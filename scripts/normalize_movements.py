#!/usr/bin/env python3
"""Deterministic Movement Taxonomy & Normalization Pipeline (Stage 1: lexicon-normalizer).

Implements docs/movement_taxonomy_agent.md using Python 3 stdlib only:
1. Verifies read-only data/chat.txt integrity.
2. Parses WhatsApp messages and isolates P_ATHLETE training logs/fragments/intent.
3. Applies the 6-stage deterministic text preprocessing pipeline:
   - Wrapper stripping (Entreno:, trailing :)
   - Unicode NFD & smart-apostrophe folding
   - Glued token boundary repair (e.g. Cuad ext3x@10 -> cuad ext)
   - Whitespace collapse
   - Modifier extraction (beltless, bw, per_hand, per_leg, variant modifiers)
   - Orthographic repair (esquio de pie -> isquio de pie, sensaxiones -> sensaciones)
4. Performs participant-specific contextual disambiguation (Conve -> competition_deadlift,
   Agarre medio -> medium_grip_bench_press, headless L279-280 -> competition_squat,
   excludes Air sq readiness & subjective-note mentions while keeping Lu raises).
5. Emits deterministic, sorted-key artifacts under data/lexicon/:
   - participant_pii_map.json
   - movement_taxonomy.json
   - alias_lookup.csv
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


EXPECTED_CHAT_SHA256 = "403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf"
EXPECTED_CHAT_LINES = 429
EXPECTED_CHAT_BYTES = 18528
SCHEMA_VERSION = "1.0.0"

SYSTEM_EVENT_RE = re.compile(
    r"^\[(\d{1,2}/\d{1,2}/\d{2}),\s(\d{1,2}:\d{2}:\d{2}\s[AP]M)\]\s-\s(.*)$"
)
STANDARD_MSG_RE = re.compile(
    r"^\[(\d{1,2}/\d{1,2}/\d{2}),\s(\d{1,2}:\d{2}:\d{2}\s[AP]M)\]\s([^:]+):\s(.*)$"
)
EXPLICIT_DATE_RE = re.compile(r"^(\d{2}-\d{2})$")
PROGRAM_DAY_RE = re.compile(r"^Dia\s+\d+\s+semana\s+\d+$", re.IGNORECASE)
BW_ANCHOR_RE = re.compile(r"^Bw\s*:\s*(\d+(?:\.\d+)?)$", re.IGNORECASE)

# Subjective / non-exercise line prefixes inside training_log messages
SUBJECTIVE_PREFIX_RE = re.compile(
    r"^(?:sensaciones\s+previas|previas|sensaciones\s+post|sensaxiones\s+post|post|intra\s+y\s+post)\s*:",
    re.IGNORECASE,
)
AIR_SQ_READINESS_RE = re.compile(r"^\s*air\s+sq(?:uat)?\b", re.IGNORECASE)
POST_CONTINUATION_LINES = {"despues bien"}

# Prescription detection (used to separate movement headers from prescription lines)
GLUED_PRESCRIPTION_RE = re.compile(r"([a-z])(\d+\s*[xX]\s*[@\d])")
RX_START_PATTERN = (
    r"(?:"
    r"\d+(?:\.\d+)?\s*(?:kg|lbs)\b"
    r"|\d+(?:\.\d+)?\s*[xX]\s*(?:bw\b|\d+|@)"
    r"|\d+(?:\.\d+)?\s+\d+\s*[xX]"
    r"|discos\s+de\s+\d+"
    r"|bw\s+\d+\s*[xX]"
    r"|\d+\s+sets\b"
    r"|\d+(?:\s*,\s*\d+)+"
    r")"
)
PRESCRIPTION_START_RE = re.compile(r"^" + RX_START_PATTERN, re.IGNORECASE)
TRAILING_PRESCRIPTION_RE = re.compile(
    r"^(?P<head>.+?)\s+(?P<rx>" + RX_START_PATTERN + r".*)$",
    re.IGNORECASE,
)

# Controlled schema enums (docs/schema.md)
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
VALID_LAYERS = {"squat", "bench", "deadlift"}
VALID_LOAD_SEMANTICS = {
    "total_barbell",
    "per_hand",
    "per_leg",
    "bodyweight",
    "added_to_bw",
    "unloaded",
    "unspecified",
}
VALID_EQUIPMENT_MODIFIERS = {
    "beltless",
    "2ct",
    "larsen",
    "feet_up",
    "neutral_grip",
    "neutral_close_grip",
    "band",
}
VALID_RESOLUTION_RULES = {
    "exact_canonical",
    "synonym_cluster",
    "orthographic_repair",
    "participant_intent_binding",
    "slot_load_disambiguation",
    "headless_context_inference",
}

PARTICIPANT_PII_MAP = {
    "participants": {
        "Luis Luarte": {
            "is_tracked_athlete": 0,
            "participant_token": "P_COACH",
            "role": "coach",
        },
        "Nashiet": {
            "is_tracked_athlete": 0,
            "participant_token": "P_RESEARCHER",
            "role": "researcher",
        },
        "SYSTEM": {
            "is_tracked_athlete": 0,
            "participant_token": "P_SYSTEM",
            "role": "system",
        },
        "Tú": {
            "is_tracked_athlete": 1,
            "participant_token": "P_ATHLETE",
            "role": "athlete",
        },
    },
    "schema_version": SCHEMA_VERSION,
}

# Authoritative 30-movement taxonomy specification (docs/movement_taxonomy_agent.md §5)
CANONICAL_MOVEMENTS_SPEC: Dict[str, Dict[str, object]] = {
    "competition_squat": {
        "movement_type": "competition_lift",
        "movement_category": "squat_pattern",
        "primary_multiplex_layer": "squat",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": None,
    },
    "hack_squat": {
        "movement_type": "accessory",
        "movement_category": "squat_pattern",
        "primary_multiplex_layer": "squat",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": None,
    },
    "belt_squat": {
        "movement_type": "accessory",
        "movement_category": "squat_pattern",
        "primary_multiplex_layer": "squat",
        "secondary_multiplex_layer": "deadlift",
        "layer_transfer_weight": 0.2,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": None,
    },
    "bulgarian_split_squat": {
        "movement_type": "accessory",
        "movement_category": "squat_pattern",
        "primary_multiplex_layer": "squat",
        "secondary_multiplex_layer": "deadlift",
        "layer_transfer_weight": 0.2,
        "is_unilateral": 1,
        "default_load_semantics": "per_leg",
        "default_equipment_modifier": None,
    },
    "leg_extension_bilateral": {
        "movement_type": "isolation",
        "movement_category": "quad_isolation",
        "primary_multiplex_layer": "squat",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": None,
    },
    "leg_extension_unilateral": {
        "movement_type": "isolation",
        "movement_category": "quad_isolation",
        "primary_multiplex_layer": "squat",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 1,
        "default_load_semantics": "per_leg",
        "default_equipment_modifier": None,
    },
    "competition_bench_press": {
        "movement_type": "competition_lift",
        "movement_category": "horizontal_press",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": None,
    },
    "medium_grip_bench_press": {
        "movement_type": "close_variation",
        "movement_category": "horizontal_press",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": None,
    },
    "close_grip_bench_press": {
        "movement_type": "close_variation",
        "movement_category": "horizontal_press",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": None,
    },
    "close_grip_larsen_bench_press": {
        "movement_type": "close_variation",
        "movement_category": "horizontal_press",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": "larsen",
    },
    "two_count_pause_bench_press": {
        "movement_type": "close_variation",
        "movement_category": "horizontal_press",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": "2ct",
    },
    "feet_up_bench_press": {
        "movement_type": "close_variation",
        "movement_category": "horizontal_press",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": "feet_up",
    },
    "incline_dumbbell_press": {
        "movement_type": "accessory",
        "movement_category": "horizontal_press",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "per_hand",
        "default_equipment_modifier": None,
    },
    "lateral_raise": {
        "movement_type": "isolation",
        "movement_category": "shoulder_isolation",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "per_hand",
        "default_equipment_modifier": None,
    },
    "lu_raise": {
        "movement_type": "mobility",
        "movement_category": "mobility_warmup",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "unloaded",
        "default_equipment_modifier": None,
    },
    "rear_delt_fly": {
        "movement_type": "isolation",
        "movement_category": "shoulder_isolation",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "unspecified",
        "default_equipment_modifier": None,
    },
    "face_pull": {
        "movement_type": "isolation",
        "movement_category": "shoulder_isolation",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "unspecified",
        "default_equipment_modifier": None,
    },
    "biceps_curl": {
        "movement_type": "isolation",
        "movement_category": "elbow_flexion",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 0,
        "default_load_semantics": "per_hand",
        "default_equipment_modifier": None,
    },
    "cable_biceps_curl": {
        "movement_type": "isolation",
        "movement_category": "elbow_flexion",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": None,
        "layer_transfer_weight": 0.0,
        "is_unilateral": 1,
        "default_load_semantics": "per_hand",
        "default_equipment_modifier": None,
    },
    "chin_up": {
        "movement_type": "accessory",
        "movement_category": "vertical_pull",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": "deadlift",
        "layer_transfer_weight": 0.2,
        "is_unilateral": 0,
        "default_load_semantics": "added_to_bw",
        "default_equipment_modifier": None,
    },
    "pull_up": {
        "movement_type": "accessory",
        "movement_category": "vertical_pull",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": "deadlift",
        "layer_transfer_weight": 0.2,
        "is_unilateral": 0,
        "default_load_semantics": "bodyweight",
        "default_equipment_modifier": None,
    },
    "lat_pulldown_neutral": {
        "movement_type": "accessory",
        "movement_category": "vertical_pull",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": "deadlift",
        "layer_transfer_weight": 0.2,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": "neutral_grip",
    },
    "lat_pulldown_neutral_close": {
        "movement_type": "accessory",
        "movement_category": "vertical_pull",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": "deadlift",
        "layer_transfer_weight": 0.2,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": "neutral_close_grip",
    },
    "lat_pulldown_unspecified": {
        "movement_type": "accessory",
        "movement_category": "vertical_pull",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": "deadlift",
        "layer_transfer_weight": 0.2,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": None,
    },
    "cable_row": {
        "movement_type": "accessory",
        "movement_category": "horizontal_pull",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": "deadlift",
        "layer_transfer_weight": 0.25,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": None,
    },
    "barbell_row": {
        "movement_type": "accessory",
        "movement_category": "horizontal_pull",
        "primary_multiplex_layer": "bench",
        "secondary_multiplex_layer": "deadlift",
        "layer_transfer_weight": 0.35,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": None,
    },
    "competition_deadlift": {
        "movement_type": "competition_lift",
        "movement_category": "hinge_pattern",
        "primary_multiplex_layer": "deadlift",
        "secondary_multiplex_layer": "squat",
        "layer_transfer_weight": 0.25,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": None,
    },
    "sumo_deadlift": {
        "movement_type": "close_variation",
        "movement_category": "hinge_pattern",
        "primary_multiplex_layer": "deadlift",
        "secondary_multiplex_layer": "squat",
        "layer_transfer_weight": 0.25,
        "is_unilateral": 0,
        "default_load_semantics": "total_barbell",
        "default_equipment_modifier": "beltless",
    },
    "standing_leg_curl": {
        "movement_type": "isolation",
        "movement_category": "hamstring_isolation",
        "primary_multiplex_layer": "deadlift",
        "secondary_multiplex_layer": "squat",
        "layer_transfer_weight": 0.15,
        "is_unilateral": 1,
        "default_load_semantics": "per_leg",
        "default_equipment_modifier": None,
    },
    "unilateral_back_extension": {
        "movement_type": "accessory",
        "movement_category": "posterior_chain_accessory",
        "primary_multiplex_layer": "deadlift",
        "secondary_multiplex_layer": "squat",
        "layer_transfer_weight": 0.2,
        "is_unilateral": 1,
        "default_load_semantics": "bodyweight",
        "default_equipment_modifier": None,
    },
}

# Orthographic repair table (Stage 6)
ORTHOGRAPHIC_REPAIRS: Dict[str, str] = {
    "esquio de pie": "isquio de pie",
    "sensaxiones": "sensaciones",
}

# Surface -> (canonical_movement_id, equipment_modifier, resolution_rule)
NORMALIZED_SURFACE_MAP: Dict[str, Tuple[str, str, str]] = {
    # Squat pattern
    "squat": ("competition_squat", "", "exact_canonical"),
    "sq": ("competition_squat", "", "synonym_cluster"),
    "[headless]": ("competition_squat", "", "headless_context_inference"),
    "__headless_w3_d1__": ("competition_squat", "", "headless_context_inference"),
    "hack squat": ("hack_squat", "", "exact_canonical"),
    "hack sq": ("hack_squat", "", "synonym_cluster"),
    "belt squat": ("belt_squat", "", "exact_canonical"),
    "bulgaras": ("bulgarian_split_squat", "", "exact_canonical"),
    "extension de rodilla": ("leg_extension_bilateral", "", "exact_canonical"),
    "ext de rodilla": ("leg_extension_bilateral", "", "synonym_cluster"),
    "cuad ext": ("leg_extension_bilateral", "", "synonym_cluster"),
    "extension de rodilla unilateral": ("leg_extension_unilateral", "", "exact_canonical"),
    "ext de rodilla unilateral": ("leg_extension_unilateral", "", "synonym_cluster"),
    # Bench & upper accessories
    "comp bench": ("competition_bench_press", "", "exact_canonical"),
    "bench": ("competition_bench_press", "", "synonym_cluster"),
    "bp": ("competition_bench_press", "", "synonym_cluster"),
    "banca agarre medio": ("medium_grip_bench_press", "", "exact_canonical"),
    "banca mid grip": ("medium_grip_bench_press", "", "synonym_cluster"),
    "agarre medio": ("medium_grip_bench_press", "", "slot_load_disambiguation"),
    "close grip": ("close_grip_bench_press", "", "exact_canonical"),
    "close grip larsen": ("close_grip_larsen_bench_press", "larsen", "exact_canonical"),
    "banca 2ct": ("two_count_pause_bench_press", "2ct", "exact_canonical"),
    "banca feet up": ("feet_up_bench_press", "feet_up", "exact_canonical"),
    "inclinado con mancuernas": ("incline_dumbbell_press", "", "exact_canonical"),
    "vuelos laterales": ("lateral_raise", "", "exact_canonical"),
    "elev laterales": ("lateral_raise", "", "synonym_cluster"),
    "lu raises": ("lu_raise", "", "exact_canonical"),
    "rear delt flys": ("rear_delt_fly", "", "orthographic_repair"),
    "face pull": ("face_pull", "", "exact_canonical"),
    "biceps": ("biceps_curl", "", "exact_canonical"),
    "bicep polea": ("cable_biceps_curl", "", "exact_canonical"),
    "chin up": ("chin_up", "", "exact_canonical"),
    "pull up": ("pull_up", "", "exact_canonical"),
    "dominadas": ("pull_up", "", "synonym_cluster"),
    "jalon al pecho neutro": ("lat_pulldown_neutral", "neutral_grip", "exact_canonical"),
    "jalon al pecho agarre neutro y cerrado": (
        "lat_pulldown_neutral_close",
        "neutral_close_grip",
        "exact_canonical",
    ),
    "jalon al pecho": ("lat_pulldown_unspecified", "", "exact_canonical"),
    "remo en polea": ("cable_row", "", "exact_canonical"),
    "remo con barra": ("barbell_row", "", "exact_canonical"),
    # Deadlift & posterior chain
    "conve": ("competition_deadlift", "", "participant_intent_binding"),
    "sumo": ("sumo_deadlift", "beltless", "exact_canonical"),
    "isquio de pie": ("standing_leg_curl", "", "orthographic_repair"),
    "hiper extension unilateral": ("unilateral_back_extension", "", "exact_canonical"),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_chat_integrity(chat_path: Path) -> Dict[str, object]:
    raw_bytes = chat_path.read_bytes()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    lines = raw_bytes.decode("utf-8").splitlines()
    if len(raw_bytes) != EXPECTED_CHAT_BYTES:
        raise ValueError(
            f"chat.txt byte count mismatch: {len(raw_bytes)} != {EXPECTED_CHAT_BYTES}"
        )
    if len(lines) != EXPECTED_CHAT_LINES:
        raise ValueError(
            f"chat.txt line count mismatch: {len(lines)} != {EXPECTED_CHAT_LINES}"
        )
    if actual_sha != EXPECTED_CHAT_SHA256:
        raise ValueError(
            f"chat.txt SHA-256 mismatch: {actual_sha} != {EXPECTED_CHAT_SHA256}"
        )
    return {
        "byte_count": len(raw_bytes),
        "line_count": len(lines),
        "sha256": actual_sha,
    }


def strip_accents_and_fold(text: str) -> str:
    """Stage 2: Strip smart/ASCII apostrophes in plural tokens, NFD-fold accents, lowercase."""
    cleaned = text.replace("\u2019", "").replace("\u2018", "").replace("'", "")
    nfd = unicodedata.normalize("NFD", cleaned)
    no_marks = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return no_marks.lower()


def split_glued_boundary(text: str) -> Tuple[str, str]:
    """Stage 3: Split glued movement surface from trailing prescription (e.g. cuad ext3x@10)."""
    repaired = GLUED_PRESCRIPTION_RE.sub(r"\1 \2", text)
    m = TRAILING_PRESCRIPTION_RE.match(repaired)
    if m:
        return m.group("head").strip(), m.group("rx").strip()
    return repaired.strip(), ""


def repair_orthography(text: str) -> Tuple[str, bool]:
    """Stage 6: Deterministic orthographic repair table."""
    if text in ORTHOGRAPHIC_REPAIRS:
        return ORTHOGRAPHIC_REPAIRS[text], True
    repaired = text
    changed = False
    for bad, good in ORTHOGRAPHIC_REPAIRS.items():
        if bad in repaired:
            repaired = repaired.replace(bad, good)
            changed = True
    return repaired, changed


def preprocess_surface(raw_surface: str) -> Dict[str, object]:
    """Run ordered 6-stage normalization pipeline on a raw exercise surface string."""
    # Stage 1: Wrapper stripping
    s1 = re.sub(r"^\s*entreno\s*:\s*", "", raw_surface.strip(), flags=re.IGNORECASE)
    s1 = s1.rstrip(":").strip()

    # Stage 2: Unicode & Quote Folding
    s2 = strip_accents_and_fold(s1)

    # Stage 3: Glued Token Boundary Repair
    s3_head, inline_rx = split_glued_boundary(s2)

    # Stage 4: Whitespace Collapse
    s4 = re.sub(r"\s+", " ", s3_head).strip()

    # Stage 5: Modifier Extraction
    equipment_modifier: Optional[str] = None
    load_semantics_override: Optional[str] = None
    is_unilateral_flag: Optional[int] = None

    tokens = s4.split()
    kept_tokens: List[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "beltless":
            equipment_modifier = "beltless"
            i += 1
            continue
        if tok == "bw" and len(tokens) > 1:
            load_semantics_override = "bodyweight"
            i += 1
            continue
        kept_tokens.append(tok)
        i += 1
    s5 = " ".join(kept_tokens).strip()

    if "unilateral" in s5:
        is_unilateral_flag = 1
    if s5 in {"banca 2ct"}:
        equipment_modifier = "2ct"
    elif s5 in {"banca feet up"}:
        equipment_modifier = "feet_up"
    elif s5 in {"close grip larsen"}:
        equipment_modifier = "larsen"
    elif s5 in {"jalon al pecho neutro"}:
        equipment_modifier = "neutral_grip"
    elif s5 in {"jalon al pecho agarre neutro y cerrado"}:
        equipment_modifier = "neutral_close_grip"

    # Stage 6: Orthographic Repair
    s6, ortho_changed = repair_orthography(s5)

    return {
        "normalized_surface": s6,
        "inline_prescription": inline_rx,
        "equipment_modifier": equipment_modifier,
        "load_semantics_override": load_semantics_override,
        "is_unilateral": is_unilateral_flag,
        "orthographic_repaired": ortho_changed,
    }


def parse_whatsapp_messages(chat_path: Path, pii_map: Dict[str, object]) -> List[Dict[str, object]]:
    """Parse data/chat.txt into 224 stitched messages with exact 1-based line ranges."""
    participants = pii_map["participants"]
    lines = chat_path.read_text(encoding="utf-8").splitlines()
    messages: List[Dict[str, object]] = []

    for idx, line in enumerate(lines, start=1):
        if idx == 1 and not line.startswith("["):
            messages.append(
                {
                    "message_id": f"M_{len(messages) + 1:04d}",
                    "line_start": 1,
                    "line_end": 1,
                    "raw_lines": [(1, line)],
                    "participant_token": "P_SYSTEM",
                    "raw_sender": "SYSTEM",
                }
            )
            continue

        sys_match = SYSTEM_EVENT_RE.match(line)
        if sys_match:
            messages.append(
                {
                    "message_id": f"M_{len(messages) + 1:04d}",
                    "line_start": idx,
                    "line_end": idx,
                    "raw_lines": [(idx, sys_match.group(3))],
                    "participant_token": "P_SYSTEM",
                    "raw_sender": "SYSTEM",
                }
            )
            continue

        std_match = STANDARD_MSG_RE.match(line)
        if std_match:
            sender = std_match.group(3)
            if sender not in participants:
                raise ValueError(f"Unmapped sender '{sender}' at line {idx}")
            token = participants[sender]["participant_token"]
            messages.append(
                {
                    "message_id": f"M_{len(messages) + 1:04d}",
                    "line_start": idx,
                    "line_end": idx,
                    "raw_lines": [(idx, std_match.group(4))],
                    "participant_token": token,
                    "raw_sender": sender,
                }
            )
            continue

        # Continuation line (including nested pasted transcripts L11-17 and blank lines)
        if not messages:
            raise ValueError(f"Unexpected continuation line at {idx}: {line}")
        messages[-1]["line_end"] = idx
        messages[-1]["raw_lines"].append((idx, line))

    return messages


def classify_athlete_message(msg: Dict[str, object]) -> str:
    """Classify a P_ATHLETE message deterministically for movement surface extraction."""
    raw_lines = [txt for _, txt in msg["raw_lines"]]
    full_text = "\n".join(raw_lines).strip()

    if full_text == "Eliminaste este mensaje.":
        return "deleted"
    if "<sticker omitido>" in full_text or "<imagen omitida>" in full_text:
        return "media_omitted"
    if full_text.startswith("[Reenviado]"):
        return "forwarded_external"
    if BW_ANCHOR_RE.match(full_text):
        return "anthropometric"
    if full_text.startswith("Hoy comp dl"):
        return "training_intent"

    first_line = raw_lines[0].strip()
    if EXPLICIT_DATE_RE.match(first_line):
        return "training_log"

    # Week 1 Day 1 same-evening fragments (L108, L121-123)
    if msg["line_start"] in {108, 121, 122, 123}:
        return "training_fragment"

    return "banter"


def extract_surface_occurrences_from_chat(
    chat_path: Path, pii_map: Dict[str, object]
) -> Tuple[List[Dict[str, object]], List[Dict[str, object]]]:
    """Extract all raw movement surface occurrences + line citations from P_ATHLETE logs."""
    messages = parse_whatsapp_messages(chat_path, pii_map)
    if len(messages) != 224:
        raise ValueError(f"Expected 224 messages, got {len(messages)}")

    occurrences: List[Dict[str, object]] = []
    intent_occurrences: List[Dict[str, object]] = []

    for msg in messages:
        if msg["participant_token"] != "P_ATHLETE":
            continue
        mclass = classify_athlete_message(msg)
        if mclass == "training_intent":
            # L366: "Hoy comp dl 🫪" binds competition_deadlift context
            for line_no, text in msg["raw_lines"]:
                intent_occurrences.append(
                    {
                        "line_no": line_no,
                        "raw_text": text.strip(),
                        "canonical_movement_id": "competition_deadlift",
                    }
                )
            continue
        if mclass not in {"training_log", "training_fragment"}:
            continue
        if msg["line_start"] in {122, 123}:
            # L122-123 are subjective follow-up fragments for S_01
            continue

        in_subjective_section = False
        pending_headless_handled = False

        for idx_in_msg, (line_no, raw_line) in enumerate(msg["raw_lines"]):
            stripped = raw_line.strip()
            if not stripped:
                continue

            # Explicit session headers
            if idx_in_msg == 0 and EXPLICIT_DATE_RE.match(stripped):
                continue
            if PROGRAM_DAY_RE.match(stripped):
                continue

            # Subjective section headers & continuations
            if SUBJECTIVE_PREFIX_RE.match(stripped):
                in_subjective_section = True
                continue
            if stripped.lower() in POST_CONTINUATION_LINES:
                in_subjective_section = True
                continue
            if AIR_SQ_READINESS_RE.match(stripped):
                # Air sq readiness check stays in subjective_annotations
                continue

            # Entreno: standalone wrapper line
            if re.match(r"^entreno\s*:\s*$", stripped, flags=re.IGNORECASE):
                in_subjective_section = False
                continue

            # Inline Entreno: movement ... (e.g. L145, L323)
            if re.match(r"^entreno\s*:\s*\S", stripped, flags=re.IGNORECASE):
                in_subjective_section = False
                after_entreno = re.sub(
                    r"^entreno\s*:\s*", "", stripped, flags=re.IGNORECASE
                ).strip()
                surface_raw = _split_raw_surface_prefix(after_entreno)
                occurrences.append(
                    {
                        "line_no": line_no,
                        "raw_surface": surface_raw,
                        "message_id": msg["message_id"],
                    }
                )
                continue

            if in_subjective_section:
                # Ignore lines inside Previas/Post blocks unless Entreno: reset it
                # Wait: in messages without explicit "Entreno:" (e.g. L152->L153),
                # Previas: ends at the first non-subjective movement line.
                # Only Post:/Sensaciones post:/Intra y Post: stay subjective through message end.
                prev_text = "\n".join(t for _, t in msg["raw_lines"][:idx_in_msg]).lower()
                if any(
                    k in prev_text
                    for k in ("post:", "sensaciones post:", "sensaxiones post:", "intra y post:")
                ):
                    continue
                in_subjective_section = False

            # Check if line is a standalone prescription line under an existing movement
            folded = strip_accents_and_fold(stripped)
            if PRESCRIPTION_START_RE.match(folded):
                # Special case: headless L279-280 in S_09 (M_0180)
                if msg["line_start"] == 276 and not pending_headless_handled:
                    occurrences.append(
                        {
                            "line_no": line_no,
                            "raw_surface": "[headless]",
                            "message_id": msg["message_id"],
                            "extra_aliases": ["__headless_w3_d1__"],
                        }
                    )
                    # Cite both L279 and L280 for headless competition_squat
                    occurrences.append(
                        {
                            "line_no": line_no + 1,
                            "raw_surface": "[headless]",
                            "message_id": msg["message_id"],
                            "extra_aliases": ["__headless_w3_d1__"],
                            "citation_only": True,
                        }
                    )
                    pending_headless_handled = True
                continue

            # Otherwise, this line introduces a movement header (possibly with inline prescription)
            surface_raw = _split_raw_surface_prefix(stripped)
            occurrences.append(
                {
                    "line_no": line_no,
                    "raw_surface": surface_raw,
                    "message_id": msg["message_id"],
                }
            )

    return occurrences, intent_occurrences


def _split_raw_surface_prefix(text: str) -> str:
    """Extract the verbatim raw movement prefix before any inline prescription."""
    # First check glued boundary like "Cuad ext3x@10 90 kg (11,10,10)"
    m_fused = re.match(r"^(.*?[A-Za-z])(?=\d+\s*[xX]\s*[@\d])", text)
    if m_fused:
        return m_fused.group(1).strip()

    # Check space-separated inline prescription after movement name
    m_inline = re.match(
        r"^(?P<head>.+?)\s+(?=" + RX_START_PATTERN + r")",
        text,
        re.IGNORECASE,
    )
    if m_inline:
        return m_inline.group("head").strip()

    return text.strip()


def build_lexicon_artifacts(
    chat_path: Path,
) -> Tuple[Dict[str, object], Dict[str, object], List[Dict[str, str]], List[str]]:
    """Build participant_pii_map, movement_taxonomy, alias_lookup rows, and raw surfaces."""
    occurrences, intent_occurrences = extract_surface_occurrences_from_chat(
        chat_path, PARTICIPANT_PII_MAP
    )

    # Track evidence_lines per canonical movement and per alias row
    movement_evidence: Dict[str, set] = {cid: set() for cid in CANONICAL_MOVEMENTS_SPEC}
    alias_records: Dict[Tuple[str, str], Dict[str, object]] = {}
    extracted_raw_surfaces: List[str] = []

    for intent in intent_occurrences:
        movement_evidence[intent["canonical_movement_id"]].add(intent["line_no"])

    for occ in occurrences:
        raw_surface = str(occ["raw_surface"])
        line_no = int(occ["line_no"])
        if not occ.get("citation_only"):
            extracted_raw_surfaces.append(raw_surface)

        if raw_surface == "[headless]":
            norm_surfaces = ["[headless]", "__headless_w3_d1__"]
            eq_mod = ""
        else:
            prep = preprocess_surface(raw_surface)
            norm_surfaces = [str(prep["normalized_surface"])]
            eq_mod = str(prep["equipment_modifier"] or "")

        for norm in norm_surfaces:
            if norm not in NORMALIZED_SURFACE_MAP:
                raise ValueError(
                    f"Unmapped normalized surface '{norm}' from raw '{raw_surface}' (L{line_no})"
                )
            cid, map_mod, rule = NORMALIZED_SURFACE_MAP[norm]
            effective_mod = map_mod or eq_mod
            movement_evidence[cid].add(line_no)

            key = (cid, norm)
            if key not in alias_records:
                alias_records[key] = {
                    "normalized_surface": norm,
                    "raw_examples": [],
                    "canonical_movement_id": cid,
                    "equipment_modifier": effective_mod,
                    "resolution_rule": rule,
                    "evidence_lines": set(),
                }
            rec = alias_records[key]
            # Strip trailing ':' only? No, keep verbatim raw surface example (e.g. "Squat:")
            ex_label = raw_surface if norm != "__headless_w3_d1__" else "__headless_w3_d1__"
            if ex_label not in rec["raw_examples"]:
                rec["raw_examples"].append(ex_label)
            rec["evidence_lines"].add(line_no)

    # Also register `sq` synonym from L330 readiness context ("comodo en SQ")
    chat_lines = chat_path.read_text(encoding="utf-8").splitlines()
    if "SQ" in chat_lines[329]:
        alias_records[("competition_squat", "sq")] = {
            "normalized_surface": "sq",
            "raw_examples": ["SQ"],
            "canonical_movement_id": "competition_squat",
            "equipment_modifier": "",
            "resolution_rule": "synonym_cluster",
            "evidence_lines": {330},
        }

    # Construct movement_taxonomy.json
    movements_out: Dict[str, Dict[str, object]] = {}
    for cid in sorted(CANONICAL_MOVEMENTS_SPEC.keys()):
        spec = dict(CANONICAL_MOVEMENTS_SPEC[cid])
        spec["evidence_lines"] = sorted(movement_evidence[cid])
        if not spec["evidence_lines"]:
            raise ValueError(f"Canonical movement '{cid}' has empty evidence_lines")
        movements_out[cid] = spec

    taxonomy_obj = {
        "movements": movements_out,
        "schema_version": SCHEMA_VERSION,
        "source_chat_sha256": EXPECTED_CHAT_SHA256,
    }

    # Construct sorted alias_lookup.csv rows
    alias_rows: List[Dict[str, str]] = []
    for cid, norm in sorted(alias_records.keys(), key=lambda k: (k[0], k[1])):
        rec = alias_records[(cid, norm)]
        alias_rows.append(
            {
                "normalized_surface": str(rec["normalized_surface"]),
                "raw_surface_examples": "|".join(rec["raw_examples"]),
                "canonical_movement_id": str(rec["canonical_movement_id"]),
                "equipment_modifier": str(rec["equipment_modifier"]),
                "resolution_rule": str(rec["resolution_rule"]),
                "evidence_lines": "|".join(str(x) for x in sorted(rec["evidence_lines"])),
            }
        )

    return PARTICIPANT_PII_MAP, taxonomy_obj, alias_rows, extracted_raw_surfaces


def validate_lexicon(
    chat_path: Path,
    taxonomy_obj: Dict[str, object],
    alias_rows: List[Dict[str, str]],
    extracted_raw_surfaces: Sequence[str],
) -> None:
    """Enforce docs/movement_taxonomy_agent.md §7 validation gate assertions."""
    movements = taxonomy_obj["movements"]
    if len(movements) != 30:
        raise ValueError(f"Expected 30 canonical movements, found {len(movements)}")

    chat_lines = chat_path.read_text(encoding="utf-8").splitlines()
    for cid, meta in movements.items():
        if meta["movement_type"] not in VALID_MOVEMENT_TYPES:
            raise ValueError(f"{cid}: invalid movement_type {meta['movement_type']}")
        if meta["movement_category"] not in VALID_MOVEMENT_CATEGORIES:
            raise ValueError(f"{cid}: invalid movement_category {meta['movement_category']}")
        if meta["primary_multiplex_layer"] not in VALID_LAYERS:
            raise ValueError(f"{cid}: invalid primary_multiplex_layer")
        sec = meta["secondary_multiplex_layer"]
        if sec is not None and sec not in VALID_LAYERS:
            raise ValueError(f"{cid}: invalid secondary_multiplex_layer {sec}")
        w = float(meta["layer_transfer_weight"])
        if not (0.0 <= w <= 1.0):
            raise ValueError(f"{cid}: invalid layer_transfer_weight {w}")
        if meta["is_unilateral"] not in {0, 1}:
            raise ValueError(f"{cid}: invalid is_unilateral")
        if meta["default_load_semantics"] not in VALID_LOAD_SEMANTICS:
            raise ValueError(f"{cid}: invalid default_load_semantics")
        eq = meta["default_equipment_modifier"]
        if eq is not None and eq not in VALID_EQUIPMENT_MODIFIERS:
            raise ValueError(f"{cid}: invalid default_equipment_modifier {eq}")
        for ln in meta["evidence_lines"]:
            if not (1 <= ln <= len(chat_lines)):
                raise ValueError(f"{cid}: out-of-range evidence line {ln}")

    alias_index = {row["normalized_surface"]: row for row in alias_rows}
    for row in alias_rows:
        cid = row["canonical_movement_id"]
        if cid not in movements:
            raise ValueError(f"Dangling alias '{row['normalized_surface']}' -> '{cid}'")
        if row["resolution_rule"] not in VALID_RESOLUTION_RULES:
            raise ValueError(f"Invalid resolution_rule: {row['resolution_rule']}")
        if row["equipment_modifier"] and row["equipment_modifier"] not in VALID_EQUIPMENT_MODIFIERS:
            raise ValueError(f"Invalid equipment_modifier: {row['equipment_modifier']}")
        for ln_str in row["evidence_lines"].split("|"):
            ln = int(ln_str)
            if not (1 <= ln <= len(chat_lines)):
                raise ValueError(f"Alias {row['normalized_surface']}: invalid line {ln}")

    # 100% coverage check on all extracted raw surfaces (plus both headless markers)
    for raw in list(extracted_raw_surfaces) + ["[headless]", "__headless_w3_d1__"]:
        if raw in {"[headless]", "__headless_w3_d1__"}:
            norm = raw
        else:
            norm = str(preprocess_surface(raw)["normalized_surface"])
        if norm not in alias_index:
            raise ValueError(f"Unmapped extracted raw surface: '{raw}' (norm='{norm}')")


def write_outputs(
    output_dir: Path,
    pii_map: Dict[str, object],
    taxonomy_obj: Dict[str, object],
    alias_rows: List[Dict[str, str]],
) -> Dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)

    pii_path = output_dir / "participant_pii_map.json"
    tax_path = output_dir / "movement_taxonomy.json"
    alias_path = output_dir / "alias_lookup.csv"

    pii_path.write_text(
        json.dumps(pii_map, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    tax_path.write_text(
        json.dumps(taxonomy_obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    fieldnames = [
        "normalized_surface",
        "raw_surface_examples",
        "canonical_movement_id",
        "equipment_modifier",
        "resolution_rule",
        "evidence_lines",
    ]
    with alias_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(alias_rows)

    return {
        "participant_pii_map.json": sha256_file(pii_path),
        "movement_taxonomy.json": sha256_file(tax_path),
        "alias_lookup.csv": sha256_file(alias_path),
    }


def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(
        description="Generate deterministic powerlifting movement lexicon artifacts."
    )
    parser.add_argument(
        "--chat-path",
        type=Path,
        default=repo_root / "data" / "chat.txt",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=repo_root / "data" / "lexicon",
    )
    args = parser.parse_args()

    chat_info = verify_chat_integrity(args.chat_path)
    pii_map, taxonomy_obj, alias_rows, extracted_raw_surfaces = build_lexicon_artifacts(
        args.chat_path
    )
    validate_lexicon(args.chat_path, taxonomy_obj, alias_rows, extracted_raw_surfaces)
    hashes = write_outputs(args.output_dir, pii_map, taxonomy_obj, alias_rows)

    summary = {
        "chat_integrity": chat_info,
        "canonical_movement_count": len(taxonomy_obj["movements"]),
        "alias_row_count": len(alias_rows),
        "extracted_raw_surface_count": len(extracted_raw_surfaces),
        "unique_extracted_raw_surfaces": sorted(set(extracted_raw_surfaces)),
        "output_sha256": hashes,
    }
    print(json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=False))


if __name__ == "__main__":
    main()
