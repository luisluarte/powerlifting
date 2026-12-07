#!/usr/bin/env python3
"""Deterministic Stage-2 Run A WhatsApp Powerlifting ETL Pipeline.

Extracts data/chat.txt + data/lexicon/* into a STRICT SQLite database
(data/powerlifting.sqlite) and 9 deterministic UTF-8 RFC-4180 CSVs
(data/processed/*.csv) using Python 3 stdlib only.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

EXPECTED_CHAT_SHA256 = "403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf"
EXPECTED_CHAT_LINES = 429
EXPECTED_CHAT_BYTES = 18528

BASELINE_ANCHOR_DATE = dt.date(2026, 10, 5)
DEFAULT_BODYWEIGHT_KG = 96.0
LBS_TO_KG = 0.45359237

SYSTEM_EVENT_RE = re.compile(
    r"^\[(\d{1,2}/\d{1,2}/\d{2}),\s(\d{1,2}:\d{2}:\d{2}\s[AP]M)\]\s-\s(.*)$"
)
STANDARD_MSG_RE = re.compile(
    r"^\[(\d{1,2}/\d{1,2}/\d{2}),\s(\d{1,2}:\d{2}:\d{2}\s[AP]M)\]\s([^:]+):\s(.*)$"
)
EXPLICIT_DATE_RE = re.compile(r"^(\d{2}-\d{2})$")
DAY_LABEL_RE = re.compile(r"^Dia\s+\d+\s+semana\s+\d+$", re.IGNORECASE)
BW_ANCHOR_RE = re.compile(r"^Bw\s*:\s*(\d+(?:\.\d+)?)$", re.IGNORECASE)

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

TABLE_PRIMARY_KEYS = {
    "participants": "participant_token",
    "messages": "message_id",
    "sessions": "session_id",
    "movements_lexicon": "canonical_movement_id",
    "lift_entries": "entry_id",
    "lift_sets": "set_id",
    "subjective_annotations": "annotation_id",
    "multiplex_weekly_layers": "layer_week_id",
    "multiplex_cross_layer_edges": "edge_id",
}


def fold_surface(text: str) -> str:
    """Deterministic text folding matching docs/movement_taxonomy_agent.md §2."""
    s = text.strip()
    s = re.sub(r"^entreno\s*:\s*", "", s, flags=re.IGNORECASE).strip()
    s = s.replace("\u2019", "").replace("\u2018", "").replace("'", "")
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.lower()
    s = s.rstrip(":").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def fold_text_basic(text: str) -> str:
    """Accent-folded lowercase string for subjective clause classification."""
    s = unicodedata.normalize("NFD", text.strip())
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u2019", "'").replace("\u2018", "'")
    s = re.sub(r"\s+", " ", s.lower()).strip()
    return s


def highest_warning(flags: List[str]) -> str:
    for candidate in WARNING_PRECEDENCE:
        if candidate in flags:
            return candidate
    return "none"


def load_canonical_ddl(schema_path: Path) -> str:
    content = schema_path.read_text(encoding="utf-8")
    m = re.search(
        r"<!--\s*CANONICAL_DDL_START\s*-->\s*```sql\s*(.*?)\s*```\s*<!--\s*CANONICAL_DDL_END\s*-->",
        content,
        flags=re.DOTALL,
    )
    if not m:
        raise ValueError(f"Could not find CANONICAL_DDL markers in {schema_path}")
    return m.group(1)


def verify_source_chat(chat_path: Path) -> bytes:
    raw_bytes = chat_path.read_bytes()
    sha = hashlib.sha256(raw_bytes).hexdigest()
    n_lines = len(raw_bytes.splitlines())
    if sha != EXPECTED_CHAT_SHA256 or n_lines != EXPECTED_CHAT_LINES or len(raw_bytes) != EXPECTED_CHAT_BYTES:
        raise RuntimeError(
            f"chat.txt integrity check failed: lines={n_lines}, bytes={len(raw_bytes)}, sha256={sha}"
        )
    return raw_bytes


def parse_whatsapp_timestamp(date_str: str, time_str: str) -> str:
    parsed = dt.datetime.strptime(f"{date_str} {time_str}", "%m/%d/%y %I:%M:%S %p")
    return parsed.strftime("%Y-%m-%dT%H:%M:%S")


def parse_messages(
    chat_lines: List[str],
    pii_participants: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Stage 1: Parse 429 lines into 224 stitched messages M_0001..M_0224."""
    messages: List[Dict[str, Any]] = []

    if not chat_lines:
        raise ValueError("Empty chat.txt")

    # Line 1 E2E encryption preamble
    messages.append(
        {
            "line_start": 1,
            "line_end": 1,
            "whatsapp_timestamp_iso": None,
            "participant_token": pii_participants["SYSTEM"]["participant_token"],
            "raw_text": chat_lines[0],
            "_is_system_preamble": True,
            "_is_system_event": False,
        }
    )

    for line_no in range(2, len(chat_lines) + 1):
        line = chat_lines[line_no - 1]
        m_sys = SYSTEM_EVENT_RE.match(line)
        if m_sys:
            ts_iso = parse_whatsapp_timestamp(m_sys.group(1), m_sys.group(2))
            messages.append(
                {
                    "line_start": line_no,
                    "line_end": line_no,
                    "whatsapp_timestamp_iso": ts_iso,
                    "participant_token": pii_participants["SYSTEM"]["participant_token"],
                    "raw_text": m_sys.group(3),
                    "_is_system_preamble": False,
                    "_is_system_event": True,
                }
            )
            continue

        m_std = STANDARD_MSG_RE.match(line)
        if m_std:
            ts_iso = parse_whatsapp_timestamp(m_std.group(1), m_std.group(2))
            raw_sender = m_std.group(3).strip()
            if raw_sender not in pii_participants:
                raise KeyError(f"Unmapped sender at line {line_no}: {raw_sender!r}")
            token = pii_participants[raw_sender]["participant_token"]
            messages.append(
                {
                    "line_start": line_no,
                    "line_end": line_no,
                    "whatsapp_timestamp_iso": ts_iso,
                    "participant_token": token,
                    "raw_text": m_std.group(4),
                    "_is_system_preamble": False,
                    "_is_system_event": False,
                }
            )
            continue

        # Continuation line -> stitch onto preceding message
        messages[-1]["raw_text"] += "\n" + line
        messages[-1]["line_end"] = line_no

    for idx, msg in enumerate(messages, start=1):
        msg["message_id"] = f"M_{idx:04d}"

    return messages


def is_training_fragment_candidate(raw_text: str) -> bool:
    """Identifies unheaded training fragments (e.g. 'Squat 180x5 + 170 2x5', 'Bp 140x5 + 120 3x5')
    and immediate post-fragment subjective notes ('Incomodidad en el hombro', 'Tieso como palo')."""
    txt = raw_text.strip()
    folded = fold_text_basic(txt)
    # Must not be banter/meta-question
    if any(kw in folded for kw in ("luigi", "banearon", "torneo", "fechipo", "recurso")):
        return False
    # Contains explicit prescription like 180x5 or 120 3x5
    if re.search(r"\b\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*(?:\d+\s*x\s*\d+|x\s*\d+)", txt, flags=re.IGNORECASE):
        return True
    return False


def is_followup_subjective_fragment(raw_text: str) -> bool:
    folded = fold_text_basic(raw_text)
    if len(folded) > 80 or "?" in folded or "¿" in folded:
        return False
    return bool(
        re.search(
            r"\b(incomodidad|dolor|tieso|doms|molestia|fatiga|cansancio|pinchaz|hombro|rodilla|espalda|cadera)\b",
            folded,
        )
    )


def classify_messages(messages: List[Dict[str, Any]]) -> None:
    """Assigns message_class, is_extracted_to_log, exclusion_reason per docs/extraction_rules.md §2."""
    # First pass: classify non-athlete, system, deleted, media, forwarded, anthropometric, intent, explicit logs, and lift fragments
    last_fragment_dt: Optional[dt.datetime] = None

    for msg in messages:
        token = msg["participant_token"]
        raw = msg["raw_text"]
        line_start = msg["line_start"]

        if token == "P_SYSTEM":
            msg["message_class"] = "system_event"
            msg["is_extracted_to_log"] = 0
            msg["exclusion_reason"] = "system_preamble" if msg["_is_system_preamble"] else "system_event"
            continue

        if token in ("P_COACH", "P_RESEARCHER"):
            msg["is_extracted_to_log"] = 0
            ts = msg["whatsapp_timestamp_iso"] or ""
            date_part = ts[:10]
            # Synthetic syntax demos (9/27/26 L21 Nashiet, L23-37 Luis Luarte)
            if date_part == "2026-09-27" and 21 <= line_start <= 37 and line_start != 22:
                msg["message_class"] = "synthetic_demo"
                msg["exclusion_reason"] = "synthetic_demo"
            # Logging protocol instructions (9/27/26 L38-39 Nashiet, 10/5/26 L110-113 Luis & Nashiet)
            elif (date_part == "2026-09-27" and line_start in (38, 39)) or (
                date_part == "2026-10-05" and 110 <= line_start <= 113
            ):
                msg["message_class"] = "instruction"
                msg["exclusion_reason"] = "instruction"
            else:
                msg["message_class"] = "banter"
                msg["exclusion_reason"] = "non_athlete_sender"
            continue

        # P_ATHLETE
        stripped = raw.strip()
        first_line = stripped.splitlines()[0].strip() if stripped else ""

        if stripped == "Eliminaste este mensaje.":
            msg["message_class"] = "deleted"
            msg["is_extracted_to_log"] = 0
            msg["exclusion_reason"] = "deleted_message"
        elif "<sticker omitido>" in stripped or "<imagen omitida>" in stripped:
            msg["message_class"] = "media_omitted"
            msg["is_extracted_to_log"] = 0
            msg["exclusion_reason"] = "media_omitted"
        elif stripped.startswith("[Reenviado]"):
            msg["message_class"] = "forwarded_external"
            msg["is_extracted_to_log"] = 0
            msg["exclusion_reason"] = "forwarded_external"
        elif BW_ANCHOR_RE.fullmatch(stripped):
            msg["message_class"] = "anthropometric"
            msg["is_extracted_to_log"] = 1
            msg["exclusion_reason"] = None
        elif re.match(r"^Hoy\s+comp\s+dl\b", stripped, flags=re.IGNORECASE):
            msg["message_class"] = "training_intent"
            msg["is_extracted_to_log"] = 1
            msg["exclusion_reason"] = None
        elif EXPLICIT_DATE_RE.fullmatch(first_line):
            msg["message_class"] = "training_log"
            msg["is_extracted_to_log"] = 1
            msg["exclusion_reason"] = None
        elif is_training_fragment_candidate(stripped):
            msg["message_class"] = "training_fragment"
            msg["is_extracted_to_log"] = 1
            msg["exclusion_reason"] = None
            last_fragment_dt = dt.datetime.fromisoformat(msg["whatsapp_timestamp_iso"])
        elif (
            last_fragment_dt is not None
            and msg["whatsapp_timestamp_iso"] is not None
            and (dt.datetime.fromisoformat(msg["whatsapp_timestamp_iso"]) - last_fragment_dt).total_seconds() <= 14400
            and dt.datetime.fromisoformat(msg["whatsapp_timestamp_iso"]).date() == last_fragment_dt.date()
            and is_followup_subjective_fragment(stripped)
        ):
            msg["message_class"] = "training_fragment"
            msg["is_extracted_to_log"] = 1
            msg["exclusion_reason"] = None
            last_fragment_dt = dt.datetime.fromisoformat(msg["whatsapp_timestamp_iso"])
        else:
            msg["message_class"] = "banter"
            msg["is_extracted_to_log"] = 0
            msg["exclusion_reason"] = "banter"


def build_and_resolve_sessions(messages: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """Groups training_fragment / training_log / training_intent into 21 chronological sessions S_01..S_21."""
    candidates: List[Dict[str, Any]] = []
    frag_cluster: List[Dict[str, Any]] = []
    intent_msgs: List[Dict[str, Any]] = []

    def flush_fragments() -> None:
        nonlocal frag_cluster
        if not frag_cluster:
            return
        candidates.append(
            {
                "messages": list(frag_cluster),
                "raw_explicit_date": None,
                "program_day_label": None,
                "whatsapp_timestamp_iso": min(m["whatsapp_timestamp_iso"] for m in frag_cluster),
            }
        )
        frag_cluster = []

    for msg in messages:
        mclass = msg["message_class"]
        if mclass == "training_fragment":
            if frag_cluster:
                prev_dt = dt.datetime.fromisoformat(frag_cluster[-1]["whatsapp_timestamp_iso"])
                cur_dt = dt.datetime.fromisoformat(msg["whatsapp_timestamp_iso"])
                if cur_dt.date() == prev_dt.date() and (cur_dt - prev_dt).total_seconds() <= 14400:
                    frag_cluster.append(msg)
                else:
                    flush_fragments()
                    frag_cluster = [msg]
            else:
                frag_cluster = [msg]
        elif mclass == "training_log":
            flush_fragments()
            lines = [ln.rstrip() for ln in msg["raw_text"].splitlines()]
            raw_exp = lines[0].strip()
            day_label = None
            if len(lines) > 1 and DAY_LABEL_RE.fullmatch(lines[1].strip()):
                day_label = lines[1].strip()
            candidates.append(
                {
                    "messages": [msg],
                    "raw_explicit_date": raw_exp,
                    "program_day_label": day_label,
                    "whatsapp_timestamp_iso": msg["whatsapp_timestamp_iso"],
                }
            )
        elif mclass == "training_intent":
            intent_msgs.append(msg)

    flush_fragments()

    # Pass 1: Date resolution
    d_prev: Optional[dt.date] = None
    occupied: set[dt.date] = set()
    resolved_list: List[Dict[str, Any]] = []

    def parse_dd_mm(raw_exp: str, ref_year: int, wa_month: int) -> dt.date:
        day_s, mon_s = raw_exp.split("-")
        day, mon = int(day_s), int(mon_s)
        yr = ref_year - 1 if (wa_month == 1 and mon == 12) else ref_year
        return dt.date(yr, mon, day)

    for idx, cand in enumerate(candidates):
        wa_iso = cand["whatsapp_timestamp_iso"]
        d_wa = dt.date.fromisoformat(wa_iso[:10])
        raw_exp = cand["raw_explicit_date"]

        next_bound: Optional[dt.date] = None
        if idx + 1 < len(candidates):
            nxt = candidates[idx + 1]
            nxt_wa = dt.date.fromisoformat(nxt["whatsapp_timestamp_iso"][:10])
            if nxt["raw_explicit_date"]:
                nxt_exp = parse_dd_mm(nxt["raw_explicit_date"], nxt_wa.year, nxt_wa.month)
                next_bound = nxt_exp if 0 <= (nxt_wa - nxt_exp).days <= 6 else nxt_wa
            else:
                next_bound = nxt_wa

        d_exp: Optional[dt.date] = None
        if raw_exp is None:
            resolved = d_wa
            source = "whatsapp_timestamp"
            flag = "merged_evening_messages" if len(cand["messages"]) > 1 else "none"
        else:
            d_exp = parse_dd_mm(raw_exp, d_wa.year, d_wa.month)
            prev_month_match = (
                d_prev is not None
                and d_prev.month == d_wa.month
                and ((d_exp.month == d_wa.month - 1) or (d_wa.month == 1 and d_exp.month == 12))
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
                raise RuntimeError(
                    f"Date resolution failed at candidate {idx+1}: raw={raw_exp}, wa={d_wa}, prev={d_prev}"
                )

        if d_prev is not None and resolved <= d_prev:
            raise RuntimeError(f"Monotonicity violation at candidate {idx+1}: {resolved} <= {d_prev}")

        d_prev = resolved
        occupied.add(resolved)
        resolved_list.append(
            {
                "messages": cand["messages"],
                "whatsapp_timestamp_iso": wa_iso,
                "raw_explicit_date": raw_exp,
                "resolved_date": resolved,
                "date_resolution_source": source,
                "date_audit_flag": flag,
                "program_day_label": cand["program_day_label"],
                "_d_wa": d_wa,
                "_d_exp": d_exp,
            }
        )

    # Pass 2: Retrospective batch detection (>= 2 delayed explicit_header sessions sharing d_wa)
    i = 0
    while i < len(resolved_list):
        row = resolved_list[i]
        is_delayed = (
            row["date_resolution_source"] == "explicit_header"
            and row["_d_exp"] is not None
            and row["_d_exp"] < row["_d_wa"]
        )
        if not is_delayed:
            i += 1
            continue
        wa_day = row["_d_wa"]
        j = i + 1
        while j < len(resolved_list):
            nxt = resolved_list[j]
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
                resolved_list[k]["date_audit_flag"] = "retrospective_batch"
        i = j

    # Merge same-day training_intent messages into matching session (e.g. M_0190 into S_18)
    for imsg in intent_msgs:
        im_date = dt.date.fromisoformat(imsg["whatsapp_timestamp_iso"][:10])
        matched = [r for r in resolved_list if r["resolved_date"] == im_date]
        if not matched:
            raise RuntimeError(f"No session found on {im_date} for training_intent {imsg['message_id']}")
        target = matched[0]
        target["messages"].append(imsg)
        target["messages"].sort(key=lambda m: m["line_start"])
        target["whatsapp_timestamp_iso"] = min(m["whatsapp_timestamp_iso"] for m in target["messages"])

    sessions: List[Dict[str, Any]] = []
    msg_to_session: Dict[str, str] = {}
    for idx, row in enumerate(resolved_list, start=1):
        sid = f"S_{idx:02d}"
        src_ids = [m["message_id"] for m in row["messages"]]
        for mid in src_ids:
            msg_to_session[mid] = sid
        pweek = ((row["resolved_date"] - BASELINE_ANCHOR_DATE).days // 7) + 1
        sessions.append(
            {
                "session_id": sid,
                "participant_token": "P_ATHLETE",
                "source_message_ids": json.dumps(src_ids, separators=(",", ":")),
                "whatsapp_timestamp_iso": row["whatsapp_timestamp_iso"],
                "raw_explicit_date": row["raw_explicit_date"],
                "resolved_session_date": row["resolved_date"].isoformat(),
                "date_resolution_source": row["date_resolution_source"],
                "date_audit_flag": row["date_audit_flag"],
                "program_week": pweek,
                "program_day_label": row["program_day_label"],
                "_messages": row["messages"],
            }
        )

    return sessions, msg_to_session


def load_lexicon(lexicon_dir: Path) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    pii_data = json.loads((lexicon_dir / "participant_pii_map.json").read_text(encoding="utf-8"))
    pii_map = pii_data["participants"]

    tax_data = json.loads((lexicon_dir / "movement_taxonomy.json").read_text(encoding="utf-8"))
    taxonomy = tax_data["movements"]

    alias_map: Dict[str, Dict[str, Any]] = {}
    with (lexicon_dir / "alias_lookup.csv").open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            cid = row["canonical_movement_id"].strip()
            eq_mod = row["equipment_modifier"].strip() or None
            norm = fold_surface(row["normalized_surface"])
            alias_map[norm] = {"canonical_movement_id": cid, "equipment_modifier": eq_mod}
            for ex in re.split(r"[|;]", row.get("raw_surface_examples") or ""):
                ex_fold = fold_surface(ex)
                if ex_fold and ex_fold not in alias_map:
                    alias_map[ex_fold] = {"canonical_movement_id": cid, "equipment_modifier": eq_mod}

    return pii_map, taxonomy, alias_map


# ---------------------------------------------------------------------------
# Prescription Parsing (12 Canonical Forms + Malformed Tokens)
# ---------------------------------------------------------------------------

def parse_rpe_clause(text: str) -> Tuple[str, Optional[float], Optional[str], Optional[List[float]]]:
    m_list = re.search(r"@\s*(\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?)+)", text)
    if m_list:
        vals = [float(x.strip()) for x in m_list.group(1).split(",")]
        mean_val = round(sum(vals) / len(vals), 2)
        cleaned = (text[: m_list.start()] + " " + text[m_list.end() :]).strip()
        return cleaned, mean_val, "per_set_list", vals

    m_range = re.search(r"@\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", text)
    if m_range:
        lo, hi = float(m_range.group(1)), float(m_range.group(2))
        mid = round((lo + hi) / 2.0, 2)
        cleaned = (text[: m_range.start()] + " " + text[m_range.end() :]).strip()
        return cleaned, mid, "range", None

    m_lt = re.search(r"@\s*<\s*(\d+(?:\.\d+)?)", text)
    if m_lt:
        val = round(float(m_lt.group(1)) - 0.5, 2)
        cleaned = (text[: m_lt.start()] + " " + text[m_lt.end() :]).strip()
        return cleaned, val, "less_than", None

    m_gt = re.search(r"@\s*>\s*(\d+(?:\.\d+)?)", text)
    if m_gt:
        val = round(float(m_gt.group(1)) + 0.5, 2)
        cleaned = (text[: m_gt.start()] + " " + text[m_gt.end() :]).strip()
        return cleaned, val, "greater_than", None

    m_exact = re.search(r"@\s*(\d+(?:\.\d+)?)", text)
    if m_exact:
        val = float(m_exact.group(1))
        cleaned = (text[: m_exact.start()] + " " + text[m_exact.end() :]).strip()
        return cleaned, val, "exact", None

    return text.strip(), None, None, None


def split_prescription_chunks(line: str) -> List[str]:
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

    wx_token_re = re.compile(
        r"\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*(?:\d+\s*x\s*\d+(?:-\d+)?|x\s*(?:\d+(?:-\d+)?)?)"
        r"(?:\s*@\s*(?:[<>]?\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)?))?",
        flags=re.IGNORECASE,
    )
    final_chunks: List[str] = []
    for part in comma_parts:
        if re.search(r"\bcon\b", part, flags=re.IGNORECASE) or "," in re.sub(r"\([^)]*\)", "", part):
            final_chunks.append(part)
            continue
        matches = list(wx_token_re.finditer(part))
        if len(matches) >= 2:
            valid_starts = [
                m for m in matches
                if re.match(r"^\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*(?:\d+\s*x|x)", m.group(0), flags=re.IGNORECASE)
            ]
            if len(valid_starts) >= 2:
                leftover = part
                for m in valid_starts:
                    leftover = leftover.replace(m.group(0), "", 1)
                if not leftover.strip():
                    final_chunks.extend(m.group(0).strip() for m in valid_starts)
                    continue
        final_chunks.append(part)

    return [c for c in final_chunks if c]


def parse_single_prescription(
    chunk: str,
    canon_meta: Dict[str, Any],
    alias_equip: Optional[str],
    inherited_bw: bool,
    inherited_equip: Optional[str],
    inherited_limb_sem: Optional[str],
    headless: bool,
    baseline_bw: float,
) -> Dict[str, Any]:
    warnings: List[str] = []
    if headless:
        warnings.append("headless_movement_inferred")

    work = chunk.strip()
    inline_notes: List[str] = []
    tuple_reps: Optional[List[int]] = None

    def _paren_repl(m: re.Match[str]) -> str:
        nonlocal tuple_reps
        inner = m.group(1).strip()
        if re.fullmatch(r"\d+(?:\s*,\s*\d+)+", inner):
            tuple_reps = [int(x.strip()) for x in inner.split(",")]
        else:
            inline_notes.append(inner)
        return " "

    work = re.sub(r"\(([^)]+)\)", _paren_repl, work)
    work = re.sub(r"\s+", " ", work).strip()

    work, rpe_value, rpe_modifier, rpe_per_set = parse_rpe_clause(work)
    if rpe_modifier == "per_set_list":
        warnings.append("rpe_per_set_mean")
    elif rpe_modifier == "range":
        warnings.append("rpe_range_midpoint")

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
    default_sem = canon_meta["default_load_semantics"]

    def is_sets_x_reps_no_weight(expr: str) -> bool:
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
        if int(num_str) <= 8 and (
            default_sem in ("bodyweight", "unspecified", "unloaded")
            or canon_meta.get("_cid") == "biceps_curl"
        ):
            return True
        return False

    m_discos = re.fullmatch(r"discos\s+de\s+(\d+(?:\.\d+)?)\s+(e|\d+)\s+sets?", work, flags=re.IGNORECASE)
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

    elif (m_sets := re.fullmatch(r"(\d+)\s+sets?", work, flags=re.IGNORECASE)):
        sets = int(m_sets.group(1))

    elif (m_con := re.fullmatch(r"(\d+)\s*x\s*([\d,\s-]+?)\s+con\s+(\d+(?:\.\d+)?)\s*(kg|lbs)?", work, flags=re.IGNORECASE)):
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

    elif (m_wsr := re.fullmatch(r"(bw|\d+(?:\.\d+)?\s*(?:kg|lbs)?)\s+(\d+)\s*x\s*([\d,\s-]*)", work, flags=re.IGNORECASE)):
        w_tok = m_wsr.group(1).strip().lower()
        if w_tok == "bw":
            is_bw = True
            weight_value = baseline_bw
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

    elif (m_srw := re.fullmatch(r"(\d+)\s*x\s*([\d,\s-]*?)\s*(\d+(?:\.\d+)?)\s*(kg|lbs)", work, flags=re.IGNORECASE)):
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

    elif (
        not is_sets_x_reps_no_weight(work)
        and (m_wxr := re.fullmatch(r"(\d+(?:\.\d+)?)\s*(kg|lbs)?\s*x\s*([\d,\s-]*)", work, flags=re.IGNORECASE))
    ):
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

    elif (m_wl := re.fullmatch(r"(\d+(?:\.\d+)?)\s*(kg|lbs)\s+(\d+(?:\s*,\s*\d+)+)", work, flags=re.IGNORECASE)):
        weight_value = float(m_wl.group(1))
        weight_unit = m_wl.group(2).lower()
        reps_per_set = [int(x.strip()) for x in m_wl.group(3).split(",")]
        sets = len(reps_per_set)

    elif (m_sxr := re.fullmatch(r"(\d+)\s*x\s*(bw)?\s*([\d,\s-]+)", work, flags=re.IGNORECASE)):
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

    elif work == "":
        pass
    else:
        raise ValueError(f"Unparsed prescription chunk: {chunk!r} (work={work!r})")

    # Reconcile tuple reps -> normalize uniform tuples to scalar reps (L398)
    if reps_per_set is not None:
        if sets is None:
            sets = len(reps_per_set)
        if len(set(reps_per_set)) == 1:
            reps = reps_per_set[0]
            reps_per_set = None
        else:
            reps = None

    has_weight = weight_value is not None
    # Resolve load_semantics per docs/extraction_rules.md §4.3
    if limb_sem is not None:
        load_semantics = limb_sem
    elif is_bw:
        load_semantics = "bodyweight"
    elif default_sem == "unloaded":
        load_semantics = "unloaded"
    elif default_sem == "bodyweight":
        load_semantics = "bodyweight"
    elif default_sem == "added_to_bw":
        load_semantics = "added_to_bw" if has_weight else "bodyweight"
    elif not has_weight:
        load_semantics = "unspecified"
    else:
        load_semantics = default_sem

    equipment_modifier = chunk_equip or alias_equip or canon_meta.get("default_equipment_modifier")

    if load_semantics == "bodyweight" and weight_value is None:
        weight_value = baseline_bw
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
        "sets": sets,
        "reps": reps,
        "reps_per_set": reps_per_set,
        "reps_per_set_json": json.dumps(reps_per_set, separators=(",", ":")) if reps_per_set is not None else None,
        "target_rep_range": target_rep_range,
        "weight_value": weight_value,
        "weight_unit": weight_unit,
        "weight_kg_equivalent": weight_kg_equivalent,
        "load_semantics": load_semantics,
        "equipment_modifier": equipment_modifier,
        "rpe_value": rpe_value,
        "rpe_modifier": rpe_modifier,
        "rpe_per_set": rpe_per_set,
        "inline_notes": inline_notes,
        "parse_warning_flag": highest_warning(warnings),
    }


RX_START_RE = re.compile(
    r"(?:^|\s)("
    r"discos\s+de\s+\d+"
    r"|bw\s+\d+\s*x"
    r"|e\s+sets?\b"
    r"|\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*(?:\d+\s*x|x\b|x(?=\d|bw\b)|sets?\b)"
    r"|\d+(?:\.\d+)?\s*(?:kg|lbs)\b"
    r")",
    flags=re.IGNORECASE,
)

SUBJ_HEADER_RE = re.compile(
    r"^(sensaciones\s+previas|previas|sensa[cx]iones\s+post|post|intra\s+y\s+post)\s*:\s*(.*)$",
    flags=re.IGNORECASE,
)

AIR_SQ_RE = re.compile(r"^air\s+sq(?:uat)?\b", flags=re.IGNORECASE)


def resolve_movement(surface: Optional[str], alias_map: Dict[str, Dict[str, Any]], taxonomy: Dict[str, Dict[str, Any]]) -> Tuple[str, str, Optional[str], bool]:
    if surface is None:
        cid = "[headless]"
        folded = fold_surface(cid)
        binding = alias_map[folded]
        return "[headless]", binding["canonical_movement_id"], binding["equipment_modifier"], True

    cleaned = surface.strip()
    folded = fold_surface(cleaned)
    # Strip trailing 'bw' if needed for lookup (e.g. 'Hiper extension unilateral bw' -> 'hiper extension unilateral')
    if folded not in alias_map and folded.endswith(" bw"):
        folded_nobw = folded[:-3].strip()
        if folded_nobw in alias_map:
            folded = folded_nobw
    # Strip trailing 'beltless' if needed (e.g. 'Sumo beltless' -> 'sumo')
    equip_override: Optional[str] = None
    if re.search(r"\bbeltless\b", folded):
        equip_override = "beltless"
        if folded not in alias_map:
            folded_nobelt = re.sub(r"\bbeltless\b", "", folded).strip()
            if folded_nobelt in alias_map:
                folded = folded_nobelt

    if folded not in alias_map:
        raise KeyError(f"Unmapped movement surface: {surface!r} (folded={folded!r})")
    binding = alias_map[folded]
    cid = binding["canonical_movement_id"]
    if cid not in taxonomy:
        raise KeyError(f"Dangling canonical_movement_id: {cid!r}")
    eq = equip_override or binding["equipment_modifier"]
    return cleaned, cid, eq, False


def is_prescription_only_line(line: str) -> bool:
    """Returns True if line is a continuation prescription or rep tuple for the active exercise."""
    ln = re.sub(r"([a-zA-ZáéíóúñÁÉÍÓÚÑ]+)(\d+\s*x)", r"\1 \2", line.strip())
    if re.fullmatch(r"\d+(?:\s*,\s*\d+)+", ln):
        return True
    m = RX_START_RE.search(ln)
    return m is not None and m.start() == 0


# ---------------------------------------------------------------------------
# Subjective Clause Splitting & Attribution (SPEC §8.3 & extraction_rules §6)
# ---------------------------------------------------------------------------

KEEP_ATTACHED_PREFIXES = (
    "mas ",
    "en las ",
    "no dolor",
    "si ",
    "sin molestias",
    "manejando ",
    "se tendra ",
)


def split_subjective_clauses(body: str) -> List[str]:
    """Deterministic top-level comma splitting with SPEC §8.3.2 cohesive exceptions."""
    raw_segs: List[str] = []
    depth = 0
    start = 0
    for idx, ch in enumerate(body):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            raw_segs.append(body[start:idx].strip())
            start = idx + 1
    raw_segs.append(body[start:].strip())

    clauses: List[str] = []
    for seg in raw_segs:
        if not seg:
            continue
        seg_folded = fold_text_basic(seg)
        if clauses and any(seg_folded.startswith(pref) for pref in KEEP_ATTACHED_PREFIXES):
            clauses[-1] = f"{clauses[-1]}, {seg}"
        else:
            clauses.append(seg)
    return clauses


def extract_anatomical_and_laterality(clause: str, context_site: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
    f = fold_text_basic(clause)
    lat: Optional[str] = None
    if re.search(r"\b(lado izquierdo|izquierd[oa])\b", f):
        lat = "left"
    elif re.search(r"\b(rodilla der|derech[oa]|\bder\b)\b", f):
        lat = "right"
    elif re.search(r"\bbilateral\b", f):
        lat = "bilateral"

    site: Optional[str] = None
    if "pec superior" in f:
        site = "pec_upper"
    elif "hombro" in f:
        site = "shoulder"
    elif "rodilla der" in f:
        site = "knee_right"
        lat = lat or "right"
    elif "rodilla" in f:
        site = "knee"
    elif "cuadro lumbar" in f or "lumbar" in f or "espalda" in f:
        site = "lumbar_back"
    elif "cadera" in f:
        site = "hip"
    elif "cadena posterior" in f:
        site = "posterior_chain"
    elif re.search(r"\bcuad\b", f):
        site = "quads"
    elif "tieso" in f or "cansancio" in f or "cansaito" in f or "doms" in f or "fatiga" in f or "falta sueno" in f:
        site = "systemic"

    if site is None and context_site is not None and re.search(r"\b(dolor|doliera|molestia)\b", f):
        site = context_site

    if site in ("shoulder", "pec_upper", "knee", "knee_right", "lumbar_back", "hip", "posterior_chain", "quads"):
        lat = lat or "unspecified"

    return site, lat


def classify_subjective_clause(
    clause: str,
    scope_type: str,
    context_site: Optional[str] = None,
) -> Dict[str, Any]:
    f = fold_text_basic(clause)

    # Severity X/10
    sev: Optional[float] = None
    m_sev = re.search(r"(\d+(?:\.\d+)?)\s*/\s*10", f)
    if m_sev:
        sev = float(m_sev.group(1))

    site, lat = extract_anatomical_and_laterality(clause, context_site=context_site)

    # Dimension & Polarity classification
    if re.search(r"\b(air sq|air squat)\b", f):
        dim = "readiness"
        layer = "squat"
        pol = "negative" if "tens" in f else "positive"
        return {
            "linked_multiplex_layer": layer,
            "dimension": dim,
            "anatomical_site": None,
            "laterality": None,
            "severity_numeric_0_10": sev,
            "polarity": pol,
        }

    # Mood / motivation
    if any(k in f for k in ("quiero ser el n1", "cafeina", "se viene el ttp")):
        return {
            "linked_multiplex_layer": "systemic",
            "dimension": "mood_motivation",
            "anatomical_site": None,
            "laterality": None,
            "severity_numeric_0_10": sev,
            "polarity": "positive",
        }

    # Sleep
    if "sueno" in f:
        return {
            "linked_multiplex_layer": "systemic",
            "dimension": "sleep",
            "anatomical_site": site,
            "laterality": lat,
            "severity_numeric_0_10": sev,
            "polarity": "negative",
        }

    # Session note
    if any(k in f for k in ("siestita", "apurao", "menos en vola", "harto meme")):
        pol = "positive" if "siestita" in f else "neutral"
        return {
            "linked_multiplex_layer": "systemic",
            "dimension": "session_note",
            "anatomical_site": site if site != "systemic" else None,
            "laterality": lat,
            "severity_numeric_0_10": sev,
            "polarity": pol,
        }

    # Negated pain + tension (e.g. L186 'no dolor en la rodilla, si "tension"')
    if "no dolor" in f and "tension" in f:
        return {
            "linked_multiplex_layer": "squat",
            "dimension": "stiffness",
            "anatomical_site": "knee",
            "laterality": "unspecified",
            "severity_numeric_0_10": sev,
            "polarity": "mixed",
        }

    # Preventive / positive readiness (e.g. L141 'bien, manejando volumen... pa que no duela nada', L290 'la squat se siente mejor, sin molestias post squat')
    if ("la squat se siente mejor" in f and "sin molestias" in f):
        return {
            "linked_multiplex_layer": "squat",
            "dimension": "readiness",
            "anatomical_site": "knee",
            "laterality": "unspecified",
            "severity_numeric_0_10": sev,
            "polarity": "positive",
        }
    if "manejando volumen" in f and "no duela nada" in f:
        return {
            "linked_multiplex_layer": "systemic",
            "dimension": "readiness",
            "anatomical_site": None,
            "laterality": None,
            "severity_numeric_0_10": sev,
            "polarity": "positive",
        }

    # Intent-like readiness inside Previas (L379 'ire muy a la baja en squat')
    if "a la baja en squat" in f:
        return {
            "linked_multiplex_layer": "squat",
            "dimension": "readiness",
            "anatomical_site": None,
            "laterality": None,
            "severity_numeric_0_10": sev,
            "polarity": "negative",
        }

    # Comodo en SQ (L330)
    if "comodo en sq" in f:
        return {
            "linked_multiplex_layer": "squat",
            "dimension": "readiness",
            "anatomical_site": None,
            "laterality": None,
            "severity_numeric_0_10": sev,
            "polarity": "positive",
        }

    # Pain / discomfort
    if any(k in f for k in ("dolor", "doliera", "incomodidad", "pinchaz", "molestia")):
        if "desaparecio el dolor" in f or "sin molestias" in f or "mejor de la espalda" in f:
            pol = "positive"
        elif "se paso en el momento" in f:
            pol = "mixed"
        else:
            pol = "negative"

        if site in ("shoulder", "pec_upper"):
            layer = "bench"
        elif site in ("knee", "knee_right") or "squat" in f:
            layer = "squat"
        elif site == "lumbar_back":
            # L314 Previas espalda -> systemic/deadlift; L379/L383/L393 systemic (matches squat & deadlift via anatomical_site)
            layer = "systemic"
        else:
            layer = "systemic"

        return {
            "linked_multiplex_layer": layer,
            "dimension": "pain_discomfort",
            "anatomical_site": site,
            "laterality": lat,
            "severity_numeric_0_10": sev,
            "polarity": pol,
        }

    # Stiffness
    if any(k in f for k in ("tieso", "tomada", "tensas")):
        return {
            "linked_multiplex_layer": "systemic",
            "dimension": "stiffness",
            "anatomical_site": site or "systemic",
            "laterality": lat,
            "severity_numeric_0_10": sev,
            "polarity": "negative",
        }

    # DOMS (including numeric soreness follow-up clauses like 'cadena posterior y cuad 4/10')
    if "doms" in f or (sev is not None and site in ("posterior_chain", "quads")):
        if "menos doms" in f:
            pol = "positive"
        elif "piola" in f:
            pol = "positive"
        else:
            pol = "negative"
        layer = "squat" if "squat" in f else ("deadlift" if site == "posterior_chain" else "systemic")
        return {
            "linked_multiplex_layer": layer,
            "dimension": "doms",
            "anatomical_site": site or "systemic",
            "laterality": lat,
            "severity_numeric_0_10": sev,
            "polarity": pol,
        }

    # Fatigue
    if any(k in f for k in ("cansaito", "cansancio", "fatiga")):
        if "pero fresh" in f:
            pol = "mixed"
        else:
            pol = "negative"
        return {
            "linked_multiplex_layer": "systemic",
            "dimension": "fatigue",
            "anatomical_site": site or "systemic",
            "laterality": lat,
            "severity_numeric_0_10": sev,
            "polarity": pol,
        }

    # Default readiness (solido, normal, neutro, bien, sanito, despues bien, mejor de la espalda)
    if "mejor de la espalda" in f:
        return {
            "linked_multiplex_layer": "systemic",
            "dimension": "pain_discomfort",
            "anatomical_site": "lumbar_back",
            "laterality": "unspecified",
            "severity_numeric_0_10": sev,
            "polarity": "positive",
        }
    if any(k in f for k in ("neutro", "normal")):
        pol = "neutral"
    elif any(k in f for k in ("bien", "solido", "sanito", "fresh")):
        pol = "positive"
    else:
        pol = "neutral"

    return {
        "linked_multiplex_layer": "systemic",
        "dimension": "readiness",
        "anatomical_site": None,
        "laterality": None,
        "severity_numeric_0_10": sev,
        "polarity": pol,
    }


def find_secondary_lift_targets(
    clause: str,
    session_entries: List[Dict[str, Any]],
) -> List[Tuple[Dict[str, Any], str]]:
    """Implements docs/extraction_rules.md §6.2 & SPEC §8.4 session-presence scoping."""
    f = fold_text_basic(clause)
    if re.search(r"\b(air\s+sq|air\s+squat)\b", f):
        return []

    targets: List[Tuple[Dict[str, Any], str]] = []
    seen_entries: set[str] = set()

    def first_entry_for_cid(cids: Tuple[str, ...]) -> Optional[Dict[str, Any]]:
        for ent in session_entries:
            if ent["canonical_movement_id"] in cids:
                return ent
        return None

    # L133: '(lu raises, rot de hombro con bandita pre bp )' -> lu_raise & medium_grip_bench_press (bp)
    if "lu raises" in f:
        ent = first_entry_for_cid(("lu_raise",))
        if ent and ent["entry_id"] not in seen_entries:
            seen_entries.add(ent["entry_id"])
            targets.append((ent, "bench"))
    if re.search(r"\bpre\s+bp\b", f) or re.search(r"\bbp\b", f):
        ent = first_entry_for_cid(("competition_bench_press", "medium_grip_bench_press"))
        if ent and ent["entry_id"] not in seen_entries:
            seen_entries.add(ent["entry_id"])
            targets.append((ent, "bench"))

    # Squat / SQ mentions (L165, L290, L292, L330, L379) — only if Squat entry exists in session!
    if re.search(r"\b(squat|sq)\b", f):
        ent = first_entry_for_cid(("competition_squat",))
        if ent and ent["entry_id"] not in seen_entries:
            seen_entries.add(ent["entry_id"])
            targets.append((ent, "squat"))

    return targets


def parse_sessions_content(
    sessions: List[Dict[str, Any]],
    taxonomy: Dict[str, Dict[str, Any]],
    alias_map: Dict[str, Dict[str, Any]],
    baseline_bw: float,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Parses lift_entries, lift_sets, and subjective_annotations across all 21 sessions."""
    lift_entries: List[Dict[str, Any]] = []
    lift_sets: List[Dict[str, Any]] = []
    subjective_annotations: List[Dict[str, Any]] = []

    entry_seq = 0
    set_seq = 0
    ann_seq = 0

    def next_entry_id() -> str:
        nonlocal entry_seq
        entry_seq += 1
        return f"E_{entry_seq:04d}"

    def next_set_id() -> str:
        nonlocal set_seq
        set_seq += 1
        return f"LS_{set_seq:04d}"

    def next_ann_id() -> str:
        nonlocal ann_seq
        ann_seq += 1
        return f"A_{ann_seq:04d}"

    for sess in sessions:
        sid = sess["session_id"]
        sdate = sess["resolved_session_date"]
        sess_entries: List[Dict[str, Any]] = []
        pending_subj_blocks: List[Tuple[str, str, List[str]]] = []  # (message_id, scope_type, clauses)
        pending_inline_notes: List[Tuple[str, str, str, str]] = []  # (message_id, entry_id, layer, note)
        exercise_order = 0
        context_site: Optional[str] = None

        for msg in sess["_messages"]:
            mid = msg["message_id"]
            mclass = msg["message_class"]
            raw = msg["raw_text"]

            if mclass == "training_intent":
                pending_subj_blocks.append((mid, "training_intent", [raw.strip()]))
                continue

            if mclass == "training_fragment":
                # Could be a single-line prescription or a short subjective note
                if is_training_fragment_candidate(raw):
                    exercise_order += 1
                    ex_entries, inline_notes = process_exercise_block(
                        [raw.strip()],
                        sid=sid,
                        mid=mid,
                        sdate=sdate,
                        exercise_order=exercise_order,
                        taxonomy=taxonomy,
                        alias_map=alias_map,
                        baseline_bw=baseline_bw,
                        next_entry_id=next_entry_id,
                    )
                    sess_entries.extend(ex_entries)
                    pending_inline_notes.extend((mid, eid, lyr, nt) for eid, lyr, nt in inline_notes)
                else:
                    # S_01 M_0108 ('Incomodidad en el hombro') and M_0109 ('Tieso como palo')
                    f = fold_text_basic(raw)
                    if "hombro" in f:
                        # Lift-specific linked to Bp entry
                        bp_ent = next(
                            (e for e in sess_entries if e["canonical_movement_id"] == "competition_bench_press"),
                            None,
                        )
                        ann_id = next_ann_id()
                        subjective_annotations.append(
                            {
                                "annotation_id": ann_id,
                                "session_id": sid,
                                "message_id": mid,
                                "scope_type": "lift_specific",
                                "linked_entry_id": bp_ent["entry_id"] if bp_ent else None,
                                "linked_multiplex_layer": "bench",
                                "dimension": "pain_discomfort",
                                "anatomical_site": "shoulder",
                                "laterality": "unspecified",
                                "severity_numeric_0_10": None,
                                "polarity": "negative",
                                "raw_excerpt": raw.strip(),
                            }
                        )
                    else:
                        pending_subj_blocks.append((mid, "general_post", [raw.strip()]))
                continue

            # mclass == 'training_log'
            lines = [ln.strip() for ln in raw.splitlines()]
            # Strip line 0 (DD-MM) and optional line 1 (Dia X semana Y)
            idx = 1
            if idx < len(lines) and DAY_LABEL_RE.fullmatch(lines[idx]):
                idx += 1

            active_subj_scope: Optional[str] = None
            cur_ex_lines: List[str] = []

            def flush_exercise_block() -> None:
                nonlocal cur_ex_lines, exercise_order
                if not cur_ex_lines:
                    return
                exercise_order += 1
                ex_entries, inline_notes = process_exercise_block(
                    cur_ex_lines,
                    sid=sid,
                    mid=mid,
                    sdate=sdate,
                    exercise_order=exercise_order,
                    taxonomy=taxonomy,
                    alias_map=alias_map,
                    baseline_bw=baseline_bw,
                    next_entry_id=next_entry_id,
                )
                sess_entries.extend(ex_entries)
                pending_inline_notes.extend((mid, eid, lyr, nt) for eid, lyr, nt in inline_notes)
                cur_ex_lines = []

            while idx < len(lines):
                ln = lines[idx]
                idx += 1
                if not ln:
                    # Skip blank lines (e.g. L382) without breaking block state
                    continue

                m_subj = SUBJ_HEADER_RE.match(ln)
                if m_subj:
                    flush_exercise_block()
                    hdr = fold_text_basic(m_subj.group(1))
                    body = m_subj.group(2).strip()
                    if "previas" in hdr:
                        active_subj_scope = "general_pre"
                    elif "intra" in hdr:
                        active_subj_scope = "general_intra_post"
                    else:
                        active_subj_scope = "general_post"
                    if body:
                        clauses = split_subjective_clauses(body)
                        pending_subj_blocks.append((mid, active_subj_scope, clauses))
                        # Track session lumbar context for S_19 L383
                        for cl in clauses:
                            site_cl, _ = extract_anatomical_and_laterality(cl)
                            if site_cl == "lumbar_back":
                                context_site = "lumbar_back"
                    continue

                # Check Entreno: prefix
                if re.match(r"^entreno\s*:\s*", ln, flags=re.IGNORECASE):
                    active_subj_scope = None
                    remainder = re.sub(r"^entreno\s*:\s*", "", ln, flags=re.IGNORECASE).strip()
                    if not remainder:
                        continue
                    ln = remainder

                # Pre-session 'Air sq ...' readiness lines inside Previas
                if active_subj_scope == "general_pre" and AIR_SQ_RE.match(ln):
                    pending_subj_blocks.append((mid, "general_pre", [ln]))
                    continue

                # Continuation line of a multi-line subjective block (L166 'Despues bien')
                if active_subj_scope in ("general_intra_post", "general_post") and not is_prescription_only_line(ln):
                    # Verify it's not an exercise header by checking if it's purely a subjective continuation
                    f_ln = fold_surface(ln)
                    if f_ln not in alias_map and not RX_START_RE.search(ln):
                        pending_subj_blocks.append((mid, active_subj_scope, split_subjective_clauses(ln)))
                        continue

                # Otherwise we are in exercise blocks
                active_subj_scope = None
                if not cur_ex_lines:
                    cur_ex_lines.append(ln)
                elif is_prescription_only_line(ln):
                    cur_ex_lines.append(ln)
                else:
                    # New movement header -> flush previous exercise block
                    flush_exercise_block()
                    cur_ex_lines.append(ln)

            flush_exercise_block()

        # Append sess_entries and expand lift_sets
        lift_entries.extend(sess_entries)
        for ent in sess_entries:
            sets_cnt = ent["sets"]
            if sets_cnt is None:
                continue
            r_list = ent["_reps_per_set"]
            rpe_list = ent["_rpe_per_set"]
            sem = ent["load_semantics"]
            w_eq = ent["weight_kg_equivalent"]

            if sem == "total_barbell":
                eff_load = w_eq
            elif sem == "bodyweight":
                eff_load = w_eq
            elif sem == "added_to_bw":
                eff_load = (baseline_bw + w_eq) if w_eq is not None else None
            elif sem in ("per_hand", "per_leg"):
                eff_load = (2.0 * w_eq) if w_eq is not None else None
            else:
                eff_load = None

            for s_idx in range(1, sets_cnt + 1):
                s_reps = r_list[s_idx - 1] if r_list is not None else ent["reps"]
                s_rpe = rpe_list[s_idx - 1] if rpe_list is not None else ent["rpe_value"]
                s_tonnage = round(eff_load * s_reps, 2) if (eff_load is not None and s_reps is not None) else None

                if sem in ("per_hand", "per_leg", "unloaded", "unspecified") or eff_load is None or s_reps is None:
                    s_e1rm = None
                    e1rm_method = "not_applicable"
                elif s_rpe is not None:
                    s_e1rm = round(eff_load * (1.0 + (s_reps + (10.0 - s_rpe)) / 30.0), 2)
                    e1rm_method = "rpe_epley"
                elif s_reps == 1:
                    s_e1rm = round(eff_load, 2)
                    e1rm_method = "realized_1rm"
                else:
                    s_e1rm = round(eff_load * (1.0 + s_reps / 30.0), 2)
                    e1rm_method = "standard_epley"

                lift_sets.append(
                    {
                        "set_id": next_set_id(),
                        "entry_id": ent["entry_id"],
                        "set_number": s_idx,
                        "weight_kg_equivalent": w_eq,
                        "reps": s_reps,
                        "rpe_value": s_rpe,
                        "tonnage_kg": s_tonnage,
                        "estimated_1rm_kg": s_e1rm,
                        "e1rm_method": e1rm_method,
                    }
                )

        # Emit subjective_annotations in deterministic order:
        # 1) inline parenthetical lift_specific notes (e.g. L154 'menos en vola')
        # 2) general_* / training_intent blocks + secondary lift_specific (general_* first, then secondary lift_specific)
        for mid, eid, lyr, note in pending_inline_notes:
            subjective_annotations.append(
                {
                    "annotation_id": next_ann_id(),
                    "session_id": sid,
                    "message_id": mid,
                    "scope_type": "lift_specific",
                    "linked_entry_id": eid,
                    "linked_multiplex_layer": lyr,
                    "dimension": "session_note",
                    "anatomical_site": None,
                    "laterality": None,
                    "severity_numeric_0_10": None,
                    "polarity": "neutral",
                    "raw_excerpt": note,
                }
            )

        for mid, scope, clauses in pending_subj_blocks:
            for cl in clauses:
                if scope == "training_intent":
                    subjective_annotations.append(
                        {
                            "annotation_id": next_ann_id(),
                            "session_id": sid,
                            "message_id": mid,
                            "scope_type": "training_intent",
                            "linked_entry_id": None,
                            "linked_multiplex_layer": "deadlift",
                            "dimension": "intent",
                            "anatomical_site": None,
                            "laterality": None,
                            "severity_numeric_0_10": None,
                            "polarity": "positive",
                            "raw_excerpt": cl,
                        }
                    )
                    continue

                attr = classify_subjective_clause(
                    cl,
                    scope,
                    context_site=context_site,
                )
                if attr["anatomical_site"] in ("lumbar_back", "knee", "knee_right", "shoulder", "pec_upper"):
                    context_site = attr["anatomical_site"]
                subjective_annotations.append(
                    {
                        "annotation_id": next_ann_id(),
                        "session_id": sid,
                        "message_id": mid,
                        "scope_type": scope,
                        "linked_entry_id": None,
                        "linked_multiplex_layer": attr["linked_multiplex_layer"],
                        "dimension": attr["dimension"],
                        "anatomical_site": attr["anatomical_site"],
                        "laterality": attr["laterality"],
                        "severity_numeric_0_10": attr["severity_numeric_0_10"],
                        "polarity": attr["polarity"],
                        "raw_excerpt": cl,
                    }
                )
                # Secondary lift_specific when matching entry exists in session
                for target_ent, target_layer in find_secondary_lift_targets(cl, sess_entries):
                    sec_dim = attr["dimension"]
                    sec_pol = attr["polarity"]
                    if "a la baja" in fold_text_basic(cl):
                        sec_dim = "readiness"
                        sec_pol = "negative"
                    subjective_annotations.append(
                        {
                            "annotation_id": next_ann_id(),
                            "session_id": sid,
                            "message_id": mid,
                            "scope_type": "lift_specific",
                            "linked_entry_id": target_ent["entry_id"],
                            "linked_multiplex_layer": target_layer,
                            "dimension": sec_dim,
                            "anatomical_site": attr["anatomical_site"],
                            "laterality": attr["laterality"],
                            "severity_numeric_0_10": attr["severity_numeric_0_10"],
                            "polarity": sec_pol,
                            "raw_excerpt": cl,
                        }
                    )

    return lift_entries, lift_sets, subjective_annotations


def process_exercise_block(
    raw_lines: List[str],
    sid: str,
    mid: str,
    sdate: str,
    exercise_order: int,
    taxonomy: Dict[str, Dict[str, Any]],
    alias_map: Dict[str, Dict[str, Any]],
    baseline_bw: float,
    next_entry_id: Any,
) -> Tuple[List[Dict[str, Any]], List[Tuple[str, str, str]]]:
    """Processes one exercise block into lift_entries rows and inline notes."""
    lines = [re.sub(r"([a-zA-ZáéíóúñÁÉÍÓÚÑ]+)(\d+\s*x)", r"\1 \2", ln.strip()) for ln in raw_lines if ln.strip()]

    # Form 9 multi-line rep tuple continuation
    merged_lines: List[str] = []
    i = 0
    while i < len(lines):
        cur = lines[i]
        if (
            i + 1 < len(lines)
            and re.fullmatch(r"\d+(?:\s*,\s*\d+)+", lines[i + 1])
            and re.search(r"\d+\s*(?:kg|lbs)?", cur)
            and not re.search(r"\d+\s*x", cur, flags=re.IGNORECASE)
        ):
            merged_lines.append(f"{cur} {lines[i + 1]}")
            i += 2
        else:
            merged_lines.append(cur)
            i += 1

    first = merged_lines[0]
    m_rx = RX_START_RE.search(first)

    surface: Optional[str] = None
    rx_lines: List[str] = []
    inherited_bw = False

    if m_rx is None:
        surface = first.rstrip(":").strip()
        if re.search(r"\bbw\b", surface, flags=re.IGNORECASE):
            inherited_bw = True
        rx_lines = merged_lines[1:] if len(merged_lines) > 1 else [""]
    elif m_rx.start() == 0:
        surface = None
        rx_lines = merged_lines
    else:
        split_at = m_rx.start()
        surface = first[:split_at].rstrip(":").strip()
        rx_lines = [first[split_at:].strip()] + merged_lines[1:]

    raw_mov_text, cid, alias_equip, is_headless = resolve_movement(surface, alias_map, taxonomy)
    canon_meta = dict(taxonomy[cid])
    canon_meta["_cid"] = cid

    entries: List[Dict[str, Any]] = []
    inline_notes: List[Tuple[str, str, str]] = []
    presc_order = 0

    for rline in rx_lines:
        if rline == "":
            presc_order += 1
            parsed = parse_single_prescription(
                "",
                canon_meta=canon_meta,
                alias_equip=alias_equip,
                inherited_bw=inherited_bw,
                inherited_equip=alias_equip,
                inherited_limb_sem=None,
                headless=is_headless,
                baseline_bw=baseline_bw,
            )
            eid = next_entry_id()
            entries.append(
                _build_entry_dict(
                    eid, sid, mid, sdate, exercise_order, presc_order,
                    raw_mov_text, is_headless, cid, canon_meta, parsed
                )
            )
            continue

        line_limb: Optional[str] = None
        work_line = rline
        if re.search(r"\bcada pata\b", work_line, flags=re.IGNORECASE):
            line_limb = "per_leg"
            work_line = re.sub(r"\bcada pata\b", " ", work_line, flags=re.IGNORECASE).strip()
        if re.search(r"\b(?:each arm|cada brazo)\b", work_line, flags=re.IGNORECASE):
            line_limb = "per_hand"
            work_line = re.sub(r"\b(?:each arm|cada brazo)\b", " ", work_line, flags=re.IGNORECASE).strip()

        chunks = split_prescription_chunks(work_line)
        for ch in chunks:
            presc_order += 1
            parsed = parse_single_prescription(
                ch,
                canon_meta=canon_meta,
                alias_equip=alias_equip,
                inherited_bw=inherited_bw,
                inherited_equip=alias_equip,
                inherited_limb_sem=line_limb,
                headless=is_headless,
                baseline_bw=baseline_bw,
            )
            eid = next_entry_id()
            entries.append(
                _build_entry_dict(
                    eid, sid, mid, sdate, exercise_order, presc_order,
                    raw_mov_text, is_headless, cid, canon_meta, parsed
                )
            )
            for nt in parsed["inline_notes"]:
                inline_notes.append((eid, canon_meta["primary_multiplex_layer"], nt))

    return entries, inline_notes


def _build_entry_dict(
    eid: str,
    sid: str,
    mid: str,
    sdate: str,
    ex_order: int,
    pr_order: int,
    raw_mov_text: str,
    is_headless: bool,
    cid: str,
    canon_meta: Dict[str, Any],
    parsed: Dict[str, Any],
) -> Dict[str, Any]:
    return {
        "entry_id": eid,
        "session_id": sid,
        "message_id": mid,
        "resolved_session_date": sdate,
        "exercise_order": ex_order,
        "prescription_order": pr_order,
        "raw_movement_text": raw_mov_text,
        "movement_inferred_from_context": 1 if is_headless else 0,
        "canonical_movement_id": cid,
        "movement_type": canon_meta["movement_type"],
        "movement_category": canon_meta["movement_category"],
        "primary_multiplex_layer": canon_meta["primary_multiplex_layer"],
        "equipment_modifier": parsed["equipment_modifier"],
        "weight_value": parsed["weight_value"],
        "weight_unit": parsed["weight_unit"],
        "weight_kg_equivalent": parsed["weight_kg_equivalent"],
        "load_semantics": parsed["load_semantics"],
        "sets": parsed["sets"],
        "reps": parsed["reps"],
        "reps_per_set_json": parsed["reps_per_set_json"],
        "target_rep_range": parsed["target_rep_range"],
        "rpe_value": parsed["rpe_value"],
        "rpe_modifier": parsed["rpe_modifier"],
        "parse_warning_flag": parsed["parse_warning_flag"],
        "_reps_per_set": parsed["reps_per_set"],
        "_rpe_per_set": parsed["rpe_per_set"],
    }


# ---------------------------------------------------------------------------
# Multiplex Network Projection (docs/multiplex_sufficiency_and_replicability.md)
# ---------------------------------------------------------------------------

def site_matches_layer(layer: str, site: Optional[str]) -> bool:
    if layer in ("squat", "deadlift"):
        return site in ("lumbar_back", "posterior_chain", "hip", "knee", "knee_right")
    if layer == "bench":
        return site in ("shoulder", "pec_upper")
    return False


def build_multiplex_network(
    sessions: List[Dict[str, Any]],
    taxonomy: Dict[str, Dict[str, Any]],
    lift_entries: List[Dict[str, Any]],
    lift_sets: List[Dict[str, Any]],
    subjective_annotations: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    sess_week = {s["session_id"]: s["program_week"] for s in sessions}
    entry_map = {e["entry_id"]: e for e in lift_entries}
    ann_week = {a["annotation_id"]: sess_week[a["session_id"]] for a in subjective_annotations}

    layers = ("bench", "deadlift", "squat")
    nodes: Dict[Tuple[int, str], Dict[str, Any]] = {}

    for w in range(1, 6):
        w_start = (BASELINE_ANCHOR_DATE + dt.timedelta(days=(w - 1) * 7)).isoformat()
        w_end = (BASELINE_ANCHOR_DATE + dt.timedelta(days=(w - 1) * 7 + 6)).isoformat()
        week_sets = [s for s in lift_sets if sess_week[entry_map[s["entry_id"]]["session_id"]] == w]
        week_entries = [e for e in lift_entries if sess_week[e["session_id"]] == w]
        week_anns = [a for a in subjective_annotations if ann_week[a["annotation_id"]] == w]

        for layer in layers:
            layer_entries = [e for e in week_entries if e["primary_multiplex_layer"] == layer]
            session_count = len({e["session_id"] for e in layer_entries})

            s_all = [s for s in week_sets if entry_map[s["entry_id"]]["primary_multiplex_layer"] == layer]
            s_prim = [
                s for s in s_all
                if entry_map[s["entry_id"]]["movement_type"] in ("competition_lift", "close_variation")
            ]

            e1rms = [s["estimated_1rm_kg"] for s in s_prim if s["estimated_1rm_kg"] is not None]
            top_e1rm = max(e1rms) if e1rms else None
            loads = [s["weight_kg_equivalent"] for s in s_prim if s["weight_kg_equivalent"] is not None]
            peak_load = max(loads) if loads else None

            if len(s_prim) >= 1:
                status = "observed"
            else:
                pain_omitted = any(
                    a["dimension"] == "pain_discomfort"
                    and (a["linked_multiplex_layer"] == layer or site_matches_layer(layer, a["anatomical_site"]))
                    for a in week_anns
                )
                status = "omitted_pain_adaptation" if pain_omitted else "not_scheduled"

            total_sets = len(s_all)
            total_reps = sum(s["reps"] for s in s_all if s["reps"] is not None)
            total_tonnage = round(sum(s["tonnage_kg"] for s in s_all if s["tonnage_kg"] is not None), 2)

            support_tonnage_raw = 0.0
            for s in week_sets:
                if s["tonnage_kg"] is None:
                    continue
                ml = taxonomy[entry_map[s["entry_id"]]["canonical_movement_id"]]
                if ml["primary_multiplex_layer"] == layer:
                    w_l = 1.0
                elif ml["secondary_multiplex_layer"] == layer:
                    w_l = float(ml["layer_transfer_weight"])
                else:
                    w_l = 0.0
                support_tonnage_raw += s["tonnage_kg"] * w_l
            weighted_support_tonnage = round(support_tonnage_raw, 2)

            if total_sets > 0:
                comp_sets = sum(1 for s in s_all if entry_map[s["entry_id"]]["movement_type"] == "competition_lift")
                specificity_share: Optional[float] = round(comp_sets * 1.0 / total_sets, 6)
            else:
                specificity_share = None

            rpes = [s["rpe_value"] for s in s_all if s["rpe_value"] is not None]
            mean_rpe = round(sum(rpes) / len(rpes), 3) if rpes else None

            # pre_readiness_score
            pre_anns = [
                a for a in week_anns
                if a["scope_type"] == "general_pre" and a["linked_multiplex_layer"] in (layer, "systemic")
            ]
            if pre_anns:
                scores: List[float] = []
                pol_map = {"positive": 7.5, "neutral": 5.0, "mixed": 4.0, "negative": 2.5}
                for a in pre_anns:
                    sev = a["severity_numeric_0_10"]
                    if a["dimension"] == "readiness" and sev is not None:
                        scores.append(float(sev))
                    elif a["dimension"] in ("doms", "fatigue", "pain_discomfort", "stiffness") and sev is not None:
                        scores.append(10.0 - float(sev))
                    else:
                        scores.append(pol_map[a["polarity"]])
                pre_readiness: Optional[float] = round(sum(scores) / len(scores), 3)
            else:
                pre_readiness = None

            intra_post_pain = 1 if any(
                a["scope_type"] in ("general_intra_post", "general_post", "lift_specific")
                and a["dimension"] == "pain_discomfort"
                and (
                    a["linked_multiplex_layer"] == layer
                    or (a["linked_multiplex_layer"] == "systemic" and site_matches_layer(layer, a["anatomical_site"]))
                )
                for a in week_anns
            ) else 0

            nodes[(w, layer)] = {
                "layer_week_id": f"W{w}_{layer}",
                "program_week": w,
                "multiplex_layer": layer,
                "week_start_date": w_start,
                "week_end_date": w_end,
                "session_count": session_count,
                "layer_status": status,
                "top_set_e1rm_kg": top_e1rm,
                "peak_load_kg": peak_load,
                "total_working_sets": total_sets,
                "total_reps": total_reps,
                "total_tonnage_kg": total_tonnage,
                "weighted_support_tonnage_kg": weighted_support_tonnage,
                "specificity_share": specificity_share,
                "mean_rpe": mean_rpe,
                "pre_readiness_score": pre_readiness,
                "intra_post_pain_flag": intra_post_pain,
            }

    edges: List[Dict[str, Any]] = []

    # Intra-layer transitions (12 edges)
    for w in range(1, 5):
        for layer in layers:
            frm = nodes[(w, layer)]
            to = nodes[(w + 1, layer)]
            delta_e1rm = (
                round(to["top_set_e1rm_kg"] - frm["top_set_e1rm_kg"], 2)
                if (to["top_set_e1rm_kg"] is not None and frm["top_set_e1rm_kg"] is not None)
                else None
            )
            edges.append(
                {
                    "edge_id": f"E_INTRA_W{w}_W{w+1}_{layer}",
                    "edge_kind": "intra_layer_transition",
                    "program_week_from": w,
                    "program_week_to": w + 1,
                    "layer_from": layer,
                    "layer_to": layer,
                    "delta_sets": to["total_working_sets"] - frm["total_working_sets"],
                    "delta_tonnage_kg": round(to["total_tonnage_kg"] - frm["total_tonnage_kg"], 2),
                    "delta_top_e1rm_kg": delta_e1rm,
                    "coupling_mechanism": "weekly_plan_progression",
                    "coupling_strength": to["specificity_share"],
                }
            )

    # Inter-layer couplings (15 edges)
    inter_pairs = (("squat", "bench"), ("squat", "deadlift"), ("bench", "deadlift"))
    for w in range(1, 6):
        week_sets = [s for s in lift_sets if sess_week[entry_map[s["entry_id"]]["session_id"]] == w]
        week_anns = [a for a in subjective_annotations if ann_week[a["annotation_id"]] == w]
        for a_layer, b_layer in inter_pairs:
            n_a = nodes[(w, a_layer)]
            n_b = nodes[(w, b_layer)]

            if (
                (a_layer, b_layer) == ("squat", "deadlift")
                and any(
                    a["dimension"] in ("pain_discomfort", "doms")
                    and a["anatomical_site"] in ("lumbar_back", "posterior_chain", "hip")
                    for a in week_anns
                )
            ):
                mech = "lumbar_posterior_chain_pain"
            elif (
                "bench" in (a_layer, b_layer)
                and any(
                    a["dimension"] == "pain_discomfort"
                    and a["anatomical_site"] in ("shoulder", "pec_upper")
                    for a in week_anns
                )
            ):
                mech = "shoulder_pec_coupling"
            elif any(
                a["linked_multiplex_layer"] == "systemic"
                and a["dimension"] in ("fatigue", "stiffness", "sleep")
                and a["polarity"] in ("negative", "mixed")
                for a in week_anns
            ):
                mech = "shared_systemic_fatigue"
            else:
                mech = "empirical_state_correlation"

            t_ab = 0.0
            for s in week_sets:
                if s["tonnage_kg"] is None:
                    continue
                ml = taxonomy[entry_map[s["entry_id"]]["canonical_movement_id"]]
                p_l = ml["primary_multiplex_layer"]
                s_l = ml["secondary_multiplex_layer"]
                if (p_l == a_layer and s_l == b_layer) or (p_l == b_layer and s_l == a_layer):
                    t_ab += s["tonnage_kg"] * float(ml["layer_transfer_weight"])

            denom = max(1.0, n_a["total_tonnage_kg"] + n_b["total_tonnage_kg"])
            strength = round(t_ab / denom, 4)

            edges.append(
                {
                    "edge_id": f"E_INTER_W{w}_{a_layer}_{b_layer}",
                    "edge_kind": "inter_layer_coupling",
                    "program_week_from": w,
                    "program_week_to": w,
                    "layer_from": a_layer,
                    "layer_to": b_layer,
                    "delta_sets": None,
                    "delta_tonnage_kg": None,
                    "delta_top_e1rm_kg": None,
                    "coupling_mechanism": mech,
                    "coupling_strength": strength,
                }
            )

    node_rows = sorted(nodes.values(), key=lambda r: r["layer_week_id"])
    edge_rows = sorted(edges, key=lambda r: r["edge_id"])
    return node_rows, edge_rows


# ---------------------------------------------------------------------------
# SQLite Insertion & 1:1 RFC-4180 CSV Export
# ---------------------------------------------------------------------------

def insert_and_export(
    db_path: Path,
    output_dir: Path,
    ddl_sql: str,
    tables_data: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Dict[str, Any]]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(ddl_sql)
        conn.execute("PRAGMA foreign_keys = ON;")

        insert_order = [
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

        for table in insert_order:
            pk_col = TABLE_PRIMARY_KEYS[table]
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}");').fetchall()]
            rows = sorted(tables_data[table], key=lambda r: str(r[pk_col]))
            placeholders = ", ".join("?" for _ in cols)
            col_list = ", ".join(cols)
            sql = f'INSERT INTO "{table}" ({col_list}) VALUES ({placeholders});'
            values = [tuple(row[c] for c in cols) for row in rows]
            conn.executemany(sql, values)

        conn.commit()

        ic = conn.execute("PRAGMA integrity_check;").fetchone()[0]
        if ic != "ok":
            raise RuntimeError(f"PRAGMA integrity_check failed: {ic}")
        fk_viols = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_viols:
            raise RuntimeError(f"PRAGMA foreign_key_check violations: {fk_viols}")

        csv_stats: Dict[str, Dict[str, Any]] = {}
        for table in insert_order:
            pk_col = TABLE_PRIMARY_KEYS[table]
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}");').fetchall()]
            db_rows = conn.execute(f'SELECT {", ".join(cols)} FROM "{table}" ORDER BY "{pk_col}";').fetchall()
            csv_path = output_dir / f"{table}.csv"
            with csv_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f, lineterminator="\n")
                writer.writerow(cols)
                for db_r in db_rows:
                    writer.writerow(["" if v is None else v for v in db_r])
            raw_csv = csv_path.read_bytes()
            csv_stats[f"{table}.csv"] = {
                "rows": len(db_rows),
                "sha256": hashlib.sha256(raw_csv).hexdigest(),
            }
        return csv_stats
    finally:
        conn.close()


def run_pipeline(
    chat_path: Path,
    lexicon_dir: Path,
    schema_path: Path,
    db_path: Path,
    output_dir: Path,
) -> Dict[str, Any]:
    raw_bytes = verify_source_chat(chat_path)
    chat_lines = raw_bytes.decode("utf-8").splitlines()
    ddl_sql = load_canonical_ddl(schema_path)
    pii_map, taxonomy, alias_map = load_lexicon(lexicon_dir)

    messages = parse_messages(chat_lines, pii_map)
    classify_messages(messages)

    # Extract baseline bodyweight from anthropometric anchor (L61)
    baseline_bw = DEFAULT_BODYWEIGHT_KG
    for m in messages:
        if m["message_class"] == "anthropometric":
            mbw = BW_ANCHOR_RE.fullmatch(m["raw_text"].strip())
            if mbw:
                baseline_bw = float(mbw.group(1))

    # Build participants table (zero PII names)
    participants_by_token: Dict[str, Dict[str, Any]] = {}
    for meta in pii_map.values():
        tok = meta["participant_token"]
        participants_by_token[tok] = {
            "participant_token": tok,
            "role": meta["role"],
            "is_tracked_athlete": int(meta["is_tracked_athlete"]),
            "baseline_bodyweight_kg": baseline_bw if tok == "P_ATHLETE" else None,
        }
    participants = list(participants_by_token.values())

    sessions, _ = build_and_resolve_sessions(messages)

    movements_lexicon = [
        {
            "canonical_movement_id": cid,
            "movement_type": meta["movement_type"],
            "movement_category": meta["movement_category"],
            "primary_multiplex_layer": meta["primary_multiplex_layer"],
            "secondary_multiplex_layer": meta["secondary_multiplex_layer"],
            "layer_transfer_weight": float(meta["layer_transfer_weight"]),
            "is_unilateral": int(meta["is_unilateral"]),
            "default_load_semantics": meta["default_load_semantics"],
        }
        for cid, meta in taxonomy.items()
    ]

    lift_entries, lift_sets, subjective_annotations = parse_sessions_content(
        sessions, taxonomy, alias_map, baseline_bw
    )

    weekly_layers, cross_edges = build_multiplex_network(
        sessions, taxonomy, lift_entries, lift_sets, subjective_annotations
    )

    tables_data = {
        "participants": participants,
        "messages": messages,
        "sessions": sessions,
        "movements_lexicon": movements_lexicon,
        "lift_entries": lift_entries,
        "lift_sets": lift_sets,
        "subjective_annotations": subjective_annotations,
        "multiplex_weekly_layers": weekly_layers,
        "multiplex_cross_layer_edges": cross_edges,
    }

    csv_stats = insert_and_export(db_path, output_dir, ddl_sql, tables_data)
    return {
        "chat_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "db_path": str(db_path),
        "output_dir": str(output_dir),
        "tables": csv_stats,
    }


def main(argv: Optional[List[str]] = None) -> int:
    repo_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Deterministic Powerlifting WhatsApp ETL Pipeline (Run A)")
    parser.add_argument(
        "--db-path",
        type=Path,
        default=repo_root / "data" / "powerlifting.sqlite",
        help="Path to output SQLite database (default: data/powerlifting.sqlite)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=repo_root / "data" / "processed",
        help="Directory for 9 RFC-4180 CSV exports (default: data/processed)",
    )
    parser.add_argument(
        "--chat-path",
        type=Path,
        default=repo_root / "data" / "chat.txt",
        help="Path to read-only WhatsApp chat export",
    )
    parser.add_argument(
        "--lexicon-dir",
        type=Path,
        default=repo_root / "data" / "lexicon",
        help="Path to frozen lexicon directory",
    )
    parser.add_argument(
        "--schema-path",
        type=Path,
        default=repo_root / "docs" / "schema.md",
        help="Path to canonical schema specification",
    )
    args = parser.parse_args(argv)

    summary = run_pipeline(
        chat_path=args.chat_path,
        lexicon_dir=args.lexicon_dir,
        schema_path=args.schema_path,
        db_path=args.db_path,
        output_dir=args.output_dir,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
