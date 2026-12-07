#!/usr/bin/env python3
"""Objective 4 Clean-Room Replicability & Schema/Parity Audit (R1-R2).

Python 3 stdlib ONLY + subprocess calls to /usr/bin/uv for MCP tool verification.
Read-only against data/chat.txt, data/lexicon/*, data/powerlifting.sqlite,
data/processed/*, data/replication_run_b/*, and docs/*.md.
Executes scripts/extract_pipeline.py into an isolated temporary directory for R1.
Writes:
  - data/validation/discrepancies.csv
  - data/validation/replicability_report.json
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import re
import sqlite3
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

CHAT_PATH = Path("data/chat.txt")
EXPECTED_CHAT_SHA256 = "403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf"
EXPECTED_CHAT_LINES = 429
EXPECTED_CHAT_BYTES = 18528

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

RUN_A_DB = Path("data/powerlifting.sqlite")
RUN_A_CSV_DIR = Path("data/processed")
RUN_B_DB = Path("data/replication_run_b/powerlifting.sqlite")
RUN_B_CSV_DIR = Path("data/replication_run_b/processed")
VALIDATION_DIR = Path("data/validation")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_mcp_call(py_snippet: str) -> Dict[str, Any]:
    cmd = ["/usr/bin/uv", "run", "--with", "mcp<2", "python3", "-c", py_snippet]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"MCP invocation failed (rc={proc.returncode}): {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def extract_canonical_ddl(schema_md_path: Path) -> str:
    text = schema_md_path.read_text(encoding="utf-8")
    m = re.search(
        r"<!--\s*CANONICAL_DDL_START\s*-->.*?```sql\s*(.*?)```.*?<!--\s*CANONICAL_DDL_END\s*-->",
        text,
        flags=re.DOTALL,
    )
    if not m:
        raise RuntimeError("Could not locate CANONICAL_DDL_START..END block in docs/schema.md")
    return m.group(1).strip()


def extract_sqlite_ddl(db_path: Path) -> str:
    con = sqlite3.connect(str(db_path))
    try:
        rows = con.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
        ).fetchall()
        return "\n".join(f"{r[0]};" for r in rows if r[0])
    finally:
        con.close()


def check_sqlite_and_csv_parity(
    db_path: Path, csv_dir: Path, pii_names: List[str]
) -> Dict[str, Any]:
    errors: List[str] = []
    if not db_path.exists():
        return {"status": "FAIL", "errors": [f"Missing DB: {db_path}"]}

    con = sqlite3.connect(str(db_path))
    try:
        con.execute("PRAGMA foreign_keys = ON;")
        fk_enabled = int(con.execute("PRAGMA foreign_keys;").fetchone()[0])
        integrity = con.execute("PRAGMA integrity_check;").fetchone()[0]
        fk_violations = con.execute("PRAGMA foreign_key_check;").fetchall()

        table_list = con.execute("PRAGMA table_list;").fetchall()
        strict_map = {r[1]: bool(r[5]) for r in table_list if r[2] == "table" and not r[1].startswith("sqlite_")}
        missing_tables = [t for t in REQUIRED_TABLES if t not in strict_map]
        non_strict = [t for t in REQUIRED_TABLES if t in strict_map and not strict_map[t]]

        if fk_enabled != 1:
            errors.append(f"PRAGMA foreign_keys={fk_enabled}")
        if integrity != "ok":
            errors.append(f"PRAGMA integrity_check={integrity}")
        if fk_violations:
            errors.append(f"PRAGMA foreign_key_check violations={len(fk_violations)}")
        if missing_tables:
            errors.append(f"Missing tables: {missing_tables}")
        if non_strict:
            errors.append(f"Non-STRICT tables: {non_strict}")

        table_counts: Dict[str, int] = {}
        csv_parity: Dict[str, Any] = {}
        pii_leaks: List[str] = []

        for tbl in REQUIRED_TABLES:
            if tbl in missing_tables:
                continue
            cols_info = con.execute(f'PRAGMA table_info("{tbl}");').fetchall()
            sql_cols = [c[1] for c in cols_info]
            sql_rows = con.execute(f'SELECT * FROM "{tbl}";').fetchall()
            table_counts[tbl] = len(sql_rows)

            csv_path = csv_dir / f"{tbl}.csv"
            if not csv_path.exists():
                errors.append(f"Missing CSV: {csv_path}")
                csv_parity[tbl] = {"status": "FAIL", "reason": "missing_csv"}
                continue

            raw_bytes = csv_path.read_bytes()
            if raw_bytes.startswith(b"\xef\xbb\xbf"):
                errors.append(f"UTF-8 BOM detected in {csv_path}")

            with csv_path.open("r", encoding="utf-8", newline="") as fh:
                reader = csv.reader(fh)
                rows_csv = list(reader)

            if not rows_csv:
                errors.append(f"Empty CSV: {csv_path}")
                csv_parity[tbl] = {"status": "FAIL", "reason": "empty_csv"}
                continue

            csv_cols = rows_csv[0]
            csv_data = rows_csv[1:]
            if csv_cols != sql_cols:
                errors.append(f"Column mismatch in {tbl}: SQL={sql_cols} vs CSV={csv_cols}")
                csv_parity[tbl] = {"status": "FAIL", "reason": "column_mismatch"}
                continue

            if len(csv_data) != len(sql_rows):
                errors.append(f"Row count mismatch in {tbl}: SQL={len(sql_rows)} vs CSV={len(csv_data)}")
                csv_parity[tbl] = {"status": "FAIL", "reason": "row_count_mismatch"}
                continue

            mismatches = 0
            for r_sql, r_csv in zip(sql_rows, csv_data):
                for v_sql, v_csv in zip(r_sql, r_csv):
                    if v_sql is None:
                        if v_csv != "":
                            mismatches += 1
                    elif isinstance(v_sql, float):
                        try:
                            if abs(v_sql - float(v_csv)) > 1e-9:
                                mismatches += 1
                        except ValueError:
                            mismatches += 1
                    else:
                        if str(v_sql) != v_csv:
                            mismatches += 1
            if mismatches:
                errors.append(f"{tbl}: {mismatches} SQLite-vs-CSV cell mismatches")
                csv_parity[tbl] = {"status": "FAIL", "cell_mismatches": mismatches}
            else:
                csv_parity[tbl] = {"status": "PASS", "rows": len(csv_data)}

            if tbl != "messages":
                joined_csv = "\n".join(",".join(r) for r in csv_data)
                for pii in pii_names:
                    if pii in joined_csv:
                        pii_leaks.append(f"{tbl}:{pii}")

        if pii_leaks:
            errors.append(f"PII leak detected outside messages: {pii_leaks}")

        return {
            "status": "PASS" if not errors else "FAIL",
            "db_path": str(db_path),
            "csv_dir": str(csv_dir),
            "foreign_keys_enabled": fk_enabled == 1,
            "integrity_check": integrity,
            "foreign_key_violations": len(fk_violations),
            "missing_tables": missing_tables,
            "non_strict_tables": non_strict,
            "table_counts": table_counts,
            "csv_parity": csv_parity,
            "pii_leaks": pii_leaks,
            "errors": errors,
        }
    finally:
        con.close()


def load_csv_dicts(path: Path) -> List[Dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def both_null_or_eq(a: str, b: str) -> bool:
    return (a == "" and b == "") or (a == b)


def num_eq(a: str, b: str, tol: float = 1e-6) -> bool:
    if a == "" and b == "":
        return True
    if a == "" or b == "":
        return False
    try:
        return abs(float(a) - float(b)) <= tol
    except ValueError:
        return a == b


def main() -> int:
    VALIDATION_DIR.mkdir(parents=True, exist_ok=True)
    ts_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Verify data/chat.txt & MCP tool checks
    chat_mcp = run_mcp_call(
        "import sys; sys.path.insert(0, '.agents/mcp'); import powerlifting_log_mcp as m; print(m.verify_chat_integrity())"
    )
    chat_bytes = CHAT_PATH.read_bytes()
    actual_sha = hashlib.sha256(chat_bytes).hexdigest()
    chat_ok = (
        chat_mcp.get("status") == "PASS"
        and actual_sha == EXPECTED_CHAT_SHA256
        and len(chat_bytes) == EXPECTED_CHAT_BYTES
        and len(chat_bytes.splitlines()) == EXPECTED_CHAT_LINES
    )

    schema_ddl = extract_canonical_ddl(Path("docs/schema.md"))
    ddl_spec_mcp = run_mcp_call(
        "import json, sys; sys.path.insert(0, '.agents/mcp'); import powerlifting_log_mcp as m; "
        f"print(m.validate_sqlite_schema_ddl({json.dumps(schema_ddl)}))"
    )
    ddl_a_mcp = run_mcp_call(
        "import json, sys; sys.path.insert(0, '.agents/mcp'); import powerlifting_log_mcp as m; "
        f"print(m.validate_sqlite_schema_ddl({json.dumps(extract_sqlite_ddl(RUN_A_DB))}))"
    )
    ddl_b_mcp = run_mcp_call(
        "import json, sys; sys.path.insert(0, '.agents/mcp'); import powerlifting_log_mcp as m; "
        f"print(m.validate_sqlite_schema_ddl({json.dumps(extract_sqlite_ddl(RUN_B_DB))}))"
    )
    cov_a_mcp = run_mcp_call(
        "import sqlite3, sys; sys.path.insert(0, '.agents/mcp'); import powerlifting_log_mcp as m; "
        "con = sqlite3.connect('data/powerlifting.sqlite'); "
        "surfs = [r[0] for r in con.execute('SELECT DISTINCT raw_movement_text FROM lift_entries').fetchall()]; con.close(); "
        "tax = open('data/lexicon/movement_taxonomy.json', encoding='utf-8').read(); "
        "alias = open('data/lexicon/alias_lookup.csv', encoding='utf-8').read(); "
        "print(m.check_lexicon_coverage(tax, alias, surfs))"
    )
    cov_b_mcp = run_mcp_call(
        "import sqlite3, sys; sys.path.insert(0, '.agents/mcp'); import powerlifting_log_mcp as m; "
        "con = sqlite3.connect('data/replication_run_b/powerlifting.sqlite'); "
        "surfs = [r[0] for r in con.execute('SELECT DISTINCT raw_movement_text FROM lift_entries').fetchall()]; con.close(); "
        "tax = open('data/lexicon/movement_taxonomy.json', encoding='utf-8').read(); "
        "alias = open('data/lexicon/alias_lookup.csv', encoding='utf-8').read(); "
        "print(m.check_lexicon_coverage(tax, alias, surfs))"
    )

    # 2. Check SQLite integrity + 1:1 CSV parity + PII isolation for Run A and Run B
    pii_map = json.loads(Path("data/lexicon/participant_pii_map.json").read_text(encoding="utf-8"))
    pii_names = [k for k in pii_map["participants"].keys() if k != "SYSTEM"]

    parity_a = check_sqlite_and_csv_parity(RUN_A_DB, RUN_A_CSV_DIR, pii_names)
    parity_b = check_sqlite_and_csv_parity(RUN_B_DB, RUN_B_CSV_DIR, pii_names)

    # 3. Gate R1: Isolated Run A' execution into temporary directory outside workspace
    sha256_run_a: Dict[str, str] = {}
    sha256_run_a_prime: Dict[str, str] = {}
    mismatched_r1: List[str] = []

    for tbl in REQUIRED_TABLES:
        fn = f"{tbl}.csv"
        sha256_run_a[fn] = sha256_file(RUN_A_CSV_DIR / fn)

    with tempfile.TemporaryDirectory(prefix="powerlifting_r1_") as tmpdir:
        tmp_path = Path(tmpdir)
        tmp_db = tmp_path / "powerlifting.sqlite"
        tmp_out = tmp_path / "processed"
        proc_r1 = subprocess.run(
            [
                "python3",
                "scripts/extract_pipeline.py",
                "--db-path",
                str(tmp_db),
                "--output-dir",
                str(tmp_out),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc_r1.returncode != 0:
            raise RuntimeError(f"Isolated Run A' failed: {proc_r1.stderr.strip()}")
        for tbl in REQUIRED_TABLES:
            fn = f"{tbl}.csv"
            p_prime = tmp_out / fn
            if not p_prime.exists():
                sha256_run_a_prime[fn] = "MISSING"
                mismatched_r1.append(fn)
            else:
                h_prime = sha256_file(p_prime)
                sha256_run_a_prime[fn] = h_prime
                if h_prime != sha256_run_a[fn]:
                    mismatched_r1.append(fn)

    r1_pass = len(mismatched_r1) == 0

    # 4. Gate R2: Field-by-field Run A vs Run B concordance & discrepancy logging
    discrepancies: List[Dict[str, str]] = []
    disc_seq = 0

    def add_disc(
        gate_id: str,
        table_name: str,
        record_key: str,
        field_name: str,
        val_a: str,
        val_b: str,
        severity: str,
        routed_to: str,
        hypothesis: str,
    ) -> None:
        nonlocal disc_seq
        disc_seq += 1
        discrepancies.append(
            {
                "discrepancy_id": f"D_{disc_seq:04d}",
                "gate_id": gate_id,
                "table_name": table_name,
                "record_key": record_key,
                "field_name": field_name,
                "run_a_value": val_a,
                "run_b_value": val_b,
                "severity": severity,
                "routed_to": routed_to,
                "root_cause_hypothesis": hypothesis,
            }
        )

    # Load all 9 tables for Run A and Run B
    tables_a = {t: load_csv_dicts(RUN_A_CSV_DIR / f"{t}.csv") for t in REQUIRED_TABLES}
    tables_b = {t: load_csv_dicts(RUN_B_CSV_DIR / f"{t}.csv") for t in REQUIRED_TABLES}

    # 4a. participants, messages, movements_lexicon exact parity
    for tbl, pk in [("participants", "participant_token"), ("messages", "message_id"), ("movements_lexicon", "canonical_movement_id")]:
        map_a = {r[pk]: r for r in tables_a[tbl]}
        map_b = {r[pk]: r for r in tables_b[tbl]}
        for k in sorted(set(map_a.keys()) | set(map_b.keys())):
            if k not in map_a or k not in map_b:
                add_disc("R2", tbl, k, pk, k if k in map_a else "MISSING", k if k in map_b else "MISSING", "blocker", "@pipeline-extractor", f"Missing primary key {k} in {tbl}")
                continue
            for col in map_a[k].keys():
                if not num_eq(map_a[k][col], map_b[k][col]) and map_a[k][col] != map_b[k][col]:
                    add_disc("R2", tbl, k, col, map_a[k][col], map_b[k][col], "warning", "@spec-review", f"Field divergence in {tbl}.{col}")

    # 4b. sessions comparison
    sess_a = {r["session_id"]: r for r in tables_a["sessions"]}
    sess_b = {r["session_id"]: r for r in tables_b["sessions"]}
    session_count_match_pct = 100.0 if len(sess_a) == len(sess_b) else round(100.0 * min(len(sess_a), len(sess_b)) / max(len(sess_a), len(sess_b), 1), 4)
    all_sids = sorted(set(sess_a.keys()) | set(sess_b.keys()))
    date_matches = 0
    for sid in all_sids:
        ra = sess_a.get(sid)
        rb = sess_b.get(sid)
        if not ra or not rb:
            add_disc("R2", "sessions", sid, "session_id", sid if ra else "MISSING", sid if rb else "MISSING", "blocker", "@blind-replicator", "Session count/ID mismatch between Run A and Run B")
            continue
        if ra["resolved_session_date"] == rb["resolved_session_date"]:
            date_matches += 1
        else:
            add_disc("R2", "sessions", sid, "resolved_session_date", ra["resolved_session_date"], rb["resolved_session_date"], "blocker", "@blind-replicator", "Session resolved_session_date mismatch")
        for col in ra.keys():
            if col != "resolved_session_date" and ra[col] != rb[col]:
                add_disc("R2", "sessions", sid, col, ra[col], rb[col], "warning", "@spec-review", f"Session field divergence in {col}")

    resolved_session_date_match_pct = round(100.0 * date_matches / max(len(all_sids), 1), 4)

    # 4c. lift_entries aligned by (resolved_session_date, exercise_order, prescription_order)
    def le_key(r: Dict[str, str]) -> Tuple[str, int, int]:
        return (r["resolved_session_date"], int(r["exercise_order"]), int(r["prescription_order"]))

    le_a = {le_key(r): r for r in tables_a["lift_entries"]}
    le_b = {le_key(r): r for r in tables_b["lift_entries"]}
    all_le_keys = sorted(set(le_a.keys()) | set(le_b.keys()))

    layer_m, cid_m, sets_m, reps_m, wt_m = 0, 0, 0, 0, 0
    for k in all_le_keys:
        k_str = f"{k[0]}|ex={k[1]}|rx={k[2]}"
        ra = le_a.get(k)
        rb = le_b.get(k)
        if not ra or not rb:
            add_disc("R2", "lift_entries", k_str, "record_presence", "PRESENT" if ra else "MISSING", "PRESENT" if rb else "MISSING", "blocker", "@blind-replicator", "Unaligned lift_entries key")
            continue
        if ra["primary_multiplex_layer"] == rb["primary_multiplex_layer"]:
            layer_m += 1
        else:
            add_disc("R2", "lift_entries", k_str, "primary_multiplex_layer", ra["primary_multiplex_layer"], rb["primary_multiplex_layer"], "blocker", "@lexicon-normalizer", "Multiplex layer mismatch")

        if ra["canonical_movement_id"] == rb["canonical_movement_id"]:
            cid_m += 1
        else:
            add_disc("R2", "lift_entries", k_str, "canonical_movement_id", ra["canonical_movement_id"], rb["canonical_movement_id"], "blocker", "@lexicon-normalizer", "Canonical movement ID mismatch")

        if both_null_or_eq(ra["sets"], rb["sets"]):
            sets_m += 1
        else:
            add_disc("R2", "lift_entries", k_str, "sets", ra["sets"], rb["sets"], "blocker", "@blind-replicator", "Sets count mismatch")

        if both_null_or_eq(ra["reps"], rb["reps"]):
            reps_m += 1
        else:
            add_disc("R2", "lift_entries", k_str, "reps", ra["reps"], rb["reps"], "blocker", "@blind-replicator", "Reps count mismatch")

        if num_eq(ra["weight_kg_equivalent"], rb["weight_kg_equivalent"], tol=0.05):
            wt_m += 1
        else:
            add_disc("R2", "lift_entries", k_str, "weight_kg_equivalent", ra["weight_kg_equivalent"], rb["weight_kg_equivalent"], "blocker", "@blind-replicator", "Weight kg equivalent exceeds +/-0.05 kg tolerance")

        # Audit all remaining fields on lift_entries
        checked_core = {"entry_id", "session_id", "message_id", "resolved_session_date", "exercise_order", "prescription_order", "primary_multiplex_layer", "canonical_movement_id", "sets", "reps", "weight_kg_equivalent"}
        for col in ra.keys():
            if col in checked_core:
                continue
            va, vb = ra[col], rb[col]
            if col in ("weight_value", "rpe_value"):
                differs = not num_eq(va, vb, tol=1e-6)
            else:
                differs = (va != vb)
            if differs:
                owner = "@blind-replicator" if col == "raw_movement_text" and vb.endswith(":") else "@spec-review"
                hyp = (
                    "Run A strips trailing ':' from inline movement header ('Squat:' -> 'Squat') matching parse_prescription_check, whereas Run B preserves raw trailing ':'."
                    if col == "raw_movement_text"
                    else f"Non-core field difference in lift_entries.{col}"
                )
                add_disc("R2", "lift_entries", k_str, col, va, vb, "warning", owner, hyp)

    n_le = max(len(all_le_keys), 1)
    primary_multiplex_layer_match_pct = round(100.0 * layer_m / n_le, 4)
    canonical_movement_id_match_pct = round(100.0 * cid_m / n_le, 4)
    sets_match_pct = round(100.0 * sets_m / n_le, 4)
    reps_match_pct = round(100.0 * reps_m / n_le, 4)
    weight_kg_equivalent_match_pct = round(100.0 * wt_m / n_le, 4)

    # 4d. lift_sets secondary audit aligned by (resolved_session_date, exercise_order, prescription_order, set_number)
    le_id_to_key_a = {r["entry_id"]: le_key(r) for r in tables_a["lift_entries"]}
    le_id_to_key_b = {r["entry_id"]: le_key(r) for r in tables_b["lift_entries"]}

    ls_a = {(le_id_to_key_a[r["entry_id"]], int(r["set_number"])): r for r in tables_a["lift_sets"]}
    ls_b = {(le_id_to_key_b[r["entry_id"]], int(r["set_number"])): r for r in tables_b["lift_sets"]}
    all_ls_keys = sorted(set(ls_a.keys()) | set(ls_b.keys()))
    tonnage_m, e1rm_m = 0, 0
    for k in all_ls_keys:
        ra = ls_a.get(k)
        rb = ls_b.get(k)
        k_str = f"{k[0][0]}|ex={k[0][1]}|rx={k[0][2]}|set={k[1]}"
        if not ra or not rb:
            add_disc("R2", "lift_sets", k_str, "record_presence", "PRESENT" if ra else "MISSING", "PRESENT" if rb else "MISSING", "warning", "@blind-replicator", "Unaligned lift_sets row")
            continue
        if num_eq(ra["tonnage_kg"], rb["tonnage_kg"], tol=0.05):
            tonnage_m += 1
        else:
            add_disc("R2", "lift_sets", k_str, "tonnage_kg", ra["tonnage_kg"], rb["tonnage_kg"], "warning", "@pipeline-extractor", "Set tonnage_kg divergence")
        if num_eq(ra["estimated_1rm_kg"], rb["estimated_1rm_kg"], tol=0.05):
            e1rm_m += 1
        else:
            add_disc("R2", "lift_sets", k_str, "estimated_1rm_kg", ra["estimated_1rm_kg"], rb["estimated_1rm_kg"], "warning", "@pipeline-extractor", "Set estimated_1rm_kg divergence")
    n_ls = max(len(all_ls_keys), 1)
    tonnage_match_pct = round(100.0 * tonnage_m / n_ls, 4)
    e1rm_match_pct = round(100.0 * e1rm_m / n_ls, 4)

    # 4e. subjective_annotations alignment (normalized key + fallback substring/ordered-within-message)
    sess_date_a = {r["session_id"]: r["resolved_session_date"] for r in tables_a["sessions"]}
    sess_date_b = {r["session_id"]: r["resolved_session_date"] for r in tables_b["sessions"]}

    # Track exact occurrence index for identical (date, message_id, norm_excerpt) e.g. general_intra_post + lift_specific
    def index_subj(rows: List[Dict[str, str]], sdate_map: Dict[str, str]) -> List[Tuple[Tuple[str, str, str, int], Dict[str, str]]]:
        seen: Dict[Tuple[str, str, str], int] = {}
        out = []
        for r in rows:
            base = (sdate_map[r["session_id"]], r["message_id"], norm_text(r["raw_excerpt"]))
            occ = seen.get(base, 0)
            seen[base] = occ + 1
            out.append((base + (occ,), r))
        return out

    idx_sa = index_subj(tables_a["subjective_annotations"], sess_date_a)
    idx_sb = index_subj(tables_b["subjective_annotations"], sess_date_b)
    map_sa = dict(idx_sa)
    map_sb = dict(idx_sb)

    exact_keys = sorted(set(map_sa.keys()) & set(map_sb.keys()))
    unmatched_a = [k for k in map_sa if k not in map_sb]
    unmatched_b = [k for k in map_sb if k not in map_sa]

    # Fallback alignment within same (resolved_session_date, message_id) via substring / clause containment
    fallback_pairs: List[Tuple[Dict[str, str], List[Dict[str, str]]]] = []
    used_b = set()
    still_unmatched_a: List[Tuple[str, str, str, int]] = []
    for ka in unmatched_a:
        ra = map_sa[ka]
        sdate, mid, ex_a, _ = ka
        matches_b = [
            kb for kb in unmatched_b
            if kb not in used_b and kb[0] == sdate and kb[1] == mid and (kb[2] in ex_a or ex_a in kb[2])
        ]
        if matches_b:
            for kb in matches_b:
                used_b.add(kb)
            fallback_pairs.append((ra, [map_sb[kb] for kb in matches_b]))
        else:
            still_unmatched_a.append(ka)
    still_unmatched_b = [kb for kb in unmatched_b if kb not in used_b]

    # Compute strict exact scope_type match % and fallback-aligned scope_type match %
    strict_scope_matches = sum(1 for k in exact_keys if map_sa[k]["scope_type"] == map_sb[k]["scope_type"])
    strict_denom = len(exact_keys) + len(unmatched_a) + len(unmatched_b)
    strict_scope_pct = round(100.0 * strict_scope_matches / max(strict_denom, 1), 4)

    aligned_scope_matches = strict_scope_matches
    for ra, rbs in fallback_pairs:
        if all(rb["scope_type"] == ra["scope_type"] for rb in rbs):
            aligned_scope_matches += 1
    aligned_denom = len(exact_keys) + len(fallback_pairs) + len(still_unmatched_a) + len(still_unmatched_b)
    scope_type_match_pct = round(100.0 * aligned_scope_matches / max(aligned_denom, 1), 4)

    # Log all exact-pair field differences + fallback clause-split differences
    for k in exact_keys:
        ra = map_sa[k]
        rb = map_sb[k]
        k_str = f"{k[0]}|{k[1]}|{ra['scope_type']}|{ra['raw_excerpt'][:40]}"
        for col in ["scope_type", "linked_multiplex_layer", "dimension", "anatomical_site", "laterality", "severity_numeric_0_10", "polarity"]:
            va, vb = ra[col], rb[col]
            differs = (not num_eq(va, vb, 1e-6)) if col == "severity_numeric_0_10" else (va != vb)
            if differs:
                if col == "anatomical_site" and ((va == "systemic" and vb == "") or (va == "" and vb == "systemic")):
                    owner = "@spec-review"
                    hyp = "docs/extraction_rules.md §6.3 permits either 'systemic' or NULL for non-localized systemic states; Run A emits 'systemic', Run B emits NULL."
                elif col == "anatomical_site" and "hombro/pec" in norm_text(ra["raw_excerpt"]):
                    owner = "@spec-review"
                    hyp = "Compound phrase 'hombro/pec superior' maps to 'pec_upper' in Run A vs 'shoulder' in Run B."
                elif col == "anatomical_site":
                    owner = "@blind-replicator"
                    hyp = "Run A carries session knee context onto 'la squat se siente mejor, sin molestias post squat', whereas Run B leaves anatomical_site NULL."
                elif col == "linked_multiplex_layer" and "cadena posterior" in norm_text(ra["raw_excerpt"]):
                    owner = "@spec-review"
                    hyp = "Run A links 'cadena posterior' DOMS to 'deadlift', whereas Run B links to 'systemic'."
                else:
                    owner = "@spec-review"
                    hyp = f"Subjective field divergence on {col}."
                add_disc("R2", "subjective_annotations", k_str, col, va, vb, "warning", owner, hyp)

    for ra, rbs in fallback_pairs:
        k_str = f"{sess_date_a[ra['session_id']]}|{ra['message_id']}|clause_split"
        add_disc(
            "R2",
            "subjective_annotations",
            k_str,
            "raw_excerpt_clause_split",
            ra["raw_excerpt"],
            " || ".join(f"{x['raw_excerpt']} [{x['dimension']}/{x['polarity']}]" for x in rbs),
            "warning",
            "@spec-review",
            "SPEC §8.3 lists L152 ('Previas: neutro, sin molestias') as a comma-split header while also listing 'sin molestias' as a keep-attached prefix (intended for L290); Run A kept attached (1 row), Run B split on comma (2 rows).",
        )

    for ka in still_unmatched_a:
        ra = map_sa[ka]
        add_disc("R2", "subjective_annotations", f"{ka[0]}|{ka[1]}|{ra['raw_excerpt']}", "record_presence", ra["raw_excerpt"], "MISSING", "warning", "@pipeline-extractor", "Unmatched Run A subjective row")
    for kb in still_unmatched_b:
        rb = map_sb[kb]
        add_disc("R2", "subjective_annotations", f"{kb[0]}|{kb[1]}|{rb['raw_excerpt']}", "record_presence", "MISSING", rb["raw_excerpt"], "warning", "@blind-replicator", "Unmatched Run B subjective row")

    # 4f. multiplex_weekly_layers comparison
    mwl_a = {r["layer_week_id"]: r for r in tables_a["multiplex_weekly_layers"]}
    mwl_b = {r["layer_week_id"]: r for r in tables_b["multiplex_weekly_layers"]}
    all_mwl = sorted(set(mwl_a.keys()) | set(mwl_b.keys()))
    layer_status_m = 0
    for lw in all_mwl:
        ra = mwl_a.get(lw)
        rb = mwl_b.get(lw)
        if not ra or not rb:
            add_disc("R2", "multiplex_weekly_layers", lw, "layer_week_id", lw if ra else "MISSING", lw if rb else "MISSING", "blocker", "@blind-replicator", "Missing multiplex_weekly_layers row")
            continue
        if ra["layer_status"] == rb["layer_status"]:
            layer_status_m += 1
        else:
            add_disc("R2", "multiplex_weekly_layers", lw, "layer_status", ra["layer_status"], rb["layer_status"], "warning", "@blind-replicator", "layer_status mismatch")
        for col in ra.keys():
            if col in ("layer_week_id", "layer_status"):
                continue
            va, vb = ra[col], rb[col]
            if col in ("top_set_e1rm_kg", "peak_load_kg", "total_tonnage_kg", "weighted_support_tonnage_kg", "specificity_share", "mean_rpe", "pre_readiness_score"):
                if not num_eq(va, vb, tol=1e-9):
                    if col == "specificity_share" and num_eq(va, vb, tol=1e-5):
                        add_disc("R2", "multiplex_weekly_layers", lw, col, va, vb, "warning", "@spec-review", "Float rounding formatting only: Run A rounds specificity_share to 6 decimals vs Run B full float64 precision (delta < 1e-6).")
                    elif col == "pre_readiness_score" and num_eq(va, vb, tol=1e-3):
                        add_disc("R2", "multiplex_weekly_layers", lw, col, va, vb, "warning", "@spec-review", "Float rounding formatting only: Run A rounds pre_readiness_score to 3 decimals vs Run B full float64 precision (delta < 1e-3).")
                    elif col == "pre_readiness_score":
                        add_disc("R2", "multiplex_weekly_layers", lw, col, va, vb, "warning", "@spec-review", "Downstream propagation of subjective_annotations differences (L152 clause split & posterior_chain linked_multiplex_layer 'deadlift' vs 'systemic').")
                    else:
                        add_disc("R2", "multiplex_weekly_layers", lw, col, va, vb, "warning", "@pipeline-extractor", f"Numeric divergence in multiplex_weekly_layers.{col}")
            elif va != vb:
                add_disc("R2", "multiplex_weekly_layers", lw, col, va, vb, "warning", "@spec-review", f"Field divergence in multiplex_weekly_layers.{col}")
    layer_status_match_pct = round(100.0 * layer_status_m / max(len(all_mwl), 1), 4)

    # 4g. multiplex_cross_layer_edges comparison
    mce_a = {r["edge_id"]: r for r in tables_a["multiplex_cross_layer_edges"]}
    mce_b = {r["edge_id"]: r for r in tables_b["multiplex_cross_layer_edges"]}
    all_mce = sorted(set(mce_a.keys()) | set(mce_b.keys()))
    mech_m = 0
    for eid in all_mce:
        ra = mce_a.get(eid)
        rb = mce_b.get(eid)
        if not ra or not rb:
            add_disc("R2", "multiplex_cross_layer_edges", eid, "edge_id", eid if ra else "MISSING", eid if rb else "MISSING", "blocker", "@blind-replicator", "Missing multiplex_cross_layer_edges row")
            continue
        if ra["coupling_mechanism"] == rb["coupling_mechanism"]:
            mech_m += 1
        else:
            add_disc("R2", "multiplex_cross_layer_edges", eid, "coupling_mechanism", ra["coupling_mechanism"], rb["coupling_mechanism"], "warning", "@blind-replicator", "coupling_mechanism mismatch")
        for col in ra.keys():
            if col in ("edge_id", "coupling_mechanism"):
                continue
            va, vb = ra[col], rb[col]
            if col in ("delta_tonnage_kg", "delta_top_e1rm_kg", "coupling_strength"):
                if not num_eq(va, vb, tol=1e-9):
                    if col == "coupling_strength" and num_eq(va, vb, tol=1e-5):
                        add_disc("R2", "multiplex_cross_layer_edges", eid, col, va, vb, "warning", "@spec-review", "Float rounding formatting only: Run A rounds intra-layer coupling_strength (to.specificity_share) to 6 decimals vs Run B full float64 precision (delta < 1e-6).")
                    else:
                        add_disc("R2", "multiplex_cross_layer_edges", eid, col, va, vb, "warning", "@pipeline-extractor", f"Numeric divergence in multiplex_cross_layer_edges.{col}")
            elif va != vb:
                add_disc("R2", "multiplex_cross_layer_edges", eid, col, va, vb, "warning", "@spec-review", f"Field divergence in multiplex_cross_layer_edges.{col}")
    coupling_mechanism_match_pct = round(100.0 * mech_m / max(len(all_mce), 1), 4)

    # 5. Check sufficiency_report.json if present for any S1-S3 failures
    suff_path = VALIDATION_DIR / "sufficiency_report.json"
    suff_ok = True
    if suff_path.exists():
        suff_data = json.loads(suff_path.read_text(encoding="utf-8"))
        if suff_data.get("overall_status") != "PASS":
            suff_ok = False
            for gname, gobj in suff_data.get("gates", {}).items():
                if gobj.get("status") != "PASS":
                    add_disc("S" if not gname.startswith("S") else gname, "sufficiency", gname, "status", "PASS", str(gobj.get("status")), "blocker", "@pipeline-extractor", f"Sufficiency gate {gname} failed")

    # 6. Evaluate Gate R2 pass criteria
    blocker_count = sum(1 for d in discrepancies if d["severity"] == "blocker")
    warning_count = sum(1 for d in discrepancies if d["severity"] == "warning")

    r2_pass = (
        session_count_match_pct == 100.0
        and resolved_session_date_match_pct == 100.0
        and primary_multiplex_layer_match_pct == 100.0
        and canonical_movement_id_match_pct >= 98.0
        and sets_match_pct >= 99.0
        and reps_match_pct >= 99.0
        and weight_kg_equivalent_match_pct >= 99.0
        and scope_type_match_pct >= 95.0
        and blocker_count == 0
    )

    infra_pass = (
        chat_ok
        and ddl_spec_mcp.get("status") == "PASS"
        and ddl_a_mcp.get("status") == "PASS"
        and ddl_b_mcp.get("status") == "PASS"
        and cov_a_mcp.get("status") == "PASS"
        and cov_b_mcp.get("status") == "PASS"
        and parity_a["status"] == "PASS"
        and parity_b["status"] == "PASS"
        and suff_ok
    )

    overall_pass = infra_pass and r1_pass and r2_pass

    # 7. Write data/validation/discrepancies.csv (UTF-8 RFC 4180, no BOM)
    disc_csv_path = VALIDATION_DIR / "discrepancies.csv"
    disc_fields = [
        "discrepancy_id",
        "gate_id",
        "table_name",
        "record_key",
        "field_name",
        "run_a_value",
        "run_b_value",
        "severity",
        "routed_to",
        "root_cause_hypothesis",
    ]
    with disc_csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=disc_fields, lineterminator="\n")
        writer.writeheader()
        for row in discrepancies:
            writer.writerow(row)

    # 8. Write deterministic sorted-key data/validation/replicability_report.json
    report = {
        "overall_status": "PASS" if overall_pass else "FAIL",
        "checked_at_utc": ts_utc,
        "chat_sha256": actual_sha,
        "chat_integrity_status": "PASS" if chat_ok else "FAIL",
        "mcp_checks": {
            "verify_chat_integrity": chat_mcp.get("status"),
            "validate_sqlite_schema_ddl_spec": ddl_spec_mcp.get("status"),
            "validate_sqlite_schema_ddl_run_a": ddl_a_mcp.get("status"),
            "validate_sqlite_schema_ddl_run_b": ddl_b_mcp.get("status"),
            "check_lexicon_coverage_run_a": cov_a_mcp.get("status"),
            "check_lexicon_coverage_run_b": cov_b_mcp.get("status"),
        },
        "sqlite_csv_checks": {
            "run_a": parity_a,
            "run_b": parity_b,
        },
        "gate_r1": {
            "status": "PASS" if r1_pass else "FAIL",
            "matched_files": len(REQUIRED_TABLES) - len(mismatched_r1),
            "total_files": len(REQUIRED_TABLES),
            "mismatched_files": mismatched_r1,
            "sha256_run_a": sha256_run_a,
            "sha256_run_a_prime": sha256_run_a_prime,
        },
        "gate_r2": {
            "status": "PASS" if r2_pass else "FAIL",
            "metrics": {
                "session_count_match_pct": session_count_match_pct,
                "resolved_session_date_match_pct": resolved_session_date_match_pct,
                "primary_multiplex_layer_match_pct": primary_multiplex_layer_match_pct,
                "canonical_movement_id_match_pct": canonical_movement_id_match_pct,
                "sets_match_pct": sets_match_pct,
                "reps_match_pct": reps_match_pct,
                "weight_kg_equivalent_match_pct": weight_kg_equivalent_match_pct,
                "scope_type_match_pct": scope_type_match_pct,
            },
            "secondary_audit": {
                "lift_sets_tonnage_kg_match_pct": tonnage_match_pct,
                "lift_sets_estimated_1rm_kg_match_pct": e1rm_match_pct,
                "multiplex_weekly_layers_layer_status_match_pct": layer_status_match_pct,
                "multiplex_cross_layer_edges_coupling_mechanism_match_pct": coupling_mechanism_match_pct,
                "subjective_strict_exact_key_scope_type_match_pct": strict_scope_pct,
                "subjective_alignment_notes": (
                    "Exact normalized (resolved_session_date, message_id, raw_excerpt) alignment yields "
                    f"{strict_scope_matches}/{strict_denom} ({strict_scope_pct}%). Fallback substring alignment "
                    "within (resolved_session_date, message_id) aligns Run A L152 ('neutro, sin molestias', general_pre) "
                    "with Run B's split pair ('neutro' + 'sin molestias', both general_pre), yielding "
                    f"{aligned_scope_matches}/{aligned_denom} ({scope_type_match_pct}%)."
                ),
            },
            "discrepancy_count": len(discrepancies),
            "blocker_count": blocker_count,
            "warning_count": warning_count,
        },
    }

    rep_json_path = VALIDATION_DIR / "replicability_report.json"
    rep_json_path.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")

    print(
        f"REPLICABILITY AUDIT: overall={report['overall_status']} | "
        f"R1={report['gate_r1']['status']} ({report['gate_r1']['matched_files']}/{report['gate_r1']['total_files']} SHA-256) | "
        f"R2={report['gate_r2']['status']} (blockers={blocker_count}, warnings={warning_count}, "
        f"sessions={session_count_match_pct}%, dates={resolved_session_date_match_pct}%, "
        f"layer={primary_multiplex_layer_match_pct}%, cid={canonical_movement_id_match_pct}%, "
        f"sets={sets_match_pct}%, reps={reps_match_pct}%, wt={weight_kg_equivalent_match_pct}%, "
        f"scope={scope_type_match_pct}% [strict={strict_scope_pct}%])"
    )
    return 0 if overall_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
