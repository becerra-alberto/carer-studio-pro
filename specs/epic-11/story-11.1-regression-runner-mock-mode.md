---
id: "11.1"
epic: 11
title: "Regression Runner: Mock Mode"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: critical
estimation: large
depends_on: ["10.1", "10.2", "9.2", "9.3"]
batch: 3
---

# Story 11.1 --- Regression Runner: Mock Mode

## User Story
As a developer modifying prompts or ranking logic, I want to run `run_regressions` in mock mode to verify I have not degraded output quality, so that I catch regressions before they affect real applications.

## Technical Context

### New Module: `pipeline/regression.py`

Create the regression runner module. The primary entry point is `run_regressions()`, which orchestrates per-fixture regression testing against golden expectations without making real LLM calls (in mock mode).

#### `run_regressions(fixture_names=None, live=False, db_path=None)`

**Signature:**
```python
def run_regressions(
    fixture_names: list[str] | None = None,
    *,
    live: bool = False,
    db_path: str | None = None,
) -> dict[str, Any]:
```

**Algorithm (mock mode, `live=False`):**

For each golden fixture directory under `tests/golden/<fixture_name>/`:

1. **Load fixture files:**
   - `jd.txt` -- full JD text
   - `atoms.json` -- atom fixture set (minimum 15 atoms per fixture)
   - `expected_analysis.json` -- expected `ApplicationAnalysis` output
   - `expected_selection.json` -- expected atom selection (ordered list of atom_ids)
   - `thresholds.json` -- minimum acceptable lint scores
   - `metadata.json` -- fixture metadata (name, role, company, date, notes)

2. **Create isolated temp DB:** Each fixture gets its own temporary SQLite database created via `tempfile.NamedTemporaryFile`. Apply all migrations via `pipeline.db.migrator.run_migrations()`. The real database is never touched.

3. **Seed temp DB:** Insert a fixture application record (company, job_title, description from `metadata.json` and `jd.txt`). Insert all atoms from `atoms.json` with `review_status='accepted'`. Insert roles referenced by atoms. Insert the expected analysis from `expected_analysis.json` with `status='confirmed'`.

4. **Run analysis (mock):** In mock mode, skip the LLM call entirely. Use `expected_analysis.json` as the analysis output. Compare field-by-field against the seeded analysis for diff reporting (in mock mode, diffs should be zero).

5. **Run retrieval + reranking:** Use the same routing logic as `pipeline/generate.py` Stage 3: check if `atom_embeddings` table has any rows. If embeddings exist, call `expand_candidates(conn, analysis_dict)` then `constrained_rerank(expanded, analysis_dict, n_select=12)` from `pipeline.hybrid_retriever`. If no embeddings exist, fall back to `rank_atoms(conn, analysis_dict)` from `pipeline.retriever`. Take the top 12 atoms by score. Compare the resulting atom_id selection and rank order against `expected_selection.json`. Classify:
   - Exact match: `pass`
   - Same atom_ids, different order: `warn` (minor reordering)
   - Atoms added or removed: `fail`

6. **Run composition (mock):** In mock mode, load pre-defined fixture composition responses from `tests/golden/<fixture_name>/mock_resume_response.json` and `mock_cover_letter_response.json`. These substitute for the LLM `compose_resume()` and `compose_cover_letter()` calls. Feed the mock outputs into `lint_outputs()` from `pipeline.linter`.

   **IMPORTANT:** `lint_outputs()` expects an `ApplicationAnalysis` Pydantic model instance (not a dict) as its `analysis` parameter. The regression runner must construct this model from the fixture's `expected_analysis.json` data:
   ```python
   from pipeline.models.analysis import ApplicationAnalysis
   analysis_model = ApplicationAnalysis.model_validate({**analysis_dict, "application_id": application_id})
   ```

7. **Run linter:** Call `lint_outputs(resume_dict, cover_letter_dict, analysis_model, settings)` from `pipeline.linter`. Compare lint scores against `thresholds.json`:
   - `keyword_coverage >= min_keyword_coverage`
   - `quantification_rate >= min_quantification_rate`
   - `estimated_resume_pages <= max_estimated_pages_resume`
   - Must-haves covered count >= `required_must_haves_covered`
   - Required atom types present in selection (from `required_atom_types_present`)

8. **Compute per-fixture status:**
   - `pass` -- analysis diffs are zero, selection matches exactly, all thresholds met.
   - `warn` -- minor selection reordering only (no atoms added/removed), all thresholds met.
   - `fail` -- atoms added or removed from selection, or any threshold not met.

9. **Store results:** Write to `regression_runs` and `regression_fixture_results` tables in the target database (either `db_path` or default `data/pipeline.db`). The regression_runs table stores the overall run metadata, prompt versions, and overall status. The regression_fixture_results table stores per-fixture analysis_status, selection_status, lint_status, overall_status, and JSON diff details.

10. **Print terminal report:** Format output per PRD FR-13:
```
=== Regression Report: [timestamp] ===
Prompt versions: analyzer_v[N], composer_resume_v[N], composer_cover_letter_v[N]
Fixtures: [total]  Pass: [N]  Warn: [N]  Fail: [N]

FIXTURE: senior_data_engineer        PASS
  Analysis:  PASS (no diffs)
  Selection: PASS
  Lint:      PASS (keyword_coverage 0.81 >= 0.70)
...
```

**Key constraints:**
- All pipeline invocations pass `skip_hitl=True` internally. HITL gates are never triggered.
- The regression runner never writes to the real atom/application tables. Fixture data lives in isolated temp DBs.
- In mock mode, zero `claude -p` subprocess calls are made.
- The `--fixture <name>` flag filters to a single named fixture.
- Total mock-mode execution must complete in under 60 seconds for all 3 fixtures.

### Database Tables (from migration 010)

The regression runner stores results in tables created by migration `010_regression_tables.sql` (Epic 10):

- `regression_runs`: `regression_run_id`, `started_at`, `ended_at`, `prompt_versions` (JSON), `fixture_names` (JSON array), `overall_status` (pass/warn/fail), `report_json`, `mode` (mock/live).
- `regression_fixture_results`: (`regression_run_id`, `fixture_name`) composite PK, `analysis_status`, `selection_status`, `lint_status`, `overall_status`, `analysis_diffs` (JSON), `selection_diffs` (JSON), `lint_scores` (JSON), `lint_threshold_results` (JSON).

### Golden Fixture Discovery

Fixtures are auto-discovered by scanning `tests/golden/` for subdirectories containing the required files (`jd.txt`, `atoms.json`, `expected_analysis.json`, `expected_selection.json`, `thresholds.json`, `metadata.json`). When `fixture_names` is provided, only those named fixtures are run.

### Dependencies on Prior Stories

- **10.1 (Golden Fixture Restructure):** Provides the `tests/golden/<fixture_name>/` directory structure with all required files.
- **10.2 (Regression DB Migration):** Provides the `regression_runs` and `regression_fixture_results` tables.
- **9.2 (Constrained Reranker):** Provides `constrained_rerank()` for the hybrid retrieval path.
- **9.3 (Wire Hybrid Retriever):** Provides `ScoredAtom.semantic_similarity_score` field and the routing logic pattern (check `atom_embeddings` count) that the regression runner replicates.

## Acceptance Criteria

### AC0: Pre-flight Check
- **Given** the spec references `pipeline.retriever.rank_atoms`, `pipeline.hybrid_retriever.expand_candidates`, `pipeline.hybrid_retriever.constrained_rerank`, `pipeline.linter.lint_outputs`, `pipeline.db.migrator.run_migrations`, `pipeline.llm.load_prompt`, and `pipeline.models.analysis.ApplicationAnalysis`
- **When** the developer verifies these imports resolve
- **Then** all referenced function signatures match the current codebase: `rank_atoms(conn, analysis)`, `expand_candidates(conn, analysis, top_k=40)`, `constrained_rerank(candidates, analysis, n_select, ...)`, `lint_outputs(resume, cover_letter, analysis_model, settings)` (note: `analysis` parameter is an `ApplicationAnalysis` Pydantic model, not a dict), `run_migrations(db_path)`, `load_prompt(name) -> (template, path, hash)`

### AC1: Mock Mode All-PASS on 3 Fixtures
- **Given** 3 golden fixtures exist with consistent expected outputs
- **When** `run_regressions()` is called with default arguments (mock mode)
- **Then** all 3 fixtures produce `overall_status = pass`, the overall regression run status is `pass`, and zero `claude -p` calls are made

### AC2: Fixture Mismatch Produces FAIL
- **Given** a golden fixture where `expected_selection.json` contains an atom_id that the retriever would not select
- **When** `run_regressions()` is called
- **Then** that fixture produces `selection_status = fail` and `overall_status = fail`

### AC3: Minor Reordering Produces WARN
- **Given** a fixture where the retriever produces the same atom_ids as `expected_selection.json` but in a different rank order
- **When** `run_regressions()` is called
- **Then** that fixture produces `selection_status = warn` and `overall_status = warn`

### AC4: Single Fixture via --fixture
- **Given** 3 golden fixtures exist
- **When** `run_regressions(fixture_names=["senior_data_engineer"])` is called
- **Then** only the `senior_data_engineer` fixture is executed, results contain only that fixture, and the other 2 fixtures are not touched

### AC5: Performance Under 60 Seconds
- **Given** all 3 golden fixtures
- **When** `run_regressions()` is called in mock mode
- **Then** total execution time is under 60 seconds

### AC6: skip_hitl Always Passed
- **Given** the regression runner is executing any fixture
- **When** the internal pipeline stages are invoked
- **Then** every invocation that accepts a `skip_hitl` parameter receives `skip_hitl=True`, and no HITL prompts appear

### AC7: Results Stored in DB Tables
- **Given** `run_regressions()` completes
- **When** the `regression_runs` and `regression_fixture_results` tables are queried
- **Then** one `regression_runs` row exists with correct `mode`, `overall_status`, `prompt_versions`, and `fixture_names`; one `regression_fixture_results` row per fixture exists with correct status fields and JSON diff data

## Test Definition

### Unit Tests (`tests/unit/test_regression.py`)

- `test_mock_mode_all_pass` -- Seed 3 golden fixtures with matching expected outputs. Run `run_regressions()`. Assert all 3 fixtures produce `overall_status = pass`. Assert overall run status is `pass`. Assert no subprocess calls were made.
- `test_fixture_mismatch_fail` -- Modify one fixture's `expected_selection.json` to include an atom_id not produced by the retriever. Run `run_regressions()`. Assert that fixture produces `overall_status = fail` with `selection_status = fail`.
- `test_minor_reorder_warn` -- Modify one fixture's `expected_selection.json` to swap two atom positions while keeping the same atom_ids. Run `run_regressions()`. Assert `selection_status = warn` and `overall_status = warn`.
- `test_single_fixture` -- Run `run_regressions(fixture_names=["senior_data_engineer"])`. Assert only 1 fixture result is returned. Assert it is the `senior_data_engineer` fixture.
- `test_performance_60s` -- Run `run_regressions()` with all 3 fixtures. Assert wall-clock time < 60 seconds.
- `test_skip_hitl` -- Verify that all internal pipeline invocations pass `skip_hitl=True`. Use mocking to intercept calls and assert the parameter.
- `test_results_stored` -- Run `run_regressions()`. Query `regression_runs` and `regression_fixture_results`. Assert correct row counts, statuses, and JSON content.

## Files to Create/Modify
- `pipeline/regression.py` -- Regression runner module with `run_regressions()` (create)
- `tests/unit/test_regression.py` -- Unit tests for regression runner mock mode (create)
