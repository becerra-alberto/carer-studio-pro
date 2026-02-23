---
id: "14.6"
epic: 14
title: "Module I Tests — Comprehensive Test Suite"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["14.1", "14.2", "14.3", "14.4", "14.5"]
---

# Story 14.6 — Module I Tests — Comprehensive Test Suite

## User Story
As a developer, I want a comprehensive test suite covering all Module I features so that regressions are caught immediately and all speed/caching/UX changes are verified end-to-end.

## Technical Context

### Stories covered

This story consolidates and expands the test definitions from Stories 14.1--14.5 into a single comprehensive test file, adding integration-level tests that exercise cross-story interactions:

- **Story 14.1** (Parallel composition): `pipeline/generate.py` — `ThreadPoolExecutor` for `compose_resume` + `compose_cover_letter`
- **Story 14.2** (Async analyze-jd): `pipeline/cli.py` + `pipeline/analyzer.py` — `subprocess.Popen` background analysis
- **Story 14.3** (Content-hash caching): `pipeline/llm.py` — cache table integration in `invoke()`
- **Story 14.4** (Warm embedding index): `pipeline/hybrid_retriever.py` — module-level singleton for model + matrix
- **Story 14.5** (Streamlined HITL UX): `pipeline/hitl.py` + `pipeline/generate.py` — Enter-to-confirm at all gates

### Testing conventions (from CLAUDE.md)

- No test makes real network requests (no live Claude API).
- No test reads from or writes to the real DB. Tests set `CARER_DB_PATH` to a temp path.
- Each test uses an isolated temp SQLite database.
- `claude -p` calls mocked via test shim returning pre-defined JSON.
- Full suite must pass from cold clone after dependency install.

### Key test fixtures needed

1. **Mock LLM shim**: Returns pre-defined JSON for compose_resume and compose_cover_letter calls. Already exists in test infrastructure but needs new fixture responses for parallel composition testing.
2. **Seeded DB**: Application, application_analysis (confirmed), atoms (accepted, with embeddings), background_tasks table, cache table. Requires migrations through 013 applied.
3. **Mock SentenceTransformer**: Patches `sentence_transformers.SentenceTransformer` to return a fake model that produces deterministic embeddings.

### Integration test scenarios

Beyond unit tests in each story, this story adds integration tests that verify cross-story behavior:

1. **Cache + async**: An async analysis caches its result; a subsequent sync analysis for the same JD hits the cache.
2. **Warm index + parallel composition**: After warm index is loaded, parallel composition runs use the same warm index (no reload between resume and cover letter retrieval).
3. **HITL UX + parallel composition**: Enter-to-confirm at Gate B triggers parallel composition correctly.
4. **Full pipeline with all optimizations**: A complete `run_generation_pipeline` call with caching, warm index, parallel composition, and streamlined HITL — verifying timing breakdown keys and output correctness.

## Acceptance Criteria

### AC1: Parallel composition produces identical output to sequential
- **Given** a fixed set of analysis and atoms inputs
- **When** `run_generation_pipeline` runs with parallel composition
- **And** `run_generation_pipeline` runs with sequential fallback (via mocked ThreadPoolExecutor failure)
- **Then** the `resume_dict` and `cl_dict` outputs are byte-identical

### AC2: Cache hit/miss behavior verified
- **Given** a seeded temp DB with the cache table (migration 013)
- **When** `invoke()` is called twice with the same inputs and a DB connection
- **Then** the first call invokes the LLM (cache miss), the second does not (cache hit)
- **And** both return the same result

### AC3: Async analyze-jd spawns and completes
- **Given** a seeded temp DB with a captured application
- **When** the async analysis worker function is called directly (bypassing subprocess for test determinism)
- **Then** the `background_tasks` row transitions pending -> running -> completed
- **And** an `application_analysis` record exists in the DB

### AC4: Warm index singleton reuse verified
- **Given** a seeded temp DB with accepted atoms and embeddings
- **When** `expand_candidates()` is called twice without modifying embeddings
- **Then** `SentenceTransformer.__init__` is invoked exactly once (not twice)

### AC5: HITL Enter-to-confirm at all gates
- **Given** empty input (just `\n`) at each gate
- **When** Gates A, B, and C process the input
- **Then** Gate A returns `CONFIRMED`, Gate B returns the selected atoms (not aborted), Gate C returns `"render"`

### AC6: Full pipeline integration
- **Given** a fully seeded temp DB (application, confirmed analysis, accepted atoms with embeddings, cache table, background_tasks table)
- **When** `run_generation_pipeline` is run with `skip_hitl=True` and mocked LLM
- **Then** the pipeline completes with `status='success'`
- **And** `timing_breakdown` contains keys: `retrieval_ms`, `composition_parallel_ms`, `composition_resume_ms`, `composition_cover_letter_ms`, `lint_ms`, `render_ms`, `delivery_ms`, `total_ms`
- **And** `delivery_directory` is a valid path containing `resume.pdf` and `cover_letter.pdf`

### AC7: No cross-test state leakage
- **Given** all tests in the Module I test suite
- **When** tests run in any order
- **Then** no test depends on module-level singleton state from a previous test (warm index is reset between tests via `CARER_WARM_INDEX=0` or explicit singleton reset)

## Test Definition

### Unit Tests (consolidated from 14.1--14.5)

**Parallel Composition (14.1):**
- `test_parallel_composition_both_succeed`
- `test_parallel_composition_resume_fails`
- `test_parallel_composition_cover_letter_fails`
- `test_parallel_composition_fallback_sequential`
- `test_parallel_timing_keys`
- `test_parallel_prompt_model_versions`

**Async Analyze (14.2):**
- `test_async_flag_creates_task`
- `test_async_spawns_subprocess`
- `test_status_flag_pending`
- `test_status_flag_completed`
- `test_status_flag_failed`
- `test_status_flag_not_found`
- `test_sync_mode_unchanged`
- `test_async_worker_success`
- `test_async_worker_failure`

**Content-Hash Cache (14.3):**
- `test_cache_miss_stores_result`
- `test_cache_hit_returns_cached`
- `test_cache_miss_on_prompt_change`
- `test_cache_miss_on_input_change`
- `test_no_cache_flag_bypasses`
- `test_clear_cache_deletes_all`
- `test_failed_invocation_not_cached`
- `test_no_conn_skips_cache`
- `test_cache_key_determinism`

**Warm Embedding Index (14.4):**
- `test_warm_index_first_load`
- `test_warm_index_reuse`
- `test_warm_index_invalidation`
- `test_warm_index_disabled`
- `test_warm_index_staleness_check_query`
- `test_warm_index_empty_embeddings`

**Streamlined HITL UX (14.5):**
- `test_gate_a_enter_confirms`
- `test_gate_a_c_still_confirms`
- `test_gate_a_e_still_edits`
- `test_gate_a_a_still_aborts`
- `test_gate_a_prompt_text`
- `test_gate_b_enter_confirms`
- `test_gate_b_prompt_text`
- `test_gate_c_enter_renders`
- `test_gate_c_enter_renders_with_lint_failure`
- `test_gate_c_p_still_previews`
- `test_gate_c_a_still_aborts`
- `test_gate_c_prompt_text`

### Integration Tests

- `test_parallel_vs_sequential_identical` — Run `run_generation_pipeline` twice (once parallel, once with forced sequential fallback). Compare outputs byte-for-byte.
- `test_cache_round_trip` — Call `invoke()` with mocked LLM, verify cache write. Call again, verify cache hit (no LLM call). Compare outputs.
- `test_async_worker_caches_result` — Run the async analysis worker. Verify the analysis result is cached. Call `invoke()` again with the same inputs and verify cache hit.
- `test_warm_index_across_retrievals` — Call `expand_candidates()` twice. Verify model loaded once. Modify embeddings. Call again. Verify model reloaded.
- `test_full_pipeline_with_all_optimizations` — Seed a complete DB. Run `run_generation_pipeline(skip_hitl=True)` with mocked LLM. Verify success, all timing keys present, delivery dir populated.

## Files to Create/Modify

- `tests/unit/test_module_i.py` — Comprehensive test file for all Module I features: parallel composition, async analysis, caching, warm index, HITL UX (create)
- `tests/integration/test_module_i_integration.py` — Integration tests for cross-story interactions (create)
- `tests/fixtures/` — Add mock LLM response fixtures for composition and analysis if not already present (modify if needed)
- `tests/conftest.py` — Add shared fixtures for seeded DB with migrations through 013, mock SentenceTransformer, and warm index reset (modify)
