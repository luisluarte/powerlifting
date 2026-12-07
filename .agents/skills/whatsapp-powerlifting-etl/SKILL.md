---
name: whatsapp-powerlifting-etl
description: >-
  Guides deterministic extraction of the WhatsApp powerlifting export in
  data/chat.txt into data/powerlifting.sqlite and data/processed/*.csv. Use when
  implementing or auditing message parsing, participant filtering, date-typo
  resolution, 12-form prescription extraction, set expansion, or SQLite/CSV
  exports against docs/schema.md and docs/extraction_rules.md.
---

# WhatsApp Powerlifting ETL

Use this skill when building or validating the deterministic extraction pipeline (`scripts/extract_pipeline.*`) or clean-room Run B replicator (`scripts/replicate_blind.*`).

## Prerequisites & References

- Schema contract: `docs/schema.md`
- Parsing, date-audit, and expansion rules: `docs/extraction_rules.md`
- Canonical lexicon inputs: `data/lexicon/movement_taxonomy.json`, `data/lexicon/alias_lookup.csv`
- MCP verification tools (`powerlifting-log-mcp`): `verify_chat_integrity`, `validate_sqlite_schema_ddl`, `audit_date_resolution`, `parse_prescription_check`

## Steps

1. **Verify Source Integrity**: Call `verify_chat_integrity` on `data/chat.txt` to confirm `429` lines, `18528` bytes, and SHA-256 `403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf` before reading.
2. **Validate Target Schema**: Pass the canonical `STRICT` DDL from `docs/schema.md` into `validate_sqlite_schema_ddl` and confirm all 9 required tables pass with `PRAGMA foreign_keys = ON;` and `PRAGMA integrity_check;`.
3. **Parse Envelopes & Partition Senders**: Stitch multi-line messages (including nested pasted transcripts at L10–L17), assign pseudonymous tokens (`P_ATHLETE`, `P_COACH`, `P_RESEARCHER`, `P_SYSTEM`) keeping PII out of analytical tables, and extract L61 (`Bw : 96.00`) as the `anthropometric` baseline anchor.
4. **Audit Session Dates**: Merge same-evening `10/5/26` fragments (`S_01`, `merged_evening_messages`) and run `audit_date_resolution` over all 21 candidate sessions so raw explicit headers (`14-10` on L302, `04-10` on L392) and resolved dates (`2026-10-21`, `2026-11-04`) preserve full audit trails.
5. **Parse Prescriptions & Expand Sets**: Apply the 12-form grammar and malformed-token rules (`40x`, `e sets`, `Lu raises`, `40lbs each arm`, `cada pata`, `bw`) via `parse_prescription_check`, expand `lift_entries` into `lift_sets` with MECE `tonnage_kg` and `estimated_1rm_kg`, and attach `subjective_annotations` and `multiplex_weekly_layers` / `multiplex_cross_layer_edges`.
6. **Export & Verify Idempotency**: Write `data/powerlifting.sqlite` (`STRICT`, `PRAGMA foreign_keys = ON;`), export all 9 tables 1:1 to `data/processed/*.csv` (UTF-8 RFC 4180, `NULL` as `""`, booleans `0`/`1`), and re-run to confirm identical CSV SHA-256 checksums.
