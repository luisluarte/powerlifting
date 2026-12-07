# Deterministic Extraction Grammar, Timestamp Audit & Subjective Attribution Rules (`docs/extraction_rules.md`)

This specification defines the complete, deterministic parsing rules for translating [`data/chat.txt`](../data/chat.txt) (429 lines, SHA-256 `403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf`) into the 9-table relational database defined in [`docs/schema.md`](schema.md). Both `pipeline-extractor` (Run A) and `blind-replicator` (Run B) MUST implement every rule below identically.

Related specifications:
- Relational storage & 9-table SQLite `STRICT` DDL: [`docs/schema.md`](schema.md)
- Movement normalization & 30-movement canonical lexicon: [`docs/movement_taxonomy_agent.md`](movement_taxonomy_agent.md)
- Multiplex projection, sufficiency & replicability gates: [`docs/multiplex_sufficiency_and_replicability.md`](multiplex_sufficiency_and_replicability.md)
- Master orchestration & disjoint file ownership: [`docs/workflow.md`](workflow.md)

---

## 1. Envelope Parsing & Multi-Line Stitching

### 1.1 Line-by-Line WhatsApp Envelope Regex
Read `data/chat.txt` in UTF-8, preserving exact line numbers (`1..429`). Strip trailing `\r?\n` per line before matching:

- **Line 1 E2E Encryption Preamble**:
  - Line 1 (`Los mensajes y las llamadas están cifrados de extremo a extremo...`) lacks leading `[...]`.
  - Emit `message_id = 'M_0001'`, `line_start = 1`, `line_end = 1`, `whatsapp_timestamp_iso = NULL`, `participant_token = 'P_SYSTEM'`, `message_class = 'system_event'`, `is_extracted_to_log = 0`, `exclusion_reason = 'system_preamble'`.
- **System Event Regex** (lines 2–4):
  ```regex
  ^\[(\d{1,2}/\d{1,2}/\d{2}),\s(\d{1,2}:\d{2}:\d{2}\s[AP]M)\]\s-\s(.*)$
  ```
  - Emits `M_0002`–`M_0004` with `participant_token = 'P_SYSTEM'`, `message_class = 'system_event'`, `is_extracted_to_log = 0`, `exclusion_reason = 'system_event'`.
- **Standard Message Regex**:
  ```regex
  ^\[(\d{1,2}/\d{1,2}/\d{2}),\s(\d{1,2}:\d{2}:\d{2}\s[AP]M)\]\s([^:]+):\s(.*)$
  ```
  - Group 1: `M/D/YY` (US WhatsApp export format; 2-digit year `YY` -> `20YY`).
  - Group 2: `H:MM:SS AM/PM` (12-hour clock -> 24-hour `HH:MM:SS`).
  - Group 3: Raw sender string (resolved via `data/lexicon/participant_pii_map.json`).
  - Group 4: First line of message body.
  - Format `whatsapp_timestamp_iso` as local wall-clock ISO 8601 `YYYY-MM-DDTHH:MM:SS`.

### 1.2 Multi-Line Stitching & Nested Pasted Transcripts
- Any line `i >= 2` that matches NEITHER the System Event Regex NOR the Standard Message Regex is a continuation line.
- Append `"\n" + line` to the immediately preceding message's `raw_text` and update its `line_end = i`.
- **Nested Pasted Transcript Rule (Lines 10–17)**:
  - Lines 11–17 (`27/9/2026, 21:36 - ...` and `27/9/2026, 21:38 - Ignacio: Ola`) are pasted WhatsApp text lacking leading `[...]` brackets.
  - They MUST stitch onto parent message `M_0010` (`line_start = 10, line_end = 17`, emitted by `P_COACH`), never parsed as standalone messages.

### 1.3 Message Inventory Invariant
Running the envelope parser on `data/chat.txt` MUST yield **exactly 224 messages** (`M_0001`..`M_0224`):
- `P_ATHLETE` (`Tú`): `86` messages
- `P_COACH` (`Luis Luarte`): `82` messages
- `P_RESEARCHER` (`Nashiet`): `52` messages
- `P_SYSTEM`: `4` messages (`M_0001` preamble + `M_0002`–`M_0004` system events)

---

## 2. Participant Partitioning, Non-Log Filtering & Special Anchors

### 2.1 Participant Token Mapping
Raw WhatsApp sender names are mapped via `data/lexicon/participant_pii_map.json` and excluded from `data/powerlifting.sqlite` and `data/processed/*.csv`:

| Raw WhatsApp Sender | `participant_token` | `role` | `is_tracked_athlete` | `baseline_bodyweight_kg` |
| :--- | :--- | :--- | :--- | :--- |
| `Tú` | `P_ATHLETE` | `athlete` | `1` | `96.0` (from L61 `Bw : 96.00`) |
| `Luis Luarte` | `P_COACH` | `coach` | `0` | `NULL` |
| `Nashiet` | `P_RESEARCHER` | `researcher` | `0` | `NULL` |
| *(system / preamble)* | `P_SYSTEM` | `system` | `0` | `NULL` |

### 2.2 Non-Log Filtering Rules (`is_extracted_to_log = 0`)
1. **All `P_SYSTEM` messages**:
   - L1 (`M_0001`): `message_class = 'system_event'`, `exclusion_reason = 'system_preamble'`.
   - L2–L4 (`M_0002`–`M_0004`): `message_class = 'system_event'`, `exclusion_reason = 'system_event'`.
2. **All `P_COACH` and `P_RESEARCHER` messages**:
   - Never extracted to `sessions`, `lift_entries`, or `subjective_annotations`.
   - Synthetic syntax demos (`9/27/26` L21 `Nashiet`, L23–37 `Luis Luarte` such as `sq 100x10, sq 300 z10`, `w1 -> fuerte sq`): `message_class = 'synthetic_demo'`, `exclusion_reason = 'synthetic_demo'`.
   - Logging protocol instructions (`9/27/26` L38–39 `Nashiet`, `10/5/26` L110–113 `Luis Luarte` & `Nashiet`): `message_class = 'instruction'`, `exclusion_reason = 'instruction'`.
   - All other `P_COACH` / `P_RESEARCHER` messages: `message_class = 'banter'`, `exclusion_reason = 'non_athlete_sender'`.
3. **`P_ATHLETE` Non-Log Messages**:
   - **Deleted messages**: L187 (`M_0119`), L391 (`M_0194`) matching `^Eliminaste este mensaje\.$` -> `message_class = 'deleted'`, `exclusion_reason = 'deleted_message'`.
   - **Media omitted**: L44 (`<sticker omitido>`), L105 (`<imagen omitida> On it`), L212 (`<sticker omitido>`), L261 (`<imagen omitida>`) containing `<sticker omitido>` or `<imagen omitida>` -> `message_class = 'media_omitted'`, `exclusion_reason = 'media_omitted'`.
   - **Forwarded external notice**: L225–242 (`M_0146`, `[Reenviado] Estimados: ... Comisión Técnica FECHIPO`) -> `message_class = 'forwarded_external'`, `exclusion_reason = 'forwarded_external'`.
   - **Chat / coordination banter**: All remaining conversational `P_ATHLETE` messages lacking lift prescriptions, session headers, anthropometric data, or training intent (e.g., L18, L20, L40–41, L46, L51, L56–57, L64–102, L107, L109, L118, L204–224, L243–275, L402–427) -> `message_class = 'banter'`, `exclusion_reason = 'banter'`.

### 2.3 Special `P_ATHLETE` Extracted Non-Lift Anchors (`is_extracted_to_log = 1`, `exclusion_reason = NULL`)
- **Anthropometric Anchor (L61 / `M_0047`)**:
  - Text: `[9/28/26, 11:43:23 AM] Tú: Bw : 96.00`.
  - Regex: `^Bw\s*:\s*(\d+(?:\.\d+)?)$` (case-insensitive).
  - Classify as `message_class = 'anthropometric'`, `is_extracted_to_log = 1`, `exclusion_reason = NULL`.
  - Populates `participants.baseline_bodyweight_kg = 96.0` for `P_ATHLETE`. Does NOT create a `sessions` row.
- **Pre-Session Training Intent Note (L366 / `M_0190`)**:
  - Text: `[10/30/26, 11:47:33 AM] Tú: Hoy comp dl 🫪`.
  - Classify as `message_class = 'training_intent'`, `is_extracted_to_log = 1`, `exclusion_reason = NULL`.
  - Merged into same-day session `S_18` (`2026-10-30`, L367–377) and emits a `subjective_annotations` row: `scope_type = 'training_intent'`, `linked_entry_id = NULL`, `linked_multiplex_layer = 'deadlift'`, `dimension = 'intent'`, `polarity = 'positive'`, `raw_excerpt = 'Hoy comp dl 🫪'`.
- **Pre-Session `Air sq` Readiness Rule (L144, L303, L368)**:
  - Lines `Air sq bien` (L144), `air squat tensas` (L303), and `air squat bien 7/10` (L368) inside session preambles are readiness warm-up checks, NOT working training sets.
  - They MUST emit `subjective_annotations` (`scope_type = 'general_pre'`, `dimension = 'readiness'`, `linked_multiplex_layer = 'squat'`, `severity_numeric_0_10 = 7.0` on L368) and MUST NOT emit `lift_entries` or `lift_sets` rows.

### 2.4 Same-Evening Fragment Merging (`10/5/26` -> `S_01`)
On `2026-10-05`, `P_ATHLETE` emitted four log/note fragments without explicit `DD-MM` headers across two bursts separated by 91 minutes (interleaved only by coach/researcher meta-discussion on L109–120):
- `M_0094` (L108, `21:43:24`): `Squat 180x5 + 170 2x5` (`message_class = 'training_fragment'`)
- `M_0107` (L121, `23:14:36`): `Bp 140x5 + 120 3x5` (`message_class = 'training_fragment'`)
- `M_0108` (L122, `23:14:56`): `Incomodidad en el hombro` (`message_class = 'training_fragment'`)
- `M_0109` (L123, `23:15:03`): `Tieso como palo` (`message_class = 'training_fragment'`)

**Deterministic Merging Rule**:
- Consecutive `P_ATHLETE` `training_fragment` messages sharing the same WhatsApp calendar date, lacking an explicit `DD-MM` header, and separated by `<= 4` hours (`<= 14400` seconds) merge into a single session (`S_01`).
- `source_message_ids = '["M_0094","M_0107","M_0108","M_0109"]'`.
- `whatsapp_timestamp_iso = '2026-10-05T21:43:24'` (`MIN` over `source_message_ids`).
- `raw_explicit_date = NULL`, `resolved_session_date = '2026-10-05'`, `date_resolution_source = 'whatsapp_timestamp'`, `date_audit_flag = 'merged_evening_messages'`.
- Subjective attribution inside `S_01`:
  - L122 (`Incomodidad en el hombro`) follows `Bp` within 20 seconds and names an upper-body joint -> `scope_type = 'lift_specific'`, `linked_entry_id` = `Bp` entry (`E_0003`), `linked_multiplex_layer = 'bench'`, `dimension = 'pain_discomfort'`, `anatomical_site = 'shoulder'`, `laterality = 'unspecified'`, `polarity = 'negative'`.
  - L123 (`Tieso como palo`) expresses whole-body stiffness -> `scope_type = 'general_post'`, `linked_entry_id = NULL`, `linked_multiplex_layer = 'systemic'`, `dimension = 'stiffness'`, `anatomical_site = 'systemic'`, `laterality = NULL`, `polarity = 'negative'`.

---

## 3. Timestamp Hierarchy & Plausibility Audit Algorithm

Every row in `sessions` MUST preserve both `whatsapp_timestamp_iso` (earliest contributing message timestamp) and `raw_explicit_date` (`DD-MM` verbatim or `NULL`) alongside `resolved_session_date`, `date_resolution_source`, and `date_audit_flag`.

### 3.1 Formal Resolution Rules
Let:
- $d_{\text{wa}}$ = calendar date of `whatsapp_timestamp_iso` (`YYYY-MM-DD`).
- `raw_explicit_date` = first-line header matching `^(\d{2}-\d{2})$` if present, else `NULL`.
- $d_{\text{exp}}$ = parsed `DD-MM` date using the year of $d_{\text{wa}}$.
- $d_{\text{prev}}$ = `resolved_session_date` of the immediately preceding session.

Evaluate in order:

1. **No Explicit `DD-MM` Header (`raw_explicit_date IS NULL`)**:
   - Set `resolved_session_date` = $d_{\text{wa}}$, `date_resolution_source = 'whatsapp_timestamp'`.
   - Applies to `S_01` (`2026-10-05`, `date_audit_flag = 'merged_evening_messages'`).
2. **Explicit `DD-MM` Header Present (`raw_explicit_date IS NOT NULL`)**:
   - **Rule A — Stale Copy-Paste Day Typo (`typo_day_corrected`)**:
     - Condition: $d_{\text{exp}} \le d_{\text{prev}}$ AND $(d_{\text{wa}} - d_{\text{exp}}) \ge 7\text{ days}$ AND no prior session already occupies $d_{\text{wa}}$ AND $d_{\text{wa}}$ lies monotonically after $d_{\text{prev}}$.
     - Action: Set `resolved_session_date` = $d_{\text{wa}}$, `date_resolution_source = 'whatsapp_override_typo'`, `date_audit_flag = 'typo_day_corrected'`.
     - *Concrete case (L302 / `M_0182` -> `S_11`)*: `[10/21/26, 8:42:26 PM] Tú: 14-10` has $d_{\text{exp}} = \text{2026-10-14} \le d_{\text{prev}} = \text{2026-10-20}$ and $d_{\text{wa}} - d_{\text{exp}} = 7$ days $\rightarrow$ resolves to **`2026-10-21`**.
   - **Rule B — Month-Rollover Typo (`typo_month_corrected`)**:
     - Condition: $d_{\text{exp}}.\text{month} = d_{\text{wa}}.\text{month} - 1$ AND $|d_{\text{exp}}.\text{day} - d_{\text{wa}}.\text{day}| \le 1$ AND $d_{\text{prev}}.\text{month} = d_{\text{wa}}.\text{month}$.
     - Action: Construct `YYYY-{d_wa.month:02d}-{d_exp.day:02d}`, set `date_resolution_source = 'whatsapp_override_typo'`, `date_audit_flag = 'typo_month_corrected'`.
     - *Concrete case (L392 / `M_0195` -> `S_21`)*: `[11/4/26, 9:01:09 PM] Tú: 04-10` follows `02-11` (`S_19`) and `03-11` (`S_20`) $\rightarrow$ resolves to **`2026-11-04`**.
   - **Rule C — Valid Explicit Header & Retrospective Batch (`explicit_header`)**:
     - Condition: $d_{\text{exp}} > d_{\text{prev}}$ AND $0 \le (d_{\text{wa}} - d_{\text{exp}}) \le 6\text{ days}$.
     - Action: Set `resolved_session_date` = $d_{\text{exp}}$, `date_resolution_source = 'explicit_header'`.
     - Audit Flag (`retrospective_batch` vs `none`): Set `date_audit_flag = 'retrospective_batch'` **if and only if** $d_{\text{exp}} < d_{\text{wa}}$ AND $\ge 2$ delayed sessions ($d_{\text{exp}} < d_{\text{wa}}$) share the exact same calendar $d_{\text{wa}}$ date. Otherwise set `date_audit_flag = 'none'`.
       - `retrospective_batch` applies strictly to `S_14..S_17` (`26-10`, `27-10`, `28-10`, `29-10` all sent on `2026-10-30` morning, L329–365).
       - Single delayed logs (`S_02` `06-10` sent `10/7` where `S_03` `07-10` was same-day; `S_05` `12-10` sent `10/13`; `S_06` `13-10` sent `10/14` where `S_07` `14-10` was same-day; `S_09` `19-10` sent `10/20` where `S_10` `20-10` was same-day; `S_20` `03-11` sent `11/4` where `S_21` was same-day `2026-11-04`) have only 1 delayed session on their respective $d_{\text{wa}}$ date and therefore receive `date_audit_flag = 'none'`.
3. **Rule D — `program_week` & `program_day_label`**:
   - Compute deterministically from `resolved_session_date` anchored at Monday `2026-10-05`:
     $$\text{program\_week} = \left\lfloor \frac{\text{julianday}(\text{resolved\_session\_date}) - \text{julianday}(\text{'2026-10-05'})}{7} \right\rfloor + 1$$
   - Extract `program_day_label` from line 2 if it matches `^Dia\s+\d+\s+semana\s+\d+$` (case-insensitive), else `NULL` (`'Dia 1 semana 2'` in `S_05`, `'Dia 1 semana 3'` in `S_09`).
   - Also merge same-day `training_intent` message `M_0190` (`Hoy comp dl 🫪`) into `S_18` (`2026-10-30`) so `S_18.source_message_ids = '["M_0190","M_0191"]'` and `S_18.whatsapp_timestamp_iso = '2026-10-30T11:47:33'`.

### 3.2 Complete 21-Session Resolution Table (`S_01`..`S_21`)

| `session_id` | Lines | `source_message_ids` | `whatsapp_timestamp_iso` | `raw_explicit_date` | `resolved_session_date` | `date_resolution_source` | `date_audit_flag` | `program_week` | `program_day_label` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `S_01` | L108, L121–123 | `["M_0094","M_0107","M_0108","M_0109"]` | `2026-10-05T21:43:24` | `NULL` | `2026-10-05` | `whatsapp_timestamp` | `merged_evening_messages` | `1` | `NULL` |
| `S_02` | L127–133 | `["M_0113"]` | `2026-10-07T08:19:46` | `06-10` | `2026-10-06` | `explicit_header` | `none` | `1` | `NULL` |
| `S_03` | L134–141 | `["M_0114"]` | `2026-10-07T21:31:24` | `07-10` | `2026-10-07` | `explicit_header` | `none` | `1` | `NULL` |
| `S_04` | L142–149 | `["M_0115"]` | `2026-10-09T20:02:22` | `09-10` | `2026-10-09` | `explicit_header` | `none` | `1` | `NULL` |
| `S_05` | L150–166 | `["M_0116"]` | `2026-10-13T01:49:59` | `12-10` | `2026-10-12` | `explicit_header` | `none` | `2` | `Dia 1 semana 2` |
| `S_06` | L167–173 | `["M_0117"]` | `2026-10-14T20:57:10` | `13-10` | `2026-10-13` | `explicit_header` | `none` | `2` | `NULL` |
| `S_07` | L174–186 | `["M_0118"]` | `2026-10-14T21:29:12` | `14-10` | `2026-10-14` | `explicit_header` | `none` | `2` | `NULL` |
| `S_08` | L188–199 | `["M_0120"]` | `2026-10-15T15:30:35` | `15-10` | `2026-10-15` | `explicit_header` | `none` | `2` | `NULL` |
| `S_09` | L276–290 | `["M_0180"]` | `2026-10-20T20:34:52` | `19-10` | `2026-10-19` | `explicit_header` | `none` | `3` | `Dia 1 semana 3` |
| `S_10` | L291–301 | `["M_0181"]` | `2026-10-20T20:57:11` | `20-10` | `2026-10-20` | `explicit_header` | `none` | `3` | `NULL` |
| `S_11` | L302–312 | `["M_0182"]` | `2026-10-21T20:42:26` | `14-10` | `2026-10-21` | `whatsapp_override_typo` | `typo_day_corrected` | `3` | `NULL` |
| `S_12` | L313–320 | `["M_0183"]` | `2026-10-22T18:21:47` | `22-10` | `2026-10-22` | `explicit_header` | `none` | `3` | `NULL` |
| `S_13` | L321–327 | `["M_0184"]` | `2026-10-23T21:43:02` | `23-10` | `2026-10-23` | `explicit_header` | `none` | `3` | `NULL` |
| `S_14` | L329–337 | `["M_0186"]` | `2026-10-30T11:38:42` | `26-10` | `2026-10-26` | `explicit_header` | `retrospective_batch` | `4` | `NULL` |
| `S_15` | L338–347 | `["M_0187"]` | `2026-10-30T11:41:40` | `27-10` | `2026-10-27` | `explicit_header` | `retrospective_batch` | `4` | `NULL` |
| `S_16` | L348–359 | `["M_0188"]` | `2026-10-30T11:45:19` | `28-10` | `2026-10-28` | `explicit_header` | `retrospective_batch` | `4` | `NULL` |
| `S_17` | L360–365 | `["M_0189"]` | `2026-10-30T11:46:56` | `29-10` | `2026-10-29` | `explicit_header` | `retrospective_batch` | `4` | `NULL` |
| `S_18` | L366–377 | `["M_0190","M_0191"]` | `2026-10-30T11:47:33` | `30-10` | `2026-10-30` | `explicit_header` | `none` | `4` | `NULL` |
| `S_19` | L378–383 | `["M_0192"]` | `2026-11-02T23:06:26` | `02-11` | `2026-11-02` | `explicit_header` | `none` | `5` | `NULL` |
| `S_20` | L384–390 | `["M_0193"]` | `2026-11-04T19:38:11` | `03-11` | `2026-11-03` | `explicit_header` | `none` | `5` | `NULL` |
| `S_21` | L392–400 | `["M_0195"]` | `2026-11-04T21:01:09` | `04-10` | `2026-11-04` | `whatsapp_override_typo` | `typo_month_corrected` | `5` | `NULL` |

---

## 4. Prescription Parsing Grammar (12 Canonical Forms & Malformed Tokens)

### 4.1 Header-to-Prescription Grouping & Inline Token Splitting
1. **Header-to-Prescription Grouping**:
   - Within a session's exercise body (after stripping the `DD-MM` date header, optional `Dia X semana Y`, `Previas:`/`Sensaciones previas:`, `Air sq ...`, and `Entreno:` prefix), an exercise header line (e.g., `Squat`, `Bench`, `Close grip`) followed by one or more prescription lines (`190x5@7 (menos en vola)`, `170 3x5`) attaches all consecutive prescription lines to the same `exercise_order`, incrementing `prescription_order = 1, 2, ...` until the next movement header or subjective block (`Post:`, `Sensaciones post:`, `Sensaxiones post:`, `Intra y Post:`).
   - Inline exercise + prescription lines (e.g., `Squat: 170x5 + 120 3x5 beltless`, `Sumo beltless 220kg 3x5 @6`, `Cuad ext3x@10 90 kg (11,10,10)`) strip the movement prefix (splitting attached boundaries like `ext3x@10` -> `ext` + `3x@10`) and parse the trailing prescription block.
   - Headless exercise block (L279–280 in `S_09` `Dia 1 semana 3`): `200x5@7\n170 3x5` immediately after `Previas:` and before `Bench` has no explicit movement header; assign `raw_movement_text = '[headless]'`, `movement_inferred_from_context = 1`, `canonical_movement_id = 'competition_squat'`, and `parse_warning_flag = 'headless_movement_inferred'` (corroborated by L290 `la squat se siente mejor`).
2. **Inline Compound Splitting**:
   - Split on `+` (e.g., `180x5 + 170 2x5`, `10kg 2x8 + bw 2x8`), on `,` when separating full prescriptions (e.g., `20 x6@8.5, 15 2x6@8`, `20kg x 10, 25kgx10` — **NOT** inside rep tuples `(12, 12, 11)`, `12,12,10`, or per-set RPE `@8, 9`), and on whitespace between distinct `WxR[@RPE]` tokens (e.g., `120x4@6 125x4@7 130x4@8 120x4@6`, `80x11 80x8 80x9`, `70kg x10 70kg x10 100kg x8 cada pata`).
   - Each resulting atomic prescription emits one `lift_entries` row with incrementing `prescription_order`.

### 4.2 The 12 Canonical Prescription Forms

| Form | Pattern | `data/chat.txt` Examples | Extracted `lift_entries` Values |
| :--- | :--- | :--- | :--- |
| **1** | `Weight SetsxReps [@RPE]` | `170 3x5` (L155), `120 3x5@6` (L159), `170 3x5@6 beltless` (L333) | `sets=3, reps=5, weight_value=170.0` (or `120.0`), `weight_unit='kg'` |
| **2** | `Weight [unit] xReps [@RPE]` (implicit 1 set) | `180x5` (L108), `200x5@7` (L279), `255kg x5@7` (L370) | `sets=1, reps=5` |
| **3** | `P1 + P2` compound `+` chain | `Squat 180x5 + 170 2x5` (L108), `Chin up 10kg 2x8 + bw 2x8` (L131) | Emits 2 `lift_entries` rows (`prescription_order=1, 2`) |
| **4** | Space-separated `WxR[@RPE]` chains | `120x4@6 125x4@7 130x4@8 120x4@6` (L191), `80x11 80x8 80x9` (L195) | Emits 1 row per token (`sets=1`) |
| **5** | `SetsxReps con Weight [unit] [@RPE]` | `4x10 con 150 @7` (L146), `3x10 con 20 @9` (L147) | `sets=4, reps=10, weight_value=150.0` |
| **6** | `SetsxReps Weight [unit]` / `Setsx Tuple Weight` | `3x10 70kg` (L389), `3x 10,10,8 130kg` (L394) | `sets=3, weight=70.0` / `130.0` |
| **7** | Variable rep tuple after `Setsx` or `x` | `80kg 3x@10 (12, 12, 11)` (L140), `3x 12,13,12 @10 80kg` (L185), `35x 12,11,12 @8` (L364), `100kg x 12, 12, 10 @9` (L376), `3x 15, 15, 11 con 20 kg @9` (L325) | `sets=3, reps=NULL, reps_per_set_json='[12,12,11]'` (sets = tuple length when `Setsx` omitted, as in L364, L376) |
| **8** | Target rep range (`R1-R2`) with/without tuple | `80x10-12@10 (12,11,11)` (L170); `100kg 3x8-10 @7` (L387) | With tuple: `sets=3, reps=NULL, reps_per_set_json='[12,11,11]', target_rep_range='10-12'`. Without tuple: `sets=3, reps=NULL, reps_per_set_json=NULL, target_rep_range='8-10'` |
| **9** | Multi-line rep tuple continuation | `Bicep polea 40lbs each arm @10\n12,12,10` (L198–199) | Next line matching `^\d+(?:\s*,\s*\d+)+$` attaches to preceding header -> `sets=3, reps=NULL, reps_per_set_json='[12,12,10]'` |
| **10** | Bodyweight / `added_to_bw` / unloaded / unspecified | `Chin up 10kg 2x8` (L131), `Chin up 20 x6@8.5, 15 2x6@8` (L169); `bw 2x8` (L131), `Dominadas 3xbw 12,10,10 @9` (L388), `Hiper extension unilateral bw\n3x12 @8-9` (L395–396), `Pull up 3x10 @8` (L365); `Lu raises` (L132); `Rear delt fly’s 3x10@10` (L171), `Face pull 3x12,10,10@9` (L300), `Biceps 5 sets @10` (L172), `Biceps 3x15` (L390) | See Section 4.3 below |
| **11** | Unit-suffixed / bilateral-per-limb loads | `40lbs each arm` (L198); `70kg x10 70kg x10 100kg x8 cada pata` (L372) | `lbs -> round(val * 0.45359237, 2)` (`40 lbs -> 18.14 kg`, `load_semantics='per_hand'`); `cada pata` applies `'per_leg'` across all 3 entries on L372 |
| **12** | RPE modifier variants | `@7` (`exact`, `7.0`), `@<6` (`less_than`, `5.5`), `@>6` (`greater_than`, `6.5`), `@8-9` (`range`, `8.5`, `rpe_range_midpoint`), `@8, 9` (L398: `per_set_list`, `8.5`, `rpe_per_set_mean`, exact `[8.0, 9.0]` in `lift_sets`) | Exact numeric scalar + `rpe_modifier` |

### 4.3 Bodyweight, Unloaded & Omitted-Load Disambiguation (Form 10)
1. **Added-to-BW (`load_semantics = 'added_to_bw'`)**:
   - Numeric external loads on `chin_up` (`Chin up 10kg 2x8` L131, `Chin up 20 x6@8.5, 15 2x6@8` L169): `weight_value` = external weight (`10.0`, `20.0`, `15.0`), `weight_unit = 'kg'`, `weight_kg_equivalent = weight_value`, `load_semantics = 'added_to_bw'`.
2. **Bodyweight (`load_semantics = 'bodyweight'`)**:
   - Explicit `bw` tokens (`bw 2x8` L131, `Dominadas 3xbw 12,10,10 @9` L388, `Hiper extension unilateral bw\n3x12 @8-9` L395–396) AND implicit bodyweight `Pull up 3x10 @8` (L365, where `default_load_semantics = 'bodyweight'`):
   - Set `weight_value = 96.0`, `weight_unit = 'bw'`, `weight_kg_equivalent = 96.0`, `load_semantics = 'bodyweight'`.
3. **Unloaded Mobility (`load_semantics = 'unloaded'`)**:
   - `Lu raises` (L132): No prescription and no load -> `sets = NULL, reps = NULL, weight_value = NULL, weight_unit = NULL, weight_kg_equivalent = NULL, load_semantics = 'unloaded', parse_warning_flag = 'unloaded_no_prescription'`.
4. **General Omitted-Load Rule (`load_semantics = 'unspecified'`)**:
   - Any entry with no weight token whose canonical movement is NOT bodyweight (`chin_up`, `pull_up`, `unilateral_back_extension`) and NOT unloaded (`lu_raise`) — specifically `Rear delt fly’s 3x10@10` (L171), `Face pull 3x12,10,10@9` (L300), `Biceps 5 sets @10` (L172), and `Biceps 3x15` (L390) — MUST set `weight_value = NULL, weight_unit = NULL, weight_kg_equivalent = NULL, load_semantics = 'unspecified', parse_warning_flag = 'unspecified_load'`.

### 4.4 Malformed & Special Token Rules
- **Truncated reps (`40x`, L193)**:
  - `Inclinado con mancuernas 40x10@9 40x8@9 40x` -> third token `40x` yields `sets = 1, reps = NULL, weight_value = 40.0, weight_unit = 'kg', weight_kg_equivalent = 40.0, load_semantics = 'per_hand', rpe_value = NULL, rpe_modifier = NULL, parse_warning_flag = 'truncated_reps'`.
- **Keyboard-adjacent set-count typo (`Discos de 10 e sets @10`, L164)**:
  - `e` is immediately adjacent to `3` on QWERTY and corroborated by L287 `Discos de 10 3 sets @10`.
  - Extract `sets = 3, reps = NULL, weight_value = 10.0, weight_unit = 'kg', weight_kg_equivalent = 10.0, load_semantics = 'per_hand', rpe_value = 10.0, rpe_modifier = 'exact', parse_warning_flag = 'char_typo_inferred_sets'`.
- **`X sets` without reps (L172, L287)**:
  - `Biceps 5 sets @10` (L172): `sets = 5, reps = NULL, weight_value = NULL, load_semantics = 'unspecified', rpe_value = 10.0, parse_warning_flag = 'unspecified_load'`.
  - `Discos de 10 3 sets @10` (L287): `sets = 3, reps = NULL, weight_value = 10.0, weight_unit = 'kg', weight_kg_equivalent = 10.0, load_semantics = 'per_hand', rpe_value = 10.0, parse_warning_flag = 'none'`.
- **Uniform tuple normalization (L398)**:
  - On `35kg x 12,12 @8, 9` (L398), all tuple elements equal `12` (`len(set(tuple)) == 1`). Set `sets = 2, reps = 12, reps_per_set_json = NULL, rpe_value = 8.5, rpe_modifier = 'per_set_list', parse_warning_flag = 'rpe_per_set_mean'`, while `lift_sets` emits `set_number = 1 (rpe=8.0)` and `set_number = 2 (rpe=9.0)`.

### 4.5 `equipment_modifier` & `parse_warning_flag` Precedence
- **`equipment_modifier`**:
  - Set `'beltless'` when token `beltless` appears on the entry or prescription (applies ONLY to that prescription row, e.g. `competition_squat` L333/L380 and `sumo_deadlift` L137/L176/L304/L350; L332 `210x5@7.5` and L380 `170x5` stay `equipment_modifier = NULL` when `beltless` appears only on the second prescription).
  - Inherit canonical modifier from `movements_lexicon` / `alias_lookup.csv`: `'2ct'` (`two_count_pause_bench_press`), `'larsen'` (`close_grip_larsen_bench_press`), `'feet_up'` (`feet_up_bench_press`), `'neutral_grip'` (`lat_pulldown_neutral`), `'neutral_close_grip'` (`lat_pulldown_neutral_close`), else `NULL`.
- **`parse_warning_flag` Strict Precedence** (if multiple conditions co-occur on a single `lift_entries` row, emit the highest-priority flag):
  1. `'truncated_reps'` (L193 `40x`)
  2. `'char_typo_inferred_sets'` (L164 `e sets`)
  3. `'headless_movement_inferred'` (L279–280 `200x5@7`, `170 3x5`)
  4. `'unloaded_no_prescription'` (L132 `Lu raises`)
  5. `'unspecified_load'` (L171, L172, L300, L390)
  6. `'rpe_per_set_mean'` (L398 `@8, 9`)
  7. `'rpe_range_midpoint'` (L296, L387, L396 `@8-9`)
  8. `'none'`

---

## 5. Deterministic `lift_sets` Expansion, Tonnage & e1RM Decision Tree

### 5.1 Row Expansion (`lift_entries` -> `lift_sets`)
1. If `sets IS NULL` (`Lu raises` L132): emit **0 rows** in `lift_sets`.
2. If `sets >= 1` and `reps_per_set_json IS NOT NULL`: emit `sets` rows (`set_number = 1..sets`) with `reps = reps_per_set[set_number - 1]`.
3. If `sets >= 1` and `reps IS NOT NULL`: emit `sets` rows (`set_number = 1..sets`) with `reps = entry.reps`.
4. If `sets >= 1` and `reps IS NULL` and `reps_per_set_json IS NULL` (`40x` L193 -> 1 row; `e sets` L164 -> 3 rows; `3 sets` L287 -> 3 rows; `5 sets` L172 -> 5 rows; `3x8-10` L387 -> 3 rows): emit `sets` rows (`set_number = 1..sets`) with `reps = NULL, tonnage_kg = NULL, estimated_1rm_kg = NULL, e1rm_method = 'not_applicable'`.
5. **Per-Set RPE (`rpe_value`)**:
   - If `rpe_modifier = 'per_set_list'` (L398 `@8, 9`): assign exact per-set RPE (`8.0` for `set_number = 1`, `9.0` for `set_number = 2`).
   - Otherwise: copy `entry.rpe_value` to every expanded set row.

### 5.2 Effective Load (`effective_load_kg`) — Strictly MECE
`effective_load_kg` is an intermediate calculation value (not stored as a separate column; `lift_sets.weight_kg_equivalent` preserves the entry's single-unit kg value):

| Condition on `load_semantics` & `weight_kg_equivalent` | `effective_load_kg` | Rationale |
| :--- | :--- | :--- |
| `load_semantics = 'total_barbell'` | `weight_kg_equivalent` | Total system load on barbell/machine |
| `load_semantics = 'bodyweight'` | `weight_kg_equivalent` (`96.0`) | Athlete bodyweight load |
| `load_semantics = 'added_to_bw'` | `96.0 + weight_kg_equivalent` | Bodyweight + external load (`Chin up 10kg` -> `106.0 kg`; `20kg` -> `116.0 kg`) |
| `load_semantics IN ('per_hand', 'per_leg')` | `2.0 * weight_kg_equivalent` | Total bilateral paired exposure while preserving single-limb/hand weight in `weight_kg_equivalent` |
| `load_semantics IN ('unloaded', 'unspecified')` OR `weight_kg_equivalent IS NULL` | `NULL` | Unloaded or missing load |

### 5.3 Set Tonnage (`tonnage_kg`)
- If `effective_load_kg IS NOT NULL` AND `reps IS NOT NULL`:
  $$\text{tonnage\_kg} = \text{round}(\text{effective\_load\_kg} \times \text{reps},\; 2)$$
- Otherwise: `tonnage_kg = NULL`.

### 5.4 Set Estimated 1RM (`estimated_1rm_kg` & `e1rm_method`) — Strictly MECE

```text
IF load_semantics IN ('per_hand', 'per_leg', 'unloaded', 'unspecified')
   OR effective_load_kg IS NULL
   OR reps IS NULL:
    estimated_1rm_kg = NULL
    e1rm_method      = 'not_applicable'

ELSE (load_semantics IN ('total_barbell', 'bodyweight', 'added_to_bw')
      AND effective_load_kg IS NOT NULL
      AND reps IS NOT NULL):
    IF rpe_value IS NOT NULL:
        estimated_1rm_kg = round(effective_load_kg * (1.0 + (reps + (10.0 - rpe_value)) / 30.0), 2)
        e1rm_method      = 'rpe_epley'
    ELSE IF reps == 1:
        estimated_1rm_kg = round(effective_load_kg, 2)
        e1rm_method      = 'realized_1rm'
    ELSE:
        estimated_1rm_kg = round(effective_load_kg * (1.0 + reps / 30.0), 2)
        e1rm_method      = 'standard_epley'
```

*(Note: Under this MECE tree, `Sumo beltless 250 1x1 @7` on L352 has `rpe_value = 7.0` so it uses `'rpe_epley'` (`283.33 kg`), whereas any `1x1` without RPE uses `'realized_1rm'`.)*

---

## 6. Subjective Attribution Matrix & Controlled Vocabularies

### 6.1 Scope Mapping Rules
1. **Header-Prefixed Blocks**:
   - `Previas:` / `Sensaciones previas:` -> `scope_type = 'general_pre'`.
   - `Post:` / `Sensaciones post:` / `Sensaxiones post:` -> `scope_type = 'general_post'`.
   - `Intra y Post:` -> `scope_type = 'general_intra_post'`.
2. **Pre-Session `Air sq` Readiness Notes**:
   - L144 (`Air sq bien`), L303 (`air squat tensas`), L368 (`air squat bien 7/10`) -> `scope_type = 'general_pre'`, `dimension = 'readiness'`, `linked_multiplex_layer = 'squat'`, `linked_entry_id = NULL`.
3. **Inline Parentheticals**:
   - L154 `190x5@7 (menos en vola)` -> `scope_type = 'lift_specific'`, `linked_entry_id` = `Squat 190x5@7` entry, `linked_multiplex_layer = 'squat'`, `dimension = 'session_note'`, `polarity = 'neutral'`, `raw_excerpt = 'menos en vola'`.
4. **Standalone Follow-Up Messages (`S_01` `10/5/26`)**:
   - L122 (`Incomodidad en el hombro`) -> `scope_type = 'lift_specific'`, `linked_entry_id` = `Bp` entry, `linked_multiplex_layer = 'bench'`, `dimension = 'pain_discomfort'`, `anatomical_site = 'shoulder'`, `laterality = 'unspecified'`, `polarity = 'negative'`.
   - L123 (`Tieso como palo`) -> `scope_type = 'general_post'`, `linked_entry_id = NULL`, `linked_multiplex_layer = 'systemic'`, `dimension = 'stiffness'`, `anatomical_site = 'systemic'`, `polarity = 'negative'`.
5. **Pre-Session Training Intent**:
   - L366 (`Hoy comp dl 🫪`) -> `scope_type = 'training_intent'`, `linked_entry_id = NULL`, `linked_multiplex_layer = 'deadlift'`, `dimension = 'intent'`, `polarity = 'positive'`.

### 6.2 Secondary `lift_specific` Extraction Rule
Whenever a `general_pre`, `general_post`, or `general_intra_post` clause explicitly references a named lift or exercise in that session (or pre-session warmup exercise), emit **both** the session-level `general_*` annotation AND a secondary `lift_specific` annotation linked to the matching `lift_entries.entry_id` (when present in the session):

| Line | Session | Trigger Text | Emitted Primary Scope | Emitted Secondary `lift_specific` |
| :--- | :--- | :--- | :--- | :--- |
| L133 | `S_02` | `desaparecio el dolor con movilidad y ejercicios de hombro (lu raises, rot de hombro con bandita pre bp )` | `general_post` (`bench`, `pain_discomfort`, `shoulder`, `polarity='positive'`) | `lift_specific` linked to `lu_raise` (`bench`) & `banca mid grip` (`bench`, `polarity='positive'`) |
| L165 | `S_05` | `senti un pinchazito en la rodilla, en las algunas reps no todas de squat` | `general_intra_post` (`squat`, `pain_discomfort`, `knee`, `polarity='negative'`) | `lift_specific` linked to `Squat` entry (`squat`, `pain_discomfort`, `knee`, `polarity='negative'`) |
| L290 | `S_09` | `la squat se siente mejor, sin molestias post squat` | `general_intra_post` (`squat`, `readiness`, `knee`, `polarity='positive'`) | `lift_specific` linked to headless `Squat` entry (`squat`, `readiness`, `polarity='positive'`) |
| L379 | `S_19` | `ire muy a la baja en squat` (inside `Previas:`) | `general_pre` (`systemic`, `pain_discomfort`/`fatigue`, `lumbar_back`/`hip`, `polarity='negative'`) | `lift_specific` linked to `Squat` entry (`squat`, `readiness`, `polarity='negative'`) |

*(Note on L133: `rot de hombro con bandita pre bp` stays strictly inside `subjective_annotations` and MUST NOT generate an unlogged `lift_entries` row, whereas `Lu raises` on L132 IS a `lift_entries` row with `load_semantics = 'unloaded'`.)*

### 6.3 Controlled Vocabularies (`dimension`, `anatomical_site`, `laterality`, `severity_numeric_0_10`, `polarity`)

- **`dimension`** (`NOT NULL`):
  `fatigue`, `doms`, `pain_discomfort`, `stiffness`, `readiness`, `mood_motivation`, `session_note`, `intent`, `sleep`.
  - Example mappings: `cansaito`/`cansancio`/`fatiga` -> `fatigue`; `doms` -> `doms`; `dolor`/`incomodidad`/`pinchazito`/`molestia` -> `pain_discomfort`; `tieso`/`tensas`/`cadera medio tomada` -> `stiffness`; `solido`/`comodo`/`bien`/`neutro`/`aire sq` -> `readiness`; `quiero ser el n1`/`no hay fatiga que aguante 200mg de cafeina`/`se viene el ttp` -> `mood_motivation`; `apuro a estudiar`/`siestita express`/`menos en vola` -> `session_note`; `falta sueño` -> `sleep`; `Hoy comp dl` -> `intent`.
- **`anatomical_site`** (`NULL` if non-localized):
  `'shoulder'` (`hombro`), `'pec_upper'` (`pec superior`), `'knee'` (`rodilla`), `'knee_right'` (`rodilla der`), `'lumbar_back'` (`cuadro lumbar` / `espalda`), `'hip'` (`cadera`), `'posterior_chain'` (`cadena posterior`), `'quads'` (`cuad`), `'systemic'` (`tieso como palo` / general systemic), or `NULL`.
- **`laterality`** (`NULL` if non-anatomical):
  `'left'` (`lado izquierdo`, L135), `'right'` (`rodilla der`, L312), `'bilateral'`, `'unspecified'`.
- **`severity_numeric_0_10`** (`NULL` unless explicit `X/10` appears):
  - L143 `doms en 3/10` -> `3.0`
  - L175 `doms y cansancio (4/10)` -> `4.0`
  - L189 `doms 2/10` -> `2.0`
  - L292 `cadena posterior y cuad 4/10` -> `4.0`
  - L303 `doms 3/10` -> `3.0`
  - L339 `doms 3/10` -> `3.0`
  - L368 `air squat bien 7/10` -> `7.0`
- **`polarity`** (`NOT NULL`):
  `'positive'`, `'neutral'`, `'negative'`, `'mixed'`.
