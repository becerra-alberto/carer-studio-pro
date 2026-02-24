---
id: "2.6"
epic: 2
title: "Atom Scorer and Enricher Unit Tests"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: medium
depends_on: ["2.2", "2.4"]
---

# Story 2.6 — Atom Scorer and Enricher Unit Tests

## User Story
As a pipeline developer, I want comprehensive unit tests for the atom scorer and enricher modules so that I can verify correctness, catch regressions, and ensure guardrails hold against fabrication and data corruption.

## Technical Context
All tests use `MockProvider` (a class satisfying the `IntelligenceProvider` protocol that returns predetermined JSON responses) and the `_open_fresh_db()` fixture from `tests/unit/conftest.py` with migration 015 applied. No real LLM calls are made.

**Test file layout:**
- `tests/unit/test_atom_scorer.py` — tests for `pipeline/atom_scorer.py`
- `tests/unit/test_enricher.py` — tests for `pipeline/enricher.py`

**MockProvider pattern:**
- Accepts a `responses` list or dict in constructor.
- `invoke(prompt, *, output_schema=None)` returns the next response from the list (FIFO) or looks up by a key derived from prompt content.
- `provider_name` returns `"mock"`.
- `health_check()` returns `True`.
- This pattern should be defined in `tests/unit/conftest.py` (or a shared test fixtures module) if not already present from Story 1.x tests.

**Key guardrails to test:**
1. Scoring never writes to the `atoms` table — it only reads `text_canonical` and writes to `atom_scores`.
2. Enrichment never modifies `atoms.text_canonical` — it only writes to `enriched_atoms`.
3. Adversarial review correctly flags invented metrics, unsupported claims, and exaggerated scope.
4. Fail-closed: any malformed LLM response results in zero DB writes for that atom.
5. Batch operations correctly skip already-processed atoms (idempotency).
6. Dry run mode produces results but writes nothing to DB.
7. No invented numbers: an atom with no metrics in raw text should not have specific numbers in enriched text (unless marked as `[X]` placeholder).

## Acceptance Criteria

### AC1: Scorer Tests — Valid Output
- **Given** MockProvider returns a valid score JSON fixture with all 5 dimensions, gap_labels, and rationale
- **When** `score_atom()` is called
- **Then** the returned `AtomScore` has all fields correctly populated, `overall` is the weighted mean, and all dimension scores are between 1.0 and 5.0

### AC2: Scorer Tests — Batch Skip Logic
- **Given** a fresh DB with 5 accepted atoms, 2 already scored for the current scorer_version
- **When** `score_atoms_batch()` is called (force=False)
- **Then** MockProvider's `invoke()` is called exactly 3 times (not 5)

### AC3: Scorer Tests — Score Ordering
- **Given** two fixture atoms: one high-quality ("Reduced P99 latency from 800ms to 120ms by redesigning the caching layer for 2M daily active users") and one low-quality ("Worked on backend stuff")
- **When** both are scored with MockProvider returning appropriately calibrated scores
- **Then** the high-quality atom's overall score is strictly greater than the low-quality atom's overall score

### AC4: Enricher Tests — Valid Output
- **Given** MockProvider returns valid enrichment JSON with enriched_text, transformations_applied, support_flags, and metric_placeholders
- **When** `enrich_atom()` is called
- **Then** the returned `EnrichedAtom` has all fields correctly populated and `enriched_text` is non-empty

### AC5: Enricher Tests — Raw Atom Preserved
- **Given** an atom with `text_canonical='Built data pipeline'` in the DB
- **When** `enrich_atoms_batch()` enriches it
- **Then** after enrichment, querying `atoms` for that atom_id still returns `text_canonical='Built data pipeline'` unchanged

### AC6: Enricher Tests — Adversarial Review Flags
- **Given** MockProvider returns enrichment with an invented metric ("reduced costs by 47%" when raw text said "reduced costs")
- **When** the adversarial review mock returns `{"verdict": "flagged", "reasons": ["invented_metric: 47% not in source"]}`
- **Then** the `EnrichedAtom` has `review_verdict='flagged'` and `review_reasons` contains the reason string

### AC7: Enricher Tests — Adversarial Review Passes
- **Given** MockProvider returns a faithful enrichment
- **When** the adversarial review mock returns `{"verdict": "passed", "reasons": []}`
- **Then** the `EnrichedAtom` has `review_verdict='passed'`

### AC8: Enricher Tests — Batch Skip Logic
- **Given** a fresh DB with 5 accepted atoms, 2 already enriched for the current enrichment_version
- **When** `enrich_atoms_batch()` is called (force=False)
- **Then** MockProvider is invoked for enrichment exactly 3 times (not 5), plus 3 times for review (6 total)

### AC9: Enricher Tests — Dry Run
- **Given** a fresh DB with 3 unenriched accepted atoms
- **When** `enrich_atoms_batch(conn, provider=provider, dry_run=True)` is called
- **Then** the return list has 3 items but `SELECT count(*) FROM enriched_atoms` returns 0

### AC10: Guardrail — No Invented Numbers
- **Given** a raw atom with no numeric values: "Led migration of services to Kubernetes"
- **When** enriched by MockProvider returning text with `[X]` placeholders (e.g., "Migrated [X] services to Kubernetes")
- **Then** `metric_placeholders` is non-empty and the enriched text contains no bare (non-placeholder) specific numbers not present in the raw text

### AC11: Fail-Closed — Malformed Scorer Output
- **Given** MockProvider returns `"not json at all"` for a scoring call
- **When** `score_atom()` is called
- **Then** no `atom_scores` row is written, and the function either raises a handled exception or returns None (no crash, no partial write)

### AC12: Fail-Closed — Malformed Enricher Output
- **Given** MockProvider returns `"not json at all"` for an enrichment call
- **When** `enrich_atom()` is called
- **Then** no `enriched_atoms` row is written, and the function either raises a handled exception or returns None

### AC13: Fail-Closed — Malformed Reviewer Output
- **Given** MockProvider returns valid enrichment JSON but `"not json"` for the adversarial review call
- **When** `enrich_atom()` processes the full flow
- **Then** the enrichment is still saved with `review_verdict='pending_review'` (enrichment is preserved, review failure does not discard the enrichment)

## Test Definition

### Unit Tests (test_atom_scorer.py)
- `test_score_atom_valid_output` — MockProvider returns calibrated scores, verify AtomScore fields
- `test_score_atom_overall_weighted_mean` — verify overall = weighted mean of 5 dimensions with default equal weights
- `test_score_atoms_batch_skip_scored` — 5 atoms, 2 pre-scored, verify 3 invocations
- `test_score_atoms_batch_force` — 5 atoms, all pre-scored, force=True, verify 5 invocations
- `test_score_atom_invalid_json` — MockProvider returns garbage, verify no DB write
- `test_score_atom_out_of_range` — MockProvider returns scores >5 or <1, verify validation rejects
- `test_score_ordering` — two atoms with known quality, verify relative ordering
- `test_scorer_version_deterministic` — same prompt content -> same scorer_version string
- `test_gap_labels_from_vocabulary` — verify returned gap_labels are from the defined set

### Unit Tests (test_enricher.py)
- `test_enrich_atom_valid_output` — MockProvider returns valid enrichment, verify EnrichedAtom fields
- `test_enrich_atom_preserves_raw` — verify atoms table unchanged after enrichment
- `test_enrich_atom_adversarial_flags` — mock reviewer flags invented_metric, verify review_verdict='flagged'
- `test_enrich_atom_adversarial_passes` — mock reviewer passes, verify review_verdict='passed'
- `test_enrich_atoms_batch_skip_enriched` — 5 atoms, 2 pre-enriched, verify 3 enrichment invocations
- `test_enrich_atoms_batch_dry_run` — verify zero DB writes, non-empty return list
- `test_enrich_atom_with_scores_context` — provide AtomScore with gap_labels, verify they appear in prompt
- `test_enrich_atom_without_scores` — atom_scores=None, verify prompt renders correctly
- `test_metric_placeholders_no_invented_numbers` — raw atom has no numbers, enriched uses [X] placeholders
- `test_enrich_atom_invalid_enrichment_json` — MockProvider returns garbage for enrichment, verify no DB write
- `test_enrich_atom_invalid_review_json` — MockProvider returns garbage for review only, verify enrichment saved with pending_review
- `test_enrichment_version_deterministic` — same prompt content -> same enrichment_version string

### Integration/E2E Tests
- Not applicable (these are unit tests; integration coverage is provided by the batch operations testing against a fresh DB with all migrations applied)

## Files to Create/Modify
- `tests/unit/test_atom_scorer.py` — scorer unit tests with MockProvider (create)
- `tests/unit/test_enricher.py` — enricher unit tests with MockProvider (create)
- `tests/unit/conftest.py` — add MockProvider fixture if not already present from Epic 1 (modify, if needed)
