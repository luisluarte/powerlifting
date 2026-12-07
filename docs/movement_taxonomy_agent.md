# Movement Taxonomy & Normalization Subagent Playbook (`docs/movement_taxonomy_agent.md`)

This document specifies **Objective 3** of the WhatsApp powerlifting log extraction pipeline: a deterministic, repeatable subagent protocol for orthographic repair, alias unification, participant-specific movement disambiguation, and canonical lexicon generation. It is self-contained so it can serve both as the `/teamwork` board brief for the `lexicon-normalizer` worker on `data/chat.txt` and as a reusable `invoke_subagent` specification on future chat exports.

---

## 1. Role, Scope & Disjoint Ownership

- **Worker / Subagent Role**: `lexicon-normalizer`
- **Relevant Project Skill**: `.agents/skills/powerlifting-movement-taxonomy/SKILL.md`
- **MCP Verification Tool**: `check_lexicon_coverage` in `.agents/mcp/powerlifting_log_mcp.py` (`powerlifting-log-mcp`)
- **Read Scope**:
  - `data/chat.txt` (strictly read-only; SHA-256 `403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf`, 429 lines, 18,528 bytes)
  - `docs/workflow.md`, `docs/schema.md`, `docs/extraction_rules.md`, `docs/movement_taxonomy_agent.md`
- **Disjoint Write Ownership**:
  - `data/lexicon/**` (`data/lexicon/movement_taxonomy.json`, `data/lexicon/alias_lookup.csv`, `data/lexicon/participant_pii_map.json`)
  - `scripts/normalize_movements.*`
- **Prohibited Writes**: Do NOT touch `data/chat.txt`, `docs/*.md`, `data/powerlifting.sqlite`, `data/processed/**`, `data/replication_run_b/**`, `data/validation/**`, `figures/**`, or parent `../.agents/`.

### Invocation Modes

1. **`/teamwork` Worker Mode (`lexicon-normalizer`)**: Runs in Stage 1 before `pipeline-extractor` and `blind-replicator`. Reads `data/chat.txt` (filtering to `P_ATHLETE` training logs/fragments/intent per [`docs/extraction_rules.md`](./extraction_rules.md)), repairs and clusters all exercise surface forms, and writes the frozen lexicon artifacts under `data/lexicon/`.
2. **Standalone `invoke_subagent` Mode (Future Chat Exports)**: Accepts `{chat_path, participant_pii_map_path?, existing_taxonomy_path?}` as input. Applies the exact deterministic preprocessing, orthographic repair, and contextual disambiguation pipeline below; extends `movement_taxonomy.json` and `alias_lookup.csv` only if genuinely novel movements appear, and halts if any surface fails coverage or violates [`docs/schema.md`](./schema.md) enums.

---

## 2. Deterministic Text Preprocessing Pipeline

Every raw movement header or inline exercise prefix extracted from `P_ATHLETE` training messages MUST pass through the following ordered, idempotent normalization stages before lookup:

| Stage | Operation | Deterministic Rule | Concrete `data/chat.txt` Example |
| :--- | :--- | :--- | :--- |
| **1. Wrapper Stripping** | Remove leading log-section labels and trailing punctuation | Strip leading `Entreno:` (case-insensitive) and trailing `:` on headers; strip trailing whitespace | `Entreno: conve 245x5@7` (L145) $\to$ `conve`; `Squat:` (L380) $\to$ `Squat` |
| **2. Unicode & Quote Folding** | Normalize apostrophes and diacritics | Convert `’` (`U+2019`), `‘` (`U+2018`), `'` (`U+0027`) to ASCII empty string inside plural/possessive English tokens (`fly's` / `fly’s` $\to$ `flys`); apply Unicode NFD decomposition + strip combining marks (`\p{Mn}`); lowercase ASCII | `Rear delt fly’s` (L171) $\to$ `rear delt flys` |
| **3. Glued Token Boundary Repair** | Split movement surface from glued set/rep/RPE expression | Insert a single space before `(\d+\s*[xX]\s*[@\d])` when immediately preceded by `[a-z]` without whitespace | `Cuad ext3x@10 95 kg (12,11,10)` (L148, L326) $\to$ `cuad ext` + `3x@10 95 kg (12,11,10)` |
| **4. Whitespace Collapse** | Canonicalize internal spaces | Replace multiple spaces/tabs with a single ASCII space and trim ends | `Ext de rodilla ` (L184, L357) $\to$ `ext de rodilla` |
| **5. Modifier Extraction** | Separate execution/equipment/laterality modifiers from base movement token | Extract modifiers into structured attributes (`equipment_modifier`, `is_unilateral`, `load_semantics`) rather than discarding them; distinguish **inherent movement modifiers** from **per-prescription modifiers** | `Sumo beltless` (L137) $\to$ base `sumo` + `equipment_modifier='beltless'`; `170 3x5@6 beltless` (L333) $\to$ base `competition_squat` + `equipment_modifier='beltless'` on that prescription row only; `Banca 2ct` (L190) $\to$ `equipment_modifier='2ct'`; `Banca feet up` (L381) $\to$ `equipment_modifier='feet_up'`; `Close grip larsen` (L342) $\to$ `equipment_modifier='larsen'`; `Hiper extension unilateral bw` (L395) $\to$ `is_unilateral=1`, `load_semantics='bodyweight'`; `70kg x10 ... cada pata` (L372) $\to$ `load_semantics='per_leg'` |
| **6. Orthographic Repair** | Apply deterministic typo table before alias matching | Rewrite known participant typos in normalized surface strings and subjective section headers | `esquio de pie` (L373) $\to$ `isquio de pie`; `sensaxiones` (L149, L327) $\to$ `sensaciones` (subjective header only) |

### Modifier Handling Rules (Critical for Run A vs Run B Concordance)

1. **Per-Prescription `beltless` Scoping**: When `beltless` appears inside a prescription line (`170 3x5@6 beltless` on L333, `170x5 + 120 3x5 beltless` on L380), `equipment_modifier = 'beltless'` applies to that prescription row (on L380, `120 3x5 beltless` gets `'beltless'` while `170x5` stays `NULL`; on L333, `170 3x5@6 beltless` gets `'beltless'` while `210x5@7.5` on L332 stays `NULL`). When `beltless` appears in the movement header (`Sumo beltless` L137, L176, L304, L350), all prescriptions under that header inherit `equipment_modifier = 'beltless'`.
2. **Variant-Defining Equipment Modifiers**: The tokens `2ct`, `feet up`, `larsen`, `neutro`, and `agarre neutro y cerrado` select distinct canonical IDs (`two_count_pause_bench_press`, `feet_up_bench_press`, `close_grip_larsen_bench_press`, `lat_pulldown_neutral`, `lat_pulldown_neutral_close`) AND populate `equipment_modifier` with `'2ct'`, `'feet_up'`, `'larsen'`, `'neutral_grip'`, and `'neutral_close_grip'` respectively.
3. **Bodyweight / Laterality Tokens**: `bw` (`Dominadas 3xbw`, `Hiper extension unilateral bw`, `Chin up ... + bw 2x8`), `each arm` (`40lbs each arm`), and `cada pata` (`100kg x8 cada pata`) drive `load_semantics` (`'bodyweight'`, `'per_hand'`, `'per_leg'`) and `is_unilateral` without altering the base canonical ID.

---

## 3. Orthographic Error Repairs & Synonym Unification Rules

### 3.1 Orthographic Repairs

| Raw Token (`data/chat.txt`) | Line(s) | Normalized / Repaired Token | Target Outcome | Repair Rationale |
| :--- | :--- | :--- | :--- | :--- |
| `Esquio de pie` | L373 | `isquio de pie` | `standing_leg_curl` | Vowel substitution (`E` for `I`) on Spanish abbreviation *isquiosurales* (`Isquio de pie` on L147, L325); identical load range (20–30 kg) and Friday deadlift-day slot |
| `Sensaxiones post:` | L149, L327 | `sensaciones post:` | Subjective `general_post` header | Consonant typo (`x` adjacent to `c` on QWERTY) in Friday post-session template; prevents false movement parsing |
| `Rear delt fly’s` | L171 | `rear delt flys` | `rear_delt_fly` | Smart apostrophe normalization (`U+2019` stripped) |
| `Cuad ext3x@10` | L148, L326 | `cuad ext` + `3x@10` | `leg_extension_bilateral` | Missing space before prescription token `3x@10` |
| `Discos de 10 e sets @10` | L164 | `sets = 3` (prescription) | `lateral_raise` | Keyboard-adjacent `e` for `3` (corroborated by L287 `Discos de 10 3 sets @10`); handled in prescription parser with `parse_warning_flag = 'char_typo_inferred_sets'` |
| `Bicep` / `Biceps` | L172, L198, L288, L390 | `biceps` vs `bicep polea` | `biceps_curl` vs `cable_biceps_curl` | Singular/plural unification for free-weight `Biceps` (`biceps_curl`, `is_unilateral=0`) while preserving equipment distinction when `polea` is present (`Bicep polea` $\to$ `cable_biceps_curl`, `is_unilateral=1` from `each arm`) |

### 3.2 Synonym Clusters vs. Explicit Variant Distinctions

The normalizer MUST collapse pure orthographic/abbreviated synonyms into one `canonical_movement_id`, while preserving biomechanically or equipment-distinct variations under separate `canonical_movement_id` rows sharing a `movement_category`:

- **Collapsed Synonym Clusters (Same `canonical_movement_id`)**:
  - `{Squat, Squat:, SQ}` $\to$ `competition_squat` *(Note: `Squat` appears on L108, L153, L331; `Squat:` on L380; `SQ` in readiness/notes on L330 `comodo en SQ` and coach demos L23/L25/L31/L35)*
  - `{Bp, Bench, Comp Bench}` $\to$ `competition_bench_press` *(L121 `Bp`, L156/L281 `Bench`, L334 `Comp Bench`)*
  - `{banca mid grip, Agarre medio, Banca agarre medio}` $\to$ `medium_grip_bench_press` *(L130, L178, L293, L340, L386)*
  - `{Ext de rodilla, Extension de rodilla, Cuad ext}` $\to$ `leg_extension_bilateral` *(L140/L184/L310/L357, L375/L399, L148/L326)*
  - `{Ext de rodilla unilateral, Extension de rodilla unilateral}` $\to$ `leg_extension_unilateral` *(L139/L182/L308/L355, L397)*
  - `{Hack sq, Hack squat}` $\to$ `hack_squat` *(L138, L180/L306/L353/L394)*
  - `{Vuelos laterales, Elev laterales}` $\to$ `lateral_raise` *(L163/L286, L319)*
  - `{conve, Conve}` $\to$ `competition_deadlift` *(L145/L323, L369)*
  - `{Isquio de pie, Esquio de pie}` $\to$ `standing_leg_curl` *(L147/L325, L373)*
  - `{Pull up, Dominadas}` $\to$ `pull_up` *(L365, L388 — English and Spanish terms for pronated bodyweight pull-up, `default_load_semantics = 'bodyweight'`)*

- **Grouped by `movement_category` (Kept Distinct in `canonical_movement_id`)**:
  - **Vertical Pulls (`movement_category = 'vertical_pull'`)**:
    - `Chin up` (L131, L169) $\to$ `chin_up` (distinct supinated grip and weighted `added_to_bw` loading `10kg`, `20kg`, `15kg`, vs pronated `pull_up`).
    - `Pull up` / `Dominadas` (L365, L388) $\to$ `pull_up` (`bodyweight`).
    - `Jalon al pecho` variants split strictly by specified grip so grip progressions remain distinguishable:
      - `Jalon al pecho neutro` (L194) $\to$ `lat_pulldown_neutral` (`equipment_modifier = 'neutral_grip'`)
      - `Jalon al pecho agarre neutro y cerrado` (L295) $\to$ `lat_pulldown_neutral_close` (`equipment_modifier = 'neutral_close_grip'`)
      - `Jalon al pecho` (L344) $\to$ `lat_pulldown_unspecified` (`equipment_modifier = NULL`)
  - **Horizontal Pulls (`movement_category = 'horizontal_pull'`)**:
    - `Remo en polea` (L170, L196, L297, L389) $\to$ `cable_row` vs `Remo con barra` (L346) $\to$ `barbell_row` (`layer_transfer_weight = 0.25` vs `0.35` to `deadlift` due to unsupported spinal/hip hinge demand).
  - **Elbow Flexion (`movement_category = 'elbow_flexion'`)**:
    - `Biceps` (L172, L288, L390) $\to$ `biceps_curl` vs `Bicep polea` (L198) $\to$ `cable_biceps_curl`.
  - **Leg Extension Laterality (`movement_category = 'quad_isolation'`)**:
    - `Ext de rodilla` / `Extension de rodilla` / `Cuad ext` $\to$ `leg_extension_bilateral` (`is_unilateral = 0`, `default_load_semantics = 'total_barbell'`) vs `Ext de rodilla unilateral` / `Extension de rodilla unilateral` $\to$ `leg_extension_unilateral` (`is_unilateral = 1`, `default_load_semantics = 'per_leg'`).

---

## 4. Participant-Specific Contextual Disambiguation Rules

The subagent MUST learn and apply athlete-specific semantic bindings observed in `data/chat.txt` rather than relying on generic dictionary defaults:

1. **Intent-to-Session Deadlift Binding (`Conve` = `competition_deadlift`)**:
   - **Evidence**: On `2026-10-30`, `P_ATHLETE` sends L366 (`Hoy comp dl 🫪`) at 11:47 AM, followed at 4:41 PM by L367–369 (`30-10 ... Conve 255kg x5@7 225 3x5 @6`). Across Weeks 1, 3, and 4 (`09-10` L145, `23-10` L323, `30-10` L369), `conve`/`Conve` occupies the Friday primary hinge slot at 245–255 kg, whereas `Sumo beltless` (L137, L176, L304, L350) occupies the Wednesday secondary slot at 200–220 kg.
   - **Rule**: Map `conve` / `Conve` $\to$ `competition_deadlift` (`movement_type = 'competition_lift'`, `primary_multiplex_layer = 'deadlift'`), and `Sumo beltless` $\to$ `sumo_deadlift` (`movement_type = 'close_variation'`, `equipment_modifier = 'beltless'`).

2. **Load- and Microcycle-Slot Disambiguation (`Agarre medio` = `medium_grip_bench_press`)**:
   - **Evidence**: Standalone `Agarre medio` appears on L178 (`14-10`, `120 4x6@6`), L293 (`20-10`, `120 3x5 @6`), and L340 (`27-10`, `130x5 @7.5 120 2x5@6`). Its load (120–130 kg), rep range (5–6), and Tuesday/early-week slot match explicit `banca mid grip 120kg 3x5` (L130, `06-10`) and `Banca agarre medio 120kg 3x5@6` (L386, `03-11`).
   - **Rule**: Disambiguate `Agarre medio` $\to$ `medium_grip_bench_press` (`close_variation`, `primary_multiplex_layer = 'bench'`).

3. **Headless Prescription Inference (`200x5@7` + `170 3x5` on L279–280 = `competition_squat`)**:
   - **Evidence**: Session `19-10` (`Dia 1 semana 3`, L276–290) omits the movement header before `200x5@7` / `170 3x5`, immediately followed by `Bench` (L281), `Close grip` (L284), `Vuelos laterales` (L286), `Biceps` (L288), and `Intra y Post: la squat se siente mejor, sin molestias post squat` (L290). Compare Week 2 Day 1 (`12-10`, L151–155): `Squat 190x5@7 / 170 3x5` followed by `Bench`.
   - **Rule**: Resolve headless L279–280 $\to$ `competition_squat`, setting `raw_movement_text = '[headless]'` (matching [`docs/extraction_rules.md`](./extraction_rules.md) and [`docs/schema.md`](./schema.md)), `movement_inferred_from_context = 1`, and `parse_warning_flag = 'headless_movement_inferred'`.

4. **Pre-Session Readiness `Air sq` vs. Logged `Squat`**:
   - **Evidence**: `Air sq bien` (L144), `air squat tensas` (L303), and `air squat bien 7/10` (L368) appear inside `Sensaciones previas:` / `Previas:` sections (mirroring `P_COACH`/`P_RESEARCHER` warmup readiness instructions L38, L110–111), with no load or working-set prescription.
   - **Rule**: Do NOT classify `Air sq` / `air squat` as `lift_entries` or add it to `movements_lexicon`. Route it to `subjective_annotations` (`scope_type = 'general_pre'`, `dimension = 'readiness'`, `linked_multiplex_layer = 'squat'`).

5. **Subjective Note Movement Mentions vs. Standalone Mobility Entries**:
   - **Evidence**: L132 `Lu raises` stands alone inside `Entreno:` as an unloaded mobility/warmup exercise $\to$ emit a `lift_entries` row (`canonical_movement_id = 'lu_raise'`, `movement_type = 'mobility'`, `load_semantics = 'unloaded'`, `parse_warning_flag = 'unloaded_no_prescription'`, 0 `lift_sets` rows). Conversely, L133 `(lu raises, rot de hombro con bandita pre bp )` appears inside `Sensaciones post:` explaining why shoulder pain resolved $\to$ stays inside `subjective_annotations` and MUST NOT generate phantom `lift_entries` rows.

6. **Unilateral Standing Leg Curl Default Semantics (`standing_leg_curl`)**:
   - **Evidence**: `Isquio de pie` (L147, L325) and `Esquio de pie` (L373) represent the participant's single-leg standing hamstring curl machine (`is_unilateral = 1`).
   - **Rule**: Even when `cada pata` or `unilateral` is omitted from the surface string, `default_load_semantics = 'per_leg'` applies so Run A and Run B compute identical `weight_kg_equivalent` (`20.0` or `30.0`) and bilateral exposure tonnage (`2 * weight_kg_equivalent * reps`).

---

## 5. Complete Canonical Movement Classification Table (All 30 Canonical IDs)

Every movement entry in `data/chat.txt` MUST map to exactly one of the 30 canonical rows below. Columns match `movements_lexicon` (plus `equipment_modifier` and `raw_surface_examples` for `alias_lookup.csv`):

| `canonical_movement_id` | `movement_type` | `movement_category` | `primary_multiplex_layer` | `secondary_multiplex_layer` | `layer_transfer_weight` | `is_unilateral` | `default_load_semantics` | `equipment_modifier` | Raw Surface Forms (`data/chat.txt`) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `competition_squat` | `competition_lift` | `squat_pattern` | `squat` | `NULL` | `0.0` | `0` | `total_barbell` | `NULL` (`'beltless'` on L333/L380) | `Squat` (L108, L153, L331), `Squat:` (L380), headless L279–280; (`SQ` in L330/demos) |
| `hack_squat` | `accessory` | `squat_pattern` | `squat` | `NULL` | `0.0` | `0` | `total_barbell` | `NULL` | `Hack sq` (L138), `Hack squat` (L180, L306, L353, L394) |
| `belt_squat` | `accessory` | `squat_pattern` | `squat` | `deadlift` | `0.2` | `0` | `total_barbell` | `NULL` | `Belt squat` (L146, L324) |
| `bulgarian_split_squat` | `accessory` | `squat_pattern` | `squat` | `deadlift` | `0.2` | `1` | `per_leg` | `NULL` | `Bulgaras` (L371) |
| `leg_extension_bilateral` | `isolation` | `quad_isolation` | `squat` | `NULL` | `0.0` | `0` | `total_barbell` | `NULL` | `Ext de rodilla` (L140, L184, L310, L357), `Extension de rodilla` (L375, L399), `Cuad ext` (L148, L326) |
| `leg_extension_unilateral` | `isolation` | `quad_isolation` | `squat` | `NULL` | `0.0` | `1` | `per_leg` | `NULL` | `Ext de rodilla unilateral` (L139, L182, L308, L355), `Extension de rodilla unilateral` (L397) |
| `competition_bench_press` | `competition_lift` | `horizontal_press` | `bench` | `NULL` | `0.0` | `0` | `total_barbell` | `NULL` | `Bp` (L121), `Bench` (L156, L281), `Comp Bench` (L334) |
| `medium_grip_bench_press` | `close_variation` | `horizontal_press` | `bench` | `NULL` | `0.0` | `0` | `total_barbell` | `NULL` | `banca mid grip` (L130), `Agarre medio` (L178, L293, L340), `Banca agarre medio` (L386) |
| `close_grip_bench_press` | `close_variation` | `horizontal_press` | `bench` | `NULL` | `0.0` | `0` | `total_barbell` | `NULL` | `Close grip` (L160, L284) |
| `close_grip_larsen_bench_press` | `close_variation` | `horizontal_press` | `bench` | `NULL` | `0.0` | `0` | `total_barbell` | `'larsen'` | `Close grip larsen` (L342, L387) |
| `two_count_pause_bench_press` | `close_variation` | `horizontal_press` | `bench` | `NULL` | `0.0` | `0` | `total_barbell` | `'2ct'` | `Banca 2ct` (L190, L315, L361) |
| `feet_up_bench_press` | `close_variation` | `horizontal_press` | `bench` | `NULL` | `0.0` | `0` | `total_barbell` | `'feet_up'` | `Banca feet up` (L381) |
| `incline_dumbbell_press` | `accessory` | `horizontal_press` | `bench` | `NULL` | `0.0` | `0` | `per_hand` | `NULL` | `Inclinado con mancuernas` (L192, L317, L363) |
| `lateral_raise` | `isolation` | `shoulder_isolation` | `bench` | `NULL` | `0.0` | `0` | `per_hand` | `NULL` | `Vuelos laterales` (L163, L286), `Elev laterales` (L319) |
| `lu_raise` | `mobility` | `mobility_warmup` | `bench` | `NULL` | `0.0` | `0` | `unloaded` | `NULL` | `Lu raises` (L132) |
| `rear_delt_fly` | `isolation` | `shoulder_isolation` | `bench` | `NULL` | `0.0` | `0` | `unspecified` | `NULL` | `Rear delt fly’s` (L171) |
| `face_pull` | `isolation` | `shoulder_isolation` | `bench` | `NULL` | `0.0` | `0` | `unspecified` | `NULL` | `Face pull` (L299) |
| `biceps_curl` | `isolation` | `elbow_flexion` | `bench` | `NULL` | `0.0` | `0` | `per_hand` | `NULL` | `Biceps` (L288 with `16kg`; `unspecified` on L172, L390 when load omitted) |
| `cable_biceps_curl` | `isolation` | `elbow_flexion` | `bench` | `NULL` | `0.0` | `1` | `per_hand` | `NULL` | `Bicep polea` (L198, `40lbs each arm`) |
| `chin_up` | `accessory` | `vertical_pull` | `bench` | `deadlift` | `0.2` | `0` | `added_to_bw` | `NULL` | `Chin up` (L131, L169; `+ bw` token overrides row `load_semantics='bodyweight'`) |
| `pull_up` | `accessory` | `vertical_pull` | `bench` | `deadlift` | `0.2` | `0` | `bodyweight` | `NULL` | `Pull up` (L365), `Dominadas` (L388) |
| `lat_pulldown_neutral` | `accessory` | `vertical_pull` | `bench` | `deadlift` | `0.2` | `0` | `total_barbell` | `'neutral_grip'` | `Jalon al pecho neutro` (L194) |
| `lat_pulldown_neutral_close` | `accessory` | `vertical_pull` | `bench` | `deadlift` | `0.2` | `0` | `total_barbell` | `'neutral_close_grip'` | `Jalon al pecho agarre neutro y cerrado` (L295) |
| `lat_pulldown_unspecified` | `accessory` | `vertical_pull` | `bench` | `deadlift` | `0.2` | `0` | `total_barbell` | `NULL` | `Jalon al pecho` (L344) |
| `cable_row` | `accessory` | `horizontal_pull` | `bench` | `deadlift` | `0.25` | `0` | `total_barbell` | `NULL` | `Remo en polea` (L170, L196, L297, L389) |
| `barbell_row` | `accessory` | `horizontal_pull` | `bench` | `deadlift` | `0.35` | `0` | `total_barbell` | `NULL` | `Remo con barra` (L346) |
| `competition_deadlift` | `competition_lift` | `hinge_pattern` | `deadlift` | `squat` | `0.25` | `0` | `total_barbell` | `NULL` | `conve` (L145, L323), `Conve` (L369) |
| `sumo_deadlift` | `close_variation` | `hinge_pattern` | `deadlift` | `squat` | `0.25` | `0` | `total_barbell` | `'beltless'` | `Sumo beltless` (L137, L176, L304, L350) |
| `standing_leg_curl` | `isolation` | `hamstring_isolation` | `deadlift` | `squat` | `0.15` | `1` | `per_leg` | `NULL` | `Isquio de pie` (L147, L325), `Esquio de pie` (L373) |
| `unilateral_back_extension` | `accessory` | `posterior_chain_accessory` | `deadlift` | `squat` | `0.2` | `1` | `bodyweight` | `NULL` | `Hiper extension unilateral bw` (L395) |

---

## 6. Output Contracts (`data/lexicon/*`)

`lexicon-normalizer` MUST emit the following three deterministic files under `data/lexicon/`:

### 6.1 `data/lexicon/movement_taxonomy.json`

- **Encoding & Formatting**: UTF-8 JSON with `sort_keys=True`, `indent=2`, and trailing newline (`\n`).
- **Top-Level Structure**:
  - `schema_version`: `"1.0.0"`
  - `source_chat_sha256`: `"403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf"`
  - `movements`: JSON object keyed alphabetically by `canonical_movement_id` (30 keys). Each entry contains:
    - `movement_type`: enum from `movements_lexicon.movement_type`
    - `movement_category`: enum from `movements_lexicon.movement_category`
    - `primary_multiplex_layer`: `'squat' | 'bench' | 'deadlift'`
    - `secondary_multiplex_layer`: `'squat' | 'bench' | 'deadlift' | null`
    - `layer_transfer_weight`: float in `[0.0, 1.0]`
    - `is_unilateral`: integer `0` or `1`
    - `default_load_semantics`: enum from `movements_lexicon.default_load_semantics`
    - `default_equipment_modifier`: string or `null`
    - `evidence_lines`: sorted list of integer line numbers in `data/chat.txt` where the movement appears

```json
{
  "movements": {
    "competition_deadlift": {
      "default_equipment_modifier": null,
      "default_load_semantics": "total_barbell",
      "evidence_lines": [145, 323, 366, 369],
      "is_unilateral": 0,
      "layer_transfer_weight": 0.25,
      "movement_category": "hinge_pattern",
      "movement_type": "competition_lift",
      "primary_multiplex_layer": "deadlift",
      "secondary_multiplex_layer": "squat"
    }
  },
  "schema_version": "1.0.0",
  "source_chat_sha256": "403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf"
}
```

### 6.2 `data/lexicon/alias_lookup.csv`

- **Encoding & Format**: UTF-8, RFC 4180 CSV with LF line endings (`\n`), sorted deterministically by `(canonical_movement_id, normalized_surface)`.
- **Exact Header**:
  ```csv
  normalized_surface,raw_surface_examples,canonical_movement_id,equipment_modifier,resolution_rule,evidence_lines
  ```
- **Column Semantics**:
  - `normalized_surface`: Output of Section 2 preprocessing (e.g., `isquio de pie`, `rear delt flys`, `cuad ext`, `agarre medio`, `__headless_w3_d1__`).
  - `raw_surface_examples`: Pipe-delimited (`|`) verbatim surfaces from `data/chat.txt` (e.g., `Isquio de pie|Esquio de pie`).
  - `canonical_movement_id`: Foreign key into `movement_taxonomy.json`.
  - `equipment_modifier`: Modifier implied by the surface (`beltless`, `2ct`, `larsen`, `feet_up`, `neutral_grip`, `neutral_close_grip`), or empty `""` if `NULL`.
  - `resolution_rule`: One of `exact_canonical`, `synonym_cluster`, `orthographic_repair`, `participant_intent_binding`, `slot_load_disambiguation`, `headless_context_inference`.
  - `evidence_lines`: Pipe-delimited sorted line numbers (e.g., `147|325|373`).

### 6.3 `data/lexicon/participant_pii_map.json`

- Isolated from `data/processed/` and `data/powerlifting.sqlite` so analytical exports contain zero raw participant names.
- **Exact Mapping**:
  ```json
  {
    "participants": {
      "Luis Luarte": {
        "is_tracked_athlete": 0,
        "participant_token": "P_COACH",
        "role": "coach"
      },
      "Nashiet": {
        "is_tracked_athlete": 0,
        "participant_token": "P_RESEARCHER",
        "role": "researcher"
      },
      "SYSTEM": {
        "is_tracked_athlete": 0,
        "participant_token": "P_SYSTEM",
        "role": "system"
      },
      "Tú": {
        "is_tracked_athlete": 1,
        "participant_token": "P_ATHLETE",
        "role": "athlete"
      }
    },
    "schema_version": "1.0.0"
  }
  ```

---

## 7. Validation Gate (100% Coverage Requirement)

Before `lexicon-normalizer` posts `[done]`, ALL four checks MUST pass with zero warnings:

1. **Zero Unmapped Surfaces**: Run the MCP tool `check_lexicon_coverage(taxonomy_json, alias_csv, raw_surfaces)` (or equivalent script assertion inside `scripts/normalize_movements.*`) over the complete list of raw movement surfaces extracted from all `P_ATHLETE` `training_log` / `training_fragment` messages in `data/chat.txt`. Assert `unmapped_surfaces == []` (`0` unmapped surfaces, 100% coverage).
2. **Enum & Schema Validity**: Every row in `movement_taxonomy.json` satisfies all `CHECK` constraints in `movements_lexicon` ([`docs/schema.md`](./schema.md)), every `primary_multiplex_layer` is in `{'squat', 'bench', 'deadlift'}`, and `len(movements) == 30`.
3. **Deterministic Serialization**: Re-running `scripts/normalize_movements.*` produces identical SHA-256 checksums for `movement_taxonomy.json`, `alias_lookup.csv`, and `participant_pii_map.json`.
4. **Line-Citation Integrity**: Every `evidence_lines` entry is a valid line index $1 \le \ell \le 429$ in `data/chat.txt` whose text matches the cited raw surface (or intent/headless context).

If `pipeline-extractor`, `blind-replicator`, or `multiplex-verifier` discovers an unmapped surface or an ambiguous modifier binding during Stage 2/3, the defect is routed back to `@lexicon-normalizer`, which updates the rules in `scripts/normalize_movements.*` and regenerates `data/lexicon/*` before downstream workers re-run.
