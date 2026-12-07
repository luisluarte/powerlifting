---
name: teamwork-powerlifting-orchestration
description: >-
  Guides /teamwork coordinator and worker execution over docs/workflow.md with
  strictly pairwise disjoint file ownership, clean-room Run B isolation, and
  iterative gate routing. Use when orchestrating or reviewing the 4-worker
  powerlifting extraction and verification pipeline.
---

# Teamwork Powerlifting Orchestration

Use this skill when coordinating `/teamwork` workers executing `docs/workflow.md` from raw WhatsApp export (`data/chat.txt`) through clean-room replication and multiplex verification.

## Prerequisites & References

- Master workflow & ownership contract: `docs/workflow.md`
- Detailed specs: `docs/schema.md`, `docs/extraction_rules.md`, `docs/movement_taxonomy_agent.md`, `docs/multiplex_sufficiency_and_replicability.md`
- Project rules: `.agents/plugins/powerlifting-log-toolkit/rules/AGENTS.md`

## Disjoint Worker Ownership Matrix

1. **`lexicon-normalizer`** (`powerlifting-movement-taxonomy`): Reads `data/chat.txt`, `docs/*.md`; writes ONLY `data/lexicon/**` and `scripts/normalize_movements.*`.
2. **`pipeline-extractor`** (`whatsapp-powerlifting-etl`): Reads `data/chat.txt`, `data/lexicon/**`, `docs/*.md`; writes ONLY `scripts/extract_pipeline.*`, `data/powerlifting.sqlite`, and `data/processed/**`.
3. **`blind-replicator`** (`whatsapp-powerlifting-etl`): Reads ONLY `data/chat.txt`, `data/lexicon/**`, `docs/*.md` (strictly FORBIDDEN from reading `scripts/extract_pipeline.*`, `data/powerlifting.sqlite`, or `data/processed/**`); writes ONLY `scripts/replicate_blind.*` and `data/replication_run_b/**`.
4. **`multiplex-verifier`** (`multiplex-sufficiency-audit`): Reads `data/chat.txt`, `data/lexicon/**`, `data/powerlifting.sqlite`, `data/processed/**`, `data/replication_run_b/**`, `docs/*.md`; writes ONLY `scripts/verify_*`, `data/validation/**`, and `figures/**`.

## Execution Sequence

1. **Verify Baseline Integrity**: Run `verify_chat_integrity` on `data/chat.txt` and ensure parent `../.agents/` is untouched.
2. **Stage 1 (`lexicon-normalizer`)**: Generate `data/lexicon/movement_taxonomy.json`, `data/lexicon/alias_lookup.csv`, and `data/lexicon/participant_pii_map.json`; pass `check_lexicon_coverage` at 100%.
3. **Stage 2 (Parallel `pipeline-extractor` + `blind-replicator`)**: Execute Run A and clean-room Run B independently after Stage 1 passes. Confirm Run B never accesses Run A code or outputs.
4. **Stage 3 (`multiplex-verifier`)**: Run `S1`–`S3` sufficiency checks and `R1`–`R2` concordance gates. On any gate failure, route defects back strictly to the owning worker (`lexicon-normalizer`, `pipeline-extractor`, or `blind-replicator`) without crossing file-ownership boundaries.
5. **Final Integrity Gate**: Re-run `verify_chat_integrity` and summarize all metrics data-first.
