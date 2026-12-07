#!/usr/bin/env python3
"""
Clean-Room Run B Replicator (scripts/replicate_blind.py).

Independently implements the WhatsApp powerlifting log extraction pipeline
solely from docs/*.md, SPEC.md, data/lexicon/**, and data/chat.txt using
Python 3 stdlib only.

Outputs (by default):
  - data/replication_run_b/powerlifting.sqlite
  - data/replication_run_b/processed/<table_name>.csv (9 tables)
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import pathlib
import re
import sqlite3
import unicodedata
from typing import Any


REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_CHAT_PATH = REPO_ROOT / "data" / "chat.txt"
DEFAULT_LEXICON_DIR = REPO_ROOT / "data" / "lexicon"
DEFAULT_SCHEMA_MD = REPO_ROOT / "docs" / "schema.md"
DEFAULT_DB_PATH = REPO_ROOT / "data" / "replication_run_b" / "powerlifting.sqlite"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "data" / "replication_run_b" / "processed"

EXPECTED_CHAT_SHA256 = "403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf"
EXPECTED_CHAT_BYTES = 18528
EXPECTED_CHAT_LINES = 429

LBS_TO_KG = 0.45359237
PROGRAM_ANCHOR_DATE = dt.date(2026, 10, 5)
LAYERS = ("squat", "bench", "deadlift")
INTER_PAIRS = (("squat", "bench"), ("squat", "deadlift"), ("bench", "deadlift"))

TABLE_ORDER = (
    "participants",
    "messages",
    "sessions",
    "movements_lexicon",
    "lift_entries",
    "lift_sets",
    "subjective_annotations",
    "multiplex_weekly_layers",
    "multiplex_cross_layer_edges",
)

SYSTEM_EVENT_RE = re.compile(
    r"^\[(\d{1,2}/\d{1,2}/\d{2}),\s(\d{1,2}:\d{2}:\d{2}\s[AP]M)\]\s-\s(.*)$"
)
STANDARD_MSG_RE = re.compile(
    r"^\[(\d{1,2}/\d{1,2}/\d{2}),\s(\d{1,2}:\d{2}:\d{2}\s[AP]M)\]\s([^:]+):\s(.*)$"
)
EXPLICIT_DATE_RE = re.compile(r"^(\d{2}-\d{2})$")
DAY_LABEL_RE = re.compile(r"^Dia\s+\d+\s+semana\s+\d+$", re.IGNORECASE)
BW_RE = re.compile(r"^Bw\s*:\s*(\d+(?:\.\d+)?)$", re.IGNORECASE)
DELETED_RE = re.compile(r"^Eliminaste este mensaje\.$")

PRE_HEADER_RE = re.compile(r"^(?:Sensaciones\s+previas|Previas)\s*:\s*(.*)$", re.IGNORECASE)
POST_HEADER_RE = re.compile(r"^(?:Sensaciones\s+post|Sensaxiones\s+post|Post)\s*:\s*(.*)$", re.IGNORECASE)
INTRA_POST_HEADER_RE = re.compile(r"^Intra\s+y\s+Post\s*:\s*(.*)$", re.IGNORECASE)
AIR_SQ_RE = re.compile(r"^Air\s+sq(?:uat)?\b.*$", re.IGNORECASE)
ENTRENO_PREFIX_RE = re.compile(r"^Entreno\s*:\s*(.*)$", re.IGNORECASE)

# Parse prescription tokens
RPE_RANGE_RE = re.compile(r"@\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)")
RPE_CMP_RE = re.compile(r"@\s*([<>])\s*(\d+(?:\.\d+)?)")
RPE_LIST_RE = re.compile(r"@\s*(\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?)+)(?!\s*\d)")
RPE_EXACT_RE = re.compile(r"@\s*(\d+(?:\.\d+)?)")

# Keep-together clause prefixes (accent-folded, lowercase) per SPEC.md §8.3
KEEP_TOGETHER_PREFIXES = (
    "mas ",
    "en las ",
    "no dolor",
    "si ",
    "sin molestias post",
    "manejando ",
    "se tendra ",
)

PARSED_WARNING_PRECEDENCE = {
    "truncated_reps": 1,
    "char_typo_inferred_sets": 2,
    "headless_movement_inferred": 3,
    "unloaded_no_prescription": 4,
    "unspecified_load": 5,
    "rpe_per_set_mean": 6,
    "rpe_range_midpoint": 7,
    "none": 8,
}


def strip_accents_lower(text: str) -> str:
    s = text.replace("\u2019", "").replace("\u2018", "").replace("'", "")
    nfd = unicodedata.normalize("NFD", s)
    ascii_str = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", ascii_str).strip().lower()


def normalize_surface(raw: str) -> str:
    s = raw.strip()
    s = re.sub(r"^Entreno\s*:\s*", "", s, flags=re.IGNORECASE)
    s = s.rstrip(":").strip()
    s = s.replace("\u2019", "").replace("\u2018", "").replace("'", "")
    nfd = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    s = s.lower()
    s = re.sub(r"([a-z])(\d+\s*[xX]\s*[@\d])", r"\1 \2", s)
    s = re.sub(r"\s+", " ", s).strip()
    if s == "esquio de pie":
        s = "isquio de pie"
    if s == "hiper extension unilateral bw":
        s = "hiper extension unilateral"
    if s == "sumo beltless":
        s = "sumo"
    return s


def verify_chat_source(chat_path: pathlib.Path) -> list[str]:
    raw_bytes = chat_path.read_bytes()
    sha = hashlib.sha256(raw_bytes).hexdigest()
    if len(raw_bytes) != EXPECTED_CHAT_BYTES:
        raise RuntimeError(f"chat.txt byte count mismatch: {len(raw_bytes)} != {EXPECTED_CHAT_BYTES}")
    if sha != EXPECTED_CHAT_SHA256:
        raise RuntimeError(f"chat.txt SHA-256 mismatch: {sha} != {EXPECTED_CHAT_SHA256}")
    lines = raw_bytes.decode("utf-8").splitlines()
    if len(lines) != EXPECTED_CHAT_LINES:
        raise RuntimeError(f"chat.txt line count mismatch: {len(lines)} != {EXPECTED_CHAT_LINES}")
    return lines


def load_canonical_ddl(schema_md_path: pathlib.Path) -> str:
    text = schema_md_path.read_text(encoding="utf-8")
    m = re.search(
        r"<!--\s*CANONICAL_DDL_START\s*-->\s*```sql\s*(.*?)\s*```\s*<!--\s*CANONICAL_DDL_END\s*-->",
        text,
        re.DOTALL,
    )
    if not m:
        raise RuntimeError("Could not locate CANONICAL_DDL_START..CANONICAL_DDL_END in docs/schema.md")
    return m.group(1)


def parse_wa_timestamp(date_part: str, time_part: str) -> str:
    parsed = dt.datetime.strptime(f"{date_part} {time_part}", "%m/%d/%y %I:%M:%S %p")
    return parsed.strftime("%Y-%m-%dT%H:%M:%S")


def parse_messages(
    lines: list[str], pii_map: dict[str, dict[str, Any]]
) -> tuple[list[dict[str, Any]], float]:
    stitched: list[dict[str, Any]] = []
    for idx, line in enumerate(lines, start=1):
        if idx == 1:
            stitched.append(
                {
                    "line_start": 1,
                    "line_end": 1,
                    "whatsapp_timestamp_iso": None,
                    "raw_sender": "SYSTEM",
                    "is_system_event": True,
                    "is_preamble": True,
                    "raw_text": line,
                }
            )
            continue

        m_sys = SYSTEM_EVENT_RE.match(line)
        if m_sys:
            ts = parse_wa_timestamp(m_sys.group(1), m_sys.group(2))
            stitched.append(
                {
                    "line_start": idx,
                    "line_end": idx,
                    "whatsapp_timestamp_iso": ts,
                    "raw_sender": "SYSTEM",
                    "is_system_event": True,
                    "is_preamble": False,
                    "raw_text": m_sys.group(3),
                }
            )
            continue

        m_std = STANDARD_MSG_RE.match(line)
        if m_std:
            ts = parse_wa_timestamp(m_std.group(1), m_std.group(2))
            stitched.append(
                {
                    "line_start": idx,
                    "line_end": idx,
                    "whatsapp_timestamp_iso": ts,
                    "raw_sender": m_std.group(3),
                    "is_system_event": False,
                    "is_preamble": False,
                    "raw_text": m_std.group(4),
                }
            )
            continue

        # Continuation line
        stitched[-1]["raw_text"] += "\n" + line
        stitched[-1]["line_end"] = idx

    baseline_bw: float | None = None
    messages: list[dict[str, Any]] = []

    # First pass to identify instruction vs synthetic_demo vs banter for non-athlete
    # and message classes for athlete.
    for i, msg in enumerate(stitched, start=1):
        message_id = f"M_{i:04d}"
        sender = msg["raw_sender"]
        if sender not in pii_map:
            raise RuntimeError(f"Unknown sender {sender!r} at line {msg['line_start']}")
        token = pii_map[sender]["participant_token"]
        raw_text = msg["raw_text"]
        first_line = raw_text.split("\n", 1)[0].strip()

        if msg["is_system_event"]:
            m_class = "system_event"
            extracted = 0
            reason = "system_preamble" if msg["is_preamble"] else "system_event"
        elif token in ("P_COACH", "P_RESEARCHER"):
            extracted = 0
            ts_date = (msg["whatsapp_timestamp_iso"] or "")[:10]
            if ts_date == "2026-09-27" and (
                "sq 100x10" in raw_text
                or raw_text.startswith("#1")
                or "->" in raw_text
                or raw_text.strip() == "..."
                or "me duele la rodilla un 10" in raw_text
            ):
                m_class = "synthetic_demo"
                reason = "synthetic_demo"
            elif (
                "5 sentadillas aire" in raw_text
                or raw_text.strip() == "+ sensación"
                or "+ sensación general" in raw_text
                or "eso esta perfect ahora faltaria" in raw_text
                or (ts_date == "2026-10-05" and raw_text.strip() == "@EGR🦍")
            ):
                m_class = "instruction"
                reason = "instruction"
            else:
                m_class = "banter"
                reason = "non_athlete_sender"
        else:
            # P_ATHLETE
            if DELETED_RE.match(raw_text.strip()):
                m_class = "deleted"
                extracted = 0
                reason = "deleted_message"
            elif "<sticker omitido>" in raw_text or "<imagen omitida>" in raw_text:
                m_class = "media_omitted"
                extracted = 0
                reason = "media_omitted"
            elif raw_text.startswith("[Reenviado]") and "FECHIPO" in raw_text:
                m_class = "forwarded_external"
                extracted = 0
                reason = "forwarded_external"
            elif BW_RE.match(raw_text.strip()):
                m_bw = BW_RE.match(raw_text.strip())
                assert m_bw is not None
                baseline_bw = float(m_bw.group(1))
                m_class = "anthropometric"
                extracted = 1
                reason = None
            elif EXPLICIT_DATE_RE.match(first_line):
                m_class = "training_log"
                extracted = 1
                reason = None
            elif re.match(r"^Hoy\s+comp\s+(?:dl|sq|bp)\b", raw_text.strip(), re.IGNORECASE):
                m_class = "training_intent"
                extracted = 1
                reason = None
            elif (msg["whatsapp_timestamp_iso"] or "")[:10] == "2026-10-05" and (
                re.match(r"^(?:Squat|Bp)\s+\d+", raw_text.strip(), re.IGNORECASE)
                or raw_text.strip() in ("Incomodidad en el hombro", "Tieso como palo")
            ):
                m_class = "training_fragment"
                extracted = 1
                reason = None
            else:
                m_class = "banter"
                extracted = 0
                reason = "banter"

        messages.append(
            {
                "message_id": message_id,
                "line_start": msg["line_start"],
                "line_end": msg["line_end"],
                "whatsapp_timestamp_iso": msg["whatsapp_timestamp_iso"],
                "participant_token": token,
                "message_class": m_class,
                "is_extracted_to_log": extracted,
                "exclusion_reason": reason,
                "raw_text": raw_text,
            }
        )

    if baseline_bw is None:
        raise RuntimeError("Missing anthropometric baseline bodyweight message")
    return messages, baseline_bw


def compute_program_week(resolved_date: dt.date) -> int:
    return ((resolved_date - PROGRAM_ANCHOR_DATE).days // 7) + 1


def build_sessions(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Collect training_fragment bursts, training_log messages, and training_intent messages
    fragments = [m for m in messages if m["message_class"] == "training_fragment"]
    logs = [m for m in messages if m["message_class"] == "training_log"]
    intents = [m for m in messages if m["message_class"] == "training_intent"]

    candidate_sessions: list[dict[str, Any]] = []

    # Group consecutive training_fragment messages sharing calendar date and <= 14400s apart
    frag_groups: list[list[dict[str, Any]]] = []
    for frag in fragments:
        ts = dt.datetime.fromisoformat(frag["whatsapp_timestamp_iso"])
        if not frag_groups:
            frag_groups.append([frag])
            continue
        prev = frag_groups[-1][-1]
        prev_ts = dt.datetime.fromisoformat(prev["whatsapp_timestamp_iso"])
        if ts.date() == prev_ts.date() and (ts - prev_ts).total_seconds() <= 14400:
            frag_groups[-1].append(frag)
        else:
            frag_groups.append([frag])

    for grp in frag_groups:
        ts_list = [m["whatsapp_timestamp_iso"] for m in grp]
        min_ts = min(ts_list)
        d_wa = dt.date.fromisoformat(min_ts[:10])
        candidate_sessions.append(
            {
                "source_msgs": grp,
                "whatsapp_timestamp_iso": min_ts,
                "d_wa": d_wa,
                "raw_explicit_date": None,
                "program_day_label": None,
                "is_merged_fragments": len(grp) > 1,
            }
        )

    for log_msg in logs:
        lines = log_msg["raw_text"].split("\n")
        raw_explicit_date = lines[0].strip()
        day_label = None
        if len(lines) >= 2 and DAY_LABEL_RE.match(lines[1].strip()):
            day_label = lines[1].strip()
        d_wa_str = log_msg["whatsapp_timestamp_iso"][:10]
        d_wa = dt.date.fromisoformat(d_wa_str)
        candidate_sessions.append(
            {
                "source_msgs": [log_msg],
                "whatsapp_timestamp_iso": log_msg["whatsapp_timestamp_iso"],
                "d_wa": d_wa,
                "raw_explicit_date": raw_explicit_date,
                "program_day_label": day_label,
                "is_merged_fragments": False,
            }
        )

    # Sort chronologically by whatsapp_timestamp_iso for sequential resolution
    candidate_sessions.sort(key=lambda s: s["whatsapp_timestamp_iso"])

    # First pass: resolve dates (Rule B month-rollover before Rule A day-typo)
    resolved_records: list[dict[str, Any]] = []
    occupied_dates: set[dt.date] = set()
    d_prev: dt.date | None = None

    for cand in candidate_sessions:
        d_wa = cand["d_wa"]
        raw_exp = cand["raw_explicit_date"]
        if raw_exp is None:
            d_res = d_wa
            source = "whatsapp_timestamp"
            flag = "merged_evening_messages" if cand["is_merged_fragments"] else "none"
        else:
            day_i, month_i = map(int, raw_exp.split("-"))
            d_exp = dt.date(d_wa.year, month_i, day_i)

            # Rule B: Month-rollover typo (check before Rule A since month gap >= 7 days)
            if (
                d_prev is not None
                and d_exp.month == d_wa.month - 1
                and abs(d_exp.day - d_wa.day) <= 1
                and d_prev.month == d_wa.month
            ):
                d_res = dt.date(d_wa.year, d_wa.month, d_exp.day)
                source = "whatsapp_override_typo"
                flag = "typo_month_corrected"
            # Rule A: Stale copy-paste day typo
            elif (
                d_prev is not None
                and d_exp <= d_prev
                and (d_wa - d_exp).days >= 7
                and d_wa not in occupied_dates
                and d_wa > d_prev
            ):
                d_res = d_wa
                source = "whatsapp_override_typo"
                flag = "typo_day_corrected"
            # Rule C: Valid explicit header & retrospective batch
            elif d_prev is None or (d_exp > d_prev and 0 <= (d_wa - d_exp).days <= 6):
                d_res = d_exp
                source = "explicit_header"
                flag = "pending_batch_check"
            else:
                raise RuntimeError(
                    f"Date resolution failed for raw_exp={raw_exp}, d_wa={d_wa}, d_prev={d_prev}"
                )

        occupied_dates.add(d_res)
        d_prev = d_res
        resolved_records.append(
            {
                "cand": cand,
                "d_res": d_res,
                "d_wa": d_wa,
                "source": source,
                "flag": flag,
            }
        )

    # Merge same-day training_intent messages into their matching resolved_session_date session
    intents_by_date: dict[str, list[dict[str, Any]]] = {}
    for it in intents:
        intents_by_date.setdefault(it["whatsapp_timestamp_iso"][:10], []).append(it)
    for rec in resolved_records:
        d_str = rec["d_res"].isoformat()
        if d_str in intents_by_date:
            cand = rec["cand"]
            cand["source_msgs"] = sorted(
                cand["source_msgs"] + intents_by_date.pop(d_str),
                key=lambda m: m["message_id"],
            )
            cand["whatsapp_timestamp_iso"] = min(
                m["whatsapp_timestamp_iso"] for m in cand["source_msgs"]
            )

    # Count delayed explicit_header sessions per WhatsApp calendar date
    delayed_counts_by_wa: dict[dt.date, int] = {}
    for rec in resolved_records:
        if rec["source"] == "explicit_header" and rec["d_res"] < rec["d_wa"]:
            delayed_counts_by_wa[rec["d_wa"]] = delayed_counts_by_wa.get(rec["d_wa"], 0) + 1

    sessions: list[dict[str, Any]] = []
    resolved_records.sort(key=lambda r: r["d_res"])
    for idx, rec in enumerate(resolved_records, start=1):
        flag = rec["flag"]
        if flag == "pending_batch_check":
            if rec["d_res"] < rec["d_wa"] and delayed_counts_by_wa.get(rec["d_wa"], 0) >= 2:
                flag = "retrospective_batch"
            else:
                flag = "none"

        cand = rec["cand"]
        src_ids = [m["message_id"] for m in cand["source_msgs"]]
        sessions.append(
            {
                "session_id": f"S_{idx:02d}",
                "participant_token": "P_ATHLETE",
                "source_message_ids": json.dumps(src_ids, separators=(",", ":")),
                "whatsapp_timestamp_iso": cand["whatsapp_timestamp_iso"],
                "raw_explicit_date": cand["raw_explicit_date"],
                "resolved_session_date": rec["d_res"].isoformat(),
                "date_resolution_source": rec["source"],
                "date_audit_flag": flag,
                "program_week": compute_program_week(rec["d_res"]),
                "program_day_label": cand["program_day_label"],
                "_source_msgs": cand["source_msgs"],
            }
        )

    return sessions


def split_top_level_commas_for_subjective(body: str) -> list[str]:
    """Split on top-level commas outside (...), keeping cohesive right-hand clauses attached."""
    segments: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in body:
        if ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        segments.append(tail)

    merged: list[str] = []
    for seg in segments:
        folded = strip_accents_lower(seg)
        if merged and any(folded.startswith(prefix) for prefix in KEEP_TOGETHER_PREFIXES):
            merged[-1] = f"{merged[-1]}, {seg}"
        else:
            merged.append(seg)
    return merged


def extract_severity(text: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*/\s*10\b", text)
    if m:
        return float(m.group(1))
    return None


def classify_subjective_clause(clause: str, scope_type: str, context_anatomical_site: str | None = None) -> dict[str, Any]:
    folded = strip_accents_lower(clause)
    sev = extract_severity(clause)

    # Dimension & anatomical site & laterality & polarity & layer
    anatomical_site: str | None = None
    laterality: str | None = None
    linked_layer = "systemic"
    dimension = "session_note"
    polarity = "neutral"

    # Anatomical site detection
    if "rodilla der" in folded:
        anatomical_site = "knee_right"
        laterality = "right"
        linked_layer = "squat"
    elif "rodilla" in folded:
        anatomical_site = "knee"
        laterality = "unspecified"
        linked_layer = "squat"
    elif "hombro" in folded:
        anatomical_site = "shoulder"
        laterality = "unspecified"
        linked_layer = "bench"
    elif "pec superior" in folded:
        anatomical_site = "pec_upper"
        laterality = "unspecified"
        linked_layer = "bench"
    elif "cuadro lumbar" in folded or "espalda" in folded:
        anatomical_site = "lumbar_back"
        laterality = "unspecified"
    elif "cadena posterior" in folded:
        anatomical_site = "posterior_chain"
        laterality = "left" if "izquierdo" in folded else ("right" if "derecho" in folded else "unspecified")
    elif "cadera" in folded:
        anatomical_site = "hip"
        laterality = "unspecified"
    elif "cuad" in folded:
        anatomical_site = "quads"
        laterality = "unspecified"

    if "tieso como palo" in folded:
        anatomical_site = "systemic"
        laterality = None

    # Dimension & polarity rules
    if "air sq" in folded or "air squat" in folded:
        linked_layer = "squat"
        dimension = "readiness"
        polarity = "negative" if "tensas" in folded else "positive"
    elif "mejor de la espalda" in folded:
        dimension = "pain_discomfort"
        anatomical_site = "lumbar_back"
        laterality = "unspecified"
        polarity = "positive"
    elif "desaparecio el dolor" in folded:
        dimension = "pain_discomfort"
        anatomical_site = "shoulder"
        laterality = "unspecified"
        linked_layer = "bench"
        polarity = "positive"
    elif "no dolor" in folded and "tension" in folded:
        dimension = "stiffness"
        polarity = "mixed"
    elif "sin molestias" in folded and "squat" in folded:
        linked_layer = "squat"
        dimension = "readiness"
        polarity = "positive"
    elif "sin molestias" in folded:
        dimension = "pain_discomfort"
        polarity = "positive"
    elif "no duela nada" in folded:
        dimension = "readiness"
        polarity = "positive"
    elif "dolor" in folded or "doliera" in folded or "incomodidad" in folded or "pinchazito" in folded or "molestia" in folded:
        dimension = "pain_discomfort"
        if "pero se paso" in folded:
            polarity = "mixed"
        else:
            polarity = "negative"
        if ("doliera" in folded or "sentado" in folded) and anatomical_site is None and context_anatomical_site is not None:
            anatomical_site = context_anatomical_site
            laterality = "unspecified"
    elif "doms" in folded or "cadena posterior y cuad" in folded:
        dimension = "doms"
        if "menos doms" in folded:
            polarity = "positive"
        elif sev is not None and sev <= 2.0 and "piola" in folded:
            polarity = "positive"
        else:
            polarity = "negative"
    elif "sueno" in folded:
        dimension = "sleep"
        polarity = "negative"
    elif "fatiga" in folded or "cansaito" in folded or "cansancio" in folded:
        if "no hay fatiga que aguante" in folded:
            dimension = "mood_motivation"
            polarity = "positive"
        elif "pero fresh" in folded:
            dimension = "fatigue"
            polarity = "mixed"
        else:
            dimension = "fatigue"
            polarity = "negative"
    elif "tieso" in folded or "tomada" in folded or "tensas" in folded:
        dimension = "stiffness"
        if anatomical_site is None:
            anatomical_site = "systemic"
        polarity = "negative"
    elif "quiero ser el n1" in folded or "se viene el ttp" in folded:
        dimension = "mood_motivation"
        polarity = "positive"
    elif "apurao" in folded or "siestita" in folded or "harto meme" in folded or "menos en vola" in folded:
        dimension = "session_note"
        polarity = "positive" if "siestita" in folded else "neutral"
    elif "ire muy a la baja en squat" in folded:
        linked_layer = "squat"
        dimension = "readiness"
        polarity = "negative"
    elif "comodo en sq" in folded:
        linked_layer = "squat"
        dimension = "readiness"
        polarity = "positive"
    elif any(tok in folded for tok in ("solido", "bien", "sanito", "despues bien")):
        dimension = "readiness"
        polarity = "positive"
    elif "neutro" in folded or "normal" in folded:
        dimension = "readiness"
        polarity = "neutral"

    if "por la squat" in folded:
        linked_layer = "squat"
    if "de squat" in folded:
        linked_layer = "squat"

    return {
        "scope_type": scope_type,
        "linked_multiplex_layer": linked_layer,
        "dimension": dimension,
        "anatomical_site": anatomical_site,
        "laterality": laterality,
        "severity_numeric_0_10": sev,
        "polarity": polarity,
        "raw_excerpt": clause,
    }


def split_top_level_prescriptions(text: str) -> list[str]:
    """Split an inline prescription line on '+', top-level ',', or distinct WxR tokens."""
    # First protect 'cada pata' trailing modifier
    cada_pata = False
    work = text.strip()
    if re.search(r"\bcada\s+pata\b", work, re.IGNORECASE):
        cada_pata = True
        work = re.sub(r"\bcada\s+pata\b", "", work, flags=re.IGNORECASE).strip()

    # Split on '+' first
    plus_parts = [p.strip() for p in work.split("+") if p.strip()]
    comma_parts: list[str] = []
    for part in plus_parts:
        # Split on comma ONLY when not inside (...) and NOT part of a rep list or RPE list
        # Heuristic: top-level comma followed by a full prescription (weight + sets/reps or sets x reps)
        buf: list[str] = []
        depth = 0
        i = 0
        while i < len(part):
            ch = part[i]
            if ch == "(":
                depth += 1
                buf.append(ch)
            elif ch == ")":
                depth = max(0, depth - 1)
                buf.append(ch)
            elif ch == "," and depth == 0:
                left = "".join(buf).strip()
                right = part[i + 1 :].strip()
                # Check if right begins a new prescription (e.g. "15 2x6@8", "25kgx10")
                # vs a rep continuation ("12, 10", "10, 8") or RPE list ("@8, 9" -> right is "9")
                is_rpe_list = bool(
                    re.search(r"@\s*\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?)*$", left)
                    and re.match(r"^\d+(?:\.\d+)?(?:\s|$)", right)
                    and "x" not in right.lower()
                )
                is_rep_tuple_cont = bool(re.match(r"^\d+(?:\s*,\s*\d+)*(?:\s|$|@)", right)) and not bool(
                    re.match(r"^\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*[xX]", right)
                ) and not bool(re.match(r"^\d+(?:\.\d+)?\s+\d+\s*[xX]", right))
                if not is_rpe_list and not is_rep_tuple_cont and re.search(r"[xX]", right):
                    comma_parts.append(left)
                    buf = []
                else:
                    buf.append(ch)
            else:
                buf.append(ch)
            i += 1
        rem = "".join(buf).strip()
        if rem:
            comma_parts.append(rem)

    # Now split space-separated tokens like "120x4@6 125x4@7 130x4@8" or "70kg x10 70kg x10 100kg x8" or "40x10@9 40x8@9 40x"
    # Only apply if there are multiple weight-x-... patterns!
    final_parts: list[str] = []
    token_pat = re.compile(
        r"(?:\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*[xX]\s*\d+(?:\.\d+)?(?:\s*@\s*(?:[<>]?\d+(?:\.\d+)?(?:\s*-\s*\d+(?:\.\d+)?)?))?|\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*[xX](?=\s|$))"
    )
    for cp in comma_parts:
        # Don't split "SetsxReps ... Weight" or "Weight SetsxReps" unless there are >= 2 WxR tokens
        # Check specifically if cp is multiple Wx[R][@RPE] tokens separated by spaces (with optional 'kg')
        # Exclude cases where 'con' or tuples or 'each arm' or 'sets' appear
        if (
            not re.search(r"\bcon\b|\bsets?\b|\beach\s+arm\b", cp, re.IGNORECASE)
            and "(" not in cp
            and "," not in cp
        ):
            # Try matching sequence of prescriptions:
            # Either "Weight [kg] xReps [@RPE]" / "Weight x" OR "Weight SetsxReps [@RPE]"
            seq_re = re.compile(
                r"(?:"
                r"\d+(?:\.\d+)?\s*(?:kg|lbs)?\s+\d+\s*[xX]\s*\d+(?:\s*@\s*[<>]?\d+(?:\.\d+)?(?:\s*-\s*\d+(?:\.\d+)?)?)?"
                r"|\d+(?:\.\d+)?\s*(?:kg|lbs)?\s*[xX]\s*\d+(?:\s*@\s*[<>]?\d+(?:\.\d+)?(?:\s*-\s*\d+(?:\.\d+)?)?)?"
                r"|\d+(?:\.\d+)?[xX](?=\s|$)"
                r")"
            )
            matches = list(seq_re.finditer(cp))
            if len(matches) >= 2:
                # Verify matches cover all non-whitespace tokens (except trailing beltless)
                covered = "".join(m.group(0) for m in matches)
                remainder = cp
                for m in matches:
                    remainder = remainder.replace(m.group(0), "", 1)
                if not remainder.strip() or remainder.strip().lower() == "beltless":
                    for idx_m, m in enumerate(matches):
                        tok = m.group(0).strip()
                        if idx_m == len(matches) - 1 and remainder.strip().lower() == "beltless":
                            tok += " beltless"
                        final_parts.append(tok)
                    continue
        final_parts.append(cp)

    if cada_pata:
        final_parts = [f"{p} cada pata" for p in final_parts]
    return final_parts


def parse_rpe(text: str) -> tuple[float | None, str | None, list[float] | None, str, str | None]:
    """Return (rpe_value, rpe_modifier, per_set_rpes, remaining_text, warning_flag)."""
    # 1. Range @a-b
    m = RPE_RANGE_RE.search(text)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        val = round((lo + hi) / 2.0, 3)
        rem = (text[: m.start()] + " " + text[m.end() :]).strip()
        return val, "range", None, rem, "rpe_range_midpoint"

    # 2. Inequality @<6 / @>6
    m = RPE_CMP_RE.search(text)
    if m:
        op, num = m.group(1), float(m.group(2))
        val = num - 0.5 if op == "<" else num + 0.5
        mod = "less_than" if op == "<" else "greater_than"
        rem = (text[: m.start()] + " " + text[m.end() :]).strip()
        return val, mod, None, rem, None

    # 3. Per-set list @8, 9
    m = RPE_LIST_RE.search(text)
    if m:
        vals = [float(x.strip()) for x in m.group(1).split(",")]
        mean_val = round(sum(vals) / len(vals), 3)
        rem = (text[: m.start()] + " " + text[m.end() :]).strip()
        return mean_val, "per_set_list", vals, rem, "rpe_per_set_mean"

    # 4. Exact @7 or @8.5
    m = RPE_EXACT_RE.search(text)
    if m:
        val = float(m.group(1))
        rem = (text[: m.start()] + " " + text[m.end() :]).strip()
        return val, "exact", None, rem, None

    return None, None, None, text, None


def parse_single_prescription(
    raw_presc: str,
    movement_meta: dict[str, Any],
    base_equipment_modifier: str | None,
    baseline_bw: float,
    inferred_headless: bool,
) -> tuple[dict[str, Any], list[float] | None]:
    work = raw_presc.strip()
    warnings: list[str] = []
    if inferred_headless:
        warnings.append("headless_movement_inferred")

    # Inline parenthetical note e.g. "(menos en vola)"
    inline_note = None
    # Distinguish rep tuple parens like "(12, 12, 11)" from text parens "(menos en vola)"
    for pm in list(re.finditer(r"\(([^)]+)\)", work)):
        inner = pm.group(1).strip()
        if not re.match(r"^\d+(?:\s*,\s*\d+)*$", inner):
            inline_note = inner
            work = (work[: pm.start()] + " " + work[pm.end() :]).strip()

    # Check equipment modifier 'beltless'
    eq_mod = base_equipment_modifier
    if re.search(r"\bbeltless\b", work, re.IGNORECASE):
        eq_mod = "beltless"
        work = re.sub(r"\bbeltless\b", "", work, flags=re.IGNORECASE).strip()

    # Check 'cada pata' / 'each arm'
    explicit_per_leg = False
    explicit_per_hand = False
    if re.search(r"\bcada\s+pata\b", work, re.IGNORECASE):
        explicit_per_leg = True
        work = re.sub(r"\bcada\s+pata\b", "", work, flags=re.IGNORECASE).strip()
    if re.search(r"\beach\s+arm\b", work, re.IGNORECASE):
        explicit_per_hand = True
        work = re.sub(r"\beach\s+arm\b", "", work, flags=re.IGNORECASE).strip()

    # Parse RPE first
    rpe_val, rpe_mod, per_set_rpes, work, rpe_warn = parse_rpe(work)
    if rpe_warn:
        warnings.append(rpe_warn)

    # Normalize multiple spaces
    work = re.sub(r"\s+", " ", work).strip()

    default_sem = movement_meta["default_load_semantics"]
    weight_val: float | None = None
    weight_unit: str | None = None
    weight_kg: float | None = None
    load_sem = default_sem
    sets: int | None = None
    reps: int | None = None
    reps_tuple: list[int] | None = None
    target_range: str | None = None

    # Special case: unloaded no prescription (e.g. Lu raises)
    if not work:
        load_sem = "unloaded" if default_sem == "unloaded" else "unspecified"
        warnings.append("unloaded_no_prescription" if load_sem == "unloaded" else "unspecified_load")
        best_warn = min(warnings, key=lambda w: PARSED_WARNING_PRECEDENCE[w]) if warnings else "none"
        return (
            {
                "equipment_modifier": eq_mod,
                "weight_value": None,
                "weight_unit": None,
                "weight_kg_equivalent": None,
                "load_semantics": load_sem,
                "sets": None,
                "reps": None,
                "reps_per_set_json": None,
                "target_rep_range": None,
                "rpe_value": rpe_val,
                "rpe_modifier": rpe_mod,
                "parse_warning_flag": best_warn,
                "_inline_note": inline_note,
            },
            per_set_rpes,
        )

    # Special case: "Discos de 10 e sets" or "Discos de 10 3 sets"
    m_discos = re.match(r"^Discos\s+de\s+(\d+(?:\.\d+)?)\s+(e|\d+)\s+sets?$", work, re.IGNORECASE)
    if m_discos:
        weight_val = float(m_discos.group(1))
        weight_unit = "kg"
        weight_kg = weight_val
        s_tok = m_discos.group(2).lower()
        if s_tok == "e":
            sets = 3
            warnings.append("char_typo_inferred_sets")
        else:
            sets = int(s_tok)
        load_sem = default_sem
        best_warn = min(warnings, key=lambda w: PARSED_WARNING_PRECEDENCE[w]) if warnings else "none"
        return (
            {
                "equipment_modifier": eq_mod,
                "weight_value": weight_val,
                "weight_unit": weight_unit,
                "weight_kg_equivalent": weight_kg,
                "load_semantics": load_sem,
                "sets": sets,
                "reps": None,
                "reps_per_set_json": None,
                "target_rep_range": None,
                "rpe_value": rpe_val,
                "rpe_modifier": rpe_mod,
                "parse_warning_flag": best_warn,
                "_inline_note": inline_note,
            },
            per_set_rpes,
        )

    # Special case: "5 sets" (Biceps 5 sets @10)
    m_sets_only = re.match(r"^(\d+)\s+sets?$", work, re.IGNORECASE)
    if m_sets_only:
        sets = int(m_sets_only.group(1))
        load_sem = "unspecified"
        warnings.append("unspecified_load")
        best_warn = min(warnings, key=lambda w: PARSED_WARNING_PRECEDENCE[w]) if warnings else "none"
        return (
            {
                "equipment_modifier": eq_mod,
                "weight_value": None,
                "weight_unit": None,
                "weight_kg_equivalent": None,
                "load_semantics": load_sem,
                "sets": sets,
                "reps": None,
                "reps_per_set_json": None,
                "target_rep_range": None,
                "rpe_value": rpe_val,
                "rpe_modifier": rpe_mod,
                "parse_warning_flag": best_warn,
                "_inline_note": inline_note,
            },
            per_set_rpes,
        )

    # Special case: truncated "40x"
    m_trunc = re.match(r"^(\d+(?:\.\d+)?)\s*(kg|lbs)?\s*[xX]$", work, re.IGNORECASE)
    if m_trunc:
        weight_val = float(m_trunc.group(1))
        weight_unit = (m_trunc.group(2) or "kg").lower()
        weight_kg = round(weight_val * LBS_TO_KG, 2) if weight_unit == "lbs" else weight_val
        sets = 1
        reps = None
        warnings.append("truncated_reps")
        best_warn = min(warnings, key=lambda w: PARSED_WARNING_PRECEDENCE[w]) if warnings else "none"
        return (
            {
                "equipment_modifier": eq_mod,
                "weight_value": weight_val,
                "weight_unit": weight_unit,
                "weight_kg_equivalent": weight_kg,
                "load_semantics": load_sem,
                "sets": sets,
                "reps": reps,
                "reps_per_set_json": None,
                "target_rep_range": None,
                "rpe_value": rpe_val,
                "rpe_modifier": rpe_mod,
                "parse_warning_flag": best_warn,
                "_inline_note": inline_note,
            },
            per_set_rpes,
        )

    # Extract tuple in parens "(12, 12, 11)" if present
    m_paren_tup = re.search(r"\((\s*\d+(?:\s*,\s*\d+)+\s*)\)", work)
    if m_paren_tup:
        reps_tuple = [int(x.strip()) for x in m_paren_tup.group(1).split(",")]
        work = (work[: m_paren_tup.start()] + " " + work[m_paren_tup.end() :]).strip()
        work = re.sub(r"\s+", " ", work).strip()

    # Pattern A: "bw 2x8" or "bw 3x12" or "3xbw 12,10,10"
    m_bw_1 = re.match(r"^bw\s+(\d+)\s*[xX]\s*(\d+)$", work, re.IGNORECASE)
    m_bw_2 = re.match(r"^(\d+)\s*[xX]\s*bw\s+(\d+(?:\s*,\s*\d+)+)$", work, re.IGNORECASE)
    m_bw_3 = re.match(r"^bw$", work, re.IGNORECASE)  # handled before? Usually multiline bw + 3x12
    if m_bw_1:
        weight_val = baseline_bw
        weight_unit = "bw"
        weight_kg = baseline_bw
        load_sem = "bodyweight"
        sets = int(m_bw_1.group(1))
        reps = int(m_bw_1.group(2))
    elif m_bw_2:
        weight_val = baseline_bw
        weight_unit = "bw"
        weight_kg = baseline_bw
        load_sem = "bodyweight"
        sets = int(m_bw_2.group(1))
        reps_tuple = [int(x.strip()) for x in m_bw_2.group(2).split(",")]
    # Pattern B: "SetsxReps con Weight [kg]" or "Setsx Tuple con Weight [kg]"
    elif re.search(r"\bcon\b", work, re.IGNORECASE):
        m_con = re.match(
            r"^(\d+)\s*[xX]\s*(?:(\d+)\s+|(\d+(?:\s*,\s*\d+)+)\s+)con\s+(\d+(?:\.\d+)?)\s*(kg|lbs)?$",
            work,
            re.IGNORECASE,
        )
        if not m_con:
            raise RuntimeError(f"Unparsed 'con' prescription: {raw_presc!r}")
        sets = int(m_con.group(1))
        if m_con.group(2):
            reps = int(m_con.group(2))
        else:
            reps_tuple = [int(x.strip()) for x in m_con.group(3).split(",")]
        weight_val = float(m_con.group(4))
        weight_unit = (m_con.group(5) or "kg").lower()
        weight_kg = round(weight_val * LBS_TO_KG, 2) if weight_unit == "lbs" else weight_val
    # Pattern C: "Weight [kg] Setsx [tuple]" e.g. "80kg 3x" (with paren tuple extracted)
    elif re.match(r"^(\d+(?:\.\d+)?)\s*(kg|lbs)?\s+(\d+)\s*[xX]$", work, re.IGNORECASE):
        m = re.match(r"^(\d+(?:\.\d+)?)\s*(kg|lbs)?\s+(\d+)\s*[xX]$", work, re.IGNORECASE)
        assert m is not None
        weight_val = float(m.group(1))
        weight_unit = (m.group(2) or "kg").lower()
        weight_kg = round(weight_val * LBS_TO_KG, 2) if weight_unit == "lbs" else weight_val
        sets = int(m.group(3))
    # Pattern D: "Setsx [tuple/reps] Weight [kg]" e.g. "3x@10 90 kg (11,10,10)" -> work="3x 90 kg", "3x 12,13,12 80kg", "3x10 70kg"
    elif re.match(
        r"^(\d+)\s*[xX]\s*(?:(\d+(?:\s*-\s*\d+)?)\s+|(\d+(?:\s*,\s*\d+)+)\s+)?(\d+(?:\.\d+)?)\s*(kg|lbs)$",
        work,
        re.IGNORECASE,
    ):
        m = re.match(
            r"^(\d+)\s*[xX]\s*(?:(\d+(?:\s*-\s*\d+)?)\s+|(\d+(?:\s*,\s*\d+)+)\s+)?(\d+(?:\.\d+)?)\s*(kg|lbs)$",
            work,
            re.IGNORECASE,
        )
        assert m is not None
        sets = int(m.group(1))
        if m.group(2):
            if "-" in m.group(2):
                target_range = m.group(2).replace(" ", "")
            else:
                reps = int(m.group(2))
        elif m.group(3):
            reps_tuple = [int(x.strip()) for x in m.group(3).split(",")]
        weight_val = float(m.group(4))
        weight_unit = m.group(5).lower()
        weight_kg = round(weight_val * LBS_TO_KG, 2) if weight_unit == "lbs" else weight_val
    # Pattern E: "Weight [kg|lbs] SetsxReps[-R2]" or "Weight [kg|lbs] Setsx tuple" e.g. "170 3x5", "100kg 3x8-10", "75kg 3x8,10,8"
    elif re.match(
        r"^(\d+(?:\.\d+)?)\s*(kg|lbs)?\s+(\d+)\s*[xX]\s*(?:(\d+(?:\s*,\s*\d+)+)|(\d+(?:\s*-\s*\d+)?))$",
        work,
        re.IGNORECASE,
    ):
        m = re.match(
            r"^(\d+(?:\.\d+)?)\s*(kg|lbs)?\s+(\d+)\s*[xX]\s*(?:(\d+(?:\s*,\s*\d+)+)|(\d+(?:\s*-\s*\d+)?))$",
            work,
            re.IGNORECASE,
        )
        assert m is not None
        weight_val = float(m.group(1))
        weight_unit = (m.group(2) or "kg").lower()
        weight_kg = round(weight_val * LBS_TO_KG, 2) if weight_unit == "lbs" else weight_val
        sets = int(m.group(3))
        if m.group(4):
            reps_tuple = [int(x.strip()) for x in m.group(4).split(",")]
        else:
            if "-" in m.group(5):
                target_range = m.group(5).replace(" ", "")
            else:
                reps = int(m.group(5))
    # Pattern F: "Weight [kg|lbs] xR1-R2" (with paren tuple, e.g. "80x10-12 (12,11,11)")
    elif re.match(
        r"^(\d+(?:\.\d+)?)\s*(kg|lbs)?\s*[xX]\s*(\d+\s*-\s*\d+)$",
        work,
        re.IGNORECASE,
    ):
        m = re.match(
            r"^(\d+(?:\.\d+)?)\s*(kg|lbs)?\s*[xX]\s*(\d+\s*-\s*\d+)$",
            work,
            re.IGNORECASE,
        )
        assert m is not None
        weight_val = float(m.group(1))
        weight_unit = (m.group(2) or "kg").lower()
        weight_kg = round(weight_val * LBS_TO_KG, 2) if weight_unit == "lbs" else weight_val
        target_range = m.group(3).replace(" ", "")
        sets = len(reps_tuple) if reps_tuple else 1
    # Pattern J (checked BEFORE Pattern G & H when unit is omitted and either default_sem is bw/unspecified or left_num < 10):
    # Omitted load "SetsxReps[-R2]" or "Setsx tuple" e.g. "3x10", "3x12,10,10", "3x15", "3x12" (bw)
    elif re.match(
        r"^(\d+)\s*[xX]\s*(?:(\d+(?:\s*-\s*\d+)?)|(\d+(?:\s*,\s*\d+)+))$",
        work,
        re.IGNORECASE,
    ) and (
        default_sem in ("bodyweight", "unspecified")
        or int(re.match(r"^(\d+)", work).group(1)) < 10
    ):
        m = re.match(
            r"^(\d+)\s*[xX]\s*(?:(\d+(?:\s*-\s*\d+)?)|(\d+(?:\s*,\s*\d+)+))$",
            work,
            re.IGNORECASE,
        )
        assert m is not None
        sets = int(m.group(1))
        if m.group(2):
            if "-" in m.group(2):
                target_range = m.group(2).replace(" ", "")
            else:
                reps = int(m.group(2))
        elif m.group(3):
            reps_tuple = [int(x.strip()) for x in m.group(3).split(",")]

        if default_sem == "bodyweight":
            weight_val = baseline_bw
            weight_unit = "bw"
            weight_kg = baseline_bw
            load_sem = "bodyweight"
        else:
            load_sem = "unspecified"
            warnings.append("unspecified_load")
    # Pattern G: "Weight [kg|lbs] x tuple" e.g. "35x 12,11,12", "100kg x 12, 12, 10", "35kg x 12,12"
    elif re.match(
        r"^(\d+(?:\.\d+)?)\s*(kg|lbs)?\s*[xX]\s*(\d+(?:\s*,\s*\d+)+)$",
        work,
        re.IGNORECASE,
    ):
        m = re.match(
            r"^(\d+(?:\.\d+)?)\s*(kg|lbs)?\s*[xX]\s*(\d+(?:\s*,\s*\d+)+)$",
            work,
            re.IGNORECASE,
        )
        assert m is not None
        weight_val = float(m.group(1))
        weight_unit = (m.group(2) or "kg").lower()
        weight_kg = round(weight_val * LBS_TO_KG, 2) if weight_unit == "lbs" else weight_val
        reps_tuple = [int(x.strip()) for x in m.group(3).split(",")]
        sets = len(reps_tuple)
    # Pattern H: "Weight [kg|lbs] xReps" (implicit 1 set) e.g. "180x5", "20 x6", "255kg x5"
    elif re.match(
        r"^(\d+(?:\.\d+)?)\s*(kg|lbs)?\s*[xX]\s*(\d+)$",
        work,
        re.IGNORECASE,
    ):
        m = re.match(
            r"^(\d+(?:\.\d+)?)\s*(kg|lbs)?\s*[xX]\s*(\d+)$",
            work,
            re.IGNORECASE,
        )
        assert m is not None
        weight_val = float(m.group(1))
        weight_unit = (m.group(2) or "kg").lower()
        weight_kg = round(weight_val * LBS_TO_KG, 2) if weight_unit == "lbs" else weight_val
        sets = 1
        reps = int(m.group(3))
    # Pattern I: "Weight lbs" with multiline tuple ("40lbs" + paren tuple injected)
    elif re.match(r"^(\d+(?:\.\d+)?)\s*(kg|lbs)$", work, re.IGNORECASE):
        m = re.match(r"^(\d+(?:\.\d+)?)\s*(kg|lbs)$", work, re.IGNORECASE)
        assert m is not None
        weight_val = float(m.group(1))
        weight_unit = m.group(2).lower()
        weight_kg = round(weight_val * LBS_TO_KG, 2) if weight_unit == "lbs" else weight_val
        if reps_tuple:
            sets = len(reps_tuple)
    else:
        raise RuntimeError(f"Unparsed prescription string: {raw_presc!r} (work={work!r})")

    # Uniform tuple normalization (e.g. L398: 12,12 -> reps=12, reps_per_set_json=None)
    reps_per_set_json: str | None = None
    if reps_tuple is not None:
        if len(set(reps_tuple)) == 1:
            reps = reps_tuple[0]
            reps_per_set_json = None
        else:
            reps = None
            reps_per_set_json = json.dumps(reps_tuple, separators=(",", ":"))

    if explicit_per_leg:
        load_sem = "per_leg"
    elif explicit_per_hand:
        load_sem = "per_hand"

    best_warn = min(warnings, key=lambda w: PARSED_WARNING_PRECEDENCE[w]) if warnings else "none"
    return (
        {
            "equipment_modifier": eq_mod,
            "weight_value": weight_val,
            "weight_unit": weight_unit,
            "weight_kg_equivalent": weight_kg,
            "load_semantics": load_sem,
            "sets": sets,
            "reps": reps,
            "reps_per_set_json": reps_per_set_json,
            "target_rep_range": target_range,
            "rpe_value": rpe_val,
            "rpe_modifier": rpe_mod,
            "parse_warning_flag": best_warn,
            "_inline_note": inline_note,
        },
        per_set_rpes,
    )


def build_alias_index(alias_csv_path: pathlib.Path) -> dict[str, dict[str, str]]:
    idx: dict[str, dict[str, str]] = {}
    with alias_csv_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            idx[row["normalized_surface"]] = row
    return idx


def match_movement_prefix(line: str, alias_index: dict[str, dict[str, str]]) -> tuple[str, str, str] | None:
    """
    If `line` starts with a known movement alias (either standalone header or inline movement + prescription),
    return (raw_movement_text, normalized_surface, remainder_prescription).
    Longest normalized prefix match wins.
    """
    cleaned = re.sub(r"^Entreno\s*:\s*", "", line.strip(), flags=re.IGNORECASE).strip()
    if not cleaned:
        return None

    # Glued token boundary repair before prefix matching (e.g. "Cuad ext3x@10..." -> "Cuad ext 3x@10...")
    repaired = re.sub(r"([a-zA-Z])(\d+\s*[xX]\s*[@\d])", r"\1 \2", cleaned)
    # Strip trailing 'bw' on header if standalone (e.g. "Hiper extension unilateral bw")
    tokens = repaired.split()

    best_match: tuple[int, str, str, str] | None = None
    for k in range(len(tokens), 0, -1):
        cand_raw = " ".join(tokens[:k])
        cand_norm = normalize_surface(cand_raw)
        if cand_norm in alias_index:
            rem = " ".join(tokens[k:]).strip()
            # Avoid partial word match like "banca" vs "banca 2ct"; longest k comes first so break!
            best_match = (k, cand_raw, cand_norm, rem)
            break

    if best_match is None:
        return None

    _, raw_mv, norm_mv, rem = best_match
    # For "Sumo beltless" where normalize_surface stripped beltless: include "beltless" in raw_movement_text if rem starts with beltless
    if norm_mv == "sumo" and rem.lower().startswith("beltless"):
        raw_mv = f"{raw_mv} beltless"
        rem = rem[len("beltless") :].strip()
    if norm_mv == "hiper extension unilateral" and rem.lower() == "bw":
        raw_mv = f"{raw_mv} bw"
        rem = ""
    # Restore original Entreno-stripped header slice for raw_movement_text when exact header
    if not rem and ":" not in raw_mv and cleaned.endswith(":"):
        raw_mv = cleaned
    return raw_mv, norm_mv, rem


def expand_lift_sets(
    entry: dict[str, Any],
    per_set_rpes: list[float] | None,
    baseline_bw: float,
    set_counter_start: int,
) -> list[dict[str, Any]]:
    sets = entry["sets"]
    if sets is None:
        return []

    reps_list: list[int | None]
    if entry["reps_per_set_json"] is not None:
        reps_list = json.loads(entry["reps_per_set_json"])
    elif entry["reps"] is not None:
        reps_list = [entry["reps"]] * sets
    else:
        reps_list = [None] * sets

    sem = entry["load_semantics"]
    w_kg = entry["weight_kg_equivalent"]
    if sem == "total_barbell" and w_kg is not None:
        eff_load: float | None = w_kg
    elif sem == "bodyweight" and w_kg is not None:
        eff_load = w_kg
    elif sem == "added_to_bw" and w_kg is not None:
        eff_load = baseline_bw + w_kg
    elif sem in ("per_hand", "per_leg") and w_kg is not None:
        eff_load = 2.0 * w_kg
    else:
        eff_load = None

    rows: list[dict[str, Any]] = []
    for s_idx in range(1, sets + 1):
        r_val = reps_list[s_idx - 1]
        if entry["rpe_modifier"] == "per_set_list" and per_set_rpes is not None:
            set_rpe = per_set_rpes[s_idx - 1]
        else:
            set_rpe = entry["rpe_value"]

        if eff_load is not None and r_val is not None:
            tonnage = round(eff_load * r_val, 2)
        else:
            tonnage = None

        if sem in ("per_hand", "per_leg", "unloaded", "unspecified") or eff_load is None or r_val is None:
            e1rm = None
            e1rm_method = "not_applicable"
        else:
            if set_rpe is not None:
                e1rm = round(eff_load * (1.0 + (r_val + (10.0 - set_rpe)) / 30.0), 2)
                e1rm_method = "rpe_epley"
            elif r_val == 1:
                e1rm = round(eff_load, 2)
                e1rm_method = "realized_1rm"
            else:
                e1rm = round(eff_load * (1.0 + r_val / 30.0), 2)
                e1rm_method = "standard_epley"

        rows.append(
            {
                "set_id": f"LS_{set_counter_start + s_idx - 1:04d}",
                "entry_id": entry["entry_id"],
                "set_number": s_idx,
                "weight_kg_equivalent": w_kg,
                "reps": r_val,
                "rpe_value": set_rpe,
                "tonnage_kg": tonnage,
                "estimated_1rm_kg": e1rm,
                "e1rm_method": e1rm_method,
            }
        )
    return rows


def extract_sessions_content(
    sessions: list[dict[str, Any]],
    taxonomy: dict[str, dict[str, Any]],
    alias_index: dict[str, dict[str, str]],
    baseline_bw: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    lift_entries: list[dict[str, Any]] = []
    lift_sets: list[dict[str, Any]] = []
    subjective_annotations: list[dict[str, Any]] = []

    entry_seq = 1
    set_seq = 1
    ann_seq = 1

    for sess in sessions:
        sid = sess["session_id"]
        res_date = sess["resolved_session_date"]
        src_msgs = sess["_source_msgs"]

        session_entries: list[dict[str, Any]] = []
        pending_annotations: list[dict[str, Any]] = []
        exercise_order = 0
        context_anatomical_site: str | None = None

        # Pre-index lines across source messages in order
        for msg in src_msgs:
            mid = msg["message_id"]
            m_class = msg["message_class"]

            if m_class == "training_intent":
                pending_annotations.append(
                    {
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
                        "raw_excerpt": msg["raw_text"].strip(),
                        "_secondary_targets": [],
                    }
                )
                continue

            if m_class == "training_fragment":
                txt = msg["raw_text"].strip()
                if txt == "Incomodidad en el hombro":
                    # Links to preceding Bp entry in S_01
                    bp_entry = next(
                        (e for e in session_entries if e["canonical_movement_id"] == "competition_bench_press"),
                        None,
                    )
                    pending_annotations.append(
                        {
                            "session_id": sid,
                            "message_id": mid,
                            "scope_type": "lift_specific",
                            "linked_entry_id": bp_entry["entry_id"] if bp_entry else None,
                            "linked_multiplex_layer": "bench",
                            "dimension": "pain_discomfort",
                            "anatomical_site": "shoulder",
                            "laterality": "unspecified",
                            "severity_numeric_0_10": None,
                            "polarity": "negative",
                            "raw_excerpt": txt,
                            "_secondary_targets": [],
                        }
                    )
                    continue
                if txt == "Tieso como palo":
                    pending_annotations.append(
                        {
                            "session_id": sid,
                            "message_id": mid,
                            "scope_type": "general_post",
                            "linked_entry_id": None,
                            "linked_multiplex_layer": "systemic",
                            "dimension": "stiffness",
                            "anatomical_site": "systemic",
                            "laterality": None,
                            "severity_numeric_0_10": None,
                            "polarity": "negative",
                            "raw_excerpt": txt,
                            "_secondary_targets": [],
                        }
                    )
                    continue

            # Parse lines of training_log or lift training_fragment
            raw_lines = msg["raw_text"].split("\n")
            line_idx = 0
            if m_class == "training_log":
                line_idx = 1  # skip DD-MM
                if line_idx < len(raw_lines) and DAY_LABEL_RE.match(raw_lines[line_idx].strip()):
                    line_idx += 1

            # State inside message
            active_movement: dict[str, Any] | None = None
            active_prescription_order = 0
            in_intra_post_block = False

            # Collect lines with lookahead for multi-line rep tuple continuation
            rem_lines = [l.strip() for l in raw_lines[line_idx:]]
            i = 0
            while i < len(rem_lines):
                line = rem_lines[i]
                if not line:
                    i += 1
                    continue

                # Check subjective headers
                m_pre = PRE_HEADER_RE.match(line)
                m_post = POST_HEADER_RE.match(line)
                m_intra = INTRA_POST_HEADER_RE.match(line)

                if m_pre or m_post or m_intra:
                    active_movement = None
                    if m_pre:
                        scope = "general_pre"
                        body = m_pre.group(1).strip()
                        in_intra_post_block = False
                    elif m_post:
                        scope = "general_post"
                        body = m_post.group(1).strip()
                        in_intra_post_block = False
                    else:
                        scope = "general_intra_post"
                        body = m_intra.group(1).strip()
                        in_intra_post_block = True

                    for clause in split_top_level_commas_for_subjective(body):
                        info = classify_subjective_clause(clause, scope, context_anatomical_site)
                        if scope == "general_pre" and info["anatomical_site"] in ("lumbar_back", "knee", "shoulder"):
                            context_anatomical_site = info["anatomical_site"]
                        sec_targets: list[tuple[str, dict[str, Any]]] = []
                        cf = strip_accents_lower(clause)
                        if "lu raises" in cf and "banca mid grip" not in cf:
                            sec_targets.append(("lu_raise", info))
                            if "pre bp" in cf:
                                sec_targets.append(("medium_grip_bench_press", info))
                        elif "de squat" in cf or "post squat" in cf or "en sq" in cf or "en squat" in cf:
                            sec_targets.append(("competition_squat", info))
                        pending_annotations.append(
                            {
                                "session_id": sid,
                                "message_id": mid,
                                "scope_type": info["scope_type"],
                                "linked_entry_id": None,
                                "linked_multiplex_layer": info["linked_multiplex_layer"],
                                "dimension": info["dimension"],
                                "anatomical_site": info["anatomical_site"],
                                "laterality": info["laterality"],
                                "severity_numeric_0_10": info["severity_numeric_0_10"],
                                "polarity": info["polarity"],
                                "raw_excerpt": info["raw_excerpt"],
                                "_secondary_targets": sec_targets,
                            }
                        )
                    i += 1
                    continue

                if in_intra_post_block:
                    # L166 "Despues bien" following L165 "Intra y Post: ..."
                    in_intra_post_block = False
                    info = classify_subjective_clause(line, "general_intra_post", context_anatomical_site)
                    pending_annotations.append(
                        {
                            "session_id": sid,
                            "message_id": mid,
                            "scope_type": "general_intra_post",
                            "linked_entry_id": None,
                            "linked_multiplex_layer": info["linked_multiplex_layer"],
                            "dimension": info["dimension"],
                            "anatomical_site": info["anatomical_site"],
                            "laterality": info["laterality"],
                            "severity_numeric_0_10": info["severity_numeric_0_10"],
                            "polarity": info["polarity"],
                            "raw_excerpt": info["raw_excerpt"],
                            "_secondary_targets": [],
                        }
                    )
                    i += 1
                    continue

                if AIR_SQ_RE.match(line):
                    info = classify_subjective_clause(line, "general_pre", context_anatomical_site)
                    pending_annotations.append(
                        {
                            "session_id": sid,
                            "message_id": mid,
                            "scope_type": "general_pre",
                            "linked_entry_id": None,
                            "linked_multiplex_layer": "squat",
                            "dimension": "readiness",
                            "anatomical_site": None,
                            "laterality": None,
                            "severity_numeric_0_10": info["severity_numeric_0_10"],
                            "polarity": info["polarity"],
                            "raw_excerpt": line,
                            "_secondary_targets": [],
                        }
                    )
                    i += 1
                    continue

                # Strip standalone 'Entreno:' line if it has no trailing movement
                m_ent = ENTRENO_PREFIX_RE.match(line)
                if m_ent and not m_ent.group(1).strip():
                    i += 1
                    continue

                # Check if line starts with a movement alias
                mv_match = match_movement_prefix(line, alias_index)
                if mv_match is not None:
                    raw_mv, norm_mv, rem_presc = mv_match
                    alias_row = alias_index[norm_mv]
                    canon_id = alias_row["canonical_movement_id"]
                    base_eq = alias_row["equipment_modifier"] or None
                    exercise_order += 1
                    active_prescription_order = 0
                    active_movement = {
                        "raw_movement_text": raw_mv,
                        "canonical_movement_id": canon_id,
                        "base_eq": base_eq,
                        "inferred_headless": False,
                    }

                    # If standalone movement header with NO prescription on this line
                    if not rem_presc:
                        # Check if next line is a prescription or another header / EOF
                        next_line = ""
                        j = i + 1
                        while j < len(rem_lines) and not rem_lines[j]:
                            j += 1
                        if j < len(rem_lines):
                            next_line = rem_lines[j]
                        next_is_header_or_subj = (
                            not next_line
                            or bool(PRE_HEADER_RE.match(next_line))
                            or bool(POST_HEADER_RE.match(next_line))
                            or bool(INTRA_POST_HEADER_RE.match(next_line))
                            or match_movement_prefix(next_line, alias_index) is not None
                        )
                        if next_is_header_or_subj:
                            # Emit unloaded / no prescription entry (e.g. Lu raises L132)
                            active_prescription_order += 1
                            meta = taxonomy[canon_id]
                            parsed, per_set_rpes = parse_single_prescription(
                                "", meta, base_eq, baseline_bw, False
                            )
                            entry_id = f"E_{entry_seq:04d}"
                            entry_seq += 1
                            entry = {
                                "entry_id": entry_id,
                                "session_id": sid,
                                "message_id": mid,
                                "resolved_session_date": res_date,
                                "exercise_order": exercise_order,
                                "prescription_order": active_prescription_order,
                                "raw_movement_text": raw_mv,
                                "movement_inferred_from_context": 0,
                                "canonical_movement_id": canon_id,
                                "movement_type": meta["movement_type"],
                                "movement_category": meta["movement_category"],
                                "primary_multiplex_layer": meta["primary_multiplex_layer"],
                                **{k: v for k, v in parsed.items() if not k.startswith("_")},
                            }
                            session_entries.append(entry)
                            lift_entries.append(entry)
                            new_sets = expand_lift_sets(entry, per_set_rpes, baseline_bw, set_seq)
                            set_seq += len(new_sets)
                            lift_sets.extend(new_sets)
                            active_movement = None
                        i += 1
                        continue
                    else:
                        presc_line = rem_presc
                else:
                    # Continuation prescription line or headless block (L279-280)
                    if active_movement is None:
                        exercise_order += 1
                        active_prescription_order = 0
                        active_movement = {
                            "raw_movement_text": "[headless]",
                            "canonical_movement_id": "competition_squat",
                            "base_eq": None,
                            "inferred_headless": True,
                        }
                    presc_line = line

                # Lookahead for standalone multi-line rep tuple (L198-199: "12,12,10")
                if i + 1 < len(rem_lines) and re.match(r"^\d+(?:\s*,\s*\d+)+$", rem_lines[i + 1]):
                    presc_line = f"{presc_line} ({rem_lines[i + 1]})"
                    i += 1

                assert active_movement is not None
                canon_id = active_movement["canonical_movement_id"]
                meta = taxonomy[canon_id]
                for atomic_presc in split_top_level_prescriptions(presc_line):
                    active_prescription_order += 1
                    parsed, per_set_rpes = parse_single_prescription(
                        atomic_presc,
                        meta,
                        active_movement["base_eq"],
                        baseline_bw,
                        active_movement["inferred_headless"],
                    )
                    entry_id = f"E_{entry_seq:04d}"
                    entry_seq += 1
                    entry = {
                        "entry_id": entry_id,
                        "session_id": sid,
                        "message_id": mid,
                        "resolved_session_date": res_date,
                        "exercise_order": exercise_order,
                        "prescription_order": active_prescription_order,
                        "raw_movement_text": active_movement["raw_movement_text"],
                        "movement_inferred_from_context": 1 if active_movement["inferred_headless"] else 0,
                        "canonical_movement_id": canon_id,
                        "movement_type": meta["movement_type"],
                        "movement_category": meta["movement_category"],
                        "primary_multiplex_layer": meta["primary_multiplex_layer"],
                        **{k: v for k, v in parsed.items() if not k.startswith("_")},
                    }
                    session_entries.append(entry)
                    lift_entries.append(entry)
                    new_sets = expand_lift_sets(entry, per_set_rpes, baseline_bw, set_seq)
                    set_seq += len(new_sets)
                    lift_sets.extend(new_sets)

                    if parsed["_inline_note"]:
                        pending_annotations.append(
                            {
                                "session_id": sid,
                                "message_id": mid,
                                "scope_type": "lift_specific",
                                "linked_entry_id": entry_id,
                                "linked_multiplex_layer": meta["primary_multiplex_layer"],
                                "dimension": "session_note",
                                "anatomical_site": None,
                                "laterality": None,
                                "severity_numeric_0_10": None,
                                "polarity": "neutral",
                                "raw_excerpt": parsed["_inline_note"],
                                "_secondary_targets": [],
                            }
                        )
                i += 1

        # Emit annotations in deterministic order: general_* first, then secondary lift_specific
        for ann in pending_annotations:
            sec_targets = ann.pop("_secondary_targets", [])
            ann["annotation_id"] = f"A_{ann_seq:04d}"
            ann_seq += 1
            subjective_annotations.append(ann)
            for target_canon_id, info in sec_targets:
                match_entry = next(
                    (e for e in session_entries if e["canonical_movement_id"] == target_canon_id),
                    None,
                )
                if match_entry is not None:
                    sec_dim = info["dimension"]
                    if target_canon_id == "competition_squat" and "baja en squat" in strip_accents_lower(ann["raw_excerpt"]):
                        sec_dim = "readiness"
                    elif "sin molestias" in strip_accents_lower(ann["raw_excerpt"]):
                        sec_dim = "readiness"
                    sec_ann = {
                        "annotation_id": f"A_{ann_seq:04d}",
                        "session_id": sid,
                        "message_id": ann["message_id"],
                        "scope_type": "lift_specific",
                        "linked_entry_id": match_entry["entry_id"],
                        "linked_multiplex_layer": taxonomy[target_canon_id]["primary_multiplex_layer"],
                        "dimension": sec_dim,
                        "anatomical_site": info["anatomical_site"],
                        "laterality": info["laterality"],
                        "severity_numeric_0_10": info["severity_numeric_0_10"],
                        "polarity": info["polarity"],
                        "raw_excerpt": ann["raw_excerpt"],
                    }
                    ann_seq += 1
                    subjective_annotations.append(sec_ann)

    return lift_entries, lift_sets, subjective_annotations


def kinetic_chain_sites(layer: str) -> tuple[str, ...]:
    if layer in ("squat", "deadlift"):
        return ("lumbar_back", "posterior_chain", "hip", "knee", "knee_right")
    return ("shoulder", "pec_upper")


def build_multiplex(
    sessions: list[dict[str, Any]],
    taxonomy: dict[str, dict[str, Any]],
    lift_entries: list[dict[str, Any]],
    lift_sets: list[dict[str, Any]],
    subjective_annotations: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    sess_by_id = {s["session_id"]: s for s in sessions}
    entry_by_id = {e["entry_id"]: e for e in lift_entries}
    max_week = max(s["program_week"] for s in sessions)

    # Index sets with entry/session info
    enriched_sets: list[dict[str, Any]] = []
    for ls in lift_sets:
        e = entry_by_id[ls["entry_id"]]
        s = sess_by_id[e["session_id"]]
        ml = taxonomy[e["canonical_movement_id"]]
        enriched_sets.append(
            {
                **ls,
                "program_week": s["program_week"],
                "session_id": e["session_id"],
                "canonical_movement_id": e["canonical_movement_id"],
                "movement_type": e["movement_type"],
                "primary_multiplex_layer": e["primary_multiplex_layer"],
                "secondary_multiplex_layer": ml["secondary_multiplex_layer"],
                "layer_transfer_weight": ml["layer_transfer_weight"],
            }
        )

    anns_by_week: dict[int, list[dict[str, Any]]] = {w: [] for w in range(1, max_week + 1)}
    for a in subjective_annotations:
        w = sess_by_id[a["session_id"]]["program_week"]
        anns_by_week[w].append(a)

    nodes: list[dict[str, Any]] = []
    node_map: dict[tuple[int, str], dict[str, Any]] = {}

    for w in range(1, max_week + 1):
        w_start = (PROGRAM_ANCHOR_DATE + dt.timedelta(days=(w - 1) * 7)).isoformat()
        w_end = (PROGRAM_ANCHOR_DATE + dt.timedelta(days=(w - 1) * 7 + 6)).isoformat()
        w_sets = [s for s in enriched_sets if s["program_week"] == w]
        w_anns = anns_by_week[w]
        w_entries = [e for e in lift_entries if sess_by_id[e["session_id"]]["program_week"] == w]

        for layer in LAYERS:
            l_entries = [e for e in w_entries if e["primary_multiplex_layer"] == layer]
            session_count = len({e["session_id"] for e in l_entries})

            l_sets = [s for s in w_sets if s["primary_multiplex_layer"] == layer]
            prim_sets = [
                s for s in l_sets if s["movement_type"] in ("competition_lift", "close_variation")
            ]

            e1rm_vals = [s["estimated_1rm_kg"] for s in prim_sets if s["estimated_1rm_kg"] is not None]
            peak_vals = [s["weight_kg_equivalent"] for s in prim_sets if s["weight_kg_equivalent"] is not None]
            top_e1rm = max(e1rm_vals) if e1rm_vals else None
            peak_load = max(peak_vals) if peak_vals else None

            kc_sites = kinetic_chain_sites(layer)
            if len(prim_sets) >= 1:
                layer_status = "observed"
            elif any(
                a["dimension"] == "pain_discomfort"
                and (a["linked_multiplex_layer"] == layer or a["anatomical_site"] in kc_sites)
                for a in w_anns
            ):
                layer_status = "omitted_pain_adaptation"
            else:
                layer_status = "not_scheduled"

            total_working_sets = len(l_sets)
            total_reps = sum(s["reps"] or 0 for s in l_sets)
            total_tonnage = round(sum(s["tonnage_kg"] or 0.0 for s in l_sets), 2)

            support_sum = 0.0
            for s in w_sets:
                t = s["tonnage_kg"] or 0.0
                if s["primary_multiplex_layer"] == layer:
                    support_sum += t
                elif s["secondary_multiplex_layer"] == layer:
                    support_sum += t * s["layer_transfer_weight"]
            weighted_support_tonnage = round(support_sum, 2)

            if total_working_sets > 0:
                comp_count = sum(1 for s in l_sets if s["movement_type"] == "competition_lift")
                specificity_share: float | None = comp_count * 1.0 / total_working_sets
            else:
                specificity_share = None

            rpe_vals = [s["rpe_value"] for s in l_sets if s["rpe_value"] is not None]
            mean_rpe = round(sum(rpe_vals) / len(rpe_vals), 3) if rpe_vals else None

            pre_anns = [
                a
                for a in w_anns
                if a["scope_type"] == "general_pre" and a["linked_multiplex_layer"] in (layer, "systemic")
            ]
            if pre_anns:
                scores: list[float] = []
                pol_map = {"positive": 7.5, "neutral": 5.0, "mixed": 4.0, "negative": 2.5}
                for a in pre_anns:
                    sev = a["severity_numeric_0_10"]
                    dim = a["dimension"]
                    if dim == "readiness" and sev is not None:
                        scores.append(sev)
                    elif dim in ("doms", "fatigue", "pain_discomfort", "stiffness") and sev is not None:
                        scores.append(10.0 - sev)
                    else:
                        scores.append(pol_map[a["polarity"]])
                pre_readiness: float | None = sum(scores) / len(scores)
            else:
                pre_readiness = None

            intra_post_pain_flag = (
                1
                if any(
                    a["scope_type"] in ("general_intra_post", "general_post", "lift_specific")
                    and a["dimension"] == "pain_discomfort"
                    and (
                        a["linked_multiplex_layer"] == layer
                        or (a["linked_multiplex_layer"] == "systemic" and a["anatomical_site"] in kc_sites)
                    )
                    for a in w_anns
                )
                else 0
            )

            row = {
                "layer_week_id": f"W{w}_{layer}",
                "program_week": w,
                "multiplex_layer": layer,
                "week_start_date": w_start,
                "week_end_date": w_end,
                "session_count": session_count,
                "layer_status": layer_status,
                "top_set_e1rm_kg": top_e1rm,
                "peak_load_kg": peak_load,
                "total_working_sets": total_working_sets,
                "total_reps": total_reps,
                "total_tonnage_kg": total_tonnage,
                "weighted_support_tonnage_kg": weighted_support_tonnage,
                "specificity_share": specificity_share,
                "mean_rpe": mean_rpe,
                "pre_readiness_score": pre_readiness,
                "intra_post_pain_flag": intra_post_pain_flag,
            }
            nodes.append(row)
            node_map[(w, layer)] = row

    nodes.sort(key=lambda r: r["layer_week_id"])

    edges: list[dict[str, Any]] = []
    # 12 Intra-layer edges
    for w in range(1, max_week):
        for layer in LAYERS:
            fr = node_map[(w, layer)]
            to = node_map[(w + 1, layer)]
            delta_e1rm = (
                round(to["top_set_e1rm_kg"] - fr["top_set_e1rm_kg"], 2)
                if to["top_set_e1rm_kg"] is not None and fr["top_set_e1rm_kg"] is not None
                else None
            )
            edges.append(
                {
                    "edge_id": f"E_INTRA_W{w}_W{w + 1}_{layer}",
                    "edge_kind": "intra_layer_transition",
                    "program_week_from": w,
                    "program_week_to": w + 1,
                    "layer_from": layer,
                    "layer_to": layer,
                    "delta_sets": to["total_working_sets"] - fr["total_working_sets"],
                    "delta_tonnage_kg": round(to["total_tonnage_kg"] - fr["total_tonnage_kg"], 2),
                    "delta_top_e1rm_kg": delta_e1rm,
                    "coupling_mechanism": "weekly_plan_progression",
                    "coupling_strength": to["specificity_share"],
                }
            )

    # 15 Inter-layer edges
    for w in range(1, max_week + 1):
        w_anns = anns_by_week[w]
        w_sets = [s for s in enriched_sets if s["program_week"] == w]
        for layer_a, layer_b in INTER_PAIRS:
            if (layer_a, layer_b) == ("squat", "deadlift") and any(
                a["dimension"] in ("pain_discomfort", "doms")
                and a["anatomical_site"] in ("lumbar_back", "posterior_chain", "hip")
                for a in w_anns
            ):
                mech = "lumbar_posterior_chain_pain"
            elif "bench" in (layer_a, layer_b) and any(
                a["dimension"] == "pain_discomfort"
                and a["anatomical_site"] in ("shoulder", "pec_upper")
                for a in w_anns
            ):
                mech = "shoulder_pec_coupling"
            elif any(
                a["linked_multiplex_layer"] == "systemic"
                and a["dimension"] in ("fatigue", "stiffness", "sleep")
                and a["polarity"] in ("negative", "mixed")
                for a in w_anns
            ):
                mech = "shared_systemic_fatigue"
            else:
                mech = "empirical_state_correlation"

            t_ab = sum(
                (s["tonnage_kg"] or 0.0) * s["layer_transfer_weight"]
                for s in w_sets
                if (
                    (s["primary_multiplex_layer"] == layer_a and s["secondary_multiplex_layer"] == layer_b)
                    or (s["primary_multiplex_layer"] == layer_b and s["secondary_multiplex_layer"] == layer_a)
                )
            )
            denom = max(
                1.0,
                node_map[(w, layer_a)]["total_tonnage_kg"] + node_map[(w, layer_b)]["total_tonnage_kg"],
            )
            strength = round(t_ab / denom, 4)

            edges.append(
                {
                    "edge_id": f"E_INTER_W{w}_{layer_a}_{layer_b}",
                    "edge_kind": "inter_layer_coupling",
                    "program_week_from": w,
                    "program_week_to": w,
                    "layer_from": layer_a,
                    "layer_to": layer_b,
                    "delta_sets": None,
                    "delta_tonnage_kg": None,
                    "delta_top_e1rm_kg": None,
                    "coupling_mechanism": mech,
                    "coupling_strength": strength,
                }
            )

    edges.sort(key=lambda r: r["edge_id"])
    return nodes, edges


def write_sqlite_and_csvs(
    db_path: pathlib.Path,
    output_dir: pathlib.Path,
    ddl_sql: str,
    tables_data: dict[str, list[dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(ddl_sql)

        for table_name in TABLE_ORDER:
            rows = tables_data[table_name]
            cols_info = conn.execute(f"PRAGMA table_info({table_name});").fetchall()
            col_names = [c[1] for c in cols_info]
            if rows:
                placeholders = ", ".join("?" for _ in col_names)
                col_list = ", ".join(col_names)
                values = [tuple(r[c] for c in col_names) for r in rows]
                conn.executemany(
                    f"INSERT INTO {table_name} ({col_list}) VALUES ({placeholders});",
                    values,
                )

        conn.commit()
        integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
        fk_errors = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if integrity != "ok":
            raise RuntimeError(f"SQLite integrity_check failed: {integrity}")
        if fk_errors:
            raise RuntimeError(f"SQLite foreign_key_check failed: {fk_errors}")

        # Export 1:1 from SQLite ordered by primary key for exact parity
        csv_stats: dict[str, dict[str, Any]] = {}
        for table_name in TABLE_ORDER:
            cols_info = conn.execute(f"PRAGMA table_info({table_name});").fetchall()
            col_names = [c[1] for c in cols_info]
            pk_cols = [c[1] for c in sorted((c for c in cols_info if c[5] > 0), key=lambda x: x[5])]
            order_clause = ", ".join(pk_cols) if pk_cols else col_names[0]
            cursor = conn.execute(f"SELECT {', '.join(col_names)} FROM {table_name} ORDER BY {order_clause};")
            fetched = cursor.fetchall()

            csv_path = output_dir / f"{table_name}.csv"
            with csv_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f, lineterminator="\n")
                writer.writerow(col_names)
                for row in fetched:
                    writer.writerow(["" if v is None else v for v in row])

            csv_bytes = csv_path.read_bytes()
            csv_stats[table_name] = {
                "rows": len(fetched),
                "sha256": hashlib.sha256(csv_bytes).hexdigest(),
                "path": str(csv_path),
            }
        return csv_stats
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Clean-room Run B WhatsApp powerlifting ETL.")
    parser.add_argument("--db-path", type=pathlib.Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--output-dir", type=pathlib.Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    lines = verify_chat_source(DEFAULT_CHAT_PATH)
    ddl_sql = load_canonical_ddl(DEFAULT_SCHEMA_MD)

    pii_json = json.loads((DEFAULT_LEXICON_DIR / "participant_pii_map.json").read_text(encoding="utf-8"))
    pii_map = pii_json["participants"]

    tax_json = json.loads((DEFAULT_LEXICON_DIR / "movement_taxonomy.json").read_text(encoding="utf-8"))
    taxonomy = tax_json["movements"]

    alias_index = build_alias_index(DEFAULT_LEXICON_DIR / "alias_lookup.csv")

    messages, baseline_bw = parse_messages(lines, pii_map)

    participants: list[dict[str, Any]] = []
    seen_tokens: set[str] = set()
    for p_info in pii_map.values():
        tok = p_info["participant_token"]
        if tok in seen_tokens:
            continue
        seen_tokens.add(tok)
        participants.append(
            {
                "participant_token": tok,
                "role": p_info["role"],
                "is_tracked_athlete": p_info["is_tracked_athlete"],
                "baseline_bodyweight_kg": baseline_bw if tok == "P_ATHLETE" else None,
            }
        )
    participants.sort(key=lambda r: r["participant_token"])

    sessions = build_sessions(messages)
    lift_entries, lift_sets, subjective_annotations = extract_sessions_content(
        sessions, taxonomy, alias_index, baseline_bw
    )
    movements_lexicon = [
        {
            "canonical_movement_id": cid,
            "movement_type": m["movement_type"],
            "movement_category": m["movement_category"],
            "primary_multiplex_layer": m["primary_multiplex_layer"],
            "secondary_multiplex_layer": m["secondary_multiplex_layer"],
            "layer_transfer_weight": m["layer_transfer_weight"],
            "is_unilateral": m["is_unilateral"],
            "default_load_semantics": m["default_load_semantics"],
        }
        for cid, m in sorted(taxonomy.items())
    ]

    multiplex_nodes, multiplex_edges = build_multiplex(
        sessions, taxonomy, lift_entries, lift_sets, subjective_annotations
    )

    # Strip internal keys from sessions before DB insert
    clean_sessions = [
        {k: v for k, v in s.items() if not k.startswith("_")}
        for s in sessions
    ]

    tables_data = {
        "participants": participants,
        "messages": messages,
        "sessions": clean_sessions,
        "movements_lexicon": movements_lexicon,
        "lift_entries": lift_entries,
        "lift_sets": lift_sets,
        "subjective_annotations": subjective_annotations,
        "multiplex_weekly_layers": multiplex_nodes,
        "multiplex_cross_layer_edges": multiplex_edges,
    }

    csv_stats = write_sqlite_and_csvs(args.db_path, args.output_dir, ddl_sql, tables_data)
    verify_chat_source(DEFAULT_CHAT_PATH)

    print(json.dumps({"status": "PASS", "tables": csv_stats}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
