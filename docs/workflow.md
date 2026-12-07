# Master `/teamwork` Orchestration Playbook (`docs/workflow.md`)

This document is the authoritative orchestration playbook for translating the raw Spanish WhatsApp group export [`data/chat.txt`](../data/chat.txt) into a relational SQLite database (`data/powerlifting.sqlite`), normalized CSV exports (`data/processed/*.csv`), and a verified 3-layer multiplex graph representation (`squat`, `bench`, `deadlift`).

---

## 1. Original Objectives & Quantitative Deliverables Matrix

All four foundational objectives from the initial project workflow are preserved and mapped below to concrete specification documents, responsible `/teamwork` worker roles, output artifacts, and quantitative pass/fail gates:

| # | Original Objective | Methodological Intent (Preserved) | Specification Doc(s) | Responsible Role(s) | Exact Output Artifacts | Quantitative Pass Criteria |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | **Translate `/data/chat.txt` into a consolidated database** | Partition messages by participant tokens (`P_ATHLETE`, `P_COACH`, `P_RESEARCHER`, `P_SYSTEM`); resolve objective timestamps (`whatsapp_timestamp_iso` vs. explicit `DD-MM` headers with date-typo audit); extract structured lift rows (`movement_type`, `movement_category`, weight, reps, sets, RPE) and bind subjective notes (`lift_specific` vs. `general_pre` / `general_post` / `general_intra_post` / `training_intent`). | [`docs/schema.md`](./schema.md), [`docs/extraction_rules.md`](./extraction_rules.md) | `pipeline-extractor` | `data/powerlifting.sqlite` (`STRICT`, `PRAGMA foreign_keys = ON;`), 9 CSVs in `data/processed/*.csv` (`participants.csv`, `messages.csv`, `sessions.csv`, `movements_lexicon.csv`, `lift_entries.csv`, `lift_sets.csv`, `subjective_annotations.csv`, `multiplex_weekly_layers.csv`, `multiplex_cross_layer_edges.csv`) | **`S1`**: 100% monotonic `resolved_session_date` across all 21 `P_ATHLETE` sessions (`S_01`–`S_21`), `0` unresolved timestamps, `0` foreign-key violations (`PRAGMA foreign_key_check` empty), `PRAGMA integrity_check` = `ok`, exact 1:1 SQLite-to-CSV parity. |
| **2** | **Check that database entries contain sufficient information** | Ensure downstream modeling can construct a 3-layer multiplex graph (`squat`, `bench`, `deadlift`) where nodes represent weekly athlete fitness/readiness states, intra-layer edges encode weekly planification transitions, and inter-layer edges capture cross-lift coupling and pain/fatigue adaptations. | [`docs/multiplex_sufficiency_and_replicability.md`](./multiplex_sufficiency_and_replicability.md), [`docs/schema.md`](./schema.md) | `multiplex-verifier` | `scripts/verify_*`, `data/validation/*`, `figures/**` | **`S1`–`S3`**: 100% of `lift_entries` assigned a valid `primary_multiplex_layer IN ('squat', 'bench', 'deadlift')`; valid 3-layer multiplex `igraph`/`tidygraph` instantiation across all 5 observed weeks ($w = 1..5$); `W5_deadlift.layer_status = 'omitted_pain_adaptation'` distinguishing Week 5 pain-adapted deadlift omission from extraction failure. |
| **3** | **Check that database entries are properly noted** | Run a repeatable movement-normalization subagent/worker to repair orthographic errors (`esquio de pie` $\rightarrow$ `isquio de pie`, `sensaxiones` $\rightarrow$ `sensaciones`), apply deterministic text folding, and learn athlete-specific lift identities (`Conve` $\rightarrow$ `competition_deadlift`, `Agarre medio` $\rightarrow$ `medium_grip_bench_press`, headless L279 $\rightarrow$ `competition_squat`). | [`docs/movement_taxonomy_agent.md`](./movement_taxonomy_agent.md) | `lexicon-normalizer` | `data/lexicon/participant_pii_map.json`, `data/lexicon/movement_taxonomy.json`, `data/lexicon/alias_lookup.csv`, `scripts/normalize_movements.*` | **`S2`**: `0` unmapped raw exercise surfaces (`unmapped_surfaces == []`); 100% coverage of all 30 `canonical_movement_id` entries; deterministic sorted JSON keys; 100% valid `primary_multiplex_layer` assignments. |
| **4** | **Generate a translation method that is replicable (we obtain similar results each time)** | Re-run extraction deterministically (Run A idempotency) and execute an isolated clean-room blind extraction (Run B) reading only `docs/*.md`, `data/lexicon/**`, and `data/chat.txt`; compare Run A vs. Run B field-by-field and refine ambiguities until thresholds pass. | [`docs/multiplex_sufficiency_and_replicability.md`](./multiplex_sufficiency_and_replicability.md), [`docs/extraction_rules.md`](./extraction_rules.md) | `pipeline-extractor`, `blind-replicator`, `multiplex-verifier` | `scripts/replicate_blind.*`, `data/replication_run_b/powerlifting.sqlite`, `data/replication_run_b/processed/*.csv`, `data/validation/discrepancies.csv` | **`R1`** (Idempotency): 100% identical SHA-256 checksums across all `data/processed/*.csv` on re-run.<br>**`R2`** (Run A vs. Run B Concordance): `100%` session count & `resolved_session_date` match; `100%` `primary_multiplex_layer` match; `>= 98%` `canonical_movement_id` match; `>= 99%` numeric `sets`, `reps`, and `weight_kg_equivalent` match ($\pm 0.05$ kg); `>= 95%` `subjective_annotations.scope_type` match. |

---

## 2. Workspace & Non-Collision Rules

Because the repository workspace may be run under `workspace: "inherit"` (without per-worker `.git` branch isolation), all workers MUST obey strict read-only boundaries, pairwise-disjoint write ownership, clean-room isolation, and data-first reporting.

### 2.1 Strictly Protected Read-Only Inputs
1. **`data/chat.txt`**:
   - Strictly read-only input. NEVER edit, re-encode, strip trailing newlines, or overwrite.
   - Expected integrity fingerprint: **429 lines**, **18,528 bytes**, SHA-256:
     `403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf`
2. **Parent `../.agents/`**:
   - Parent-level skills and `epistemic-graph-mcp` are strictly read-only. Never create, edit, or shadow parent customization identifiers.
3. **Specification Suite (`docs/*.md` and `README.md`)**:
   - Read-only reference contracts during pipeline execution runs. Workers only modify `docs/*.md` if explicitly tasked by the coordinator during a spec-refinement defect cycle.

### 2.2 Pairwise-Disjoint Worker Write-Ownership Table

All four write-ownership glob sets below are strictly pairwise disjoint so concurrent workers never collide on disk:

| Worker Role | Spec Document(s) | Read Scope | Disjoint Write Ownership Globs |
| :--- | :--- | :--- | :--- |
| **`lexicon-normalizer`** | [`docs/movement_taxonomy_agent.md`](./movement_taxonomy_agent.md) | `data/chat.txt`, `docs/*.md` | `data/lexicon/**`, `scripts/normalize_movements.*` |
| **`pipeline-extractor`** | [`docs/schema.md`](./schema.md), [`docs/extraction_rules.md`](./extraction_rules.md) | `data/chat.txt`, `data/lexicon/**`, `docs/*.md` | `scripts/extract_pipeline.*`, `data/powerlifting.sqlite`, `data/processed/**` |
| **`blind-replicator`** | `docs/*.md` ONLY (clean-room) | `data/chat.txt`, `data/lexicon/**`, `docs/*.md` (**STRICTLY FORBIDDEN**: `scripts/extract_pipeline.*`, `data/powerlifting.sqlite`, `data/processed/**`) | `scripts/replicate_blind.*`, `data/replication_run_b/**` (mirrors all 9 tables as `data/replication_run_b/powerlifting.sqlite` and `data/replication_run_b/processed/*.csv`) |
| **`multiplex-verifier`** | [`docs/multiplex_sufficiency_and_replicability.md`](./multiplex_sufficiency_and_replicability.md) | `data/chat.txt`, `data/lexicon/**`, `data/powerlifting.sqlite`, `data/processed/**`, `data/replication_run_b/**`, `docs/*.md` | `scripts/verify_*`, `data/validation/**`, `figures/**` |

### 2.3 Clean-Room Isolation Rules for `blind-replicator` (Run B)

To guarantee that Gate `R2` measures genuine specification replicability rather than code copying:
- **Allowed Reads**: `docs/schema.md`, `docs/extraction_rules.md`, `docs/movement_taxonomy_agent.md`, `docs/multiplex_sufficiency_and_replicability.md`, `docs/workflow.md`, `data/lexicon/**`, and `data/chat.txt`.
- **Forbidden Reads**: `scripts/extract_pipeline.*`, `data/powerlifting.sqlite`, `data/processed/**`, and any checkpoint logs containing Run A implementation code or serialized Run A rows.
- **Required Mirror Layout**: Run B MUST emit the exact same 9-table SQLite schema (`data/replication_run_b/powerlifting.sqlite`) and 9 RFC-4180 CSVs (`data/replication_run_b/processed/<table_name>.csv`) using `scripts/replicate_blind.*`.
- **Violation Protocol**: If `blind-replicator` accidentally reads any Run A artifact, it MUST halt immediately, report `[blocked]` to the coordinator, and discard its Run B outputs so a fresh clean-room worker can be spawned.

### 2.4 Data-First Reporting Rule (`[checkpoint]` and `[done]`)

Every `[checkpoint]` and `[done]` board message from any worker MUST lead with raw quantitative evidence before prose:
1. Input integrity check (`data/chat.txt` SHA-256 match status).
2. Exact row/file counts across all produced artifacts (and SHA-256 checksums for `data/processed/*.csv`).
3. Gate metrics (`S1`–`S3`, `R1`–`R2`, `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, lexicon coverage count).
4. Concise prose summary of anomalies, flags, or defect routing.

---

## 3. Execution DAG & Iteration Protocol

### 3.1 Execution DAG

```mermaid
flowchart TD
    Coord["/teamwork Coordinator (reads README.md + docs/workflow.md)"]
    Chat["data/chat.txt (Read-Only Input, SHA-256 Verified)"]

    subgraph Stage1["Stage 1: Lexicon & Alias Learning (Objective 3)"]
        W1["Worker: lexicon-normalizer\nSpec: docs/movement_taxonomy_agent.md\nOwns: data/lexicon/**, scripts/normalize_movements.*"]
    end

    subgraph Stage2["Stage 2: Dual Extraction (Objectives 1 & 4)"]
        W2["Worker: pipeline-extractor (Run A)\nSpec: docs/schema.md + docs/extraction_rules.md\nOwns: scripts/extract_pipeline.*, data/powerlifting.sqlite, data/processed/**"]
        W3["Worker: blind-replicator (Run B Clean-Room)\nSpec: docs/*.md ONLY (cannot read Run A code/outputs)\nOwns: scripts/replicate_blind.*, data/replication_run_b/**"]
    end

    subgraph Stage3["Stage 3: Sufficiency & Replicability Gate (Objectives 2 & 4)"]
        W4["Verifier: multiplex-verifier\nSpec: docs/multiplex_sufficiency_and_replicability.md\nOwns: scripts/verify_*, data/validation/**, figures/**"]
    end

    Coord --> W1
    Chat --> W1
    Chat --> W2
    Chat --> W3
    W1 -->|"data/lexicon/movement_taxonomy.json\ndata/lexicon/alias_lookup.csv\ndata/lexicon/participant_pii_map.json"| W2
    W1 -->|"data/lexicon/movement_taxonomy.json\ndata/lexicon/alias_lookup.csv\ndata/lexicon/participant_pii_map.json"| W3
    W2 -->|"Run A: data/powerlifting.sqlite + data/processed/*.csv"| W4
    W3 -->|"Run B: data/replication_run_b/powerlifting.sqlite + processed/*.csv"| W4
    W4 -->|"Defect Report (S2 fail: unmapped/misclassified surface)"| W1
    W4 -->|"Defect Report (S1/S3/R1/R2 fail: parser/schema/metric defect)"| W2
    W4 -->|"Defect Report (R2 fail: Run B spec divergence)"| W3
    W4 -->|"[done] Quantitative Audit Tables"| Coord
```

### 3.2 Stage-by-Stage Execution & Iteration Protocol

1. **Pre-Flight Check (Coordinator)**:
   - Run `verify_chat_integrity` via `powerlifting-log-mcp` (or `sha256sum data/chat.txt`) to confirm `403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf` (`429` lines, `18528` bytes).
   - Activate project skills in `.agents/skills/` and verify `powerlifting-log-mcp` availability.
2. **Stage 1 — Lexicon & Alias Learning (`lexicon-normalizer`)**:
   - Spawn `lexicon-normalizer` alone first (Stage 2 depends on `data/lexicon/**`).
   - Worker generates `data/lexicon/participant_pii_map.json`, `data/lexicon/movement_taxonomy.json`, and `data/lexicon/alias_lookup.csv` via `scripts/normalize_movements.*`, and runs `check_lexicon_coverage` via `powerlifting-log-mcp` asserting `unmapped_surfaces == []` across all extracted raw movement surfaces.
   - Stage 1 passes only when all 30 canonical movements and all raw surfaces in `data/chat.txt` resolve cleanly with zero unmapped tokens.
3. **Stage 2 — Concurrent Dual Extraction (`pipeline-extractor` + `blind-replicator`)**:
   - Once Stage 1 posts `[done]`, launch `pipeline-extractor` (Run A) and `blind-replicator` (Run B) **in parallel** under `workspace: "inherit"`.
   - Because `pipeline-extractor` writes ONLY `scripts/extract_pipeline.*`, `data/powerlifting.sqlite`, `data/processed/**` and `blind-replicator` writes ONLY `scripts/replicate_blind.*`, `data/replication_run_b/**`, there are zero write collisions.
   - `pipeline-extractor` MUST run its extraction pipeline **twice consecutively** and compare SHA-256 checksums of all 9 `data/processed/*.csv` files to self-verify Gate `R1` before posting `[done]`.
   - `blind-replicator` MUST NOT inspect Run A scripts or outputs; it implements its parser independently from `docs/*.md` and writes the mirrored SQLite + CSV outputs under `data/replication_run_b/`.
4. **Stage 3 — Sufficiency & Replicability Verification (`multiplex-verifier`)**:
   - Once both Stage 2 workers post `[done]`, launch `multiplex-verifier`.
   - `multiplex-verifier` executes `scripts/verify_*` (R with `DBI`/`RSQLite`, `igraph`, `tidygraph` and Python cross-checks) to evaluate:
     - Schema & FK integrity (`PRAGMA integrity_check`, `PRAGMA foreign_key_check`, SQLite-to-CSV 1:1 diff).
     - Sufficiency gates `S1`, `S2`, `S3` (21 sessions, 5 weeks, 3-layer multiplex graph object construction, `W5_deadlift.layer_status = 'omitted_pain_adaptation'`).
     - Replicability gates `R1` (idempotency checksums) and `R2` (Run A vs. Run B concordance across all 9 tables, emitting `data/validation/discrepancies.csv`).
5. **Defect-Routing & Refinement Loop**:
   - If any gate (`S1`–`S3`, `R1`–`R2`) fails, `multiplex-verifier` writes `data/validation/discrepancies.csv` and routes targeted defect reports by `@role`:
     - Unmapped exercise strings, taxonomy errors, or alias ambiguity $\rightarrow$ route to `@lexicon-normalizer`, then re-run Stage 2 + Stage 3.
     - SQLite schema violations, timestamp-audit errors, grammar/tonnage/e1RM bugs, or `R1` non-determinism $\rightarrow$ route to `@pipeline-extractor`, then re-run Stage 3.
     - Run B clean-room parsing divergence where `docs/*.md` was followed inconsistently $\rightarrow$ route to `@blind-replicator` (or escalate spec ambiguity to Coordinator if Run A and Run B both expose an under-specified edge case in `docs/extraction_rules.md`), then re-run Stage 3.
   - Repeat until `S1`, `S2`, `S3`, `R1`, and `R2` all report `PASS` simultaneously.

---

## 4. `/teamwork` Worker Brief Templates (Copy-Pasteable)

Use the templates below verbatim when dispatching workers in `/teamwork`. Each brief references exact project skills and `powerlifting-log-mcp` tools in `.agents/`.

### 4.1 Role 1: `lexicon-normalizer` (Stage 1 — Objective 3)

```text
Role: lexicon-normalizer
Skill: .agents/skills/powerlifting-movement-taxonomy/SKILL.md
MCP Tools: powerlifting-log-mcp (verify_chat_integrity, check_lexicon_coverage)

Read Scope:
- data/chat.txt (READ-ONLY; verify SHA-256 = 403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf)
- docs/movement_taxonomy_agent.md
- docs/schema.md
- docs/extraction_rules.md
- docs/workflow.md

Strict Write Ownership (ONLY these paths):
- data/lexicon/participant_pii_map.json
- data/lexicon/movement_taxonomy.json
- data/lexicon/alias_lookup.csv
- scripts/normalize_movements.*

Task:
1. Verify data/chat.txt integrity using verify_chat_integrity.
2. Implement scripts/normalize_movements.* following docs/movement_taxonomy_agent.md:
   - Deterministic text preprocessing (lowercase, Unicode NFD accent folding, smart-apostrophe normalization, trailing-colon stripping, boundary splitting such as ext3x@10, and per-entry modifier extraction for beltless, 2ct, feet up, larsen, unilateral, cada pata, bw).
   - Orthographic repairs (esquio de pie -> isquio de pie -> standing_leg_curl; sensaxiones -> sensaciones; bicep/biceps vs bicep polea).
   - Participant-specific disambiguation (Conve -> competition_deadlift via L366 intent; Agarre medio -> medium_grip_bench_press; headless L279-280 -> competition_squat).
3. Generate:
   - data/lexicon/participant_pii_map.json (mapping raw WhatsApp senders to P_ATHLETE, P_COACH, P_RESEARCHER).
   - data/lexicon/movement_taxonomy.json (all 30 canonical_movement_id entries with sorted keys, movement_type, movement_category, primary_multiplex_layer, secondary_multiplex_layer, layer_transfer_weight, is_unilateral, default_load_semantics, evidence_lines).
   - data/lexicon/alias_lookup.csv (columns: normalized_surface,raw_surface_examples,canonical_movement_id,equipment_modifier,resolution_rule,evidence_lines).
4. Validate 100% coverage (unmapped_surfaces == []) via check_lexicon_coverage in powerlifting-log-mcp.

Reporting Rule:
Lead your [done] message with raw counts (chat SHA-256, canonical movement count, alias row count, unmapped surface count = 0) before prose.
```

### 4.2 Role 2: `pipeline-extractor` (Stage 2, Run A — Objectives 1 & 4)

```text
Role: pipeline-extractor
Skill: .agents/skills/whatsapp-powerlifting-etl/SKILL.md
MCP Tools: powerlifting-log-mcp (verify_chat_integrity, validate_sqlite_schema_ddl, audit_date_resolution, parse_prescription_check)

Read Scope:
- data/chat.txt (READ-ONLY; verify SHA-256 = 403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf)
- data/lexicon/**
- docs/schema.md
- docs/extraction_rules.md
- docs/movement_taxonomy_agent.md
- docs/multiplex_sufficiency_and_replicability.md
- docs/workflow.md

Strict Write Ownership (ONLY these paths):
- scripts/extract_pipeline.*
- data/powerlifting.sqlite
- data/processed/** (participants.csv, messages.csv, sessions.csv, movements_lexicon.csv, lift_entries.csv, lift_sets.csv, subjective_annotations.csv, multiplex_weekly_layers.csv, multiplex_cross_layer_edges.csv)

Task:
1. Verify data/chat.txt integrity and validate your SQLite DDL against docs/schema.md using validate_sqlite_schema_ddl (STRICT tables, PRAGMA foreign_keys = ON;).
2. Implement scripts/extract_pipeline.* following docs/extraction_rules.md and docs/schema.md:
   - Envelope parsing & multi-line stitching (224 messages total: M_0001..M_0224; L1 preamble M_0001; L2-L4 system events; L10-17 nested transcript stitched into M_0010).
   - Participant partitioning & non-log filtering (exclude P_COACH, P_RESEARCHER, P_SYSTEM, deleted, media_omitted, forwarded_external, banter; capture L61 Bw: 96.00 anthropometric anchor and L366 training_intent; merge 10/5/26 evening fragments into S_01).
   - Timestamp hierarchy & plausibility audit (resolve all 21 sessions S_01..S_21 across weeks 1..5, preserving whatsapp_timestamp_iso, raw_explicit_date, resolved_session_date, date_resolution_source, date_audit_flag; correct L302 14-10 -> 2026-10-21 typo_day_corrected and L392 04-10 -> 2026-11-04 typo_month_corrected; flag S_14..S_17 retrospective_batch).
   - All 12 prescription forms, malformed tokens (40x truncated_reps, e sets char_typo_inferred_sets, Lu raises unloaded_no_prescription, headless L279-280 headless_movement_inferred, unspecified_load, rpe_per_set_mean, rpe_range_midpoint), effective_load_kg, tonnage_kg, and estimated_1rm_kg / e1rm_method decision tree.
   - Subjective attribution matrix (general_pre, general_post, general_intra_post, lift_specific, training_intent) and Air sq readiness notes.
   - Deterministic weekly multiplex aggregation (multiplex_weekly_layers and multiplex_cross_layer_edges, including W5_deadlift layer_status = 'omitted_pain_adaptation').
3. Populate data/powerlifting.sqlite and export 1:1 UTF-8 RFC-4180 CSVs to data/processed/*.csv (NULL -> empty string "", booleans -> 0/1).
4. Gate R1 self-check: execute scripts/extract_pipeline.* twice consecutively and verify 100% identical SHA-256 checksums across all 9 data/processed/*.csv files.

Reporting Rule:
Lead your [done] message with chat SHA-256, PRAGMA integrity_check/foreign_key_check results, row counts and SHA-256 hashes for all 9 tables/CSVs, and R1 idempotency status before prose.
```

### 4.3 Role 3: `blind-replicator` (Stage 2, Run B Clean-Room — Objective 4)

```text
Role: blind-replicator
Skill: .agents/skills/whatsapp-powerlifting-etl/SKILL.md
MCP Tools: powerlifting-log-mcp (verify_chat_integrity, validate_sqlite_schema_ddl, audit_date_resolution, parse_prescription_check)

CLEAN-ROOM ISOLATION MANDATE:
- ALLOWED Reads: data/chat.txt (READ-ONLY), data/lexicon/**, docs/*.md ONLY.
- STRICTLY FORBIDDEN Reads: scripts/extract_pipeline.*, data/powerlifting.sqlite, data/processed/**, or any Run A outputs/checkpoints.
- If you observe or read any forbidden Run A artifact, STOP immediately and report [blocked].

Strict Write Ownership (ONLY these paths):
- scripts/replicate_blind.*
- data/replication_run_b/powerlifting.sqlite
- data/replication_run_b/processed/*.csv (participants.csv, messages.csv, sessions.csv, movements_lexicon.csv, lift_entries.csv, lift_sets.csv, subjective_annotations.csv, multiplex_weekly_layers.csv, multiplex_cross_layer_edges.csv)

Task:
1. Verify data/chat.txt integrity using verify_chat_integrity.
2. Independently implement scripts/replicate_blind.* solely from docs/schema.md, docs/extraction_rules.md, docs/movement_taxonomy_agent.md, docs/multiplex_sufficiency_and_replicability.md, and data/lexicon/**.
3. Build data/replication_run_b/powerlifting.sqlite (STRICT tables, PRAGMA foreign_keys = ON;) and export all 9 mirrored CSVs to data/replication_run_b/processed/*.csv.
4. Run PRAGMA integrity_check and PRAGMA foreign_key_check on data/replication_run_b/powerlifting.sqlite.

Reporting Rule:
Lead your [done] message with clean-room compliance attestation, chat SHA-256, PRAGMA integrity_check/foreign_key_check results, and row counts + SHA-256 hashes for all 9 mirrored CSVs before prose.
```

### 4.4 Role 4: `multiplex-verifier` (Stage 3 — Objectives 2 & 4)

```text
Role: multiplex-verifier
Skill: .agents/skills/multiplex-sufficiency-audit/SKILL.md
MCP Tools: powerlifting-log-mcp (verify_chat_integrity, validate_sqlite_schema_ddl, check_lexicon_coverage)

Read Scope:
- data/chat.txt (READ-ONLY)
- data/lexicon/**
- data/powerlifting.sqlite
- data/processed/**
- data/replication_run_b/**
- docs/*.md

Strict Write Ownership (ONLY these paths):
- scripts/verify_*
- data/validation/** (including data/validation/discrepancies.csv)
- figures/**

Task:
1. Verify data/chat.txt remains unmodified (SHA-256 = 403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf) and validate Run A + Run B SQLite integrity (PRAGMA integrity_check, PRAGMA foreign_key_check, 1:1 SQLite-vs-CSV parity).
2. Execute Objective 2 Sufficiency Audit (docs/multiplex_sufficiency_and_replicability.md) in R (DBI/RSQLite, igraph, tidygraph) and Python:
   - Gate S1: 100% monotonic resolved_session_date across all 21 P_ATHLETE sessions (S_01..S_21), 0 unresolved timestamps, 0 FK violations.
   - Gate S2: 0 unmapped movements and 100% of lift_entries assigned primary_multiplex_layer IN ('squat', 'bench', 'deadlift').
   - Gate S3: Valid 3-layer multiplex graph object across weeks 1..5 with W5_deadlift.layer_status = 'omitted_pain_adaptation'.
3. Execute Objective 4 Replicability Audit:
   - Gate R1: Confirm deterministic Run A CSV SHA-256 reproducibility.
   - Gate R2: Field-by-field concordance between data/processed/*.csv (Run A) and data/replication_run_b/processed/*.csv (Run B):
     * Session count & resolved_session_date match: 100%
     * primary_multiplex_layer match: 100%
     * canonical_movement_id match: >= 98%
     * Numeric sets, reps, weight_kg_equivalent match (+/- 0.05 kg): >= 99%
     * subjective_annotations.scope_type match: >= 95%
4. Emit structured audit artifacts in data/validation/ (including data/validation/discrepancies.csv) and optional multiplex diagnostic plots in figures/.
5. If any gate fails, route defects explicitly to @lexicon-normalizer, @pipeline-extractor, or @blind-replicator; otherwise post [done].

Reporting Rule:
Lead your [done] or defect message with raw S1-S3 and R1-R2 metric tables, discrepancy counts, and SHA-256 verification status before prose.
```
