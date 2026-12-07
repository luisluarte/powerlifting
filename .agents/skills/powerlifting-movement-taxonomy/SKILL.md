---
name: powerlifting-movement-taxonomy
description: >-
  Guides deterministic text folding, orthographic repair, participant-specific
  disambiguation, and generation or validation of
  data/lexicon/movement_taxonomy.json and data/lexicon/alias_lookup.csv. Use
  when normalizing raw exercise surface strings or auditing 100% movement
  lexicon coverage against docs/movement_taxonomy_agent.md.
---

# Powerlifting Movement Taxonomy

Use this skill when building, updating, or auditing the versioned canonical movement lexicon (`data/lexicon/movement_taxonomy.json` and `data/lexicon/alias_lookup.csv`).

## Prerequisites & References

- Taxonomy specification: `docs/movement_taxonomy_agent.md`
- Schema definitions for `movements_lexicon`: `docs/schema.md`
- MCP verification tools (`powerlifting-log-mcp`): `check_lexicon_coverage`, `verify_chat_integrity`

## Steps

1. **Confirm Source Read-Only State**: Call `verify_chat_integrity` on `data/chat.txt` before extracting unique exercise surface strings.
2. **Apply Deterministic Text Folding**: Lowercase strings, apply Unicode NFD accent stripping, normalize smart apostrophes (`’` -> `'`), strip trailing colons (`Squat:` -> `squat`), split fused number tokens (`ext3x@10` -> `ext` + `3x@10`), and strip per-entry modifiers (`beltless`, `unilateral`, `cada pata`, `bw`) into modifier/semantics fields.
3. **Apply Orthographic Repairs & Disambiguation**:
   - Repair known typos (`esquio de pie` -> `isquio de pie` -> `standing_leg_curl`; `sensaxiones` -> `sensaciones`).
   - Resolve participant-specific shorthand (`Conve`/`conve` -> `competition_deadlift`, `Agarre medio`/`banca mid grip` -> `medium_grip_bench_press`, headless `200x5@7` + `170 3x5` -> `competition_squat`).
   - Keep `rot de hombro con bandita pre bp` inside `subjective_annotations` while retaining `Lu raises` as an `unloaded` `lift_entries` movement.
4. **Emit Canonical Lexicon Artifacts**: Write deterministic sorted-key JSON to `data/lexicon/movement_taxonomy.json` (all 30 canonical movement IDs with `movement_type`, `movement_category`, `primary_multiplex_layer`, `secondary_multiplex_layer`, `layer_transfer_weight`, `is_unilateral`, `default_load_semantics`, and `evidence_lines`) and `data/lexicon/alias_lookup.csv` (`normalized_surface,raw_surface_examples,canonical_movement_id,equipment_modifier,resolution_rule,evidence_lines`).
5. **Verify 100% Coverage**: Run `check_lexicon_coverage` against all unique raw exercise surfaces extracted from `data/chat.txt` and assert `status == "PASS"` (`unmapped_surfaces == []`, zero invalid layer assignments, zero dangling aliases).
