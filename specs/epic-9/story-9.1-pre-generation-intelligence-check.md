---
id: "9.1"
epic: 9
title: "Pre-Generation Intelligence Check"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: critical
estimation: large
depends_on: ["6.4", "6.6"]
---

# Story 9.1 — Pre-Generation Intelligence Check

## User Story
As a pipeline user, I want the generation flow to automatically score and enrich atoms that are missing current scores or enrichments so that I can click "Generate" once and get the best possible output without manual pre-steps.

## Technical Context

Before retrieval (Stage 3 in `pipeline/generate.py`), the pipeline must insert two new auto-orchestration stages that bring all accepted atoms up to date:

- **Stage 0a (auto-score):** Query all accepted atoms (`review_status='accepted'`). For each, check `atom_scores` for a row at the current `scorer_version` (computed by `pipeline/atom_scorer._load_prompt_and_version()`). Atoms missing scores are batch-scored via `score_atoms_batch()` from `pipeline/atom_scorer.py`, using the provider resolved from `IntelligenceStage.SCORING`.

- **Stage 0b (auto-enrich):** After scoring, check `enriched_atoms` for a row at the current `enrichment_version` (computed by `pipeline/enricher._compute_enrichment_version()`). Atoms missing enrichments are batch-enriched via `enrich_atoms_batch()` from `pipeline/enricher.py`, using the provider resolved from `IntelligenceStage.ENRICHMENT`.

Both stages are no-ops when all atoms already have current scores and enrichments (the common case after the first run).

### New Module: `pipeline/orchestration.py`

Create a dedicated orchestration module to keep the auto-score/enrich logic separate from the generation pipeline itself:

```python
def ensure_atoms_ready(
    conn: sqlite3.Connection,
    *,
    scoring_model: str | None = None,
    enrichment_model: str | None = None,
    run_id: str | None = None,
) -> OrchestrationResult:
    """Ensure all accepted atoms have current scores and enrichments.

    Returns an OrchestrationResult with counts of atoms scored and enriched.
    Publishes SSE events for each stage when a run_id is provided.
    """
```

**Model preference forwarding (Decision 1):** If the generate request includes `scoring_model` or `enrichment_model` overrides, `ensure_atoms_ready()` temporarily sets the corresponding `CAREER_SCORING_MODEL` or `CAREER_ENRICHMENT_MODEL` env vars (or constructs providers directly) to forward the preference to the batch calls.

**Audit trail (Decision 11):** Auto-triggered scoring and enrichment records `triggered_by = "auto_orchestration"` in the `atom_scores` and `enriched_atoms` rows. This requires migration 020 from Story 6.6 to have been applied (adds `triggered_by TEXT` column to both tables).

**SSE events:** When `run_id` is provided, the function publishes:
- `run.stage_entered` with `{"run_id": run_id, "stage": "scoring", "stage_index": -2}` before auto-scoring
- `run.stage_entered` with `{"run_id": run_id, "stage": "enrichment", "stage_index": -1}` before auto-enriching

Stage indices are negative to indicate pre-pipeline stages (before the existing Stage 1).

**Integration with `generate.py`:** The `run_generation_pipeline()` function calls `ensure_atoms_ready()` between Stage 0 (checklist) and Stage 1 (validate analysis). The result is added to the `timing` dict as `auto_score_ms` and `auto_enrich_ms`.

### OrchestrationResult Dataclass

```python
@dataclass(frozen=True)
class OrchestrationResult:
    atoms_scored: int
    atoms_enriched: int
    scoring_skipped: bool  # True when all atoms had current scores
    enrichment_skipped: bool  # True when all atoms had current enrichments
    scoring_ms: int
    enrichment_ms: int
```

## Acceptance Criteria

### AC1: Auto-score atoms missing scores
- **Given** 5 accepted atoms exist, 3 have current `scorer_version` scores and 2 do not
- **When** `ensure_atoms_ready()` is called
- **Then** exactly 2 atoms are scored via `score_atoms_batch()` and `atoms_scored == 2`

### AC2: Auto-enrich atoms missing enrichments
- **Given** all accepted atoms have current scores but 4 are missing enrichments at the current `enrichment_version`
- **When** `ensure_atoms_ready()` is called
- **Then** exactly 4 atoms are enriched via `enrich_atoms_batch()` and `atoms_enriched == 4`

### AC3: No-op when fully current
- **Given** all accepted atoms have both current scores and current enrichments
- **When** `ensure_atoms_ready()` is called
- **Then** `scoring_skipped == True`, `enrichment_skipped == True`, `atoms_scored == 0`, `atoms_enriched == 0`

### AC4: Auto-score records triggered_by
- **Given** atoms need scoring via auto-orchestration
- **When** the scoring batch completes
- **Then** each new `atom_scores` row has `triggered_by = "auto_orchestration"`

### AC5: Auto-enrich records triggered_by
- **Given** atoms need enrichment via auto-orchestration
- **When** the enrichment batch completes
- **Then** each new `enriched_atoms` row has `triggered_by = "auto_orchestration"`

### AC6: Model override forwarding
- **Given** `ensure_atoms_ready(scoring_model="sonnet")` is called
- **When** the scoring provider is resolved
- **Then** the provider uses model `"sonnet"` instead of the registry default

### AC7: SSE events emitted for scoring and enrichment stages
- **Given** a run_id is provided and atoms need scoring
- **When** auto-scoring begins
- **Then** a `run.stage_entered` event is published with `stage: "scoring"`

### AC8: Pipeline integration
- **Given** the generation pipeline runs with atoms that need scoring
- **When** `run_generation_pipeline()` executes
- **Then** `ensure_atoms_ready()` is called before Stage 3 (retrieval) and timing is recorded as `auto_score_ms` and `auto_enrich_ms`

## Test Definition

### Unit Tests
- `test_auto_score_missing_atoms` — Create 5 accepted atoms, score 3 at current version, call `ensure_atoms_ready()` with mock provider, verify 2 new scores inserted
- `test_auto_enrich_missing_atoms` — All atoms scored, 4 missing enrichments, verify 4 new enrichments inserted
- `test_noop_all_current` — All atoms scored and enriched at current versions, verify `scoring_skipped` and `enrichment_skipped` are True and no provider calls made
- `test_auto_score_triggered_by` — Verify `triggered_by = "auto_orchestration"` on new `atom_scores` rows
- `test_auto_enrich_triggered_by` — Verify `triggered_by = "auto_orchestration"` on new `enriched_atoms` rows
- `test_model_override_forwarding_scoring` — Pass `scoring_model="sonnet"`, verify provider constructed with that model
- `test_model_override_forwarding_enrichment` — Pass `enrichment_model="opus"`, verify enrichment provider constructed with that model
- `test_sse_events_scoring` — Mock `publish_event`, verify `run.stage_entered` with `stage: "scoring"` is called when scoring is needed
- `test_sse_events_enrichment` — Mock `publish_event`, verify `run.stage_entered` with `stage: "enrichment"` is called when enrichment is needed
- `test_sse_no_events_when_skipped` — Verify no SSE events emitted when both stages are no-ops

### Integration/E2E Tests
- Covered by Story 9.5 (auto-orchestration E2E tests on port 18105)

## Files to Create/Modify
- `pipeline/orchestration.py` — Create orchestration module with `ensure_atoms_ready()` and `OrchestrationResult` (create)
- `pipeline/generate.py` — Insert `ensure_atoms_ready()` call between Stage 0 and Stage 1; record timing (modify)
- `tests/unit/test_orchestration.py` — Unit tests for auto-score, auto-enrich, no-op, triggered_by, model overrides, SSE events (create)
