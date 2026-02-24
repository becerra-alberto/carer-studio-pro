---
id: "4.4"
epic: 4
title: "Quality Gate Unit Tests"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: medium
depends_on: ["4.2", "4.3"]
---

# Story 4.4 — Quality Gate Unit Tests

## User Story
As a pipeline developer, I want comprehensive unit tests for the quality gate so that threshold logic, repair triggering, report merging, and edge cases are verified without depending on real LLM output.

## Technical Context
These tests validate the quality gate machinery, not prompt quality. All LLM calls are mocked via `MockProvider` (from the intelligence provider framework, Story 1.3). Test fixtures use resume and cover letter JSON matching the `ResumeJSON` and `CoverLetterJSON` schemas already used by the composer.

**Test strategy:**
- **Model tests:** Validate `BulletQualityScore` and `QualityGateResult` construction, validation, and serialization.
- **Evaluator tests:** Mock provider returns predetermined evaluator JSON; verify `evaluate_quality()` correctly parses it into `QualityGateResult` and applies threshold logic.
- **Repair tests:** Mock provider returns predetermined repair JSON; verify `repair_quality()` returns positionally matched improved bullets.
- **Gate logic tests:** Verify threshold configuration changes pass/fail behavior; verify repair is triggered on failure; verify single-attempt limit.
- **Merge tests:** Verify `LintResult` with quality fields correctly computes `merged_pass`.
- **Skip tests:** Verify skip flag prevents quality gate invocation.

**Fixture data:**
- `weak_resume_fixture`: Resume JSON with 5 deliberately weak bullets (task-only, vague verbs, no metrics, no commercial relevance, generic).
- `strong_resume_fixture`: Resume JSON with 5 strong bullets (outcome-driven, quantified, role-aligned, evidence-backed, specific).
- `mock_evaluator_response_weak`: JSON matching evaluator output schema, scoring weak bullets below 3.0 with issues and revision instructions.
- `mock_evaluator_response_strong`: JSON matching evaluator output schema, scoring strong bullets above 3.0 with empty issues.
- `mock_repair_response`: JSON list of improved bullet strings.

All fixtures defined as pytest fixtures or module-level constants within the test file.

## Acceptance Criteria

### AC1: Weak bullets flagged correctly
- **Given** a fixture resume with deliberately weak bullets and a mock evaluator response that scores them below 3.0
- **When** `evaluate_quality()` is called with the mock provider
- **Then** the returned `QualityGateResult` has `quality_pass=False`, each weak bullet's `BulletQualityScore` has a non-empty `issues` list and a populated `revision_instruction`

### AC2: Strong bullets pass cleanly
- **Given** a fixture resume with strong bullets and a mock evaluator response that scores them above 3.0
- **When** `evaluate_quality()` is called with the mock provider
- **Then** the returned `QualityGateResult` has `quality_pass=True`, each bullet's `issues` list is empty

### AC3: Repair loop triggered on failure
- **Given** `evaluate_quality()` returns `quality_pass=False`
- **When** the quality gate pipeline step processes the result
- **Then** `repair_quality()` is called with the failing bullets, and a second `evaluate_quality()` is called with the repaired output

### AC4: Skip flag prevents invocation
- **Given** the skip quality gate flag is `True`
- **When** the pipeline step is executed
- **Then** `evaluate_quality()` is never called and quality fields in `LintResult` are `None`

### AC5: Merged lint report completeness
- **Given** a `LintResult` extended with quality gate fields
- **When** serialized to JSON
- **Then** the JSON contains both structural fields (`pass_`, `scores`, `failures`, `warnings`, `fix_suggestions`) and quality fields (`quality_pass`, `quality_scores`, `quality_failures`, `quality_warnings`, `quality_provider`, `overall_quality_score`)

### AC6: Threshold configuration affects verdict
- **Given** a `QualityGateResult` with 4 out of 10 bullets below 3.0 (40% failure rate)
- **When** threshold is set to 30%
- **Then** `quality_pass=False`
- **When** threshold is changed to 50%
- **Then** `quality_pass=True`

## Test Definition

### Unit Tests

**Model validation tests (pipeline/models/quality.py):**
- `test_bullet_quality_score_valid`: Construct with valid data, assert all fields correct.
- `test_bullet_quality_score_out_of_range`: Score of 6.0 raises `ValidationError`.
- `test_bullet_quality_score_negative`: Score of -1.0 raises `ValidationError`.
- `test_quality_gate_result_round_trip`: JSON serialize and deserialize, assert equality.
- `test_revision_instruction_none_for_passing`: Passing bullet has `revision_instruction=None`.

**Evaluator tests (pipeline/quality_gate.py):**
- `test_evaluate_quality_weak_bullets`: Mock provider returns weak scores; assert `quality_pass=False`, correct issue count.
- `test_evaluate_quality_strong_bullets`: Mock provider returns strong scores; assert `quality_pass=True`, zero issues.
- `test_evaluate_quality_invalid_llm_output`: Mock provider returns garbage; assert `quality_pass=False`, `quality_failures` contains parse error.
- `test_evaluate_quality_without_enriched_atoms`: Pass `None` for enriched atoms; assert evaluator still runs and returns valid result.
- `test_evaluate_quality_provider_recorded`: Assert `quality_provider` in result matches mock provider name.

**Repair tests (pipeline/quality_gate.py):**
- `test_repair_quality_returns_improved_bullets`: Mock provider returns repair JSON; assert list length matches input, strings are non-empty.
- `test_repair_quality_positional_match`: Assert output[i] corresponds to input[i].

**Gate logic tests (wiring from Story 4.3):**
- `test_quality_gate_pass_no_repair`: Passing quality result; `repair_quality` not called.
- `test_quality_gate_fail_triggers_repair`: Failing quality result; `repair_quality` called once.
- `test_quality_gate_fail_after_repair_proceeds`: Both evaluations fail; pipeline proceeds with failures in lint result.
- `test_skip_quality_gate_flag`: Skip flag set; `evaluate_quality` not called, quality fields `None`.

**Threshold tests:**
- `test_threshold_30_percent_4_of_10_fails`: 40% below threshold at 30% -> fail.
- `test_threshold_50_percent_4_of_10_passes`: 40% below threshold at 50% -> pass.
- `test_threshold_0_percent_always_fails`: Any bullet below 3.0 -> fail.

**Merge tests (pipeline/models/lint.py):**
- `test_merged_pass_both_true`: `pass_=True`, `quality_pass=True` -> `merged_pass=True`.
- `test_merged_pass_structural_fail`: `pass_=False`, `quality_pass=True` -> `merged_pass=False`.
- `test_merged_pass_quality_fail`: `pass_=True`, `quality_pass=False` -> `merged_pass=False`.
- `test_merged_pass_quality_none`: `pass_=True`, `quality_pass=None` -> `merged_pass=True`.

## Files to Create/Modify
- `tests/unit/test_quality_gate.py` — All quality gate unit tests (create)
