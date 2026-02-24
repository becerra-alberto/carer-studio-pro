---
id: "2.4"
epic: 2
title: "Enricher Module with Adversarial Review"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: critical
estimation: large
depends_on: ["2.1", "2.3", "1.3"]
---

# Story 2.4 — Enricher Module with Adversarial Review

## User Story
As a pipeline developer, I want an enrichment module that transforms raw atoms into career-coach-quality statements and then subjects each enrichment to an adversarial review pass, so that enriched atoms are both compelling and defensible in an interview setting.

## Technical Context
Enrichment is the core value-add of Phase 4.5. Raw atoms extracted by the atomizer are accurate but flat — they describe what happened without framing it for maximum impact. The enricher applies career writing principles to transform each atom while the adversarial reviewer ensures nothing was fabricated or exaggerated.

**Architecture:**
- `pipeline/enricher.py` exposes three public functions:
  - `enrich_atom(raw_atom_text: str, atom_type: str, atom_scores: AtomScore | None, provider: IntelligenceProvider) -> EnrichedAtom` — enriches a single atom. If `atom_scores` is provided, the enricher prompt includes the gap labels and dimension scores to guide targeted improvement.
  - `review_enrichment(raw_text: str, enriched_text: str, provider: IntelligenceProvider) -> tuple[str, list[str]]` — adversarial review returning `(verdict, reasons)`. Verdict is one of: `passed`, `flagged`.
  - `enrich_atoms_batch(conn: sqlite3.Connection, *, provider: IntelligenceProvider, force: bool = False, dry_run: bool = False) -> list[EnrichedAtom]` — batch enriches all accepted atoms lacking enrichment for the current enrichment version. If `force=True`, re-enriches all. If `dry_run=True`, returns what would be enriched without writing to DB.

**Enrichment prompt design (`prompts/enricher_v1.md`):**
- Includes `{{career_writing_principles}}` interpolation variable (loaded from `prompts/career_writing_principles_v1.md`).
- Input variables: `raw_atom_text`, `atom_type`, `gap_labels` (from scorer, if available), `dimension_scores` (from scorer, if available).
- Applies transformation rules: task to outcome, technical to commercial, weak verbs to strong verbs, missing metrics to `[X]` placeholders.
- Output JSON schema:
  ```json
  {
    "enriched_text": "string",
    "transformations_applied": ["task_to_outcome", "verb_upgrade", ...],
    "support_flags": ["metric_from_source", "scope_from_context", ...],
    "metric_placeholders": ["[X% improvement]", "[N users]", ...]
  }
  ```
- `support_flags` document what evidence supports each claim in the enriched text. This feeds the adversarial reviewer.
- `metric_placeholders` list any `[X]` style placeholders inserted where the enricher inferred a metric should exist but could not extract one from the raw text.

**Adversarial review prompt design (`prompts/enrichment_reviewer_v1.md`):**
- Input variables: `raw_atom_text`, `enriched_text`, `support_flags`.
- Checks for 5 violation types:
  - `unsupported_claim`: enriched text asserts something not present or inferable from raw text
  - `exaggerated_scope`: enriched text inflates team size, user count, or impact beyond what raw text supports
  - `invented_metric`: enriched text contains a specific number not present in raw text and not marked as `[X]` placeholder
  - `indefensible_in_interview`: enriched text includes a claim the candidate could not substantiate if asked
  - `lost_factual_content`: enriched text drops a specific fact present in the raw text
- Output JSON schema: `{"verdict": "passed"|"flagged", "reasons": ["unsupported_claim: ...", ...]}`
- Flagged atoms get `review_verdict='flagged'` in the `enriched_atoms` table.

**Provider routing:**
- Enrichment uses the provider registered for `IntelligenceStage.enrichment`.
- Adversarial review uses the provider registered for `IntelligenceStage.adversarial_review`.
- These can be the same or different providers (configured via registry, Story 1.3).

**Enrichment never overwrites raw atoms.** The `enriched_atoms` table is a separate table with a foreign key to `atoms(atom_id)`. The raw `text_canonical` in `atoms` is immutable after acceptance.

**Enrichment version** is derived from the enricher prompt file hash, ensuring reproducibility.

## Acceptance Criteria

### AC1: Single Atom Enrichment
- **Given** a raw atom text, atom type, and optional atom scores
- **When** `enrich_atom(text, type, scores, provider)` is called
- **Then** it returns an `EnrichedAtom` with `enriched_text` (non-empty, different from raw), `transformations_applied` (list of applied rules), `support_flags`, and `metric_placeholders`

### AC2: Enrichment Preserves Raw Atom
- **Given** an atom with `atom_id='abc123'` and `text_canonical='Built data pipeline'`
- **When** enrichment completes and the result is persisted to DB
- **Then** the `atoms` table row for `atom_id='abc123'` still has `text_canonical='Built data pipeline'` unchanged, and a new row exists in `enriched_atoms` referencing that atom_id

### AC3: Adversarial Review Runs Automatically
- **Given** `enrich_atom()` returns an enriched text
- **When** the enrichment flow completes for a single atom
- **Then** `review_enrichment()` is called with the raw and enriched text, and the resulting verdict is stored in `enriched_atoms.review_verdict`

### AC4: Flagged Enrichments
- **Given** an enrichment where the enriched text contains an invented metric (e.g., "reduced latency by 47%" when raw text said "improved performance")
- **When** the adversarial reviewer evaluates it
- **Then** the verdict is `'flagged'`, reasons include `"invented_metric: ..."`, and `review_verdict='flagged'` is set on the enriched_atoms record

### AC5: Passed Enrichments
- **Given** an enrichment that faithfully transforms the raw text without fabrication
- **When** the adversarial reviewer evaluates it
- **Then** the verdict is `'passed'` and `review_verdict='passed'` is set

### AC6: Batch Enrichment Skips Already-Enriched
- **Given** a database with 5 accepted atoms, 2 of which already have enrichments for the current enrichment version
- **When** `enrich_atoms_batch(conn, provider=provider)` is called without `force=True`
- **Then** only the 3 unenriched atoms are processed

### AC7: Dry Run Writes Nothing
- **Given** a database with 3 accepted, unenriched atoms
- **When** `enrich_atoms_batch(conn, provider=provider, dry_run=True)` is called
- **Then** the returned list has 3 `EnrichedAtom` objects but the `enriched_atoms` table has zero new rows

### AC8: Career Writing Principles Interpolation
- **Given** the enricher prompt file contains `{{career_writing_principles}}`
- **When** the prompt is loaded via `load_prompt()`
- **Then** the variable is replaced with the body content of `prompts/career_writing_principles_v1.md`

### AC9: Metric Placeholders for Missing Data
- **Given** a raw atom with no numeric metrics (e.g., "Led migration to Kubernetes")
- **When** enrichment adds an impact framing
- **Then** any inferred metrics use `[X]` placeholder notation (e.g., "migrated [X] services") and are listed in `metric_placeholders`

### AC10: Fail-Closed on Invalid LLM Output
- **Given** the enrichment provider returns malformed JSON
- **When** `enrich_atom()` attempts to parse the response
- **Then** the atom is skipped, the error is logged with atom_id and raw output, and no enriched_atoms record is written

### AC11: Prompt Files Follow Registry Conventions
- **Given** `prompts/enricher_v1.md` and `prompts/enrichment_reviewer_v1.md` exist
- **When** inspected
- **Then** each has YAML frontmatter with: purpose, input variables, expected output schema, version, date

## Test Definition

### Unit Tests
- Mock enrichment provider returns valid enriched JSON -> verify `EnrichedAtom` model populated correctly
- Mock enrichment provider returns enriched text identical to raw -> verify module detects no-op (optional: warn)
- Mock review provider returns `{"verdict": "passed", "reasons": []}` -> verify `review_verdict='passed'`
- Mock review provider returns `{"verdict": "flagged", "reasons": ["unsupported_claim: ..."]}` -> verify `review_verdict='flagged'` and reasons stored
- Batch enrichment with mix of enriched/unenriched atoms -> verify only unenriched are processed
- Dry run mode -> verify zero DB writes, non-empty return list
- Enrichment with atom_scores provided -> verify gap_labels are included in prompt interpolation
- Enrichment with atom_scores=None -> verify prompt still renders correctly without score context
- Verify enriched text preserves raw atom (atoms table unchanged after enrichment)
- Verify metric_placeholders: raw atom with no numbers -> enriched text uses `[X]` notation -> placeholders list is non-empty
- Verify fail-closed: malformed enrichment JSON -> no DB write, error logged
- Verify fail-closed: malformed review JSON -> enrichment still saved with `review_verdict='pending_review'`

### Integration/E2E Tests
- Enrich a batch against a fresh DB with migrations 001-015 applied -> verify enriched_atoms rows exist with correct foreign keys and review verdicts
- Verify enrichment_version is deterministic (same prompt hash -> same version string)

## Implementation Note (added by premortem)
This story is large (3 files, 11 ACs, 2 substantial prompts). To reduce context window pressure, implement in this order:
1. Create `pipeline/enricher.py` with all 3 functions using stub prompts (minimal prompt content that defines the JSON output schema).
2. Verify unit tests pass with the stub prompts and MockProvider.
3. Flesh out `prompts/enricher_v1.md` with full career_writing_principles interpolation, transformation rules, and examples.
4. Flesh out `prompts/enrichment_reviewer_v1.md` with full violation type definitions.

**Important:** The `{{career_writing_principles}}` variable is NOT auto-resolved by `load_prompt()`. The enricher module must manually load the principles file via `load_prompt('career_writing_principles_v1.md')` and include its content in the variables dict passed to `interpolate()`.

## Files to Create/Modify
- `pipeline/enricher.py` — enrich_atom(), review_enrichment(), enrich_atoms_batch() (create)
- `prompts/enricher_v1.md` — enrichment prompt with career_writing_principles interpolation (create)
- `prompts/enrichment_reviewer_v1.md` — adversarial review prompt with violation type definitions (create)
