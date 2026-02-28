---
id: "9.5"
epic: 9
title: "Auto-Orchestration E2E Tests"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["9.1", "9.2", "9.3", "9.4", "10.2"]
---

# Story 9.5 — Auto-Orchestration E2E Tests

## User Story
As a developer, I want a comprehensive end-to-end test suite for the auto score-enrich-generate orchestration flow so that I can verify the entire pipeline works correctly when triggered via the API, including auto-scoring, auto-enriching, provider framework routing, enrichment passing, version recording, and SSE event delivery.

## Technical Context

This story creates a full E2E test suite that exercises the orchestration flow against a real FastAPI server subprocess running with `CAREER_TEST_MODE=1` (which routes all intelligence stages through `MockIntelligenceProvider`). The mock provider returns deterministic JSON responses that pass schema validation, allowing the pipeline to complete end-to-end without real LLM calls.

### Test Infrastructure

**Server port:** 18105 (dedicated to orchestration E2E tests, avoids conflicts with other test suites).

**Server subprocess:** Started via the same pattern used by existing e2e tests — launch the FastAPI server as a subprocess with `CAREER_TEST_MODE=1`, `CAREER_DB_PATH` pointing to a temp DB, and `CAREER_SERVER_PORT=18105`. Wait for `GET /status` to return 200 before running tests. Tear down after the test module completes.

**SSE test client:** Reuses the async SSE test client from `tests/e2e/helpers/sse_client.py` (created by Story 6.4). The client connects to `GET /api/v1/events/stream` and collects events into a buffer that test assertions can query.

**Test database setup:** Each test starts with a fresh temp DB with all migrations applied. The test inserts seed data:
- At least one application with a confirmed analysis
- A set of accepted atoms (some with scores, some without; some with enrichments, some without)
- The exact seed data varies per test scenario

**Generate endpoint:** Tests trigger generation via `POST /api/v1/applications/{id}/generate` (the async generation endpoint from Story 10.2, Epic 10). If this endpoint does not exist yet at implementation time, tests may fall back to calling `run_generation_pipeline()` directly through an API wrapper or test helper. The dependency on Story 10.2 is noted because the E2E tests are most valuable when exercising the real HTTP path.

### Test Scenarios

1. **Auto-score before retrieval:** Seed atoms without scores. Trigger generate. Verify `atom_scores` table has new rows with `triggered_by = "auto_orchestration"` after generation completes.

2. **Auto-enrich after scoring:** Seed atoms with scores but without enrichments. Trigger generate. Verify `enriched_atoms` table has new rows with `triggered_by = "auto_orchestration"`.

3. **Skip when current:** Seed atoms with current scores and enrichments. Trigger generate. Verify no new `atom_scores` or `enriched_atoms` rows were created (count stays the same).

4. **Composer uses provider framework:** Trigger generate with `CAREER_TEST_MODE=1`. Verify the run completes successfully, confirming that the composer routed through `MockIntelligenceProvider` (not `llm.invoke()`). The mock provider's deterministic responses should produce valid composition output.

5. **Quality gate receives enrichments:** Seed atoms with enrichments. Trigger generate. Verify the quality gate stage ran (check timing breakdown includes `quality_gate_ms`). The mock provider's quality evaluator response should reference enrichment data.

6. **Run selections record enrichment_version:** Seed atoms with enrichments at known versions. Trigger generate. Query `run_selections` for the new run_id. Verify `enrichment_version` is populated for enriched atoms and NULL for non-enriched atoms.

7. **SSE events for scoring/enrichment stages:** Connect SSE client before triggering generate with unscored atoms. Verify `run.stage_entered` events with `stage: "scoring"` and `stage: "enrichment"` are received.

8. **Model override forwarding:** If the generate endpoint supports `scoring_model`/`enrichment_model` overrides, pass them in the request. Verify the mock provider received invocations consistent with the specified model (this may require inspecting the mock provider's call log or checking `atom_scores.model_id`).

## Acceptance Criteria

### AC1: Auto-score E2E
- **Given** a running server with accepted atoms lacking scores
- **When** `POST /api/v1/applications/{id}/generate` is called
- **Then** the generation completes successfully and `atom_scores` has new rows with `triggered_by = "auto_orchestration"`

### AC2: Auto-enrich E2E
- **Given** a running server with scored but unenriched atoms
- **When** generation is triggered
- **Then** `enriched_atoms` has new rows with `triggered_by = "auto_orchestration"`

### AC3: Skip orchestration E2E
- **Given** all atoms have current scores and enrichments
- **When** generation is triggered
- **Then** no new scoring or enrichment rows are created

### AC4: Provider framework E2E
- **Given** `CAREER_TEST_MODE=1` (mock provider)
- **When** generation is triggered
- **Then** the run completes with `status = "success"` and output PDFs are generated

### AC5: Quality gate with enrichments E2E
- **Given** selected atoms have enrichment data
- **When** generation completes
- **Then** the timing breakdown includes `quality_gate_ms` (gate ran, not skipped)

### AC6: Enrichment version in selections E2E
- **Given** atoms with enrichments at version V
- **When** generation completes and run_selections are queried
- **Then** enrichment_version is populated for enriched atoms

### AC7: SSE events E2E
- **Given** an SSE client connected to the event stream
- **When** generation is triggered with unscored atoms
- **Then** the SSE client receives `run.stage_entered` events for scoring and enrichment stages

### AC8: All tests isolated
- **Given** any test in this suite
- **When** it runs
- **Then** it uses a unique temp DB (no cross-test contamination) and the server subprocess is properly torn down

## Test Definition

### Unit Tests
- None (this story is purely E2E)

### Integration/E2E Tests
- `test_auto_score_before_retrieval` — Seed unscored atoms, trigger generate, verify `atom_scores` rows with `triggered_by = "auto_orchestration"`
- `test_auto_enrich_after_scoring` — Seed scored but unenriched atoms, trigger generate, verify `enriched_atoms` rows with `triggered_by = "auto_orchestration"`
- `test_skip_when_all_current` — Seed fully scored/enriched atoms, trigger generate, verify no new rows in `atom_scores` or `enriched_atoms`
- `test_composer_provider_framework_e2e` — Trigger generate with `CAREER_TEST_MODE=1`, verify `status = "success"` and output files exist
- `test_quality_gate_receives_enrichments_e2e` — Seed enrichments, trigger generate, verify `quality_gate_ms` in timing
- `test_enrichment_version_in_selections` — Seed enrichments at known version, verify `run_selections.enrichment_version` after generate
- `test_sse_scoring_enrichment_events` — Connect SSE client, trigger generate with unscored atoms, assert `run.stage_entered` events received for scoring and enrichment
- `test_model_override_forwarding_e2e` — Pass model overrides in generate request, verify `atom_scores.model_id` matches the override

## Files to Create/Modify
- `tests/e2e/test_orchestration_e2e.py` — Full E2E test suite with FastAPI subprocess, temp DB, SSE client integration, 8 test scenarios on port 18105 (create)
