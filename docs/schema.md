# Relational Database & CSV Schema Specification (`docs/schema.md`)

This document defines the canonical relational storage contract, entity-relationship model, SQLite `STRICT` DDL, 1:1 CSV export specification, and auxiliary lexicon/PII file contracts for extracting [`data/chat.txt`](../data/chat.txt) into an analytical powerlifting database.

Related specifications:
- Master orchestration & worker ownership: [`docs/workflow.md`](workflow.md)
- Deterministic parsing, timestamp resolution & subjective attribution: [`docs/extraction_rules.md`](extraction_rules.md)
- Movement normalization & alias lexicon rules: [`docs/movement_taxonomy_agent.md`](movement_taxonomy_agent.md)
- 3-layer multiplex graph projection, sufficiency & replicability gates: [`docs/multiplex_sufficiency_and_replicability.md`](multiplex_sufficiency_and_replicability.md)

---

## 1. Storage Contract

### 1.1 Primary Relational Store & CSV Exports
- **SQLite Database Path**: `data/powerlifting.sqlite` (Run B clean-room mirror: `data/replication_run_b/powerlifting.sqlite`).
- **SQLite Engine & Integrity Settings**:
  - Requires SQLite `3.54+` (or `3.37+` for `STRICT` tables).
  - Every table MUST be declared `STRICT`.
  - Every write or verification connection MUST execute `PRAGMA foreign_keys = ON;` prior to DDL/DML operations and pass `PRAGMA foreign_key_check;` and `PRAGMA integrity_check;` with zero violations.
- **1:1 CSV Exports**: `data/processed/<table_name>.csv` (Run B clean-room mirror: `data/replication_run_b/processed/<table_name>.csv`), one file for each of the 9 canonical tables:
  1. `data/processed/participants.csv`
  2. `data/processed/messages.csv`
  3. `data/processed/sessions.csv`
  4. `data/processed/movements_lexicon.csv`
  5. `data/processed/lift_entries.csv`
  6. `data/processed/lift_sets.csv`
  7. `data/processed/subjective_annotations.csv`
  8. `data/processed/multiplex_weekly_layers.csv`
  9. `data/processed/multiplex_cross_layer_edges.csv`
- **CSV Formatting Rules**:
  - Encoding: UTF-8 (no BOM).
  - Format: RFC 4180 CSV with header row matching SQLite column names and column order **1:1**.
  - `NULL` values MUST be exported as empty string `""`.
  - Boolean flags (`INTEGER` `0`/`1`) MUST be exported as `0` or `1`.
  - Deterministic row ordering by primary key (or natural `(session_id, exercise_order, prescription_order)` / `(entry_id, set_number)` order consistent with primary key assignment) so repeated runs yield identical SHA-256 checksums (`R1`).

### 1.2 Isolated Auxiliary Lexicon & PII Files
These files reside under `data/lexicon/` and are **NOT** exported to `data/processed/` or stored inside `data/powerlifting.sqlite`:

1. **`data/lexicon/participant_pii_map.json`** (PII isolation boundary):
   - Maps raw WhatsApp sender strings (`"Tú"`, `"Luis Luarte"`, `"Nashiet"`) and system labels to pseudonymous tokens (`P_ATHLETE`, `P_COACH`, `P_RESEARCHER`, `P_SYSTEM`).
   - Excluded from `data/processed/*.csv` and `data/powerlifting.sqlite` so analytical tables contain zero personal names.
2. **`data/lexicon/movement_taxonomy.json`**:
   - Versioned canonical movement taxonomy keyed by `canonical_movement_id` with deterministic sorted keys, containing:
     `movement_type`, `movement_category`, `primary_multiplex_layer`, `secondary_multiplex_layer`, `layer_transfer_weight`, `is_unilateral`, `default_load_semantics`, and `evidence_lines`.
3. **`data/lexicon/alias_lookup.csv`**:
   - Deterministic surface-to-canonical mapping table with columns:
     `normalized_surface,raw_surface_examples,canonical_movement_id,equipment_modifier,resolution_rule,evidence_lines`.

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    PARTICIPANTS ||--o{ MESSAGES : emits
    PARTICIPANTS ||--o{ SESSIONS : logs
    MESSAGES ||--o{ LIFT_ENTRIES : sources
    MESSAGES ||--o{ SUBJECTIVE_ANNOTATIONS : sources
    SESSIONS ||--|{ LIFT_ENTRIES : contains
    SESSIONS ||--o{ SUBJECTIVE_ANNOTATIONS : contextualizes
    MOVEMENTS_LEXICON ||--o{ LIFT_ENTRIES : normalizes
    LIFT_ENTRIES ||--|{ LIFT_SETS : expands_to
    LIFT_ENTRIES |o--o{ SUBJECTIVE_ANNOTATIONS : annotated_by
    SESSIONS }|--|| MULTIPLEX_WEEKLY_LAYERS : aggregates_into
    MULTIPLEX_WEEKLY_LAYERS ||--o{ MULTIPLEX_CROSS_LAYER_EDGES : connects
```

---

## 3. Canonical 9-Table SQLite `STRICT` DDL

The authoritative DDL block below is delimited by HTML `CANONICAL_DDL_START` / `CANONICAL_DDL_END` comment markers for automated verification (`V2`) and pipeline initialization.

<!-- CANONICAL_DDL_START -->
```sql
PRAGMA foreign_keys = ON;

CREATE TABLE participants (
    participant_token TEXT PRIMARY KEY CHECK (participant_token IN ('P_ATHLETE', 'P_RESEARCHER', 'P_COACH', 'P_SYSTEM')),
    role TEXT NOT NULL CHECK (role IN ('athlete', 'researcher', 'coach', 'system')),
    is_tracked_athlete INTEGER NOT NULL CHECK (is_tracked_athlete IN (0, 1)),
    baseline_bodyweight_kg REAL CHECK (baseline_bodyweight_kg IS NULL OR baseline_bodyweight_kg > 0)
) STRICT;

CREATE TABLE messages (
    message_id TEXT PRIMARY KEY,
    line_start INTEGER NOT NULL CHECK (line_start >= 1),
    line_end INTEGER NOT NULL CHECK (line_end >= line_start),
    whatsapp_timestamp_iso TEXT,
    participant_token TEXT NOT NULL REFERENCES participants(participant_token),
    message_class TEXT NOT NULL CHECK (message_class IN (
        'training_log',
        'training_fragment',
        'training_intent',
        'anthropometric',
        'synthetic_demo',
        'instruction',
        'system_event',
        'deleted',
        'media_omitted',
        'forwarded_external',
        'banter'
    )),
    is_extracted_to_log INTEGER NOT NULL CHECK (is_extracted_to_log IN (0, 1)),
    exclusion_reason TEXT CHECK (exclusion_reason IS NULL OR exclusion_reason IN (
        'non_athlete_sender',
        'synthetic_demo',
        'instruction',
        'deleted_message',
        'media_omitted',
        'forwarded_external',
        'banter',
        'system_preamble',
        'system_event'
    )),
    raw_text TEXT NOT NULL
) STRICT;

CREATE TABLE sessions (
    session_id TEXT PRIMARY KEY,
    participant_token TEXT NOT NULL REFERENCES participants(participant_token),
    source_message_ids TEXT NOT NULL,
    whatsapp_timestamp_iso TEXT NOT NULL,
    raw_explicit_date TEXT,
    resolved_session_date TEXT NOT NULL,
    date_resolution_source TEXT NOT NULL CHECK (date_resolution_source IN (
        'explicit_header',
        'whatsapp_timestamp',
        'whatsapp_override_typo'
    )),
    date_audit_flag TEXT NOT NULL CHECK (date_audit_flag IN (
        'none',
        'typo_day_corrected',
        'typo_month_corrected',
        'retrospective_batch',
        'merged_evening_messages'
    )),
    program_week INTEGER NOT NULL CHECK (program_week >= 1),
    program_day_label TEXT
) STRICT;

CREATE TABLE movements_lexicon (
    canonical_movement_id TEXT PRIMARY KEY,
    movement_type TEXT NOT NULL CHECK (movement_type IN (
        'competition_lift',
        'close_variation',
        'accessory',
        'isolation',
        'mobility'
    )),
    movement_category TEXT NOT NULL CHECK (movement_category IN (
        'squat_pattern',
        'horizontal_press',
        'hinge_pattern',
        'quad_isolation',
        'hamstring_isolation',
        'horizontal_pull',
        'vertical_pull',
        'shoulder_isolation',
        'elbow_flexion',
        'posterior_chain_accessory',
        'mobility_warmup'
    )),
    primary_multiplex_layer TEXT NOT NULL CHECK (primary_multiplex_layer IN ('squat', 'bench', 'deadlift')),
    secondary_multiplex_layer TEXT CHECK (secondary_multiplex_layer IS NULL OR secondary_multiplex_layer IN ('squat', 'bench', 'deadlift')),
    layer_transfer_weight REAL NOT NULL CHECK (layer_transfer_weight >= 0.0 AND layer_transfer_weight <= 1.0),
    is_unilateral INTEGER NOT NULL CHECK (is_unilateral IN (0, 1)),
    default_load_semantics TEXT NOT NULL CHECK (default_load_semantics IN (
        'total_barbell',
        'per_hand',
        'per_leg',
        'bodyweight',
        'added_to_bw',
        'unloaded',
        'unspecified'
    ))
) STRICT;

CREATE TABLE lift_entries (
    entry_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id),
    message_id TEXT NOT NULL REFERENCES messages(message_id),
    resolved_session_date TEXT NOT NULL,
    exercise_order INTEGER NOT NULL CHECK (exercise_order >= 1),
    prescription_order INTEGER NOT NULL CHECK (prescription_order >= 1),
    raw_movement_text TEXT NOT NULL,
    movement_inferred_from_context INTEGER NOT NULL CHECK (movement_inferred_from_context IN (0, 1)),
    canonical_movement_id TEXT NOT NULL REFERENCES movements_lexicon(canonical_movement_id),
    movement_type TEXT NOT NULL CHECK (movement_type IN (
        'competition_lift',
        'close_variation',
        'accessory',
        'isolation',
        'mobility'
    )),
    movement_category TEXT NOT NULL CHECK (movement_category IN (
        'squat_pattern',
        'horizontal_press',
        'hinge_pattern',
        'quad_isolation',
        'hamstring_isolation',
        'horizontal_pull',
        'vertical_pull',
        'shoulder_isolation',
        'elbow_flexion',
        'posterior_chain_accessory',
        'mobility_warmup'
    )),
    primary_multiplex_layer TEXT NOT NULL CHECK (primary_multiplex_layer IN ('squat', 'bench', 'deadlift')),
    equipment_modifier TEXT CHECK (equipment_modifier IS NULL OR equipment_modifier IN (
        'beltless',
        '2ct',
        'larsen',
        'feet_up',
        'neutral_grip',
        'neutral_close_grip',
        'band'
    )),
    weight_value REAL CHECK (weight_value IS NULL OR weight_value >= 0.0),
    weight_unit TEXT CHECK (weight_unit IS NULL OR weight_unit IN ('kg', 'lbs', 'bw')),
    weight_kg_equivalent REAL CHECK (weight_kg_equivalent IS NULL OR weight_kg_equivalent >= 0.0),
    load_semantics TEXT NOT NULL CHECK (load_semantics IN (
        'total_barbell',
        'per_hand',
        'per_leg',
        'bodyweight',
        'added_to_bw',
        'unloaded',
        'unspecified'
    )),
    sets INTEGER CHECK (sets IS NULL OR sets >= 1),
    reps INTEGER CHECK (reps IS NULL OR reps >= 1),
    reps_per_set_json TEXT,
    target_rep_range TEXT,
    rpe_value REAL CHECK (rpe_value IS NULL OR (rpe_value >= 1.0 AND rpe_value <= 10.0)),
    rpe_modifier TEXT CHECK (rpe_modifier IS NULL OR rpe_modifier IN (
        'exact',
        'less_than',
        'greater_than',
        'range',
        'per_set_list'
    )),
    parse_warning_flag TEXT NOT NULL DEFAULT 'none' CHECK (parse_warning_flag IN (
        'none',
        'truncated_reps',
        'char_typo_inferred_sets',
        'unloaded_no_prescription',
        'unspecified_load',
        'headless_movement_inferred',
        'rpe_range_midpoint',
        'rpe_per_set_mean'
    )),
    UNIQUE (session_id, exercise_order, prescription_order)
) STRICT;

CREATE TABLE lift_sets (
    set_id TEXT PRIMARY KEY,
    entry_id TEXT NOT NULL REFERENCES lift_entries(entry_id),
    set_number INTEGER NOT NULL CHECK (set_number >= 1),
    weight_kg_equivalent REAL CHECK (weight_kg_equivalent IS NULL OR weight_kg_equivalent >= 0.0),
    reps INTEGER CHECK (reps IS NULL OR reps >= 1),
    rpe_value REAL CHECK (rpe_value IS NULL OR (rpe_value >= 1.0 AND rpe_value <= 10.0)),
    tonnage_kg REAL CHECK (tonnage_kg IS NULL OR tonnage_kg >= 0.0),
    estimated_1rm_kg REAL CHECK (estimated_1rm_kg IS NULL OR estimated_1rm_kg >= 0.0),
    e1rm_method TEXT NOT NULL CHECK (e1rm_method IN (
        'rpe_epley',
        'standard_epley',
        'realized_1rm',
        'not_applicable'
    )),
    UNIQUE (entry_id, set_number)
) STRICT;

CREATE TABLE subjective_annotations (
    annotation_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id),
    message_id TEXT NOT NULL REFERENCES messages(message_id),
    scope_type TEXT NOT NULL CHECK (scope_type IN (
        'general_pre',
        'general_post',
        'general_intra_post',
        'lift_specific',
        'training_intent'
    )),
    linked_entry_id TEXT REFERENCES lift_entries(entry_id),
    linked_multiplex_layer TEXT CHECK (linked_multiplex_layer IS NULL OR linked_multiplex_layer IN (
        'squat',
        'bench',
        'deadlift',
        'systemic'
    )),
    dimension TEXT NOT NULL CHECK (dimension IN (
        'fatigue',
        'doms',
        'pain_discomfort',
        'stiffness',
        'readiness',
        'mood_motivation',
        'session_note',
        'intent',
        'sleep'
    )),
    anatomical_site TEXT,
    laterality TEXT CHECK (laterality IS NULL OR laterality IN (
        'left',
        'right',
        'bilateral',
        'unspecified'
    )),
    severity_numeric_0_10 REAL CHECK (severity_numeric_0_10 IS NULL OR (severity_numeric_0_10 >= 0.0 AND severity_numeric_0_10 <= 10.0)),
    polarity TEXT NOT NULL CHECK (polarity IN ('positive', 'neutral', 'negative', 'mixed')),
    raw_excerpt TEXT NOT NULL
) STRICT;

CREATE TABLE multiplex_weekly_layers (
    layer_week_id TEXT PRIMARY KEY,
    program_week INTEGER NOT NULL CHECK (program_week >= 1),
    multiplex_layer TEXT NOT NULL CHECK (multiplex_layer IN ('squat', 'bench', 'deadlift')),
    week_start_date TEXT NOT NULL,
    week_end_date TEXT NOT NULL,
    session_count INTEGER NOT NULL CHECK (session_count >= 0),
    layer_status TEXT NOT NULL CHECK (layer_status IN (
        'observed',
        'omitted_pain_adaptation',
        'not_scheduled'
    )),
    top_set_e1rm_kg REAL CHECK (top_set_e1rm_kg IS NULL OR top_set_e1rm_kg >= 0.0),
    peak_load_kg REAL CHECK (peak_load_kg IS NULL OR peak_load_kg >= 0.0),
    total_working_sets INTEGER NOT NULL CHECK (total_working_sets >= 0),
    total_reps INTEGER NOT NULL CHECK (total_reps >= 0),
    total_tonnage_kg REAL NOT NULL CHECK (total_tonnage_kg >= 0.0),
    weighted_support_tonnage_kg REAL NOT NULL CHECK (weighted_support_tonnage_kg >= 0.0),
    specificity_share REAL CHECK (specificity_share IS NULL OR (specificity_share >= 0.0 AND specificity_share <= 1.0)),
    mean_rpe REAL CHECK (mean_rpe IS NULL OR (mean_rpe >= 1.0 AND mean_rpe <= 10.0)),
    pre_readiness_score REAL CHECK (pre_readiness_score IS NULL OR (pre_readiness_score >= 0.0 AND pre_readiness_score <= 10.0)),
    intra_post_pain_flag INTEGER NOT NULL CHECK (intra_post_pain_flag IN (0, 1)),
    UNIQUE (program_week, multiplex_layer)
) STRICT;

CREATE TABLE multiplex_cross_layer_edges (
    edge_id TEXT PRIMARY KEY,
    edge_kind TEXT NOT NULL CHECK (edge_kind IN ('intra_layer_transition', 'inter_layer_coupling')),
    program_week_from INTEGER NOT NULL CHECK (program_week_from >= 1),
    program_week_to INTEGER NOT NULL CHECK (program_week_to >= program_week_from),
    layer_from TEXT NOT NULL CHECK (layer_from IN ('squat', 'bench', 'deadlift')),
    layer_to TEXT NOT NULL CHECK (layer_to IN ('squat', 'bench', 'deadlift')),
    delta_sets INTEGER,
    delta_tonnage_kg REAL,
    delta_top_e1rm_kg REAL,
    coupling_mechanism TEXT NOT NULL CHECK (coupling_mechanism IN (
        'weekly_plan_progression',
        'shared_systemic_fatigue',
        'lumbar_posterior_chain_pain',
        'shoulder_pec_coupling',
        'empirical_state_correlation'
    )),
    coupling_strength REAL CHECK (coupling_strength IS NULL OR (coupling_strength >= 0.0 AND coupling_strength <= 1.0)),
    CHECK (
        (edge_kind = 'intra_layer_transition' AND program_week_to = program_week_from + 1 AND layer_from = layer_to)
        OR
        (edge_kind = 'inter_layer_coupling' AND program_week_to = program_week_from AND layer_from != layer_to)
    ),
    FOREIGN KEY (program_week_from, layer_from) REFERENCES multiplex_weekly_layers(program_week, multiplex_layer),
    FOREIGN KEY (program_week_to, layer_to) REFERENCES multiplex_weekly_layers(program_week, multiplex_layer)
) STRICT;
```
<!-- CANONICAL_DDL_END -->

---

## 4. Table-by-Table Column Specifications & Concrete Examples

All concrete examples below are taken verbatim from [`data/chat.txt`](../data/chat.txt) (429 lines, 224 parsed messages `M_0001`..`M_0224`, 21 sessions `S_01`..`S_21`).

### 4.1 `participants` (`data/processed/participants.csv`)
Pseudonymous participant directory. Raw WhatsApp sender names are isolated in `data/lexicon/participant_pii_map.json`.

| Column | SQLite Type | Nullability | Constraints / Domain | Description |
| :--- | :--- | :--- | :--- | :--- |
| `participant_token` | `TEXT` | `NOT NULL` | `PRIMARY KEY`, `IN ('P_ATHLETE', 'P_RESEARCHER', 'P_COACH', 'P_SYSTEM')` | Pseudonymous participant identifier |
| `role` | `TEXT` | `NOT NULL` | `IN ('athlete', 'researcher', 'coach', 'system')` | Participant role in chat |
| `is_tracked_athlete` | `INTEGER` | `NOT NULL` | `IN (0, 1)` | `1` strictly for `P_ATHLETE`, `0` otherwise |
| `baseline_bodyweight_kg` | `REAL` | `NULL` | `IS NULL OR > 0` | Baseline bodyweight (`96.0` from L61 `Bw : 96.00`) |

**Concrete Example Rows (`participants.csv`)**:

| `participant_token` | `role` | `is_tracked_athlete` | `baseline_bodyweight_kg` |
| :--- | :--- | :--- | :--- |
| `P_ATHLETE` | `athlete` | `1` | `96.0` |
| `P_COACH` | `coach` | `0` | `NULL` |
| `P_RESEARCHER` | `researcher` | `0` | `NULL` |
| `P_SYSTEM` | `system` | `0` | `NULL` |

---

### 4.2 `messages` (`data/processed/messages.csv`)
Lossless line-indexed message envelope table (`M_0001`..`M_0224`, ordered strictly by `line_start`).

| Column | SQLite Type | Nullability | Constraints / Domain | Description |
| :--- | :--- | :--- | :--- | :--- |
| `message_id` | `TEXT` | `NOT NULL` | `PRIMARY KEY` | Format `M_0001`..`M_0224` |
| `line_start` | `INTEGER` | `NOT NULL` | `>= 1` | 1-based starting line in `data/chat.txt` |
| `line_end` | `INTEGER` | `NOT NULL` | `>= line_start` | 1-based ending line (multi-line stitched) |
| `whatsapp_timestamp_iso` | `TEXT` | `NULL` | `YYYY-MM-DDTHH:MM:SS` | Local wall-clock timestamp; `NULL` only for L1 preamble `M_0001` |
| `participant_token` | `TEXT` | `NOT NULL` | `FK -> participants(participant_token)` | Message emitter token |
| `message_class` | `TEXT` | `NOT NULL` | `IN ('training_log', 'training_fragment', 'training_intent', 'anthropometric', 'synthetic_demo', 'instruction', 'system_event', 'deleted', 'media_omitted', 'forwarded_external', 'banter')` | Deterministic classification of message |
| `is_extracted_to_log` | `INTEGER` | `NOT NULL` | `IN (0, 1)` | `1` if extracted into analytical/session/participant tables |
| `exclusion_reason` | `TEXT` | `NULL` | `IN ('non_athlete_sender', 'synthetic_demo', 'instruction', 'deleted_message', 'media_omitted', 'forwarded_external', 'banter', 'system_preamble', 'system_event')` | `NULL` when `is_extracted_to_log = 1` |
| `raw_text` | `TEXT` | `NOT NULL` | — | Verbatim body (multi-line `\n` preserved) |

**Concrete Example Rows (`messages.csv`)**:

| `message_id` | `line_start` | `line_end` | `whatsapp_timestamp_iso` | `participant_token` | `message_class` | `is_extracted_to_log` | `exclusion_reason` | `raw_text` (abbreviated) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `M_0001` | `1` | `1` | `NULL` | `P_SYSTEM` | `system_event` | `0` | `system_preamble` | `Los mensajes y las llamadas están cifrados...` |
| `M_0010` | `10` | `17` | `2026-09-27T21:40:00` | `P_COACH` | `banter` | `0` | `non_athlete_sender` | `27/9/2026, 21:36 - Los mensajes...` (8 stitched lines) |
| `M_0016` | `23` | `23` | `2026-09-27T21:41:42` | `P_COACH` | `synthetic_demo` | `0` | `synthetic_demo` | `sq 100x10, sq 300 z10` |
| `M_0047` | `61` | `61` | `2026-09-28T11:43:23` | `P_ATHLETE` | `anthropometric` | `1` | `NULL` | `Bw : 96.00` |
| `M_0094` | `108` | `108` | `2026-10-05T21:43:24` | `P_ATHLETE` | `training_fragment` | `1` | `NULL` | `Squat 180x5 + 170 2x5` |
| `M_0146` | `225` | `242` | `2026-10-19T18:39:07` | `P_ATHLETE` | `forwarded_external` | `0` | `forwarded_external` | `[Reenviado] Estimados:... Comisión Técnica FECHIPO` |
| `M_0182` | `302` | `312` | `2026-10-21T20:42:26` | `P_ATHLETE` | `training_log` | `1` | `NULL` | `14-10\nPrevias : doms 3/10, air squat tensas\n...` |
| `M_0190` | `366` | `366` | `2026-10-30T11:47:33` | `P_ATHLETE` | `training_intent` | `1` | `NULL` | `Hoy comp dl 🫪` |

---

### 4.3 `sessions` (`data/processed/sessions.csv`)
Resolved chronological training sessions (`S_01`..`S_21`) for `P_ATHLETE`, ordered strictly by `resolved_session_date`.

| Column | SQLite Type | Nullability | Constraints / Domain | Description |
| :--- | :--- | :--- | :--- | :--- |
| `session_id` | `TEXT` | `NOT NULL` | `PRIMARY KEY` | Format `S_01`..`S_21` |
| `participant_token` | `TEXT` | `NOT NULL` | `FK -> participants(participant_token)` | Always `P_ATHLETE` |
| `source_message_ids` | `TEXT` | `NOT NULL` | JSON array string | Contributing `message_id`s in chronological order |
| `whatsapp_timestamp_iso` | `TEXT` | `NOT NULL` | `YYYY-MM-DDTHH:MM:SS` | `MIN(whatsapp_timestamp_iso)` across `source_message_ids` |
| `raw_explicit_date` | `TEXT` | `NULL` | Verbatim `'DD-MM'` or `NULL` | Preserved raw explicit header from body |
| `resolved_session_date` | `TEXT` | `NOT NULL` | `YYYY-MM-DD` | Audited, strictly monotonic session date |
| `date_resolution_source` | `TEXT` | `NOT NULL` | `IN ('explicit_header', 'whatsapp_timestamp', 'whatsapp_override_typo')` | Source used to assign `resolved_session_date` |
| `date_audit_flag` | `TEXT` | `NOT NULL` | `IN ('none', 'typo_day_corrected', 'typo_month_corrected', 'retrospective_batch', 'merged_evening_messages')` | Plausibility audit classification |
| `program_week` | `INTEGER` | `NOT NULL` | `>= 1` | `CAST((julianday(resolved_session_date) - julianday('2026-10-05')) / 7 AS INTEGER) + 1` (weeks `1..5`) |
| `program_day_label` | `TEXT` | `NULL` | — | Verbatim label e.g. `'Dia 1 semana 2'`, `'Dia 1 semana 3'`, else `NULL` |

**Concrete Example Rows (`sessions.csv`)**:

| `session_id` | `participant_token` | `source_message_ids` | `whatsapp_timestamp_iso` | `raw_explicit_date` | `resolved_session_date` | `date_resolution_source` | `date_audit_flag` | `program_week` | `program_day_label` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `S_01` | `P_ATHLETE` | `["M_0094","M_0107","M_0108","M_0109"]` | `2026-10-05T21:43:24` | `NULL` | `2026-10-05` | `whatsapp_timestamp` | `merged_evening_messages` | `1` | `NULL` |
| `S_05` | `P_ATHLETE` | `["M_0116"]` | `2026-10-13T01:49:59` | `12-10` | `2026-10-12` | `explicit_header` | `none` | `2` | `Dia 1 semana 2` |
| `S_11` | `P_ATHLETE` | `["M_0182"]` | `2026-10-21T20:42:26` | `14-10` | `2026-10-21` | `whatsapp_override_typo` | `typo_day_corrected` | `3` | `NULL` |
| `S_14` | `P_ATHLETE` | `["M_0186"]` | `2026-10-30T11:38:42` | `26-10` | `2026-10-26` | `explicit_header` | `retrospective_batch` | `4` | `NULL` |
| `S_18` | `P_ATHLETE` | `["M_0190","M_0191"]` | `2026-10-30T11:47:33` | `30-10` | `2026-10-30` | `explicit_header` | `none` | `4` | `NULL` |
| `S_21` | `P_ATHLETE` | `["M_0195"]` | `2026-11-04T21:01:09` | `04-10` | `2026-11-04` | `whatsapp_override_typo` | `typo_month_corrected` | `5` | `NULL` |

---

### 4.4 `movements_lexicon` (`data/processed/movements_lexicon.csv`)
Canonical exercise taxonomy (30 canonical movement IDs) materialized inside SQLite for foreign-key enforcement.

| Column | SQLite Type | Nullability | Constraints / Domain | Description |
| :--- | :--- | :--- | :--- | :--- |
| `canonical_movement_id` | `TEXT` | `NOT NULL` | `PRIMARY KEY` | Snake-case canonical exercise identifier |
| `movement_type` | `TEXT` | `NOT NULL` | `IN ('competition_lift', 'close_variation', 'accessory', 'isolation', 'mobility')` | Specificity tier |
| `movement_category` | `TEXT` | `NOT NULL` | `IN ('squat_pattern', 'horizontal_press', 'hinge_pattern', 'quad_isolation', 'hamstring_isolation', 'horizontal_pull', 'vertical_pull', 'shoulder_isolation', 'elbow_flexion', 'posterior_chain_accessory', 'mobility_warmup')` | Biomechanical pattern category |
| `primary_multiplex_layer` | `TEXT` | `NOT NULL` | `IN ('squat', 'bench', 'deadlift')` | Primary 3-layer multiplex partition |
| `secondary_multiplex_layer` | `TEXT` | `NULL` | `IS NULL OR IN ('squat', 'bench', 'deadlift')` | Secondary cross-layer transfer target |
| `layer_transfer_weight` | `REAL` | `NOT NULL` | `[0.0, 1.0]` | Transfer weight onto `secondary_multiplex_layer` |
| `is_unilateral` | `INTEGER` | `NOT NULL` | `IN (0, 1)` | `1` for unilateral/single-limb exercises |
| `default_load_semantics` | `TEXT` | `NOT NULL` | `IN ('total_barbell', 'per_hand', 'per_leg', 'bodyweight', 'added_to_bw', 'unloaded', 'unspecified')` | Default load interpretation when unit/limb text omitted |

**Concrete Example Rows (`movements_lexicon.csv`)**:

| `canonical_movement_id` | `movement_type` | `movement_category` | `primary_multiplex_layer` | `secondary_multiplex_layer` | `layer_transfer_weight` | `is_unilateral` | `default_load_semantics` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `competition_squat` | `competition_lift` | `squat_pattern` | `squat` | `NULL` | `0.0` | `0` | `total_barbell` |
| `belt_squat` | `accessory` | `squat_pattern` | `squat` | `deadlift` | `0.2` | `0` | `total_barbell` |
| `competition_bench_press` | `competition_lift` | `horizontal_press` | `bench` | `NULL` | `0.0` | `0` | `total_barbell` |
| `lu_raise` | `mobility` | `mobility_warmup` | `bench` | `NULL` | `0.0` | `0` | `unloaded` |
| `chin_up` | `accessory` | `vertical_pull` | `bench` | `deadlift` | `0.2` | `0` | `added_to_bw` |
| `sumo_deadlift` | `close_variation` | `hinge_pattern` | `deadlift` | `squat` | `0.25` | `0` | `total_barbell` |
| `standing_leg_curl` | `isolation` | `hamstring_isolation` | `deadlift` | `squat` | `0.15` | `1` | `per_leg` |

---

### 4.5 `lift_entries` (`data/processed/lift_entries.csv`)
Prescription-level log table directly satisfying Objective 1 (`timestamp`, `movement_type`, `movement_category`, `weight x reps x sets`).

| Column | SQLite Type | Nullability | Constraints / Domain | Description |
| :--- | :--- | :--- | :--- | :--- |
| `entry_id` | `TEXT` | `NOT NULL` | `PRIMARY KEY` | Format `E_0001`.. |
| `session_id` | `TEXT` | `NOT NULL` | `FK -> sessions(session_id)` | Parent session |
| `message_id` | `TEXT` | `NOT NULL` | `FK -> messages(message_id)` | Source message |
| `resolved_session_date` | `TEXT` | `NOT NULL` | `YYYY-MM-DD` | Matches `sessions.resolved_session_date` |
| `exercise_order` | `INTEGER` | `NOT NULL` | `>= 1` | 1-based movement block order in session |
| `prescription_order` | `INTEGER` | `NOT NULL` | `>= 1` | 1-based prescription line/token within exercise; `UNIQUE (session_id, exercise_order, prescription_order)` |
| `raw_movement_text` | `TEXT` | `NOT NULL` | — | Verbatim movement header (or `""` / inferred marker when headless; see `extraction_rules.md`) |
| `movement_inferred_from_context` | `INTEGER` | `NOT NULL` | `IN (0, 1)` | `1` for headless L279–280 (`competition_squat`), else `0` |
| `canonical_movement_id` | `TEXT` | `NOT NULL` | `FK -> movements_lexicon(canonical_movement_id)` | Canonical movement ID |
| `movement_type` | `TEXT` | `NOT NULL` | `IN ('competition_lift', 'close_variation', 'accessory', 'isolation', 'mobility')` | Denormalized from `movements_lexicon` |
| `movement_category` | `TEXT` | `NOT NULL` | `IN ('squat_pattern', 'horizontal_press', 'hinge_pattern', 'quad_isolation', 'hamstring_isolation', 'horizontal_pull', 'vertical_pull', 'shoulder_isolation', 'elbow_flexion', 'posterior_chain_accessory', 'mobility_warmup')` | Denormalized from `movements_lexicon` |
| `primary_multiplex_layer` | `TEXT` | `NOT NULL` | `IN ('squat', 'bench', 'deadlift')` | Denormalized from `movements_lexicon` |
| `equipment_modifier` | `TEXT` | `NULL` | `IN ('beltless', '2ct', 'larsen', 'feet_up', 'neutral_grip', 'neutral_close_grip', 'band')` | Variation/equipment modifier |
| `weight_value` | `REAL` | `NULL` | `IS NULL OR >= 0.0` | Numeric load in `weight_unit` |
| `weight_unit` | `TEXT` | `NULL` | `IN ('kg', 'lbs', 'bw')` | Unit of `weight_value` |
| `weight_kg_equivalent` | `REAL` | `NULL` | `IS NULL OR >= 0.0` | Converted single-unit kg value (`lbs * 0.45359237`, `bw = 96.0`) |
| `load_semantics` | `TEXT` | `NOT NULL` | `IN ('total_barbell', 'per_hand', 'per_leg', 'bodyweight', 'added_to_bw', 'unloaded', 'unspecified')` | Load interpretation for `tonnage_kg` & `estimated_1rm_kg` |
| `sets` | `INTEGER` | `NULL` | `IS NULL OR >= 1` | Number of sets (`NULL` only for `unloaded_no_prescription`) |
| `reps` | `INTEGER` | `NULL` | `IS NULL OR >= 1` | Uniform reps (`NULL` for variable tuple, range without tuple, or truncated) |
| `reps_per_set_json` | `TEXT` | `NULL` | JSON int array | e.g. `'[12,12,11]'` when reps vary across sets |
| `target_rep_range` | `TEXT` | `NULL` | — | e.g. `'10-12'`, `'8-10'`, else `NULL` |
| `rpe_value` | `REAL` | `NULL` | `[1.0, 10.0]` | Scalar RPE (midpoint for range, mean for per-set list) |
| `rpe_modifier` | `TEXT` | `NULL` | `IN ('exact', 'less_than', 'greater_than', 'range', 'per_set_list')` | RPE qualifier |
| `parse_warning_flag` | `TEXT` | `NOT NULL` | Default `'none'`; 8-level enum | Highest-precedence parsing anomaly flag |

**Concrete Example Rows (`lift_entries.csv`)**:

| Line | `session_id` | `raw_movement_text` | `canonical_movement_id` | `equipment_modifier` | `weight_value` | `weight_unit` | `weight_kg_equivalent` | `load_semantics` | `sets` | `reps` | `reps_per_set_json` | `rpe_value` | `rpe_modifier` | `parse_warning_flag` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| L132 | `S_02` | `Lu raises` | `lu_raise` | `NULL` | `NULL` | `NULL` | `NULL` | `unloaded` | `NULL` | `NULL` | `NULL` | `NULL` | `NULL` | `unloaded_no_prescription` |
| L164 | `S_05` | `Vuelos laterales` | `lateral_raise` | `NULL` | `10.0` | `kg` | `10.0` | `per_hand` | `3` | `NULL` | `NULL` | `10.0` | `exact` | `char_typo_inferred_sets` |
| L193 | `S_08` | `Inclinado con mancuernas` | `incline_dumbbell_press` | `NULL` | `40.0` | `kg` | `40.0` | `per_hand` | `1` | `NULL` | `NULL` | `NULL` | `NULL` | `truncated_reps` |
| L198–199 | `S_08` | `Bicep polea` | `cable_biceps_curl` | `NULL` | `40.0` | `lbs` | `18.14` | `per_hand` | `3` | `NULL` | `[12,12,10]` | `10.0` | `exact` | `none` |
| L279 | `S_09` | `[headless]` | `competition_squat` | `NULL` | `200.0` | `kg` | `200.0` | `total_barbell` | `1` | `5` | `NULL` | `7.0` | `exact` | `headless_movement_inferred` |
| L398 | `S_21` | `Extension de rodilla unilateral` | `leg_extension_unilateral` | `NULL` | `35.0` | `kg` | `35.0` | `per_leg` | `2` | `12` | `NULL` | `8.5` | `per_set_list` | `rpe_per_set_mean` |

*(Note on L398 `35kg x 12,12 @8, 9`: because both sets equal `12`, uniform `reps = 12` applies with `reps_per_set_json = NULL`, while `lift_sets` emits exact per-set `rpe_value` `8.0` and `9.0`; see [`docs/extraction_rules.md`](extraction_rules.md) §4.4 & §5.1.)*

---

### 4.6 `lift_sets` (`data/processed/lift_sets.csv`)
Atomic 1-row-per-set expansion of `lift_entries` enabling exact tonnage and set-level e1RM computation.

| Column | SQLite Type | Nullability | Constraints / Domain | Description |
| :--- | :--- | :--- | :--- | :--- |
| `set_id` | `TEXT` | `NOT NULL` | `PRIMARY KEY` | Format `LS_0001`.. |
| `entry_id` | `TEXT` | `NOT NULL` | `FK -> lift_entries(entry_id)` | Parent `lift_entries` row |
| `set_number` | `INTEGER` | `NOT NULL` | `>= 1`; `UNIQUE (entry_id, set_number)` | 1-based set index within entry |
| `weight_kg_equivalent` | `REAL` | `NULL` | `IS NULL OR >= 0.0` | Single-unit kg load from parent entry |
| `reps` | `INTEGER` | `NULL` | `IS NULL OR >= 1` | Realized reps for this set |
| `rpe_value` | `REAL` | `NULL` | `[1.0, 10.0]` | Exact set RPE (`8.0`, `9.0` for `@8, 9` L398) |
| `tonnage_kg` | `REAL` | `NULL` | `IS NULL OR >= 0.0` | `round(effective_load_kg * reps, 2)`, else `NULL` |
| `estimated_1rm_kg` | `REAL` | `NULL` | `IS NULL OR >= 0.0` | Set e1RM per MECE rule in `extraction_rules.md` |
| `e1rm_method` | `TEXT` | `NOT NULL` | `IN ('rpe_epley', 'standard_epley', 'realized_1rm', 'not_applicable')` | Method used for `estimated_1rm_kg` |

**Concrete Example Rows (`lift_sets.csv`)**:

| Example Source | `set_number` | `weight_kg_equivalent` | `reps` | `rpe_value` | `tonnage_kg` | `estimated_1rm_kg` | `e1rm_method` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| L140 `Ext de rodilla 80kg 3x@10 (12, 12, 11)` | `1` / `2` / `3` | `80.0` | `12` / `12` / `11` | `10.0` | `960.0` / `960.0` / `880.0` | `112.0` / `112.0` / `109.33` | `rpe_epley` |
| L131 `Chin up 10kg 2x8` (`effective_load = 106.0`) | `1` / `2` | `10.0` | `8` | `NULL` | `848.0` | `134.27` | `standard_epley` |
| L198–199 `Bicep polea 40lbs each arm @10\n12,12,10` | `1` / `2` / `3` | `18.14` | `12` / `12` / `10` | `10.0` | `435.36` / `435.36` / `362.8` | `NULL` | `not_applicable` |
| L352 `Sumo beltless 250 1x1 @7` | `1` | `250.0` | `1` | `7.0` | `250.0` | `283.33` | `rpe_epley` |
| L398 `Extension de rodilla unilateral 35kg x 12,12 @8, 9` | `1` / `2` | `35.0` | `12` / `12` | `8.0` / `9.0` | `840.0` / `840.0` | `NULL` | `not_applicable` |

---

### 4.7 `subjective_annotations` (`data/processed/subjective_annotations.csv`)
Structured subjective state, pain, readiness, intent, and lift-specific note annotations.

| Column | SQLite Type | Nullability | Constraints / Domain | Description |
| :--- | :--- | :--- | :--- | :--- |
| `annotation_id` | `TEXT` | `NOT NULL` | `PRIMARY KEY` | Format `A_0001`.. |
| `session_id` | `TEXT` | `NOT NULL` | `FK -> sessions(session_id)` | Parent session |
| `message_id` | `TEXT` | `NOT NULL` | `FK -> messages(message_id)` | Source message |
| `scope_type` | `TEXT` | `NOT NULL` | `IN ('general_pre', 'general_post', 'general_intra_post', 'lift_specific', 'training_intent')` | Attribution scope |
| `linked_entry_id` | `TEXT` | `NULL` | `FK -> lift_entries(entry_id)` | Linked entry (`NULL` for general/intent scopes unless attached) |
| `linked_multiplex_layer` | `TEXT` | `NULL` | `IN ('squat', 'bench', 'deadlift', 'systemic')` | Layer or systemic scope |
| `dimension` | `TEXT` | `NOT NULL` | `IN ('fatigue', 'doms', 'pain_discomfort', 'stiffness', 'readiness', 'mood_motivation', 'session_note', 'intent', 'sleep')` | Subjective construct |
| `anatomical_site` | `TEXT` | `NULL` | Controlled vocab: `'shoulder'`, `'pec_upper'`, `'knee'`, `'knee_right'`, `'lumbar_back'`, `'hip'`, `'posterior_chain'`, `'quads'`, `'systemic'`, or `NULL` | Anatomical location |
| `laterality` | `TEXT` | `NULL` | `IN ('left', 'right', 'bilateral', 'unspecified')` | Side if stated |
| `severity_numeric_0_10` | `REAL` | `NULL` | `[0.0, 10.0]` | Explicit numeric rating (`3/10`, `4/10`, `7/10`) |
| `polarity` | `TEXT` | `NOT NULL` | `IN ('positive', 'neutral', 'negative', 'mixed')` | Affective/clinical valence |
| `raw_excerpt` | `TEXT` | `NOT NULL` | — | Verbatim clause from message |

**Concrete Example Rows (`subjective_annotations.csv`)**:

| Line | `session_id` | `scope_type` | `linked_entry_id` | `linked_multiplex_layer` | `dimension` | `anatomical_site` | `laterality` | `severity_numeric_0_10` | `polarity` | `raw_excerpt` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| L122 | `S_01` | `lift_specific` | `Bp` entry | `bench` | `pain_discomfort` | `shoulder` | `unspecified` | `NULL` | `negative` | `Incomodidad en el hombro` |
| L123 | `S_01` | `general_post` | `NULL` | `systemic` | `stiffness` | `systemic` | `NULL` | `NULL` | `negative` | `Tieso como palo` |
| L144 | `S_04` | `general_pre` | `NULL` | `squat` | `readiness` | `NULL` | `NULL` | `NULL` | `positive` | `Air sq bien` |
| L154 | `S_05` | `lift_specific` | `Squat` entry | `squat` | `session_note` | `NULL` | `NULL` | `NULL` | `neutral` | `menos en vola` |
| L165 | `S_05` | `general_intra_post` | `NULL` | `squat` | `pain_discomfort` | `knee` | `unspecified` | `NULL` | `negative` | `senti un pinchazito en la rodilla, en las algunas reps no todas de squat` |
| L165 | `S_05` | `lift_specific` | `Squat` entry | `squat` | `pain_discomfort` | `knee` | `unspecified` | `NULL` | `negative` | `senti un pinchazito en la rodilla, en las algunas reps no todas de squat` |
| L366 | `S_18` | `training_intent` | `NULL` | `deadlift` | `intent` | `NULL` | `NULL` | `NULL` | `positive` | `Hoy comp dl 🫪` |
| L368 | `S_18` | `general_pre` | `NULL` | `squat` | `readiness` | `NULL` | `NULL` | `7.0` | `positive` | `air squat bien 7/10` |

---

### 4.8 `multiplex_weekly_layers` (`data/processed/multiplex_weekly_layers.csv`)
Weekly layer-node state table across weeks $w \in \{1..5\}$ and partitions $\ell \in \{\text{squat}, \text{bench}, \text{deadlift}\}$ (15 rows total).

| Column | SQLite Type | Nullability | Constraints / Domain | Description |
| :--- | :--- | :--- | :--- | :--- |
| `layer_week_id` | `TEXT` | `NOT NULL` | `PRIMARY KEY` | Format `W{week}_{layer}`, e.g. `W1_squat` |
| `program_week` | `INTEGER` | `NOT NULL` | `>= 1`; `UNIQUE (program_week, multiplex_layer)` | Monday–Sunday program week (`1..5`) |
| `multiplex_layer` | `TEXT` | `NOT NULL` | `IN ('squat', 'bench', 'deadlift')` | Multiplex partition |
| `week_start_date` | `TEXT` | `NOT NULL` | `YYYY-MM-DD` | `date('2026-10-05', '+' \|\| ((program_week - 1) * 7) \|\| ' days')` (Monday) |
| `week_end_date` | `TEXT` | `NOT NULL` | `YYYY-MM-DD` | `date(week_start_date, '+6 days')` (Sunday) |
| `session_count` | `INTEGER` | `NOT NULL` | `>= 0` | Distinct sessions in `program_week` with `>= 1` entry in `multiplex_layer` |
| `layer_status` | `TEXT` | `NOT NULL` | `IN ('observed', 'omitted_pain_adaptation', 'not_scheduled')` | Structural presence vs pain omission status |
| `top_set_e1rm_kg` | `REAL` | `NULL` | `IS NULL OR >= 0.0` | Max `estimated_1rm_kg` restricted to `competition_lift` & `close_variation` |
| `peak_load_kg` | `REAL` | `NULL` | `IS NULL OR >= 0.0` | Max `weight_kg_equivalent` restricted to `competition_lift` & `close_variation` |
| `total_working_sets` | `INTEGER` | `NOT NULL` | `>= 0` | Count of `lift_sets` in `(program_week, multiplex_layer)` |
| `total_reps` | `INTEGER` | `NOT NULL` | `>= 0` | `COALESCE(SUM(lift_sets.reps), 0)` |
| `total_tonnage_kg` | `REAL` | `NOT NULL` | `>= 0.0` | `ROUND(COALESCE(SUM(lift_sets.tonnage_kg), 0.0), 2)` |
| `weighted_support_tonnage_kg` | `REAL` | `NOT NULL` | `>= 0.0` | Direct layer tonnage + `layer_transfer_weight * secondary` tonnage |
| `specificity_share` | `REAL` | `NULL` | `[0.0, 1.0]` | Competition-lift set fraction (`NULL` if `total_working_sets = 0`) |
| `mean_rpe` | `REAL` | `NULL` | `[1.0, 10.0]` | Mean non-NULL `lift_sets.rpe_value` (`ROUND(..., 3)`) |
| `pre_readiness_score` | `REAL` | `NULL` | `[0.0, 10.0]` | Mean `[0, 10]` readiness score across week's `general_pre` annotations |
| `intra_post_pain_flag` | `INTEGER` | `NOT NULL` | `IN (0, 1)` | `1` if intra/post/lift-specific pain maps to `multiplex_layer` in week |

**Illustrative Week 5 Row (`W5_deadlift`)**:
- `layer_week_id = 'W5_deadlift'`, `program_week = 5`, `multiplex_layer = 'deadlift'`, `week_start_date = '2026-11-02'`, `week_end_date = '2026-11-08'`, `session_count = 1` (from L395 `Hiper extension unilateral bw` on `2026-11-04`), `layer_status = 'omitted_pain_adaptation'`, `top_set_e1rm_kg = NULL`, `peak_load_kg = NULL`, `intra_post_pain_flag = 1`.

---

### 4.9 `multiplex_cross_layer_edges` (`data/processed/multiplex_cross_layer_edges.csv`)
Intra-layer weekly progression edges ($w \to w+1$) and inter-layer cross-lift coupling edges within week $w$.

| Column | SQLite Type | Nullability | Constraints / Domain | Description |
| :--- | :--- | :--- | :--- | :--- |
| `edge_id` | `TEXT` | `NOT NULL` | `PRIMARY KEY` | e.g. `E_INTRA_W1_W2_squat`, `E_INTER_W5_squat_deadlift` |
| `edge_kind` | `TEXT` | `NOT NULL` | `IN ('intra_layer_transition', 'inter_layer_coupling')` | Edge type |
| `program_week_from` | `INTEGER` | `NOT NULL` | `>= 1` | Source week |
| `program_week_to` | `INTEGER` | `NOT NULL` | `>= program_week_from` | Target week (`from + 1` for intra, `from` for inter) |
| `layer_from` | `TEXT` | `NOT NULL` | `IN ('squat', 'bench', 'deadlift')` | Source layer; composite FK `(program_week_from, layer_from)` |
| `layer_to` | `TEXT` | `NOT NULL` | `IN ('squat', 'bench', 'deadlift')` | Target layer; composite FK `(program_week_to, layer_to)` |
| `delta_sets` | `INTEGER` | `NULL` | — | `to.total_working_sets - from.total_working_sets` (intra only; `NULL` for inter) |
| `delta_tonnage_kg` | `REAL` | `NULL` | — | `ROUND(to.total_tonnage_kg - from.total_tonnage_kg, 2)` (intra only; `NULL` for inter) |
| `delta_top_e1rm_kg` | `REAL` | `NULL` | — | `ROUND(to.top_set_e1rm_kg - from.top_set_e1rm_kg, 2)` if both non-NULL, else `NULL` |
| `coupling_mechanism` | `TEXT` | `NOT NULL` | `IN ('weekly_plan_progression', 'shared_systemic_fatigue', 'lumbar_posterior_chain_pain', 'shoulder_pec_coupling', 'empirical_state_correlation')` | Structural transition or cross-layer mechanism |
| `coupling_strength` | `REAL` | `NULL` | `[0.0, 1.0]` | `to.specificity_share` (intra) or normalized weighted transfer share (inter) |

**Concrete Edge Examples**:
- `E_INTRA_W1_W2_squat`: `edge_kind = 'intra_layer_transition'`, `program_week_from = 1`, `program_week_to = 2`, `layer_from = 'squat'`, `layer_to = 'squat'`, `coupling_mechanism = 'weekly_plan_progression'`.
- `E_INTER_W5_squat_deadlift`: `edge_kind = 'inter_layer_coupling'`, `program_week_from = 5`, `program_week_to = 5`, `layer_from = 'squat'`, `layer_to = 'deadlift'`, `delta_sets = NULL`, `delta_tonnage_kg = NULL`, `delta_top_e1rm_kg = NULL`, `coupling_mechanism = 'lumbar_posterior_chain_pain'`.
