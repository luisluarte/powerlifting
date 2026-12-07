#!/usr/bin/env python3
"""Local read-only / in-memory MCP Server for Powerlifting Log Extraction & Audit.

Implements the 5 required @mcp.tool() endpoints in SPEC §1.1:
  1. validate_sqlite_schema_ddl
  2. audit_date_resolution
  3. parse_prescription_check
  4. check_lexicon_coverage
  5. verify_chat_integrity

Supports --self-test CLI mode for deterministic verification without mutating
data/chat.txt or creating any extraction outputs.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:
    try:
        from mcp.server.mcpserver import MCPServer as FastMCP  # type: ignore
    except ImportError as exc:
        raise ImportError("Please run with 'mcp<2' installed.") from exc

mcp = FastMCP("powerlifting-log-mcp")

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CHAT_PATH = str(REPO_ROOT / "data" / "chat.txt")
DEFAULT_CHAT_SHA256 = "403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf"
DEFAULT_CHAT_LINES = 429
DEFAULT_CHAT_BYTES = 18528
BASELINE_BODYWEIGHT_KG = 96.0
LBS_TO_KG = 0.45359237

REQUIRED_TABLES = [
    "participants",
    "messages",
    "sessions",
    "movements_lexicon",
    "lift_entries",
    "lift_sets",
    "subjective_annotations",
    "multiplex_weekly_layers",
    "multiplex_cross_layer_edges",
]

VALID_MOVEMENT_TYPES = {
    "competition_lift",
    "close_variation",
    "accessory",
    "isolation",
    "mobility",
}

VALID_MOVEMENT_CATEGORIES = {
    "squat_pattern",
    "horizontal_press",
    "hinge_pattern",
    "quad_isolation",
    "hamstring_isolation",
    "horizontal_pull",
    "vertical_pull",
    "shoulder_isolation",
    "elbow_flexion",
    "posterior_chain_accessory",
    "mobility_warmup",
}

VALID_MULTIPLEX_LAYERS = {"squat", "bench", "deadlift"}

VALID_LOAD_SEMANTICS = {
    "total_barbell",
    "per_hand",
    "per_leg",
    "bodyweight",
    "added_to_bw",
    "unloaded",
    "unspecified",
}

REQUIRED_ALIAS_COLUMNS = [
    "normalized_surface",
    "raw_surface_examples",
    "canonical_movement_id",
    "equipment_modifier",
    "resolution_rule",
    "evidence_lines",
]

WARNING_PRECEDENCE = [
    "truncated_reps",
    "char_typo_inferred_sets",
    "headless_movement_inferred",
    "unloaded_no_prescription",
    "unspecified_load",
    "rpe_per_set_mean",
    "rpe_range_midpoint",
    "none",
]


def _fold_surface(text: str) -> str:
    """Deterministic text folding matching SPEC §1.3.6."""
    s = text.strip().lower()
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.replace("\u2019", "").replace("\u2018", "").replace("'", "")
    s = s.rstrip(":").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _highest_warning(flags: List[str]) -> str:
    for candidate in WARNING_PRECEDENCE:
        if candidate in flags:
            return candidate
    return "none"


def _infer_movement_defaults(
    movement_surface: Optional[str],
    has_weight: bool,
    is_bw: bool,
) -> Tuple[str, Optional[str]]:
    """Infers default load_semantics and intrinsic equipment_modifier from movement surface."""
    if not movement_surface:
        return ("bodyweight" if is_bw else ("total_barbell" if has_weight else "unspecified")), None

    folded = _fold_surface(movement_surface)

    equip_mod: Optional[str] = None
    if "beltless" in folded:
        equip_mod = "beltless"
    elif "2ct" in folded:
        equip_mod = "2ct"
    elif "larsen" in folded:
        equip_mod = "larsen"
    elif "feet up" in folded:
        equip_mod = "feet_up"
    elif "neutro y cerrado" in folded:
        equip_mod = "neutral_close_grip"
    elif "neutro" in folded:
        equip_mod = "neutral_grip"

    if "lu raise" in folded or "lu raises" in folded:
        return "unloaded", equip_mod
    if "chin up" in folded:
        return ("bodyweight" if is_bw else ("added_to_bw" if has_weight else "bodyweight")), equip_mod
    if "pull up" in folded or "dominadas" in folded or "hiper extension" in folded:
        return "bodyweight", equip_mod
    if "bulgara" in folded or "isquio" in folded or "esquio" in folded:
        return "per_leg", equip_mod
    if ("ext de rodilla" in folded or "extension de rodilla" in folded) and "unilateral" in folded:
        return "per_leg", equip_mod
    if (
        "mancuerna" in folded
        or "vuelos laterales" in folded
        or "elev laterales" in folded
        or "bicep polea" in folded
    ):
        return "per_hand", equip_mod
    if folded in {"bicep", "biceps"}:
        return ("per_hand" if has_weight else "unspecified"), equip_mod
    if "rear delt" in folded or "face pull" in folded:
        return ("per_hand" if has_weight else "unspecified"), equip_mod

    if is_bw:
        return "bodyweight", equip_mod
    if has_weight:
        return "total_barbell", equip_mod
    return "unspecified", equip_mod


def _parse_rpe_clause(text: str) -> Tuple[str, Optional[float], Optional[str], Optional[List[float]]]:
    """Extracts RPE clause from a prescription chunk."""
    # Per-set RPE list: @8, 9
    m_list = re.search(r"@\s*(\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?)+)", text)
    if m_list:
        vals = [float(x.strip()) for x in m_list.group(1).split(",")]
        mean_val = round(sum(vals) / len(vals), 2)
        cleaned = (text[: m_list.start()] + " " + text[m_list.end() :]).strip()
        return cleaned, mean_val, "per_set_list", vals

    # Range: @8-9 or @7-8
    m_range = re.search(r"@\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", text)
    if m_range:
        lo, hi = float(m_range.group(1)), float(m_range.group(2))
        mid = round((lo + hi) / 2.0, 2)
        cleaned = (text[: m_range.start()] + " " + text[m_range.end() :]).strip()
        return cleaned, mid, "range", None

    # Less than: @<6
    m_lt = re.search(r"@\s*<\s*(\d+(?:\.\d+)?)", text)
    if m_lt:
        val = round(float(m_lt.group(1)) - 0.5, 2)
        cleaned = (text[: m_lt.start()] + " " + text[m_lt.end() :]).strip()
        return cleaned, val, "less_than", None

    # Greater than: @>6
    m_gt = re.search(r"@\s*>\s*(\d+(?:\.\d+)?)", text)
    if m_gt:
        val = round(float(m_gt.group(1)) + 0.5, 2)
        cleaned = (text[: m_gt.start()] + " " + text[m_gt.end() :]).strip()
        return cleaned, val, "greater_than", None

    # Exact: @7 or @8.5 or @10
    m_exact = re.search(r"@\s*(\d+(?:\.\d+)?)", text)
    if m_exact:
        val = float(m_exact.group(1))
        cleaned = (text[: m_exact.start()] + " " + text[m_exact.end() :]).strip()
        return cleaned, val, "exact", None

    return text.strip(), None, None, None


def _split_prescription_chunks(line: str) -> List[str]:
    """Splits compound prescription lines into individual prescription chunks."""
    # Split on '+' outside parentheses
    plus_parts: List[str] = []
    depth = 0
    start = 0
    for idx, ch in enumerate(line):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == "+" and depth == 0:
            plus_parts.append(line[start:idx].strip())
            start = idx + 1
    plus_parts.append(line[start:].strip())

    # Split on ',' when separating complete prescriptions (e.g. '20 x6@8.5, 15 2x6@8', '20kg x 10, 25kgx10')
    comma_parts: List[str] = []
    new_rx_after_comma = re.compile(
        r"^\s*(?:bw\b|\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*(?:\d+\s*x|x(?:\s*\d+)?))"
    )
    for part in plus_parts:
        if not part:
            continue
        depth = 0
        seg_start = 0
        for idx, ch in enumerate(part):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif ch == "," and depth == 0:
                left = part[seg_start:idx].strip()
                right = part[idx + 1 :].strip()
                if re.search(r"x\s*\d+", left, flags=re.IGNORECASE) and new_rx_after_comma.match(right):
                    comma_parts.append(left)
                    seg_start = idx + 1
        tail = part[seg_start:].strip()
        if tail:
            comma_parts.append(tail)

    # Split space-separated WxR[@RPE] / W <S>x<R>[@RPE] / Wx chains
    # Token pattern matching a standalone Wx... prescription token
    wx_token_re = re.compile(
        r"\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*(?:\d+\s*x\s*\d+(?:-\d+)?|x\s*(?:\d+(?:-\d+)?)?)"
        r"(?:\s*@\s*(?:[<>]?\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)?))?",
        flags=re.IGNORECASE,
    )
    final_chunks: List[str] = []
    for part in comma_parts:
        # Never split if there's a rep list outside parens like '100kg x 12, 12, 10' or '3x 10,10,8 130kg' or 'con '
        if re.search(r"\bcon\b", part, flags=re.IGNORECASE) or "," in re.sub(r"\([^)]*\)", "", part):
            final_chunks.append(part)
            continue
        matches = list(wx_token_re.finditer(part))
        if len(matches) >= 2:
            # Verify matches cover multiple distinct tokens (not inside '3x10 70kg')
            # A true chain has each match starting with weight+x or weight+sets+x
            valid_starts = [
                m for m in matches
                if re.match(r"^\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*(?:\d+\s*x|x)", m.group(0), flags=re.IGNORECASE)
            ]
            if len(valid_starts) >= 2:
                # Check remainder outside valid_starts is only whitespace
                covered = "".join(m.group(0) for m in valid_starts)
                leftover = part
                for m in valid_starts:
                    leftover = leftover.replace(m.group(0), "", 1)
                if not leftover.strip():
                    final_chunks.extend(m.group(0).strip() for m in valid_starts)
                    continue
        final_chunks.append(part)

    return [c for c in final_chunks if c]


def _parse_single_prescription(
    chunk: str,
    movement_surface: Optional[str],
    inherited_bw: bool,
    inherited_equip: Optional[str],
    inherited_limb_sem: Optional[str],
    headless: bool,
) -> Dict[str, Any]:
    """Parses a single prescription chunk into structured fields."""
    warnings: List[str] = []
    if headless:
        warnings.append("headless_movement_inferred")

    work = chunk.strip()
    notes: List[str] = []
    tuple_reps: Optional[List[int]] = None

    # Extract parentheticals: numeric tuple '(12, 12, 11)' vs text note '(menos en vola)'
    def _paren_repl(m: re.Match[str]) -> str:
        nonlocal tuple_reps
        inner = m.group(1).strip()
        if re.fullmatch(r"\d+(?:\s*,\s*\d+)+", inner):
            tuple_reps = [int(x.strip()) for x in inner.split(",")]
        else:
            notes.append(inner)
        return " "

    work = re.sub(r"\(([^)]+)\)", _paren_repl, work)
    work = re.sub(r"\s+", " ", work).strip()

    # Extract RPE
    work, rpe_value, rpe_modifier, rpe_per_set = _parse_rpe_clause(work)
    if rpe_modifier == "per_set_list":
        warnings.append("rpe_per_set_mean")
    elif rpe_modifier == "range":
        warnings.append("rpe_range_midpoint")

    # Extract line/chunk modifiers
    chunk_equip = inherited_equip
    if re.search(r"\bbeltless\b", work, flags=re.IGNORECASE):
        chunk_equip = "beltless"
        work = re.sub(r"\bbeltless\b", " ", work, flags=re.IGNORECASE)

    limb_sem = inherited_limb_sem
    if re.search(r"\b(?:each arm|cada brazo)\b", work, flags=re.IGNORECASE):
        limb_sem = "per_hand"
        work = re.sub(r"\b(?:each arm|cada brazo)\b", " ", work, flags=re.IGNORECASE)
    if re.search(r"\bcada pata\b", work, flags=re.IGNORECASE):
        limb_sem = "per_leg"
        work = re.sub(r"\bcada pata\b", " ", work, flags=re.IGNORECASE)

    work = re.sub(r"\s+", " ", work).strip()

    sets: Optional[int] = None
    reps: Optional[int] = None
    reps_per_set: Optional[List[int]] = tuple_reps
    target_rep_range: Optional[str] = None
    weight_value: Optional[float] = None
    weight_unit: Optional[str] = None
    is_bw = inherited_bw

    # Disambiguate '<W>x<R>' vs '<S>x<R>' when no explicit 'kg'/'lbs' unit is attached
    def _is_sets_x_reps_no_weight(expr: str) -> bool:
        m_chk = re.fullmatch(
            r"(\d+(?:\.\d+)?)\s*(kg|lbs)?\s*x\s*(bw)?\s*([\d,\s-]*)",
            expr,
            flags=re.IGNORECASE,
        )
        if not m_chk:
            return False
        num_str, unit_tok, bw_tok, rep_tail = m_chk.groups()
        if unit_tok or "." in num_str or not rep_tail.strip():
            return False
        if bw_tok or inherited_bw:
            return True
        if int(num_str) <= 8:
            sem, _ = _infer_movement_defaults(movement_surface, False, False)
            if sem in ("bodyweight", "unspecified", "unloaded"):
                return True
        return False

    # Pattern A: 'Discos de 10 e sets' or 'Discos de 10 3 sets'
    m_discos = re.fullmatch(
        r"discos\s+de\s+(\d+(?:\.\d+)?)\s+(e|\d+)\s+sets?",
        work,
        flags=re.IGNORECASE,
    )
    if m_discos:
        weight_value = float(m_discos.group(1))
        weight_unit = "kg"
        sets_tok = m_discos.group(2).lower()
        if sets_tok == "e":
            sets = 3
            warnings.append("char_typo_inferred_sets")
        else:
            sets = int(sets_tok)
        limb_sem = limb_sem or "per_hand"

    # Pattern B: '5 sets' (no weight)
    elif re.fullmatch(r"(\d+)\s+sets?", work, flags=re.IGNORECASE):
        m_sets = re.fullmatch(r"(\d+)\s+sets?", work, flags=re.IGNORECASE)
        assert m_sets is not None
        sets = int(m_sets.group(1))

    # Pattern C: Form 5 '<S>x<R_or_list> con <W> [kg|lbs]'
    elif re.fullmatch(
        r"(\d+)\s*x\s*([\d,\s-]+?)\s+con\s+(\d+(?:\.\d+)?)\s*(kg|lbs)?",
        work,
        flags=re.IGNORECASE,
    ):
        m_con = re.fullmatch(
            r"(\d+)\s*x\s*([\d,\s-]+?)\s+con\s+(\d+(?:\.\d+)?)\s*(kg|lbs)?",
            work,
            flags=re.IGNORECASE,
        )
        assert m_con is not None
        sets = int(m_con.group(1))
        rep_part = m_con.group(2).strip()
        weight_value = float(m_con.group(3))
        weight_unit = (m_con.group(4) or "kg").lower()
        if "," in rep_part:
            reps_per_set = [int(x.strip()) for x in rep_part.split(",")]
        elif "-" in rep_part:
            target_rep_range = rep_part.replace(" ", "")
        else:
            reps = int(rep_part)

    # Pattern D: Form 1/3/7/8 '<W>[kg|lbs] <S>x[<R_or_range>]' or 'bw <S>x<R>'
    elif re.fullmatch(
        r"(bw|\d+(?:\.\d+)?\s*(?:kg|lbs)?)\s+(\d+)\s*x\s*([\d,\s-]*)",
        work,
        flags=re.IGNORECASE,
    ):
        m_wsr = re.fullmatch(
            r"(bw|\d+(?:\.\d+)?\s*(?:kg|lbs)?)\s+(\d+)\s*x\s*([\d,\s-]*)",
            work,
            flags=re.IGNORECASE,
        )
        assert m_wsr is not None
        w_tok = m_wsr.group(1).strip().lower()
        if w_tok == "bw":
            is_bw = True
            weight_value = BASELINE_BODYWEIGHT_KG
            weight_unit = "bw"
        else:
            m_wu = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(kg|lbs)?", w_tok)
            assert m_wu is not None
            weight_value = float(m_wu.group(1))
            weight_unit = (m_wu.group(2) or "kg").lower()
        sets = int(m_wsr.group(2))
        rep_part = m_wsr.group(3).strip()
        if rep_part:
            if "," in rep_part:
                reps_per_set = [int(x.strip()) for x in rep_part.split(",")]
            elif "-" in rep_part:
                target_rep_range = rep_part.replace(" ", "")
            else:
                reps = int(rep_part)

    # Pattern E: Form 6/7 '<S>x[<R_or_list>] <W>[kg|lbs]' (e.g. '3x10 70kg', '3x 10,10,8 130kg', '3x 90 kg')
    elif re.fullmatch(
        r"(\d+)\s*x\s*([\d,\s-]*?)\s*(\d+(?:\.\d+)?)\s*(kg|lbs)",
        work,
        flags=re.IGNORECASE,
    ):
        m_srw = re.fullmatch(
            r"(\d+)\s*x\s*([\d,\s-]*?)\s*(\d+(?:\.\d+)?)\s*(kg|lbs)",
            work,
            flags=re.IGNORECASE,
        )
        assert m_srw is not None
        sets = int(m_srw.group(1))
        rep_part = m_srw.group(2).strip()
        weight_value = float(m_srw.group(3))
        weight_unit = m_srw.group(4).lower()
        if rep_part:
            if "," in rep_part:
                reps_per_set = [int(x.strip()) for x in rep_part.split(",")]
            elif "-" in rep_part:
                target_rep_range = rep_part.replace(" ", "")
            else:
                reps = int(rep_part)

    # Pattern F: Form 2/4/7/8/9 '<W>[kg|lbs] x [<R_or_range_or_list>]' or '<W>x' (truncated)
    elif (
        not _is_sets_x_reps_no_weight(work)
        and re.fullmatch(
            r"(\d+(?:\.\d+)?)\s*(kg|lbs)?\s*x\s*([\d,\s-]*)",
            work,
            flags=re.IGNORECASE,
        )
    ):
        m_wxr = re.fullmatch(
            r"(\d+(?:\.\d+)?)\s*(kg|lbs)?\s*x\s*([\d,\s-]*)",
            work,
            flags=re.IGNORECASE,
        )
        assert m_wxr is not None
        weight_value = float(m_wxr.group(1))
        weight_unit = (m_wxr.group(2) or "kg").lower()
        rep_part = m_wxr.group(3).strip()
        if not rep_part and reps_per_set is None:
            sets = 1
            reps = None
            warnings.append("truncated_reps")
        elif rep_part:
            if "," in rep_part:
                reps_per_set = [int(x.strip()) for x in rep_part.split(",")]
                sets = len(reps_per_set)
            elif "-" in rep_part:
                target_rep_range = rep_part.replace(" ", "")
                sets = len(reps_per_set) if reps_per_set else 1
            else:
                reps = int(rep_part)
                sets = 1

    # Pattern G: Form 9 merged '<W>(kg|lbs) <rep_list>' (e.g. '40lbs 12,12,10')
    elif re.fullmatch(
        r"(\d+(?:\.\d+)?)\s*(kg|lbs)\s+(\d+(?:\s*,\s*\d+)+)",
        work,
        flags=re.IGNORECASE,
    ):
        m_wl = re.fullmatch(
            r"(\d+(?:\.\d+)?)\s*(kg|lbs)\s+(\d+(?:\s*,\s*\d+)+)",
            work,
            flags=re.IGNORECASE,
        )
        assert m_wl is not None
        weight_value = float(m_wl.group(1))
        weight_unit = m_wl.group(2).lower()
        reps_per_set = [int(x.strip()) for x in m_wl.group(3).split(",")]
        sets = len(reps_per_set)

    # Pattern H: Form 10 '<S>xbw <rep_list>' or '<S>x<R_or_range_or_list>' (no weight)
    elif re.fullmatch(
        r"(\d+)\s*x\s*(bw)?\s*([\d,\s-]+)",
        work,
        flags=re.IGNORECASE,
    ):
        m_sxr = re.fullmatch(
            r"(\d+)\s*x\s*(bw)?\s*([\d,\s-]+)",
            work,
            flags=re.IGNORECASE,
        )
        assert m_sxr is not None
        sets = int(m_sxr.group(1))
        if m_sxr.group(2):
            is_bw = True
        rep_part = m_sxr.group(3).strip()
        if "," in rep_part:
            reps_per_set = [int(x.strip()) for x in rep_part.split(",")]
        elif "-" in rep_part:
            target_rep_range = rep_part.replace(" ", "")
        else:
            reps = int(rep_part)

    # Pattern I: Unloaded / no prescription (e.g. 'Lu raises' -> empty work)
    elif work == "":
        pass

    # If tuple_reps present, reconcile sets & reps (normalize uniform tuples to scalar reps)
    if reps_per_set is not None:
        if sets is None:
            sets = len(reps_per_set)
        if len(set(reps_per_set)) == 1:
            reps = reps_per_set[0]
            reps_per_set = None
        else:
            reps = None

    has_weight = weight_value is not None
    default_sem, default_equip = _infer_movement_defaults(movement_surface, has_weight, is_bw)
    load_semantics = limb_sem or default_sem
    equipment_modifier = chunk_equip or default_equip

    if load_semantics == "bodyweight" and weight_value is None:
        weight_value = BASELINE_BODYWEIGHT_KG
        weight_unit = "bw"

    if weight_value is not None and weight_unit is not None:
        if weight_unit == "lbs":
            weight_kg_equivalent = round(weight_value * LBS_TO_KG, 2)
        else:
            weight_kg_equivalent = round(weight_value, 2)
    else:
        weight_kg_equivalent = None

    if load_semantics == "unloaded" and sets is None and reps is None:
        warnings.append("unloaded_no_prescription")
    elif load_semantics == "unspecified" and weight_value is None:
        warnings.append("unspecified_load")

    return {
        "raw_chunk": chunk.strip(),
        "sets": sets,
        "reps": reps,
        "reps_per_set": reps_per_set,
        "reps_per_set_json": json.dumps(reps_per_set) if reps_per_set is not None else None,
        "target_rep_range": target_rep_range,
        "weight_value": weight_value,
        "weight_unit": weight_unit,
        "weight_kg_equivalent": weight_kg_equivalent,
        "load_semantics": load_semantics,
        "equipment_modifier": equipment_modifier,
        "rpe_value": rpe_value,
        "rpe_modifier": rpe_modifier,
        "rpe_per_set": rpe_per_set,
        "inline_notes": notes,
        "parse_warning_flag": _highest_warning(warnings),
    }


@mcp.tool()
def validate_sqlite_schema_ddl(ddl_sql: str) -> str:
    """Executes DDL inside sqlite3 :memory: with PRAGMA foreign_keys = ON; and audits all 9 STRICT tables."""
    errors: List[str] = []
    tables_info: Dict[str, Any] = {}
    missing_tables: List[str] = []
    non_strict_tables: List[str] = []
    fk_violations: List[Any] = []
    integrity_result = "not_run"
    fk_enabled = 0

    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(ddl_sql)
        conn.execute("PRAGMA foreign_keys = ON;")
        fk_enabled = int(conn.execute("PRAGMA foreign_keys;").fetchone()[0])
        if fk_enabled != 1:
            errors.append(f"PRAGMA foreign_keys expected 1, got {fk_enabled}.")

        master_rows = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
        ).fetchall()
        present_map = {name: sql for name, sql in master_rows}

        strict_map: Dict[str, bool] = {}
        try:
            for row in conn.execute("PRAGMA table_list;").fetchall():
                # (schema, name, type, ncol, wr, strict)
                if len(row) >= 6 and row[2] == "table":
                    strict_map[row[1]] = bool(row[5])
        except sqlite3.OperationalError:
            for name, sql in present_map.items():
                strict_map[name] = bool(re.search(r"\bSTRICT\b", sql or "", flags=re.IGNORECASE))

        for req in REQUIRED_TABLES:
            if req not in present_map:
                missing_tables.append(req)

        if missing_tables:
            errors.append(f"Missing required tables: {missing_tables}")

        for name, sql in present_map.items():
            is_strict = strict_map.get(name, False)
            if not is_strict:
                non_strict_tables.append(name)
            cols = [
                {
                    "cid": r[0],
                    "name": r[1],
                    "type": r[2],
                    "notnull": bool(r[3]),
                    "default": r[4],
                    "pk": r[5],
                }
                for r in conn.execute(f'PRAGMA table_info("{name}");').fetchall()
            ]
            fks = [
                {
                    "id": r[0],
                    "seq": r[1],
                    "table": r[2],
                    "from": r[3],
                    "to": r[4],
                }
                for r in conn.execute(f'PRAGMA foreign_key_list("{name}");').fetchall()
            ]
            tables_info[name] = {
                "strict": is_strict,
                "column_count": len(cols),
                "columns": cols,
                "foreign_keys": fks,
            }

        if non_strict_tables:
            errors.append(f"Tables missing STRICT modifier: {non_strict_tables}")

        integrity_rows = conn.execute("PRAGMA integrity_check;").fetchall()
        integrity_result = integrity_rows[0][0] if integrity_rows else "unknown"
        if integrity_result != "ok":
            errors.append(f"PRAGMA integrity_check returned: {integrity_result}")

        fk_violations = [list(r) for r in conn.execute("PRAGMA foreign_key_check;").fetchall()]
        if fk_violations:
            errors.append(f"PRAGMA foreign_key_check violations: {fk_violations}")
    except sqlite3.Error as exc:
        errors.append(f"SQLite execution error: {exc}")
    finally:
        conn.close()

    status = "PASS" if not errors else "FAIL"
    return json.dumps(
        {
            "status": status,
            "sqlite_version": sqlite3.sqlite_version,
            "foreign_keys_enabled": bool(fk_enabled),
            "integrity_check": integrity_result,
            "foreign_key_check_violations": fk_violations,
            "required_tables_expected": len(REQUIRED_TABLES),
            "required_tables_present": len(REQUIRED_TABLES) - len(missing_tables),
            "missing_tables": missing_tables,
            "non_strict_tables": non_strict_tables,
            "tables": tables_info,
            "errors": errors,
        },
        indent=2,
    )


def _parse_iso_date(iso_str: str) -> dt.date:
    return dt.date.fromisoformat(iso_str[:10])


def _parse_dd_mm(raw_explicit: str, ref_year: int, wa_month: int) -> dt.date:
    m = re.fullmatch(r"\s*(\d{1,2})[-/](\d{1,2})\s*", raw_explicit)
    if not m:
        raise ValueError(f"Invalid DD-MM explicit date: {raw_explicit!r}")
    day = int(m.group(1))
    month = int(m.group(2))
    year = ref_year - 1 if (wa_month == 1 and month == 12) else ref_year
    return dt.date(year, month, day)


@mcp.tool()
def audit_date_resolution(entries_json: str) -> str:
    """Applies the monotonicity + envelope-lag date audit algorithm (SPEC §1.3.3)."""
    items = json.loads(entries_json)
    if not isinstance(items, list):
        raise ValueError("entries_json must encode a JSON list of session items.")

    indexed = list(enumerate(items))
    indexed.sort(key=lambda pair: (pair[1].get("session_seq", pair[0]), pair[0]))

    errors: List[str] = []
    resolved_rows: List[Dict[str, Any]] = []
    d_prev: Optional[dt.date] = None
    occupied: set[dt.date] = set()

    for pos, (_, item) in enumerate(indexed):
        wa_iso = item["whatsapp_timestamp_iso"]
        d_wa = _parse_iso_date(wa_iso)
        raw_exp = item.get("raw_explicit_date")
        if isinstance(raw_exp, str):
            raw_exp = raw_exp.strip() or None

        # Determine upper-bound date from next entry if available
        next_bound: Optional[dt.date] = None
        if pos + 1 < len(indexed):
            nxt = indexed[pos + 1][1]
            nxt_wa = _parse_iso_date(nxt["whatsapp_timestamp_iso"])
            nxt_raw = nxt.get("raw_explicit_date")
            if isinstance(nxt_raw, str) and nxt_raw.strip():
                try:
                    nxt_exp = _parse_dd_mm(nxt_raw, nxt_wa.year, nxt_wa.month)
                    if 0 <= (nxt_wa - nxt_exp).days <= 6:
                        next_bound = nxt_exp
                    else:
                        next_bound = nxt_wa
                except ValueError:
                    next_bound = nxt_wa
            else:
                next_bound = nxt_wa

        d_exp: Optional[dt.date] = None
        if raw_exp is None:
            resolved = d_wa
            source = "whatsapp_timestamp"
            is_merged = bool(
                item.get("is_merged_evening")
                or item.get("message_count", 1) > 1
                or len(item.get("source_message_ids", [])) > 1
            )
            flag = "merged_evening_messages" if is_merged else "none"
        else:
            d_exp = _parse_dd_mm(raw_exp, d_wa.year, d_wa.month)
            prev_month_match = (
                d_prev is not None
                and d_prev.month == d_wa.month
                and (
                    (d_exp.month == d_wa.month - 1)
                    or (d_wa.month == 1 and d_exp.month == 12)
                )
                and abs(d_exp.day - d_wa.day) <= 1
            )

            if prev_month_match:
                resolved = dt.date(d_wa.year, d_wa.month, d_exp.day)
                source = "whatsapp_override_typo"
                flag = "typo_month_corrected"
            elif (
                d_prev is not None
                and d_exp <= d_prev
                and (d_wa - d_exp).days >= 7
                and d_wa not in occupied
                and d_wa > d_prev
                and (next_bound is None or d_wa <= next_bound)
            ):
                resolved = d_wa
                source = "whatsapp_override_typo"
                flag = "typo_day_corrected"
            elif (d_prev is None or d_exp > d_prev) and 0 <= (d_wa - d_exp).days <= 6:
                resolved = d_exp
                source = "explicit_header"
                flag = "none"
            else:
                resolved = d_exp
                source = "explicit_header"
                flag = "none"
                errors.append(
                    f"Non-monotonic or out-of-envelope explicit date at seq={item.get('session_seq')}: "
                    f"raw={raw_exp}, wa={d_wa.isoformat()}, prev={d_prev.isoformat() if d_prev else None}"
                )

        if d_prev is not None and resolved <= d_prev:
            errors.append(
                f"Monotonicity violation at seq={item.get('session_seq')}: "
                f"resolved={resolved.isoformat()} <= prev={d_prev.isoformat()}"
            )

        d_prev = resolved
        occupied.add(resolved)
        resolved_rows.append(
            {
                "session_seq": item.get("session_seq", pos + 1),
                "whatsapp_timestamp_iso": wa_iso,
                "raw_explicit_date": raw_exp,
                "resolved_session_date": resolved.isoformat(),
                "date_resolution_source": source,
                "date_audit_flag": flag,
                "_d_wa": d_wa,
                "_d_exp": d_exp,
                "_resolved": resolved,
            }
        )

    # Pass 2: Retrospective batch detection (>= 2 consecutive delayed explicit_header sessions sharing d_wa)
    i = 0
    while i < len(resolved_rows):
        row = resolved_rows[i]
        is_delayed_explicit = (
            row["date_resolution_source"] == "explicit_header"
            and row["_d_exp"] is not None
            and row["_d_exp"] < row["_d_wa"]
        )
        if not is_delayed_explicit:
            i += 1
            continue
        wa_day = row["_d_wa"]
        j = i + 1
        while j < len(resolved_rows):
            nxt = resolved_rows[j]
            if (
                nxt["date_resolution_source"] == "explicit_header"
                and nxt["_d_exp"] is not None
                and nxt["_d_exp"] < nxt["_d_wa"]
                and nxt["_d_wa"] == wa_day
            ):
                j += 1
            else:
                break
        if j - i >= 2:
            for k in range(i, j):
                resolved_rows[k]["date_audit_flag"] = "retrospective_batch"
        i = j

    # Program week assignment anchored on Monday 2026-10-05 when applicable
    anchor = dt.date(2026, 10, 5)
    if resolved_rows and resolved_rows[0]["_resolved"] < anchor:
        first_d = resolved_rows[0]["_resolved"]
        anchor = first_d - dt.timedelta(days=first_d.weekday())

    flag_counts: Dict[str, int] = {}
    out_entries: List[Dict[str, Any]] = []
    for row in resolved_rows:
        pweek = ((row["_resolved"] - anchor).days // 7) + 1
        flag = row["date_audit_flag"]
        flag_counts[flag] = flag_counts.get(flag, 0) + 1
        out_entries.append(
            {
                "session_seq": row["session_seq"],
                "whatsapp_timestamp_iso": row["whatsapp_timestamp_iso"],
                "raw_explicit_date": row["raw_explicit_date"],
                "resolved_session_date": row["resolved_session_date"],
                "date_resolution_source": row["date_resolution_source"],
                "date_audit_flag": flag,
                "program_week": pweek,
            }
        )

    is_monotonic = all(
        out_entries[k]["resolved_session_date"] > out_entries[k - 1]["resolved_session_date"]
        for k in range(1, len(out_entries))
    )
    if not is_monotonic and "Monotonicity violation" not in " ".join(errors):
        errors.append("Resolved session dates are not strictly monotonic.")

    return json.dumps(
        {
            "status": "PASS" if not errors and is_monotonic else "FAIL",
            "session_count": len(out_entries),
            "is_monotonic": is_monotonic,
            "audit_flag_counts": flag_counts,
            "resolved_entries": out_entries,
            "errors": errors,
        },
        indent=2,
    )


@mcp.tool()
def parse_prescription_check(raw_block: str) -> str:
    """Parses a single-line or multi-line exercise/prescription block across all 12 canonical forms."""
    raw_lines = [ln.strip() for ln in raw_block.splitlines() if ln.strip()]
    if not raw_lines:
        return json.dumps(
            {
                "status": "error",
                "movement_surface": None,
                "movement_inferred_from_context": False,
                "prescriptions": [],
                "error": "Empty raw_block",
            },
            indent=2,
        )

    # Strip optional 'Entreno:' label from first line
    if re.match(r"^entreno\s*:\s*", raw_lines[0], flags=re.IGNORECASE):
        raw_lines[0] = re.sub(r"^entreno\s*:\s*", "", raw_lines[0], flags=re.IGNORECASE).strip()
        if not raw_lines[0]:
            raw_lines = raw_lines[1:]

    if not raw_lines:
        return json.dumps(
            {
                "status": "error",
                "movement_surface": None,
                "movement_inferred_from_context": False,
                "prescriptions": [],
                "error": "Empty raw_block after stripping header label",
            },
            indent=2,
        )

    # Boundary split e.g. 'ext3x@10' -> 'ext 3x@10'
    lines = [
        re.sub(r"([a-zA-ZáéíóúñÁÉÍÓÚÑ]+)(\d+\s*x)", r"\1 \2", ln)
        for ln in raw_lines
    ]

    # Form 9 multi-line rep tuple continuation:
    # e.g. 'Bicep polea 40lbs each arm @10' + '\n12,12,10'
    merged_lines: List[str] = []
    idx = 0
    while idx < len(lines):
        cur = lines[idx]
        if (
            idx + 1 < len(lines)
            and re.fullmatch(r"\d+(?:\s*,\s*\d+)+", lines[idx + 1])
            and re.search(r"\d+\s*(?:kg|lbs)?", cur)
            and not re.search(r"\d+\s*x", cur, flags=re.IGNORECASE)
        ):
            merged_lines.append(f"{cur} {lines[idx + 1]}")
            idx += 2
        else:
            merged_lines.append(cur)
            idx += 1

    rx_start_re = re.compile(
        r"(?:^|\s)("
        r"discos\s+de\s+\d+"
        r"|bw\s+\d+\s*x"
        r"|e\s+sets?\b"
        r"|\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*(?:\d+\s*x|x\b|x(?=\d|bw\b)|sets?\b)"
        r"|\d+(?:\.\d+)?\s*(?:kg|lbs)\b"
        r")",
        flags=re.IGNORECASE,
    )

    first = merged_lines[0]
    m_rx = rx_start_re.search(first)

    movement_surface: Optional[str] = None
    rx_lines: List[str] = []
    inherited_bw = False
    inherited_equip: Optional[str] = None
    inherited_limb: Optional[str] = None
    headless = False

    if m_rx is None:
        # Line 0 is a pure movement header (e.g. 'Squat', 'Hiper extension unilateral bw', 'Lu raises')
        movement_surface = first.rstrip(":").strip()
        if re.search(r"\bbw\b", movement_surface, flags=re.IGNORECASE):
            inherited_bw = True
        if len(merged_lines) > 1:
            rx_lines = merged_lines[1:]
        else:
            rx_lines = [""]  # e.g. 'Lu raises'
    elif m_rx.start() == 0:
        # Line 0 starts immediately with prescription tokens -> headless
        headless = True
        movement_surface = None
        rx_lines = merged_lines
    else:
        # Line 0 has both movement prefix and prescription suffix
        split_at = m_rx.start()
        movement_surface = first[:split_at].rstrip(":").strip()
        first_rx = first[split_at:].strip()
        rx_lines = [first_rx] + merged_lines[1:]

    if movement_surface:
        _, inherited_equip = _infer_movement_defaults(movement_surface, True, inherited_bw)

    prescriptions: List[Dict[str, Any]] = []
    for rline in rx_lines:
        if rline == "":
            prescriptions.append(
                _parse_single_prescription(
                    "",
                    movement_surface,
                    inherited_bw,
                    inherited_equip,
                    inherited_limb,
                    headless,
                )
            )
            continue

        # Line-level trailing limb/equipment modifiers across multiple space-separated tokens
        line_limb = inherited_limb
        line_equip = inherited_equip
        work_line = rline
        if re.search(r"\bcada pata\b", work_line, flags=re.IGNORECASE):
            line_limb = "per_leg"
            work_line = re.sub(r"\bcada pata\b", " ", work_line, flags=re.IGNORECASE).strip()
        if re.search(r"\b(?:each arm|cada brazo)\b", work_line, flags=re.IGNORECASE):
            line_limb = "per_hand"
            work_line = re.sub(r"\b(?:each arm|cada brazo)\b", " ", work_line, flags=re.IGNORECASE).strip()

        chunks = _split_prescription_chunks(work_line)
        for ch in chunks:
            prescriptions.append(
                _parse_single_prescription(
                    ch,
                    movement_surface,
                    inherited_bw,
                    line_equip,
                    line_limb,
                    headless,
                )
            )

    return json.dumps(
        {
            "movement_surface": movement_surface,
            "movement_inferred_from_context": headless,
            "prescription_count": len(prescriptions),
            "prescriptions": prescriptions,
        },
        indent=2,
    )


@mcp.tool()
def check_lexicon_coverage(
    taxonomy_json: str,
    alias_csv: str,
    raw_surfaces: List[str],
) -> str:
    """Validates movement_taxonomy.json schema, alias_lookup.csv bindings, and 100% surface coverage."""
    errors: List[str] = []
    invalid_taxonomy_entries: List[Dict[str, Any]] = []
    dangling_aliases: List[Dict[str, Any]] = []
    missing_csv_columns: List[str] = []

    try:
        taxonomy = json.loads(taxonomy_json)
    except json.JSONDecodeError as exc:
        return json.dumps({"status": "FAIL", "errors": [f"Invalid taxonomy_json: {exc}"]}, indent=2)

    if not isinstance(taxonomy, dict):
        return json.dumps(
            {"status": "FAIL", "errors": ["taxonomy_json must be a JSON object keyed by canonical_movement_id."]},
            indent=2,
        )

    movements_map = taxonomy["movements"] if isinstance(taxonomy.get("movements"), dict) else taxonomy

    required_tax_fields = {
        "movement_type",
        "movement_category",
        "primary_multiplex_layer",
        "secondary_multiplex_layer",
        "layer_transfer_weight",
        "is_unilateral",
        "default_load_semantics",
    }

    for cid, meta in movements_map.items():
        if not isinstance(meta, dict):
            invalid_taxonomy_entries.append({"canonical_movement_id": cid, "reason": "Entry is not an object"})
            continue
        missing_fields = sorted(required_tax_fields - set(meta.keys()))
        if missing_fields:
            invalid_taxonomy_entries.append({"canonical_movement_id": cid, "reason": f"Missing fields: {missing_fields}"})
            continue
        if meta["movement_type"] not in VALID_MOVEMENT_TYPES:
            invalid_taxonomy_entries.append({"canonical_movement_id": cid, "reason": f"Invalid movement_type: {meta['movement_type']}"})
        if meta["movement_category"] not in VALID_MOVEMENT_CATEGORIES:
            invalid_taxonomy_entries.append({"canonical_movement_id": cid, "reason": f"Invalid movement_category: {meta['movement_category']}"})
        if meta["primary_multiplex_layer"] not in VALID_MULTIPLEX_LAYERS:
            invalid_taxonomy_entries.append({"canonical_movement_id": cid, "reason": f"Invalid primary_multiplex_layer: {meta['primary_multiplex_layer']}"})
        sec = meta["secondary_multiplex_layer"]
        if sec is not None and sec not in VALID_MULTIPLEX_LAYERS:
            invalid_taxonomy_entries.append({"canonical_movement_id": cid, "reason": f"Invalid secondary_multiplex_layer: {sec}"})
        w = meta["layer_transfer_weight"]
        if not isinstance(w, (int, float)) or not (0.0 <= float(w) <= 1.0):
            invalid_taxonomy_entries.append({"canonical_movement_id": cid, "reason": f"Invalid layer_transfer_weight: {w}"})
        if meta["is_unilateral"] not in (0, 1, False, True):
            invalid_taxonomy_entries.append({"canonical_movement_id": cid, "reason": f"Invalid is_unilateral: {meta['is_unilateral']}"})
        if meta["default_load_semantics"] not in VALID_LOAD_SEMANTICS:
            invalid_taxonomy_entries.append({"canonical_movement_id": cid, "reason": f"Invalid default_load_semantics: {meta['default_load_semantics']}"})

    reader = csv.DictReader(io.StringIO(alias_csv.strip()))
    fieldnames = reader.fieldnames or []
    missing_csv_columns = [c for c in REQUIRED_ALIAS_COLUMNS if c not in fieldnames]
    if missing_csv_columns:
        errors.append(f"alias_csv missing columns: {missing_csv_columns}")

    normalized_map: Dict[str, str] = {}
    for row in reader:
        norm = _fold_surface(row.get("normalized_surface", ""))
        cid = (row.get("canonical_movement_id") or "").strip()
        if norm:
            normalized_map[norm] = cid
        if cid not in movements_map:
            dangling_aliases.append({"normalized_surface": norm, "canonical_movement_id": cid})
        examples = row.get("raw_surface_examples") or ""
        for ex in re.split(r"[|;]", examples):
            ex_folded = _fold_surface(ex)
            if ex_folded and ex_folded not in normalized_map:
                normalized_map[ex_folded] = cid

    unmapped_surfaces: List[str] = []
    mapped_details: List[Dict[str, str]] = []
    for surf in raw_surfaces:
        folded = _fold_surface(surf)
        if folded in normalized_map and normalized_map[folded] in movements_map:
            mapped_details.append({"raw_surface": surf, "folded": folded, "canonical_movement_id": normalized_map[folded]})
        else:
            unmapped_surfaces.append(surf)

    if invalid_taxonomy_entries:
        errors.append(f"{len(invalid_taxonomy_entries)} invalid taxonomy entries.")
    if dangling_aliases:
        errors.append(f"{len(dangling_aliases)} dangling alias references.")
    if unmapped_surfaces:
        errors.append(f"{len(unmapped_surfaces)} unmapped raw surfaces.")

    total = len(raw_surfaces)
    mapped_count = total - len(unmapped_surfaces)
    coverage_pct = round((mapped_count / total) * 100.0, 2) if total > 0 else 100.0

    return json.dumps(
        {
            "status": "PASS" if not errors else "FAIL",
            "taxonomy_count": len(movements_map),
            "alias_entries_indexed": len(normalized_map),
            "total_surfaces": total,
            "mapped_count": mapped_count,
            "coverage_pct": coverage_pct,
            "unmapped_surfaces": unmapped_surfaces,
            "invalid_taxonomy_entries": invalid_taxonomy_entries,
            "dangling_aliases": dangling_aliases,
            "missing_csv_columns": missing_csv_columns,
            "errors": errors,
        },
        indent=2,
    )


@mcp.tool()
def verify_chat_integrity(
    chat_path: str = DEFAULT_CHAT_PATH,
    expected_sha256: str = DEFAULT_CHAT_SHA256,
) -> str:
    """Checks read-only integrity of data/chat.txt (existence, 429 lines, 18528 bytes, SHA-256)."""
    p = Path(chat_path)
    errors: List[str] = []
    if not p.exists() or not p.is_file():
        return json.dumps(
            {
                "status": "FAIL",
                "exists": False,
                "chat_path": str(p),
                "errors": [f"File not found: {p}"],
            },
            indent=2,
        )

    raw_bytes = p.read_bytes()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    actual_bytes = len(raw_bytes)
    actual_lines = len(raw_bytes.splitlines())

    sha_match = actual_sha == expected_sha256
    if not sha_match:
        errors.append(f"SHA-256 mismatch: expected {expected_sha256}, got {actual_sha}")
    if actual_lines != DEFAULT_CHAT_LINES:
        errors.append(f"Line count mismatch: expected {DEFAULT_CHAT_LINES}, got {actual_lines}")
    if actual_bytes != DEFAULT_CHAT_BYTES:
        errors.append(f"Byte count mismatch: expected {DEFAULT_CHAT_BYTES}, got {actual_bytes}")

    return json.dumps(
        {
            "status": "PASS" if not errors else "FAIL",
            "exists": True,
            "chat_path": str(p),
            "byte_count": actual_bytes,
            "expected_byte_count": DEFAULT_CHAT_BYTES,
            "line_count": actual_lines,
            "expected_line_count": DEFAULT_CHAT_LINES,
            "sha256": actual_sha,
            "expected_sha256": expected_sha256,
            "sha256_match": sha_match,
            "errors": errors,
        },
        indent=2,
    )


def _run_self_test() -> None:
    print("=== powerlifting-log-mcp Self-Test ===")

    # 1. verify_chat_integrity
    chat_res = json.loads(verify_chat_integrity())
    assert chat_res["status"] == "PASS", f"verify_chat_integrity failed: {chat_res}"
    assert chat_res["line_count"] == 429
    assert chat_res["byte_count"] == 18528
    assert chat_res["sha256_match"] is True
    print(f"[PASS] verify_chat_integrity: {chat_res['line_count']} lines, {chat_res['byte_count']} bytes, sha256 verified")

    # 2. validate_sqlite_schema_ddl
    sample_ddl = """
    CREATE TABLE participants (
        participant_token TEXT PRIMARY KEY CHECK (participant_token IN ('P_ATHLETE', 'P_RESEARCHER', 'P_COACH', 'P_SYSTEM')),
        role TEXT NOT NULL,
        is_tracked_athlete INTEGER NOT NULL CHECK (is_tracked_athlete IN (0, 1)),
        baseline_bodyweight_kg REAL
    ) STRICT;
    CREATE TABLE messages (
        message_id TEXT PRIMARY KEY,
        line_start INTEGER NOT NULL,
        line_end INTEGER NOT NULL,
        whatsapp_timestamp_iso TEXT,
        participant_token TEXT NOT NULL REFERENCES participants(participant_token),
        message_class TEXT NOT NULL,
        is_extracted_to_log INTEGER NOT NULL,
        exclusion_reason TEXT,
        raw_text TEXT NOT NULL
    ) STRICT;
    CREATE TABLE sessions (
        session_id TEXT PRIMARY KEY,
        participant_token TEXT NOT NULL REFERENCES participants(participant_token),
        source_message_ids TEXT NOT NULL,
        whatsapp_timestamp_iso TEXT NOT NULL,
        raw_explicit_date TEXT,
        resolved_session_date TEXT NOT NULL,
        date_resolution_source TEXT NOT NULL,
        date_audit_flag TEXT NOT NULL,
        program_week INTEGER NOT NULL,
        program_day_label TEXT
    ) STRICT;
    CREATE TABLE movements_lexicon (
        canonical_movement_id TEXT PRIMARY KEY,
        movement_type TEXT NOT NULL,
        movement_category TEXT NOT NULL,
        primary_multiplex_layer TEXT NOT NULL,
        secondary_multiplex_layer TEXT,
        layer_transfer_weight REAL NOT NULL,
        is_unilateral INTEGER NOT NULL,
        default_load_semantics TEXT NOT NULL
    ) STRICT;
    CREATE TABLE lift_entries (
        entry_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES sessions(session_id),
        message_id TEXT NOT NULL REFERENCES messages(message_id),
        resolved_session_date TEXT NOT NULL,
        exercise_order INTEGER NOT NULL,
        prescription_order INTEGER NOT NULL,
        raw_movement_text TEXT NOT NULL,
        movement_inferred_from_context INTEGER NOT NULL,
        canonical_movement_id TEXT NOT NULL REFERENCES movements_lexicon(canonical_movement_id),
        movement_type TEXT NOT NULL,
        movement_category TEXT NOT NULL,
        primary_multiplex_layer TEXT NOT NULL,
        equipment_modifier TEXT,
        weight_value REAL,
        weight_unit TEXT,
        weight_kg_equivalent REAL,
        load_semantics TEXT NOT NULL,
        sets INTEGER,
        reps INTEGER,
        reps_per_set_json TEXT,
        target_rep_range TEXT,
        rpe_value REAL,
        rpe_modifier TEXT,
        parse_warning_flag TEXT NOT NULL DEFAULT 'none'
    ) STRICT;
    CREATE TABLE lift_sets (
        set_id TEXT PRIMARY KEY,
        entry_id TEXT NOT NULL REFERENCES lift_entries(entry_id),
        set_number INTEGER NOT NULL,
        weight_kg_equivalent REAL,
        reps INTEGER,
        rpe_value REAL,
        tonnage_kg REAL,
        estimated_1rm_kg REAL,
        e1rm_method TEXT NOT NULL
    ) STRICT;
    CREATE TABLE subjective_annotations (
        annotation_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES sessions(session_id),
        message_id TEXT NOT NULL REFERENCES messages(message_id),
        scope_type TEXT NOT NULL,
        linked_entry_id TEXT REFERENCES lift_entries(entry_id),
        linked_multiplex_layer TEXT,
        dimension TEXT NOT NULL,
        anatomical_site TEXT,
        laterality TEXT,
        severity_numeric_0_10 REAL,
        polarity TEXT NOT NULL,
        raw_excerpt TEXT NOT NULL
    ) STRICT;
    CREATE TABLE multiplex_weekly_layers (
        layer_week_id TEXT PRIMARY KEY,
        program_week INTEGER NOT NULL,
        multiplex_layer TEXT NOT NULL,
        week_start_date TEXT NOT NULL,
        week_end_date TEXT NOT NULL,
        session_count INTEGER NOT NULL,
        layer_status TEXT NOT NULL,
        top_set_e1rm_kg REAL,
        peak_load_kg REAL,
        total_working_sets INTEGER NOT NULL,
        total_reps INTEGER NOT NULL,
        total_tonnage_kg REAL NOT NULL,
        weighted_support_tonnage_kg REAL NOT NULL,
        specificity_share REAL,
        mean_rpe REAL,
        pre_readiness_score REAL,
        intra_post_pain_flag INTEGER NOT NULL,
        UNIQUE (program_week, multiplex_layer)
    ) STRICT;
    CREATE TABLE multiplex_cross_layer_edges (
        edge_id TEXT PRIMARY KEY,
        edge_kind TEXT NOT NULL,
        program_week_from INTEGER NOT NULL,
        program_week_to INTEGER NOT NULL,
        layer_from TEXT NOT NULL,
        layer_to TEXT NOT NULL,
        delta_sets INTEGER,
        delta_tonnage_kg REAL,
        delta_top_e1rm_kg REAL,
        coupling_mechanism TEXT NOT NULL,
        coupling_strength REAL,
        FOREIGN KEY (program_week_from, layer_from) REFERENCES multiplex_weekly_layers(program_week, multiplex_layer),
        FOREIGN KEY (program_week_to, layer_to) REFERENCES multiplex_weekly_layers(program_week, multiplex_layer)
    ) STRICT;
    """
    ddl_res = json.loads(validate_sqlite_schema_ddl(sample_ddl))
    assert ddl_res["status"] == "PASS", f"validate_sqlite_schema_ddl failed: {ddl_res}"
    assert ddl_res["required_tables_present"] == 9
    assert ddl_res["non_strict_tables"] == []
    bad_ddl_res = json.loads(validate_sqlite_schema_ddl("CREATE TABLE participants (id TEXT PRIMARY KEY);"))
    assert bad_ddl_res["status"] == "FAIL"
    print(f"[PASS] validate_sqlite_schema_ddl: 9/9 STRICT tables verified (SQLite {ddl_res['sqlite_version']})")

    # 3. audit_date_resolution across all 21 sessions from SPEC §1.3.3
    sessions_21 = [
        {"session_seq": 1, "whatsapp_timestamp_iso": "2026-10-05T21:43:24", "raw_explicit_date": None, "is_merged_evening": True},
        {"session_seq": 2, "whatsapp_timestamp_iso": "2026-10-07T08:19:46", "raw_explicit_date": "06-10"},
        {"session_seq": 3, "whatsapp_timestamp_iso": "2026-10-07T21:31:24", "raw_explicit_date": "07-10"},
        {"session_seq": 4, "whatsapp_timestamp_iso": "2026-10-09T20:02:22", "raw_explicit_date": "09-10"},
        {"session_seq": 5, "whatsapp_timestamp_iso": "2026-10-13T01:49:59", "raw_explicit_date": "12-10"},
        {"session_seq": 6, "whatsapp_timestamp_iso": "2026-10-14T20:57:10", "raw_explicit_date": "13-10"},
        {"session_seq": 7, "whatsapp_timestamp_iso": "2026-10-14T21:29:12", "raw_explicit_date": "14-10"},
        {"session_seq": 8, "whatsapp_timestamp_iso": "2026-10-15T15:30:35", "raw_explicit_date": "15-10"},
        {"session_seq": 9, "whatsapp_timestamp_iso": "2026-10-20T20:34:52", "raw_explicit_date": "19-10"},
        {"session_seq": 10, "whatsapp_timestamp_iso": "2026-10-20T20:57:11", "raw_explicit_date": "20-10"},
        {"session_seq": 11, "whatsapp_timestamp_iso": "2026-10-21T20:42:26", "raw_explicit_date": "14-10"},
        {"session_seq": 12, "whatsapp_timestamp_iso": "2026-10-22T18:21:47", "raw_explicit_date": "22-10"},
        {"session_seq": 13, "whatsapp_timestamp_iso": "2026-10-23T21:43:02", "raw_explicit_date": "23-10"},
        {"session_seq": 14, "whatsapp_timestamp_iso": "2026-10-30T11:38:42", "raw_explicit_date": "26-10"},
        {"session_seq": 15, "whatsapp_timestamp_iso": "2026-10-30T11:41:40", "raw_explicit_date": "27-10"},
        {"session_seq": 16, "whatsapp_timestamp_iso": "2026-10-30T11:45:19", "raw_explicit_date": "28-10"},
        {"session_seq": 17, "whatsapp_timestamp_iso": "2026-10-30T11:46:56", "raw_explicit_date": "29-10"},
        {"session_seq": 18, "whatsapp_timestamp_iso": "2026-10-30T16:41:14", "raw_explicit_date": "30-10"},
        {"session_seq": 19, "whatsapp_timestamp_iso": "2026-11-02T23:06:26", "raw_explicit_date": "02-11"},
        {"session_seq": 20, "whatsapp_timestamp_iso": "2026-11-04T19:38:11", "raw_explicit_date": "03-11"},
        {"session_seq": 21, "whatsapp_timestamp_iso": "2026-11-04T21:01:09", "raw_explicit_date": "04-10"},
    ]
    date_res = json.loads(audit_date_resolution(json.dumps(sessions_21)))
    assert date_res["status"] == "PASS", f"audit_date_resolution failed: {date_res}"
    assert date_res["session_count"] == 21
    assert date_res["is_monotonic"] is True
    by_seq = {e["session_seq"]: e for e in date_res["resolved_entries"]}
    assert by_seq[1]["date_audit_flag"] == "merged_evening_messages"
    assert by_seq[6]["date_audit_flag"] == "none"
    assert by_seq[11]["resolved_session_date"] == "2026-10-21"
    assert by_seq[11]["date_audit_flag"] == "typo_day_corrected"
    assert by_seq[14]["date_audit_flag"] == "retrospective_batch"
    assert by_seq[17]["date_audit_flag"] == "retrospective_batch"
    assert by_seq[18]["date_audit_flag"] == "none"
    assert by_seq[20]["date_audit_flag"] == "none"
    assert by_seq[21]["resolved_session_date"] == "2026-11-04"
    assert by_seq[21]["date_audit_flag"] == "typo_month_corrected"
    print(f"[PASS] audit_date_resolution: 21 sessions monotonic, flags={date_res['audit_flag_counts']}")

    # 4. parse_prescription_check across all 12 forms + malformed tokens
    p1 = json.loads(parse_prescription_check("Squat 180x5 + 170 2x5"))
    assert p1["prescription_count"] == 2 and p1["prescriptions"][0]["sets"] == 1 and p1["prescriptions"][1]["sets"] == 2

    p2 = json.loads(parse_prescription_check("Bicep polea 40lbs each arm @10\n12,12,10"))
    assert p2["prescription_count"] == 1
    assert p2["prescriptions"][0]["reps_per_set"] == [12, 12, 10]
    assert p2["prescriptions"][0]["weight_kg_equivalent"] == 18.14
    assert p2["prescriptions"][0]["load_semantics"] == "per_hand"

    p3 = json.loads(parse_prescription_check("Hiper extension unilateral bw\n3x12 @8-9"))
    assert p3["prescriptions"][0]["sets"] == 3 and p3["prescriptions"][0]["reps"] == 12
    assert p3["prescriptions"][0]["weight_kg_equivalent"] == 96.0
    assert p3["prescriptions"][0]["load_semantics"] == "bodyweight"
    assert p3["prescriptions"][0]["rpe_value"] == 8.5
    assert p3["prescriptions"][0]["parse_warning_flag"] == "rpe_range_midpoint"

    p4 = json.loads(parse_prescription_check("Inclinado con mancuernas\n40x10@9 40x8@9 40x"))
    assert p4["prescription_count"] == 3
    assert p4["prescriptions"][2]["parse_warning_flag"] == "truncated_reps"
    assert p4["prescriptions"][2]["reps"] is None

    p5 = json.loads(parse_prescription_check("Vuelos laterales\nDiscos de 10 e sets @10"))
    assert p5["prescriptions"][0]["sets"] == 3
    assert p5["prescriptions"][0]["weight_kg_equivalent"] == 10.0
    assert p5["prescriptions"][0]["parse_warning_flag"] == "char_typo_inferred_sets"

    p6 = json.loads(parse_prescription_check("Lu raises"))
    assert p6["prescriptions"][0]["load_semantics"] == "unloaded"
    assert p6["prescriptions"][0]["parse_warning_flag"] == "unloaded_no_prescription"

    p7 = json.loads(parse_prescription_check("Extension de rodilla unilateral\n35kg x 12,12 @8, 9"))
    assert p7["prescriptions"][0]["sets"] == 2
    assert p7["prescriptions"][0]["reps"] == 12
    assert p7["prescriptions"][0]["reps_per_set"] is None
    assert p7["prescriptions"][0]["reps_per_set_json"] is None
    assert p7["prescriptions"][0]["rpe_value"] == 8.5
    assert p7["prescriptions"][0]["rpe_per_set"] == [8.0, 9.0]
    assert p7["prescriptions"][0]["parse_warning_flag"] == "rpe_per_set_mean"

    p8 = json.loads(parse_prescription_check("Bulgaras\n70kg x10 70kg x10 100kg x8 cada pata"))
    assert p8["prescription_count"] == 3
    assert all(x["load_semantics"] == "per_leg" for x in p8["prescriptions"])

    p9 = json.loads(parse_prescription_check("200x5@7\n170 3x5"))
    assert p9["movement_inferred_from_context"] is True
    assert p9["prescriptions"][0]["parse_warning_flag"] == "headless_movement_inferred"

    p10 = json.loads(parse_prescription_check("Cuad ext3x@10 90 kg (11,10,10)"))
    assert p10["movement_surface"] == "Cuad ext"
    assert p10["prescriptions"][0]["reps_per_set"] == [11, 10, 10]
    assert p10["prescriptions"][0]["weight_kg_equivalent"] == 90.0

    p11 = json.loads(parse_prescription_check("Remo en polea 80x10-12@10 (12,11,11)"))
    assert p11["prescriptions"][0]["target_rep_range"] == "10-12"
    assert p11["prescriptions"][0]["reps_per_set"] == [12, 11, 11]

    p12 = json.loads(parse_prescription_check("Rear delt fly’s 3x10@10"))
    assert p12["prescriptions"][0]["load_semantics"] == "unspecified"
    assert p12["prescriptions"][0]["parse_warning_flag"] == "unspecified_load"

    p13 = json.loads(parse_prescription_check("Dominadas 3xbw 12,10,10 @9"))
    assert p13["prescriptions"][0]["sets"] == 3
    assert p13["prescriptions"][0]["reps_per_set"] == [12, 10, 10]
    assert p13["prescriptions"][0]["load_semantics"] == "bodyweight"
    assert p13["prescriptions"][0]["weight_kg_equivalent"] == 96.0

    p14 = json.loads(parse_prescription_check("Chin up 20 x6@8.5, 15 2x6@8"))
    assert p14["prescription_count"] == 2
    assert p14["prescriptions"][0]["load_semantics"] == "added_to_bw"
    assert p14["prescriptions"][0]["weight_kg_equivalent"] == 20.0
    assert p14["prescriptions"][1]["sets"] == 2 and p14["prescriptions"][1]["reps"] == 6

    p_empty = json.loads(parse_prescription_check("Entreno:"))
    assert p_empty["status"] == "error" and p_empty["prescriptions"] == [] and "error" in p_empty
    print("[PASS] parse_prescription_check: all 12 canonical forms, malformed tokens, uniform tuple normalization, and empty Entreno guard verified")

    # 5. check_lexicon_coverage (both wrapped §6.1 format and flat dict + apostrophe folding)
    assert _fold_surface("Rear delt fly’s") == "rear delt flys"
    sample_tax_wrapped = json.dumps(
        {
            "schema_version": "1.0.0",
            "source_chat_sha256": DEFAULT_CHAT_SHA256,
            "movements": {
                "competition_squat": {
                    "movement_type": "competition_lift",
                    "movement_category": "squat_pattern",
                    "primary_multiplex_layer": "squat",
                    "secondary_multiplex_layer": None,
                    "layer_transfer_weight": 0.0,
                    "is_unilateral": 0,
                    "default_load_semantics": "total_barbell",
                },
                "standing_leg_curl": {
                    "movement_type": "isolation",
                    "movement_category": "hamstring_isolation",
                    "primary_multiplex_layer": "deadlift",
                    "secondary_multiplex_layer": "squat",
                    "layer_transfer_weight": 0.15,
                    "is_unilateral": 1,
                    "default_load_semantics": "per_leg",
                },
                "rear_delt_fly": {
                    "movement_type": "isolation",
                    "movement_category": "shoulder_isolation",
                    "primary_multiplex_layer": "bench",
                    "secondary_multiplex_layer": None,
                    "layer_transfer_weight": 0.0,
                    "is_unilateral": 0,
                    "default_load_semantics": "unspecified",
                },
            },
        }
    )
    sample_csv = (
        "normalized_surface,raw_surface_examples,canonical_movement_id,equipment_modifier,resolution_rule,evidence_lines\n"
        "squat,Squat|Squat:,competition_squat,,exact_canonical,108\n"
        "esquio de pie,Esquio de pie,standing_leg_curl,,orthographic_repair,373\n"
        "rear delt flys,Rear delt fly’s,rear_delt_fly,,orthographic_repair,171\n"
    )
    cov_pass = json.loads(check_lexicon_coverage(sample_tax_wrapped, sample_csv, ["Squat:", "Esquio de pie", "Rear delt fly’s"]))
    assert cov_pass["status"] == "PASS" and cov_pass["unmapped_surfaces"] == [] and cov_pass["taxonomy_count"] == 3
    cov_fail = json.loads(check_lexicon_coverage(sample_tax_wrapped, sample_csv, ["Squat:", "Unknown lift"]))
    assert cov_fail["status"] == "FAIL" and cov_fail["unmapped_surfaces"] == ["Unknown lift"]
    # Also verify flat taxonomy dict fallback
    sample_tax_flat = json.dumps(json.loads(sample_tax_wrapped)["movements"])
    cov_flat = json.loads(check_lexicon_coverage(sample_tax_flat, sample_csv, ["Rear delt fly’s"]))
    assert cov_flat["status"] == "PASS" and cov_flat["taxonomy_count"] == 3
    print("[PASS] check_lexicon_coverage: wrapped §6.1 & flat taxonomy formats, apostrophe folding, and unmapped surface detection verified")

    print("=== All powerlifting-log-mcp self-tests passed! ===")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        _run_self_test()
    else:
        mcp.run()
