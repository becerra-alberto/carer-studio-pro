---
id: "11.4"
epic: 11
title: "Regression Runner: Live Mode"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: medium
estimation: small
depends_on: ["11.1", "11.3"]
batch: 4
---

# Story 11.4 --- Regression Runner: Live Mode

## User Story
As a developer intentionally updating prompt versions, I want to run `run_regressions --live` to see how real LLM outputs compare to golden expectations, so that I can update golden fixtures when the change is intentional and beneficial.

## Technical Context

### Extending `run_regressions()` in `pipeline/regression.py`

The `run_regressions()` function (created in Story 11.1) already accepts a `live: bool` parameter. Story 11.1 implements the `live=False` (mock) path. This story implements the `live=True` path.

**Changes to the per-fixture loop when `live=True`:**

#### Step 4: Analysis (live)

Instead of using `expected_analysis.json` directly, invoke the real JD analyzer:
```python
from pipeline.analyzer import analyze_jd
analysis_result = analyze_jd(
    conn,
    application_id,
    claude_cli=None,  # uses default claude CLI
    skip_hitl=True,
)
```

This calls `pipeline.llm.invoke()` which spawns a `claude -p` subprocess. The live analysis output is then compared field-by-field against `expected_analysis.json` to report diffs. Diffs are stored in `regression_fixture_results.analysis_diffs`.

**Key difference from mock mode:** In mock mode, analysis diffs are always zero (the expected analysis IS the analysis). In live mode, the LLM may produce different `must_haves`, `keywords`, `rubric` weights, etc. These diffs are informational -- they show how the current prompt version behaves differently from the golden expectation.

#### Step 6: Composition (live)

Instead of loading mock composition responses from fixture files, invoke the real composers:
```python
from pipeline.composer import compose_resume, compose_cover_letter

resume_obj = compose_resume(analysis_dict, atoms_dicts, claude_cli=None)
cover_letter_obj = compose_cover_letter(analysis_dict, cl_atoms_dicts, claude_cli=None)
```

The live composition outputs are then passed to `lint_outputs()` identically to mock mode. The linter comparison against `thresholds.json` works the same way.

**Live composition diffs:** The live resume and cover letter are compared structurally against the mock fixture responses (`mock_resume_response.json`, `mock_cover_letter_response.json`). Diffs are reported but do not automatically trigger FAIL -- only threshold violations trigger FAIL. This allows developers to see how prompt changes affect output quality without requiring exact output match.

#### Unchanged Steps

- **Step 2-3 (temp DB creation and seeding):** Identical to mock mode. Each fixture still gets an isolated temp DB.
- **Step 5 (retrieval + reranking):** Identical to mock mode. Retrieval is deterministic and not LLM-dependent.
- **Step 7 (linter):** Identical. Thresholds are evaluated the same way.
- **Step 8-10 (status computation, DB storage, terminal report):** Identical logic. The `mode` field in `regression_runs` is set to `"live"` instead of `"mock"`.

#### Analysis Re-analysis Handling

When `live=True`, the `analyze_jd()` function writes a draft analysis to the temp DB's `application_analysis` table. However, the golden analysis was already seeded in Step 3 with `status='confirmed'`. To avoid the idempotency guard in `analyze_jd()` (which raises `ValueError` if an analysis already exists), the live path must:
1. Skip seeding the golden analysis in Step 3 when `live=True`.
2. Let `analyze_jd()` create the analysis from scratch.
3. After `analyze_jd()` returns, compare its output against `expected_analysis.json` to compute diffs.
4. Confirm the analysis (set `status='confirmed'`) before proceeding to retrieval.

#### Error Handling in Live Mode

If a `claude -p` invocation fails (`LLMInvocationError`) or produces unparseable output (`LLMParseError`), the fixture is marked as `fail` with the error details recorded in the appropriate diffs JSON. The regression runner does not halt -- it continues to the next fixture.

### CLI Integration

The `--live` flag in the `run_regressions` CLI (Story 11.2) passes through to `run_regressions(live=True)`. No additional CLI changes are needed.

### Test Strategy

Live mode tests mock the `claude -p` subprocess at the `subprocess.run` level (not at the `pipeline.llm.invoke` level) to verify the live code path is exercised without making real API calls. The mock subprocess returns deterministic JSON matching the golden fixture expectations but with minor variations to test diff reporting.

## Acceptance Criteria

### AC0: Pre-flight Check
- **Given** the spec references `pipeline.analyzer.analyze_jd(conn, application_id, claude_cli=None, skip_hitl=True)`, `pipeline.composer.compose_resume(analysis, atoms, claude_cli=None)`, `pipeline.composer.compose_cover_letter(analysis, atoms, claude_cli=None)`, and `pipeline.llm.invoke()`
- **When** the developer verifies these imports resolve
- **Then** all function signatures match the current codebase: `analyze_jd` returns a dict, `compose_resume` returns `ResumeJSON`, `compose_cover_letter` returns `CoverLetterJSON`

### AC1: Live Code Path Exercised
- **Given** golden fixtures exist and `claude -p` subprocess is mocked to return valid JSON
- **When** `run_regressions(live=True)` is called
- **Then** the analysis step invokes `analyze_jd()` (which calls `pipeline.llm.invoke()`), the composition step invokes `compose_resume()` and `compose_cover_letter()` (which call `pipeline.llm.invoke()`), and no mock fixture files are used for analysis or composition

### AC2: Live Diffs Reported
- **Given** the mocked `claude -p` subprocess returns analysis output that differs from `expected_analysis.json` (e.g., different `must_haves` ordering)
- **When** `run_regressions(live=True)` completes
- **Then** the `analysis_diffs` JSON in `regression_fixture_results` contains the field-level differences between live and expected analysis

### AC3: Live Results Stored with Correct Mode
- **Given** `run_regressions(live=True)` completes
- **When** the `regression_runs` table is queried
- **Then** the run record has `mode = 'live'`, correct `prompt_versions`, and per-fixture results in `regression_fixture_results`

### AC4: LLM Failure Handled Gracefully
- **Given** the mocked subprocess returns a non-zero exit code for one fixture's analysis
- **When** `run_regressions(live=True)` is called
- **Then** that fixture is marked `fail` with error details, and the runner continues to process remaining fixtures

### AC5: Mock Mode Unchanged
- **Given** the live mode implementation is added
- **When** `run_regressions(live=False)` is called (mock mode)
- **Then** behavior is identical to Story 11.1 -- no subprocess calls, fixture mocks used, all existing tests pass

## Test Definition

### Unit Tests (`tests/unit/test_regression.py` -- modify)

- `test_live_mode_with_mock_subprocess` -- Patch `subprocess.run` to return deterministic JSON matching the golden fixtures. Call `run_regressions(live=True)`. Assert `analyze_jd` was called (via the subprocess mock being invoked with a prompt containing JD analyzer content). Assert `compose_resume` and `compose_cover_letter` were called (via subprocess invocations with composition prompt content). Assert overall result structure is valid.
- `test_live_diffs_reported` -- Patch `subprocess.run` to return analysis JSON with a modified `must_haves` list (one item reworded). Call `run_regressions(live=True)`. Assert `analysis_diffs` in the fixture result is non-empty and identifies the changed field.
- `test_live_results_stored` -- Patch `subprocess.run` to return valid fixture responses. Call `run_regressions(live=True, db_path=temp_db)`. Query `regression_runs`. Assert `mode = 'live'`. Query `regression_fixture_results`. Assert per-fixture rows exist with populated `lint_scores` and `analysis_diffs`.

## Files to Create/Modify
- `pipeline/regression.py` -- Extend `run_regressions()` with live mode code path (modify)
- `tests/unit/test_regression.py` -- Add live mode tests with mocked subprocess (modify)
