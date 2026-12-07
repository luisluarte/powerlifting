# Multiplex Graph Sufficiency & Clean-Room Replicability Protocol (`docs/multiplex_sufficiency_and_replicability.md`)

This document specifies **Objectives 2 and 4** of the WhatsApp powerlifting log extraction workflow:
1. Projecting the normalized SQLite/CSV database (`data/powerlifting.sqlite` and `data/processed/*.csv`) into a 3-layer multiplex fitness/fatigue network $\mathcal{G}$ loadable in R (`DBI`/`RSQLite`, `igraph`, `tidygraph`) and Python.
2. Enforcing quantitative **Sufficiency Gates (`S1`–`S3`)** proving the extracted database supports downstream weekly latent-state and cross-lift transition modeling.
3. Enforcing **Replicability Gates (`R1`–`R2`)** comparing deterministic Run A against an isolated clean-room Run B (`blind-replicator`) and routing any discrepancies back to root-cause owners.

---

## 1. Role, Scope & Disjoint Ownership

- **Verifier Role**: `multiplex-verifier`
- **Relevant Project Skill**: `.agents/skills/multiplex-sufficiency-audit/SKILL.md`
- **Read Scope**:
  - `data/chat.txt` (SHA-256 verified read-only)
  - `docs/*.md`
  - `data/lexicon/**`
  - Run A outputs: `data/powerlifting.sqlite`, `data/processed/*.csv`
  - Run B outputs: `data/replication_run_b/powerlifting.sqlite`, `data/replication_run_b/processed/*.csv`
- **Disjoint Write Ownership**:
  - `scripts/verify_*` (e.g., `scripts/verify_multiplex.R`, `scripts/verify_replicability.py`)
  - `data/validation/**` (`data/validation/discrepancies.csv`, `data/validation/sufficiency_report.json`, `data/validation/replicability_report.json`)
  - `figures/**` (optional diagnostic plots of multiplex layers)
- **Prohibited Writes**: Do NOT edit `data/chat.txt`, `data/lexicon/**`, `data/powerlifting.sqlite`, `data/processed/**`, `data/replication_run_b/**`, `docs/*.md`, `scripts/normalize_movements.*`, `scripts/extract_pipeline.*`, `scripts/replicate_blind.*`, or parent `../.agents/`.

---

## 2. Mathematical & Relational Projection into the 3-Layer Multiplex Network

### 2.1 Graph Formalism

The extracted training history across program weeks $w \in \{1, 2, 3, 4, 5\}$ (Monday–Sunday anchors starting `2026-10-05`) projects onto a 3-layer multiplex network:

$$\mathcal{G} = \left(\{V^{(\text{sq})}, V^{(\text{bp})}, V^{(\text{dl})}\},\; E_{\text{intra}},\; E_{\text{inter}}\right)$$

where:
- **Layer Set**: $\mathcal{L} = \{\text{squat}, \text{bench}, \text{deadlift}\}$.
- **Layer-Week Nodes $v_{w,\ell} \in V^{(\ell)}$**: Stored in `multiplex_weekly_layers` (`15` rows for $w \in \{1..5\}$, $\ell \in \mathcal{L}$), representing weekly fitness, readiness, pain, and workload states per lift partition.
- **Intra-Layer Directed Edges $e_{w \to w+1}^{(\ell)} \in E_{\text{intra}}$**: Stored in `multiplex_cross_layer_edges` with `edge_kind = 'intra_layer_transition'` (`12` edges across $w \in \{1..4\}$ and $\ell \in \mathcal{L}$), capturing weekly planification transitions and performance deltas.
- **Inter-Layer Coupling Edges $e_w^{(\ell \leftrightarrow \ell')} \in E_{\text{inter}}$**: Stored in `multiplex_cross_layer_edges` with `edge_kind = 'inter_layer_coupling'` (`15` edges across $w \in \{1..5\}$ and canonical unordered pairs $(\text{squat}, \text{bench})$, $(\text{squat}, \text{deadlift})$, $(\text{bench}, \text{deadlift})$), capturing anatomical pain bridges, systemic fatigue, and accessory support load transfer.

### 2.2 Deterministic Weekly Node Formulas (`multiplex_weekly_layers`)

Every node row `layer_week_id = 'W' || program_week || '_' || multiplex_layer` MUST be computed deterministically from `sessions`, `movements_lexicon`, `lift_entries`, `lift_sets`, and `subjective_annotations` (see [`docs/schema.md`](./schema.md) for exact column DDL):

1. **Calendar Boundaries**:
   - `program_week`: `CAST((julianday(resolved_session_date) - julianday('2026-10-05')) / 7 AS INTEGER) + 1`
   - `week_start_date`: `date('2026-10-05', '+' || ((program_week - 1) * 7) || ' days')` (Monday `YYYY-MM-DD`)
   - `week_end_date`: `date(week_start_date, '+6 days')` (Sunday `YYYY-MM-DD`)
2. **Session Count**:
   - `session_count`: Count of distinct `sessions.session_id` in `program_week` having $\ge 1$ `lift_entries` row where `primary_multiplex_layer = multiplex_layer`.
3. **Primary-Lift Peak Performance Metrics (Strictly Scoped)**:
   - Let $\mathcal{S}^{\text{prim}}_{w,\ell}$ be the set of `lift_sets` joined to `lift_entries` and `sessions` in `program_week = w` with `le.primary_multiplex_layer = \ell` AND `le.movement_type IN ('competition_lift', 'close_variation')`.
   - `top_set_e1rm_kg`: $\max_{s \in \mathcal{S}^{\text{prim}}_{w,\ell}} s.\text{estimated\_1rm\_kg}$ if $|\mathcal{S}^{\text{prim}}_{w,\ell}| > 0$ (and non-NULL e1RMs exist), else `NULL`.
   - `peak_load_kg`: $\max_{s \in \mathcal{S}^{\text{prim}}_{w,\ell}} s.\text{weight\_kg\_equivalent}$ if $|\mathcal{S}^{\text{prim}}_{w,\ell}| > 0$, else `NULL`.
   - *Critical Invariant*: Accessory and isolation exercises (e.g., Week 5 `unilateral_back_extension` on `2026-11-04`) MUST NOT populate `top_set_e1rm_kg` or `peak_load_kg` for `W5_deadlift`.
4. **Layer Status (`layer_status`)**:
   - `'observed'`: $|\mathcal{S}^{\text{prim}}_{w,\ell}| \ge 1$ (at least one `competition_lift` or `close_variation` set exists in `(w, \ell)`).
   - `'omitted_pain_adaptation'`: $|\mathcal{S}^{\text{prim}}_{w,\ell}| = 0$ AND at least one `subjective_annotations` row in `program_week = w` reports `dimension = 'pain_discomfort'` affecting layer $\ell$'s kinetic chain:
     - For `squat` or `deadlift`: `linked_multiplex_layer = \ell` OR `anatomical_site IN ('lumbar_back', 'posterior_chain', 'hip', 'knee', 'knee_right')`
     - For `bench`: `linked_multiplex_layer = 'bench'` OR `anatomical_site IN ('shoulder', 'pec_upper')`
     - *Concrete case (`W5_deadlift`)*: Week 5 (`2026-11-02`..`2026-11-08`) has `0` competition/close-variation deadlift sets (`S_21` logs `unilateral_back_extension` accessory sets only) AND lumbar/back `pain_discomfort` on `2026-11-02` (`S_19`, L379/L383) and `2026-11-04` (`S_21`, L393). Thus `W5_deadlift` MUST have `layer_status = 'omitted_pain_adaptation'`, `top_set_e1rm_kg = NULL`, and `peak_load_kg = NULL`.
   - `'not_scheduled'`: Otherwise.
5. **Volume, Specificity & Intensity Metrics**:
   - Let $\mathcal{S}_{w,\ell}$ be all `lift_sets` in `program_week = w` with `le.primary_multiplex_layer = \ell`.
   - `total_working_sets`: $|\mathcal{S}_{w,\ell}|$ (`COUNT(*)`).
   - `total_reps`: `COALESCE(SUM(ls.reps), 0)` over $\mathcal{S}_{w,\ell}$.
   - `total_tonnage_kg`: `ROUND(COALESCE(SUM(ls.tonnage_kg), 0.0), 2)` over $\mathcal{S}_{w,\ell}$.
   - `weighted_support_tonnage_kg`: Across ALL `lift_sets` in `program_week = w` joined to `movements_lexicon ml`:
     $$\text{ROUND}\!\left(\text{COALESCE}\!\left(\sum_{s \in \mathcal{S}_w} s.\text{tonnage\_kg} \cdot w_{\ell}(ml),\; 0.0\right),\; 2\right)$$
     where $w_{\ell}(ml) = 1.0$ if `ml.primary_multiplex_layer = \ell`, `ml.layer_transfer_weight` if `ml.secondary_multiplex_layer = \ell`, else `0.0`.
   - `specificity_share`: `COUNT(s in S_{w,l} where le.movement_type = 'competition_lift') * 1.0 / total_working_sets` if `total_working_sets > 0`, else `NULL`.
   - `mean_rpe`: `ROUND(AVG(ls.rpe_value), 3)` over non-NULL `ls.rpe_value` in $\mathcal{S}_{w,\ell}$, else `NULL`.
6. **Readiness & Pain Covariates**:
   - `pre_readiness_score`: Mean $[0, 10]$ readiness across `subjective_annotations` rows in `program_week = w` with `scope_type = 'general_pre'` and `linked_multiplex_layer IN (\ell, 'systemic')`, mapping each row to $r_i \in [0, 10]$:
     - If `dimension = 'readiness'` and `severity_numeric_0_10 IS NOT NULL`: $r_i = \text{severity\_numeric\_0\_10}$.
     - Else if `dimension IN ('doms', 'fatigue', 'pain_discomfort', 'stiffness')` and `severity_numeric_0_10 IS NOT NULL`: $r_i = 10.0 - \text{severity\_numeric\_0\_10}$.
     - Else map `polarity`: `'positive' -> 7.5`, `'neutral' -> 5.0`, `'mixed' -> 4.0`, `'negative' -> 2.5`.
     - `NULL` if zero qualifying `general_pre` annotations exist.
   - `intra_post_pain_flag`: `1` iff any `subjective_annotations` row in `program_week = w` has `scope_type IN ('general_intra_post', 'general_post', 'lift_specific')` AND `dimension = 'pain_discomfort'` AND (`linked_multiplex_layer = \ell` OR (`linked_multiplex_layer = 'systemic'` AND `anatomical_site` matches layer $\ell$'s kinetic chain above)), else `0`.

### 2.3 Deterministic Edge Formulas (`multiplex_cross_layer_edges`)

1. **Intra-Layer Transitions (`edge_kind = 'intra_layer_transition'`)**:
   - Constructed for every $w \in \{1, 2, 3, 4\}$ (`program_week_from = w`, `program_week_to = w + 1`) and $\ell \in \mathcal{L}$ (`layer_from = layer_to = \ell`), with `edge_id = 'E_INTRA_W' || w || '_W' || (w+1) || '_' || \ell`.
   - `delta_sets = to.total_working_sets - from.total_working_sets`
   - `delta_tonnage_kg = ROUND(to.total_tonnage_kg - from.total_tonnage_kg, 2)`
   - `delta_top_e1rm_kg = ROUND(to.top_set_e1rm_kg - from.top_set_e1rm_kg, 2)` if both `to.top_set_e1rm_kg` and `from.top_set_e1rm_kg` are non-NULL, else `NULL` (e.g., `E_INTRA_W4_W5_deadlift.delta_top_e1rm_kg = NULL`).
   - `coupling_mechanism = 'weekly_plan_progression'`
   - `coupling_strength = to.specificity_share`
2. **Inter-Layer Couplings (`edge_kind = 'inter_layer_coupling'`)**:
   - Constructed for every $w \in \{1, 2, 3, 4, 5\}$ (`program_week_from = program_week_to = w`) and canonical pair $(A, B) \in \{(\text{squat}, \text{bench}), (\text{squat}, \text{deadlift}), (\text{bench}, \text{deadlift})\}$, with `edge_id = 'E_INTER_W' || w || '_' || A || '_' || B`.
   - `delta_sets = NULL`, `delta_tonnage_kg = NULL`, `delta_top_e1rm_kg = NULL`.
   - `coupling_mechanism` precedence for week $w$, pair $(A, B)$:
     1. `'lumbar_posterior_chain_pain'` if $(A, B) = (\text{squat}, \text{deadlift})$ AND any `subjective_annotations` row in week $w$ has `dimension IN ('pain_discomfort', 'doms')` with `anatomical_site IN ('lumbar_back', 'posterior_chain', 'hip')` (triggers in Week 1, Week 3, and Week 5; Week 4 triggers `shoulder_pec_coupling`).
     2. `'shoulder_pec_coupling'` if `'bench' IN (A, B)` AND any annotation in week $w$ has `dimension = 'pain_discomfort'` with `anatomical_site IN ('shoulder', 'pec_upper')` (triggers in Week 1 and Week 4).
     3. `'shared_systemic_fatigue'` if any annotation in week $w$ has `linked_multiplex_layer = 'systemic'` AND `dimension IN ('fatigue', 'stiffness', 'sleep')` AND `polarity IN ('negative', 'mixed')`.
     4. `'empirical_state_correlation'` otherwise.
   - `coupling_strength`:
     $$\text{ROUND}\!\left(\frac{T_{A \to B}^{(w)} + T_{B \to A}^{(w)}}{\max\!\left(1.0,\; \text{total\_tonnage}_{w,A} + \text{total\_tonnage}_{w,B}\right)},\; 4\right)$$
     where $T_{A \to B}^{(w)}$ is the sum of `ls.tonnage_kg * ml.layer_transfer_weight` in week $w$ for exercises with `ml.primary_multiplex_layer = A` and `ml.secondary_multiplex_layer = B`. Since `0 <= layer_transfer_weight <= 1`, `coupling_strength` is guaranteed in `[0.0, 1.0]`.

### 2.4 Reference Loaders (R and Python)

#### R (`DBI` / `RSQLite`, `igraph`, `tidygraph`)

```r
library(DBI)
library(RSQLite)
library(dplyr)
library(igraph)
library(tidygraph)

con <- dbConnect(RSQLite::SQLite(), "data/powerlifting.sqlite")
dbExecute(con, "PRAGMA foreign_keys = ON;")

nodes_df <- dbReadTable(con, "multiplex_weekly_layers") |>
  mutate(name = layer_week_id) |>
  relocate(name)

edges_df <- dbReadTable(con, "multiplex_cross_layer_edges") |>
  mutate(
    from = paste0("W", program_week_from, "_", layer_from),
    to   = paste0("W", program_week_to, "_", layer_to)
  ) |>
  relocate(from, to)

dbDisconnect(con)

# Directed intra-layer + undirected/symmetric inter-layer representation in igraph & tidygraph
g_igraph <- graph_from_data_frame(d = edges_df, vertices = nodes_df, directed = TRUE)
g_tidy   <- as_tbl_graph(g_igraph)

stopifnot(vcount(g_igraph) == 15L, ecount(g_igraph) == 27L)
```

#### Python (`sqlite3`, `pandas`, `networkx`)

```python
import sqlite3
import pandas as pd
import networkx as nx

con = sqlite3.connect("data/powerlifting.sqlite")
con.execute("PRAGMA foreign_keys = ON;")
nodes_df = pd.read_sql_query("SELECT * FROM multiplex_weekly_layers", con)
edges_df = pd.read_sql_query("SELECT * FROM multiplex_cross_layer_edges", con)
con.close()

G = nx.MultiDiGraph()
for row in nodes_df.to_dict(orient="records"):
    G.add_node(row["layer_week_id"], **row)
for row in edges_df.to_dict(orient="records"):
    u = f"W{row['program_week_from']}_{row['layer_from']}"
    v = f"W{row['program_week_to']}_{row['layer_to']}"
    G.add_edge(u, v, key=row["edge_id"], **row)
```

---

## 3. Objective 2 — Sufficiency Gates (`S1`–`S3`)

`multiplex-verifier` MUST evaluate and log all three gates in `data/validation/sufficiency_report.json`:

| Gate | Requirement | Exact SQL / Graph Check | Expected Value (`data/chat.txt`) |
| :--- | :--- | :--- | :--- |
| **`S1`** | **100% monotonic session dates & zero unresolved timestamps / FK errors** | 1. `PRAGMA foreign_key_check;` returns 0 rows.<br>2. `SELECT COUNT(*) FROM sessions WHERE resolved_session_date IS NULL;` == `0`.<br>3. Verify `resolved_session_date` is strictly increasing across `session_id` (`S_01`..`S_21`) and both known typos (`S_11` raw `14-10` $\to$ `2026-10-21` `typo_day_corrected`; `S_21` raw `04-10` $\to$ `2026-11-04` `typo_month_corrected`) are resolved.<br>4. Verify `messages` total == `224` and `participants.baseline_bodyweight_kg` == `96.0` for `P_ATHLETE`. | `21` sessions across `5` weeks; `0` FK errors; `0` monotonicity inversions |
| **`S2`** | **0 unmapped movements & 100% layer assignment** | 1. Run `check_lexicon_coverage` against all raw exercise surfaces.<br>2. `SELECT COUNT(*) FROM lift_entries WHERE primary_multiplex_layer NOT IN ('squat','bench','deadlift') OR canonical_movement_id IS NULL;` == `0`.<br>3. `SELECT COUNT(*) FROM movements_lexicon;` == `30`. | `0` unmapped surfaces; `100%` valid `primary_multiplex_layer` |
| **`S3`** | **Valid 3-layer multiplex graph across Weeks 1–5 with pain-adaptation differentiation** | 1. `multiplex_weekly_layers` has `15` nodes (`5` weeks $\times$ `3` layers); `igraph`/`tidygraph` builds cleanly (`vcount == 15`, `ecount == 27`, `0` isolated components in `W1..W5`).<br>2. `SELECT layer_status, top_set_e1rm_kg, peak_load_kg FROM multiplex_weekly_layers WHERE layer_week_id = 'W5_deadlift';` returns `('omitted_pain_adaptation', NULL, NULL)`.<br>3. `W5_squat` has `intra_post_pain_flag = 1` or `pre_readiness_score` depressed, and `E_INTER_W5_squat_deadlift.coupling_mechanism = 'lumbar_posterior_chain_pain'`. | `15` nodes, `27` edges, `W5_deadlift = omitted_pain_adaptation` |

---

## 4. Objective 4 — Clean-Room Replicability Protocol (`R1`–`R2`)

### 4.1 Clean-Room Isolation Contract (`blind-replicator`)

To prevent expectation bias or shared implementation bugs, Run B (`blind-replicator`) executes in a strict clean room:
- **Allowed Inputs**: `data/chat.txt`, `docs/*.md`, `data/lexicon/**`.
- **Forbidden Inputs**: `scripts/extract_pipeline.*`, `data/powerlifting.sqlite`, `data/processed/**`.
- **Run B Outputs**: `scripts/replicate_blind.*`, `data/replication_run_b/powerlifting.sqlite`, `data/replication_run_b/processed/*.csv` (mirroring all 9 tables with identical column order and CSV formatting).

### 4.2 Replicability Gates (`R1` and `R2`)

1. **Gate `R1` (Deterministic Idempotency — Run A vs. Run A')**:
   - Execute `pipeline-extractor` twice from scratch (Run A, then Run A' into a temporary comparison buffer or re-run in-place after recording hashes).
   - Compute SHA-256 digests across all 9 CSV exports in `data/processed/*.csv`.
   - **Pass Criterion**: **100% bit-level SHA-256 equality** across all 9 CSV files (`9 / 9` exact matches).

2. **Gate `R2` (Clean-Room Concordance — Run A vs. Run B)**:
   Compare `data/processed/*.csv` (Run A) against `data/replication_run_b/processed/*.csv` (Run B) via primary/natural keys:

   | Dimension | Alignment Key | Comparison Rule | Required Threshold |
   | :--- | :--- | :--- | :--- |
   | **Session Count & Dates** | `session_id` / chronological rank | Exact match on `COUNT(*)` and `resolved_session_date` | **100%** |
   | **Multiplex Layer Assignment** | `(resolved_session_date, exercise_order, prescription_order)` | Exact match on `lift_entries.primary_multiplex_layer` | **100%** |
   | **Canonical Movement ID** | `(resolved_session_date, exercise_order, prescription_order)` | Exact match on `lift_entries.canonical_movement_id` | **$\ge 98\%$** |
   | **Numeric Prescription Fields** | `(resolved_session_date, exercise_order, prescription_order)` | Exact match on `sets`, `reps` (both `NULL` or equal), and `abs(weight_kg_equivalent_A - weight_kg_equivalent_B) <= 0.05` (both `NULL` or within $\pm 0.05$ kg) | **$\ge 99\%$** |
   | **Subjective Scope Type** | `(resolved_session_date, message_id, raw_excerpt)` (ordered alignment within session/message) | Exact match on `subjective_annotations.scope_type` | **$\ge 95\%$** |

   *Secondary Audit*: Also report concordance for `lift_sets.tonnage_kg`, `lift_sets.estimated_1rm_kg`, `multiplex_weekly_layers.layer_status`, and `multiplex_cross_layer_edges.coupling_mechanism` in `data/validation/replicability_report.json` so downstream drift is visible even when primary thresholds pass.

---

## 5. Validation Output Contracts & Defect Routing Loop

### 5.1 Required Validation Files (`data/validation/*`)

1. **`data/validation/discrepancies.csv`**:
   - UTF-8 RFC 4180 CSV logging every Run A vs Run B mismatch or sufficiency failure.
   - **Header**:
     ```csv
     discrepancy_id,gate_id,table_name,record_key,field_name,run_a_value,run_b_value,severity,routed_to,root_cause_hypothesis
     ```
   - `severity` $\in \{\text{'blocker'}, \text{'warning'}\}$; `routed_to` $\in \{\text{'@lexicon-normalizer'}, \text{'@pipeline-extractor'}, \text{'@blind-replicator'}, \text{'@spec-review'}\}$.
   - Even when all gates pass, write the header row (`0` data rows) so downstream checks always find a valid CSV.

2. **`data/validation/sufficiency_report.json`**:
   - Deterministic JSON (`sort_keys=True`, `indent=2`) reporting:
     - `overall_status`: `"PASS" | "FAIL"`
     - `chat_sha256`: verified SHA-256 of `data/chat.txt`
     - `gates`: objects `S1`, `S2`, `S3` with `status`, numeric metrics (`session_count`, `week_count`, `unmapped_surfaces`, `fk_violations`, `igraph_vcount`, `igraph_ecount`, `w5_deadlift_status`), and check timestamps.

3. **`data/validation/replicability_report.json`**:
   - Deterministic JSON (`sort_keys=True`, `indent=2`) reporting:
     - `overall_status`: `"PASS" | "FAIL"`
     - `gate_r1`: `{ "status": "PASS"|"FAIL", "sha256_run_a": {...}, "sha256_run_a_prime": {...}, "mismatched_files": [] }`
     - `gate_r2`: `{ "status": "PASS"|"FAIL", "metrics": { "session_count_match_pct": ..., "resolved_session_date_match_pct": ..., "primary_multiplex_layer_match_pct": ..., "canonical_movement_id_match_pct": ..., "sets_match_pct": ..., "reps_match_pct": ..., "weight_kg_equivalent_match_pct": ..., "scope_type_match_pct": ... }, "discrepancy_count": ... }`

### 5.2 Iterative Refinement & Defect-Routing Protocol

If any gate in `S1`–`S3` or `R1`–`R2` fails (`overall_status == "FAIL"`):

1. `multiplex-verifier` writes all failing fields to `data/validation/discrepancies.csv` and posts a data-first `[blocked]` / `[checkpoint]` summary naming the failing gate, exact percentages, and `@owner` targets.
2. The coordinator routes each discrepancy strictly by root cause:
   - **Unmapped surface, wrong `canonical_movement_id`, or ambiguous `default_load_semantics`** $\to$ `@lexicon-normalizer` updates `scripts/normalize_movements.*` and regenerates `data/lexicon/*`; then Run A and Run B re-run.
   - **Date resolution error, malformed prescription divergence, `lift_sets` formula bug, or SQLite FK failure in Run A** $\to$ `@pipeline-extractor` fixes `scripts/extract_pipeline.*` and regenerates `data/powerlifting.sqlite` + `data/processed/*`.
   - **Clean-room misinterpretation of `docs/*.md` by Run B (while Run A obeys the spec)** $\to$ `@blind-replicator` fixes `scripts/replicate_blind.*` and regenerates `data/replication_run_b/*`.
   - **Underspecified ambiguity discovered between Run A and Run B where both interpretations appear valid** $\to$ Coordinator flags the spec gap before re-running.
3. Repeat verification (`S1`–`S3`, `R1`–`R2`) until `sufficiency_report.json` AND `replicability_report.json` both report `"overall_status": "PASS"` with zero blocker discrepancies.
