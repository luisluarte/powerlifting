# Powerlifting WhatsApp Log Extraction & Multiplex Modeling Pipeline

This repository translates the raw 429-line Spanish WhatsApp training group export ([`data/chat.txt`](data/chat.txt), strictly read-only) into a normalized, foreign-key-enforced SQLite database (`data/powerlifting.sqlite`) and 1:1 RFC-4180 CSV exports (`data/processed/*.csv`) designed for downstream **3-layer multiplex latent-state graph modeling** across `squat`, `bench`, and `deadlift`.

The specification and orchestration architecture enforces:
- **Deterministic Relational Storage**: 9 `STRICT` SQLite tables (`PRAGMA foreign_keys = ON;`) paired 1:1 with CSV exports for direct loading in R (`DBI`/`RSQLite`, `igraph`, `tidygraph`) and Python.
- **Explicit Date-Typo & Timestamp Auditing**: Preserves both `whatsapp_timestamp_iso` and `raw_explicit_date` alongside `resolved_session_date` and `date_audit_flag`, cleanly resolving in-message date typos (`14-10` $\rightarrow$ `2026-10-21` and `04-10` $\rightarrow$ `2026-11-04`) and retrospective batch logs across all 21 athlete sessions (`S_01`–`S_21`, weeks 1–5).
- **Versioned Canonical Movement Lexicon**: 30 canonical movements with deterministic text folding, orthographic repair, and participant-specific alias disambiguation.
- **Multiplex Sufficiency & Clean-Room Replicability**: Quantitative `S1`–`S3` graph sufficiency checks (including Week 5 `omitted_pain_adaptation` on deadlift) plus `R1` idempotency and `R2` clean-room Run A vs. Run B concordance verification.

---

## Target Repository Layout

```text
powerlifting/
├── README.md                          # Repository entrypoint & documentation map
├── .agents/                           # Project-level Antigravity skills, plugin rules & MCP server
│   ├── skills.json
│   ├── plugins.json
│   ├── mcp/powerlifting_log_mcp.py    # Local read-only verification MCP server
│   ├── plugins/powerlifting-log-toolkit/
│   └── skills/                        # 4 domain-specific SKILL.md modules
├── data/
│   ├── chat.txt                       # Read-only source WhatsApp export (429 lines, 18,528 bytes)
│   ├── powerlifting.sqlite            # Run A canonical SQLite DB (generated on execution)
│   ├── lexicon/                       # Stage 1 outputs: movement_taxonomy.json, alias_lookup.csv, participant_pii_map.example.json
│   ├── processed/                     # Run A 1:1 CSV exports (9 tables)
│   ├── replication_run_b/             # Clean-room Run B outputs (powerlifting.sqlite + processed/*.csv)
│   └── validation/                    # Stage 3 sufficiency & concordance reports (incl. discrepancies.csv)
├── docs/                              # /teamwork-ready specification suite
│   ├── workflow.md
│   ├── schema.md
│   ├── extraction_rules.md
│   ├── movement_taxonomy_agent.md
│   ├── multiplex_sufficiency_and_replicability.md
│   └── graph_model.md                 # Multi-scale causal multiplex graph & do-calculus spec
├── src/                               # Rcpp/C++ quadrature, CK composition & causal rollout kernels
│   └── epistemic_causal_kernels.cpp
├── scripts/                           # Worker-owned ETL, replication, R/Rcpp causal modeling & verification scripts
├── figures/                           # Multiplex & causal recommendation diagnostic plots
└── paper/                             # LaTeX arXiv preprints: main.pdf (18p formal) & intuitive_overview.pdf (2p plain-English)
```

> **Source & Privacy Integrity**: `data/chat.txt` MUST remain byte-for-byte unmodified (SHA-256: `403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf`). Local PII lookup `data/lexicon/participant_pii_map.json` is gitignored (copy `data/lexicon/participant_pii_map.example.json` when running raw extraction on a fresh clone). Parent customizations under `../.agents/` are also strictly read-only.

---

## Documentation Map

| Document | Purpose | Primary Consumer(s) |
| :--- | :--- | :--- |
| [`docs/workflow.md`](docs/workflow.md) | Master `/teamwork` orchestration playbook: Objectives 1–4 deliverables matrix, pairwise-disjoint worker write ownership, clean-room Run B isolation rules, execution DAG, iteration protocol, and copy-pasteable worker brief templates. | `/teamwork` Coordinator & All Workers |
| [`docs/schema.md`](docs/schema.md) | Exact 9-table SQLite `STRICT` DDL (`participants`, `messages`, `sessions`, `movements_lexicon`, `lift_entries`, `lift_sets`, `subjective_annotations`, `multiplex_weekly_layers`, `multiplex_cross_layer_edges`) and 1:1 `data/processed/*.csv` export contracts. | `pipeline-extractor`, `blind-replicator`, `multiplex-verifier` |
| [`docs/extraction_rules.md`](docs/extraction_rules.md) | Deterministic parsing rules for WhatsApp envelopes, multi-line stitching, participant partitioning, same-evening fragment merging, timestamp monotonicity/typo audit, all 12 prescription forms, malformed tokens, `tonnage_kg` / `estimated_1rm_kg` formulas, and subjective attribution. | `pipeline-extractor`, `blind-replicator` |
| [`docs/movement_taxonomy_agent.md`](docs/movement_taxonomy_agent.md) | Repeatable movement-normalization subagent specification: text folding, orthographic repairs, athlete-specific contextual disambiguation, all 30 canonical movements, and `data/lexicon/` schema + validation gates. | `lexicon-normalizer` |
| [`docs/multiplex_sufficiency_and_replicability.md`](docs/multiplex_sufficiency_and_replicability.md) | Mathematical specification of the 3-layer multiplex network (`squat`, `bench`, `deadlift`), weekly node/edge aggregation, sufficiency gates (`S1`–`S3`), Run A idempotency (`R1`), and Run A vs. Run B clean-room concordance (`R2`). | `multiplex-verifier`, `pipeline-extractor` |
| [`docs/graph_model.md`](docs/graph_model.md) | Controlled multi-scale causal multiplex architecture in $\mathbb{K}(\mathsf{BorelStoch})$, 11-slice interventional foliar wiring, 5-stage Fisher-Rao & Left Kan Extension derivations, sequential $g$-computation ($do$-calculus), counterfactual policy optimization (`P0`–`P5`), receding-horizon weekly plan inference ($\psi_{ww}^{(\text{pop}\to\text{ind})}$), and scale-invariant zero-weight RPE policy extraction + disturbance-rejection bounds. | Causal Graph & General RPE Engine (`src/epistemic_causal_kernels.cpp`, `scripts/run_causal_graph_diagnostics.R`, `scripts/infer_optimal_weekly_plan.R`, `scripts/extract_general_rpe_plan.R`) |
| [`paper/main.tex`](paper/main.tex) | Complete 18-page arXiv-style LaTeX + BibTeX technical manuscript (`paper/main.pdf`) presenting all five stages of the architecture, TikZ string diagrams, empirical validation tables, mathematical proofs, and pathology audit. | `latexmk -pdf main.tex` |
| [`paper/intuitive_overview.tex`](paper/intuitive_overview.tex) | Standalone 2-page arXiv-style plain-English companion paper (`paper/intuitive_overview.pdf`) explaining all five system stages with zero equations, paired with the actionable 5-day effort (RPE) blueprint and traffic-light readiness guide. | `latexmk -pdf intuitive_overview.tex` |

---

## Project-Level `.agents/` Skills & MCP Server

Project-specific Antigravity customizations live under `.agents/` without shadowing parent skills or `epistemic-graph-mcp`:

- **Skills (`.agents/skills/`)**:
  - `whatsapp-powerlifting-etl`: Deterministic extraction of `data/chat.txt` into `data/powerlifting.sqlite` and `data/processed/*.csv`.
  - `powerlifting-movement-taxonomy`: Text normalization, spelling repair, contextual disambiguation, and `data/lexicon/*` generation.
  - `multiplex-sufficiency-audit`: 3-layer multiplex graph projection (`igraph`/`tidygraph`/Python) and `S1`–`S3` / `R1`–`R2` verification.
  - `teamwork-powerlifting-orchestration`: `/teamwork` DAG coordination, disjoint file ownership, and defect-routing iteration.
- **Plugin & Rules (`.agents/plugins/powerlifting-log-toolkit/`)**: Enforces read-only protection on `data/chat.txt` and `../.agents/`, `STRICT` SQLite typing, timestamp audit preservation, Run B clean-room isolation, and data-first reporting.
- **Local MCP Server (`powerlifting-log-mcp` at `.agents/mcp/powerlifting_log_mcp.py`)**: Exposes five read-only verification tools:
  1. `validate_sqlite_schema_ddl` — executes DDL in `sqlite3 :memory:` with `PRAGMA foreign_keys = ON;` and verifies all 9 required tables.
  2. `audit_date_resolution` — runs the monotonicity + envelope-lag plausibility algorithm on session headers.
  3. `parse_prescription_check` — parses exercise/prescription blocks across all 12 canonical forms and malformed-token rules.
  4. `check_lexicon_coverage` — validates taxonomy JSON/CSV schema and asserts 100% raw-surface coverage.
  5. `verify_chat_integrity` — checks `data/chat.txt` existence, line count (`429`), byte count (`18528`), and SHA-256 checksum.

---

## Running the Pipeline with `/teamwork` or Causal Weekly Planner

Start a `/teamwork` extraction & replication session from the repository root with:

```text
/teamwork Execute the full pipeline specified in docs/workflow.md and verify all sufficiency and replicability gates.
```

Run the two-step causal graph diagnostics and optimal weekly plan inference pipeline with:

```bash
Rscript --vanilla scripts/run_causal_graph_diagnostics.R
Rscript --vanilla scripts/plot_causal_recommendations.R
Rscript --vanilla scripts/infer_optimal_weekly_plan.R
Rscript --vanilla scripts/plot_optimal_weekly_plan.R
Rscript --vanilla scripts/extract_general_rpe_plan.R
Rscript --vanilla scripts/plot_general_rpe_plan.R
```
