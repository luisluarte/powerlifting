# Powerlifting Log Extraction & Multiplex Rules

These invariants apply to all agents operating inside this repository.

## 1. Read-Only Source Data & Parent Customizations
- `data/chat.txt` is strictly read-only. Before and after any pipeline run, verify its integrity with `verify_chat_integrity` (`429` lines, `18528` bytes, SHA-256 `403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf`).
- `../.agents/` (parent directory `.agents/`) is strictly read-only. Never create, modify, rename, or delete files in `../.agents/`, and never shadow parent skill or MCP names (`epistemic-graph-mcp`, etc.).

## 2. SQLite `STRICT` Typing & Foreign-Key Enforcement
- All SQLite databases (`data/powerlifting.sqlite` and `data/replication_run_b/powerlifting.sqlite`) MUST use `STRICT` table definitions and enable `PRAGMA foreign_keys = ON;` on every connection.
- Validate any DDL changes in memory via `validate_sqlite_schema_ddl` in `powerlifting-log-mcp` and confirm `PRAGMA integrity_check;` returns `ok` and `PRAGMA foreign_key_check;` returns zero rows.
- Export all 9 analytical tables 1:1 to UTF-8 RFC 4180 CSVs under `data/processed/*.csv` (`NULL` as `""`, booleans as `0`/`1`). Keep PII (`data/lexicon/participant_pii_map.json`) out of SQLite and CSV exports.

## 3. Non-Destructive Timestamp & Date-Typo Audit Trail
- Every session row in `sessions` MUST preserve all five audit fields: `whatsapp_timestamp_iso`, `raw_explicit_date`, `resolved_session_date`, `date_resolution_source`, and `date_audit_flag`.
- Never silently rewrite explicit date headers (`14-10` on L302, `04-10` on L392). Run `audit_date_resolution` so stale copy-paste typos (`typo_day_corrected`), month-rollover typos (`typo_month_corrected`), retrospective batch logs (`retrospective_batch`), and same-evening fragment merges (`merged_evening_messages`) remain auditable.

## 4. Clean-Room Run B Isolation (`blind-replicator`)
- When executing Run B clean-room replication, `blind-replicator` may read ONLY `data/chat.txt`, `data/lexicon/**`, and `docs/*.md`.
- `blind-replicator` is strictly FORBIDDEN from reading Run A extraction code (`scripts/extract_pipeline.*`) or Run A outputs (`data/powerlifting.sqlite`, `data/processed/**`).
- Run B outputs MUST live exclusively under `scripts/replicate_blind.*` and `data/replication_run_b/**`.

## 5. Data-First Reporting
- Lead every `[checkpoint]` and `[done]` update with raw counts, SHA-256 checksums, SQLite/gate pass metrics, and concordance percentages before prose explanations.
- Do not extrapolate omitted weeks or missing primary lifts as zero-strength observations; distinguish `'omitted_pain_adaptation'` from `'not_scheduled'` and `'observed'`.
