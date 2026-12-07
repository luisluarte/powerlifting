---
name: multiplex-sufficiency-audit
description: >-
  Guides 3-layer multiplex graph projection (squat, bench, deadlift) in R and
  Python, S1-S3 sufficiency verification, and Run A versus clean-room Run B
  R1-R2 concordance checks. Use when auditing analytical readiness or
  replicability against docs/multiplex_sufficiency_and_replicability.md.
---

# Multiplex Sufficiency & Replicability Audit

Use this skill when verifying database sufficiency (`S1`–`S3`), building 3-layer multiplex graph projections in R (`DBI`/`RSQLite`, `igraph`, `tidygraph`) or Python, or running Run A vs Run B replicability gates (`R1`–`R2`).

## Prerequisites & References

- Sufficiency & replicability specification: `docs/multiplex_sufficiency_and_replicability.md`
- Database & aggregation contract: `docs/schema.md`
- MCP verification tools (`powerlifting-log-mcp`): `validate_sqlite_schema_ddl`, `audit_date_resolution`, `check_lexicon_coverage`, `verify_chat_integrity`

## Steps

1. **Check Database Integrity (`S1`)**: Confirm `data/powerlifting.sqlite` passes `PRAGMA foreign_keys = ON;`, `PRAGMA foreign_key_check;` (empty), `PRAGMA integrity_check;` (`ok`), `0` unresolved timestamps, and 100% monotonic `resolved_session_date` across all 21 `P_ATHLETE` sessions.
2. **Check Movement & Layer Coverage (`S2`)**: Confirm `0` unmapped movements via `check_lexicon_coverage` and verify 100% of `lift_entries` have `primary_multiplex_layer IN ('squat', 'bench', 'deadlift')`.
3. **Verify 3-Layer Multiplex Graph (`S3`)**:
   - Aggregate `multiplex_weekly_layers` over weeks `1..5` and layers `('squat', 'bench', 'deadlift')`, keeping `top_set_e1rm_kg` and `peak_load_kg` restricted strictly to `movement_type IN ('competition_lift', 'close_variation')`.
   - Confirm `W5_deadlift` records `layer_status = 'omitted_pain_adaptation'`, `top_set_e1rm_kg = NULL`, and `intra_post_pain_flag = 1` (distinguishing lumbar-pain adaptation from missing extraction).
   - Project intra-layer weekly transitions (`weekly_plan_progression`) and inter-layer couplings (`multiplex_cross_layer_edges`) into `igraph`/`tidygraph` objects and emit validation tables under `data/validation/` and diagnostic plots under `figures/`.
4. **Verify Idempotency & Clean-Room Concordance (`R1`–`R2`)**:
   - `R1`: Confirm repeated Run A execution produces 100% identical SHA-256 checksums across `data/processed/*.csv`.
   - `R2`: Compare Run A (`data/processed/*.csv`) against clean-room Run B (`data/replication_run_b/processed/*.csv`) and assert: 100% session count/date match, 100% `primary_multiplex_layer` match, >= 98% `canonical_movement_id` match, >= 99% numeric `sets`/`reps`/`weight_kg_equivalent` (±0.05 kg) match, and >= 95% `subjective_annotations.scope_type` match.
5. **Report Data-First**: Lead reports with raw table counts, SHA-256 checksums, and gate pass/fail tables before summary prose.
