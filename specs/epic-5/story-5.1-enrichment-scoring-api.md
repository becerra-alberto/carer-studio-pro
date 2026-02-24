---
id: "5.1"
epic: 5
title: "Enrichment and Scoring API Endpoints"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: medium
depends_on: ["2.4", "2.2"]
---

# Story 5.1 — Enrichment and Scoring API Endpoints

## User Story
As a GUI or CLI consumer, I want HTTP endpoints that expose atom enrichment data, quality scores, and batch trigger actions so that I can inspect enriched atoms, view score vectors, check enrichment status, and kick off batch enrichment/scoring jobs without touching the database directly.

## Technical Context

Five new endpoints are added to `server/main.py`, following the existing patterns exactly:

1. **GET /atoms/{atom_id}/enrichment** — Single-atom enrichment detail. Joins `atoms` with the enrichment table (written by Epic 2). Returns the enriched text, quality scores, review status, and the raw atom text. When an atom exists but has no enrichment row, return the raw atom with `enrichment: null` (200, not 404) so callers always get at least the base atom.

2. **GET /atoms/{atom_id}/scores** — Multi-dimensional score vector for one atom. Returns 404 if the atom has no scores row. Score dimensions come from the scoring pipeline (Story 2.2).

3. **GET /atoms/enrichment/status** — Aggregate dashboard: counts of enriched, pending (accepted atoms without enrichment), and flagged atoms. If multiple providers have been used, group counts by provider. This is a read-only summary; no background task needed.

4. **POST /atoms/enrich** — Trigger batch enrichment as a background task. Creates a task via `server/tasks.py` (`create_task`), returns `{"task_id": "..."}`. Accepts an optional JSON body with `force` (re-enrich already-enriched atoms), `provider`, and `model` overrides. The background worker iterates pending atoms, calls the enrichment pipeline, and updates task progress.

5. **POST /atoms/score** — Trigger batch scoring as a background task. Same pattern as enrich: create task, return task_id, accept optional `provider`/`model` overrides.

All database access uses `_get_db_connection()` with try/finally cleanup. All responses use typed Pydantic models. Background tasks follow the existing pattern: POST creates task, client polls `GET /tasks/{task_id}`.

## Acceptance Criteria

### AC1: Single-atom enrichment with data
- **Given** an atom with id=42 that has an enrichment row in the database
- **When** I call `GET /atoms/42/enrichment`
- **Then** the response is 200 with an `EnrichmentResponse` containing the enriched text, quality scores, review status, raw atom text, and enrichment metadata (provider, model, timestamp)

### AC2: Single-atom enrichment without data
- **Given** an atom with id=42 that has no enrichment row
- **When** I call `GET /atoms/42/enrichment`
- **Then** the response is 200 with `enrichment: null` and the raw atom fields still populated

### AC3: Single-atom enrichment for nonexistent atom
- **Given** no atom with id=999 exists
- **When** I call `GET /atoms/999/enrichment`
- **Then** the response is 404 with a descriptive error message

### AC4: Score vector retrieval
- **Given** an atom with id=42 that has a scores row
- **When** I call `GET /atoms/42/scores`
- **Then** the response is 200 with an `AtomScoreResponse` containing the multi-dimensional score vector and metadata

### AC5: Score vector not found
- **Given** an atom with id=42 that has no scores row
- **When** I call `GET /atoms/42/scores`
- **Then** the response is 404

### AC6: Enrichment status summary
- **Given** a database with 10 enriched atoms, 5 pending atoms, and 2 flagged atoms
- **When** I call `GET /atoms/enrichment/status`
- **Then** the response is 200 with `EnrichmentStatusResponse` containing `enriched_count: 10`, `pending_count: 5`, `flagged_count: 2`, and a `by_provider` breakdown if multiple providers were used

### AC7: Batch enrichment trigger
- **Given** there are pending atoms without enrichment
- **When** I call `POST /atoms/enrich` with `{"force": false}`
- **Then** the response is 202 with `{"task_id": "..."}` and the task is created in `server/tasks.py`
- **And** polling `GET /tasks/{task_id}` eventually shows `status: completed`
- **Note:** The background worker obtains its provider via `get_registry().get_provider(IntelligenceStage.enrichment)` from `pipeline/intelligence/registry.py`. It does NOT receive a provider from request context.

### AC8: Batch scoring trigger
- **Given** there are enriched atoms without scores
- **When** I call `POST /atoms/score`
- **Then** the response is 202 with `{"task_id": "..."}` and the task is created in `server/tasks.py`
- **And** polling `GET /tasks/{task_id}` eventually shows `status: completed`
- **Note:** The background worker obtains its provider via `get_registry().get_provider(IntelligenceStage.scoring)` from `pipeline/intelligence/registry.py`. It does NOT receive a provider from request context.

### AC9: Validation errors
- **Given** a request body with an invalid `provider` value (e.g., empty string)
- **When** I call `POST /atoms/enrich` with that body
- **Then** the response is 422 with Pydantic validation error details

## Test Definition

### Unit Tests
- `test_enrichment_response_model_serialization` — EnrichmentResponse round-trips correctly, enrichment=null case serializes properly
- `test_atom_score_response_model` — AtomScoreResponse includes all score dimensions
- `test_enrichment_status_response_grouping` — EnrichmentStatusResponse groups by provider correctly
- `test_enrich_batch_request_defaults` — EnrichBatchRequest defaults: force=False, provider=None, model=None
- `test_score_batch_request_defaults` — ScoreBatchRequest defaults: provider=None, model=None

### Integration/E2E Tests
- Covered by Story 5.2

## Files to Create/Modify
- `server/main.py` — add 5 endpoint functions with route decorators (modify)
- `server/models.py` — add EnrichmentResponse, AtomScoreResponse, EnrichmentStatusResponse, EnrichBatchRequest, ScoreBatchRequest Pydantic models (modify)
