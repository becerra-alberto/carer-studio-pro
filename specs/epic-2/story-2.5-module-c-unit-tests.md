---
id: "2.5"
epic: 2
title: "Module C Comprehensive Unit Tests"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["2.1", "2.2", "2.3"]
batch: 4
---

# Story 2.5 --- Module C Comprehensive Unit Tests

## User Story
As a developer, I want comprehensive test coverage for all Module C components so that I can refactor and extend the JD analyzer, HITL gate, and CLI with confidence that regressions are caught immediately.

## Technical Context

### Test Strategy
This story fills coverage gaps left by the per-story test definitions in 2.1-2.4 and adds cross-cutting integration-style tests that exercise multiple Module C components together. It also creates the invalid response fixture used across multiple test scenarios.

### Test Fixture Files
- `tests/fixtures/jd_analysis_response.json` -- Already created in Story 2.1. Contains a fully valid LLM response for the JD analyzer, used as the "golden" mock response.
- `tests/fixtures/jd_analysis_invalid.json` -- New. Contains an LLM response that is structurally valid JSON but fails Pydantic validation in multiple ways: empty `must_haves`, rubric weights summing to 0.7, invalid `role_archetype` value. Used to test fail-closed behavior comprehensively.

### Fixture Design Principles
Both fixture files must be self-consistent:
- Valid fixture: All rubric weights sum to exactly 1.0. All required arrays are non-empty. All enum values are valid members. The response matches the structure that `claude -p --json-schema` would produce.
- Invalid fixture: Designed to trigger specific known validation failure modes. Each invalid aspect is documented with a comment in the test that references it.

### Test Categories

**1. Analyzer Module Tests** (`tests/unit/test_analyzer.py`):
- Valid mock response path: LLM returns `jd_analysis_response.json` content, assert DB record created with correct field mapping, assert `analysis_version` is a 64-character hex string, assert `status = 'draft'`.
- Invalid mock response path: LLM returns `jd_analysis_invalid.json` content, assert `ValidationError` raised, assert zero rows in `application_analysis`, assert error message contains specific field names.
- Idempotency: Call `analyze_jd` twice for the same application_id. Assert the second call raises an appropriate error (not a duplicate key crash) or handles the existing record gracefully.
- Application with missing description: Insert application with `description = NULL`. Assert `ValueError` with specific message.
- Application with empty string description: Insert application with `description = ''`. Assert `ValueError`.

**2. HITL Gate A Tests** (`tests/unit/test_hitl.py`):
- Display format verification: Capture output, assert contains all PRD-mandated sections in order (header, seniority, archetype, must-haves, nice-to-haves, keywords, rubric, dealbreakers, action prompt).
- Confirm flow: Assert DB record transitions from `draft` to `confirmed`.
- Abort flow: Assert DB record remains `draft`.
- Edit flow (must_haves): Feed 'e' -> 'must_haves' -> new JSON list -> 'c'. Assert DB updated, status confirmed.
- Edit flow (rubric with invalid sum): Feed 'e' -> 'rubric' -> invalid weights -> assert error -> valid weights -> 'c'. Assert final DB state correct.
- skip_hitl=True: Assert zero bytes written to output_fn, status becomes `confirmed`.
- EOF/keyboard interrupt: Feed empty input (simulating Ctrl+D). Assert graceful exit without crash.

**3. CLI Tests** (`tests/unit/test_cli.py`):
- Help text: `analyze_jd(["--help"])` exits 0.
- Missing required arg: `analyze_jd([])` exits 2.
- `--skip-hitl` flag parsed correctly.
- `--debug` sets DEBUG log level.
- `--db` overrides default path.
- Entry point callable assertion.

**4. Cross-Component Tests** (added to `tests/unit/test_analyzer.py`):
- Full happy path with mock LLM: Create application in DB -> call `analyze_jd` with mocked LLM -> call `display_analysis` with auto-confirm -> assert final DB state is `status = 'confirmed'` with all fields populated.
- Error propagation: Mock LLM raising `LLMInvocationError` at the analyzer level. Assert the CLI-level wrapper catches it and the DB has no analysis record.

## Acceptance Criteria

### AC1: Valid Response Fixture Produces Correct DB Record
- **Given** the `jd_analysis_response.json` fixture is loaded as the mock LLM response
- **When** `analyze_jd()` processes it against a fixture application
- **Then** the resulting `application_analysis` DB record has: all list fields as proper JSON arrays, rubric as a JSON object with 4 keys, `role_archetype` and `seniority_level` as valid enum strings, `analysis_version` as a 64-char hex string, `status = 'draft'`, and `created_at`/`updated_at` as ISO timestamps

### AC2: Invalid Response Fixture Triggers Fail-Closed
- **Given** the `jd_analysis_invalid.json` fixture is loaded as the mock LLM response
- **When** `analyze_jd()` processes it
- **Then** a `ValidationError` is raised listing all validation failures (empty must_haves, invalid rubric sum, invalid archetype), zero rows exist in `application_analysis`, and the raw output is available in the exception context for logging

### AC3: HITL Display Contains All PRD Sections
- **Given** a valid analysis record and application metadata
- **When** `display_analysis()` renders to a captured StringIO
- **Then** the output contains, in order: the `=== JD Analysis:` header, `Seniority:`, `Archetype:`, `Must-haves:` with numbered items, `Nice-to-haves:` with numbered items, `Top keywords:`, `Rubric weights:` with 4 aligned entries, `Dealbreakers:`, and the `[C]onfirm  [E]dit  [A]bort >` prompt

### AC4: Edit Flow Persists and Re-validates
- **Given** a displayed analysis at the HITL gate
- **When** the user edits the rubric with valid new weights and confirms
- **Then** the DB record reflects the new rubric values, the weight sum is re-validated before persistence, and the final `status = 'confirmed'`

### AC5: Full Suite Passes from Cold Clone
- **Given** a fresh checkout with dependencies installed
- **When** `pytest tests/unit/test_analyzer.py tests/unit/test_hitl.py` is run
- **Then** all tests pass with zero failures and zero warnings about missing fixtures or imports

### AC6: No Real LLM or Network Calls
- **Given** any test in the Module C test suite
- **When** the test executes
- **Then** no real `claude -p` subprocess is spawned, no network requests are made, and all LLM responses come from fixture files or mock return values

## Test Definition

### Unit Tests
- `test_valid_fixture_db_record_fields`: Full field-by-field assertion of the DB record created from the valid fixture.
- `test_invalid_fixture_validation_errors`: Assert `ValidationError` enumerates all three known invalid aspects of the fixture.
- `test_idempotency_second_call`: Two calls to `analyze_jd` for the same application. Assert second call handled gracefully.
- `test_null_description_error_message`: Assert `ValueError` message contains "no job description".
- `test_empty_description_error_message`: Assert `ValueError` message contains "no job description".
- `test_hitl_display_section_order`: Parse captured output into sections, assert correct ordering per PRD.
- `test_hitl_edit_rubric_persist_revalidate`: Edit rubric flow with valid weights. Assert DB rubric matches new values.
- `test_hitl_eof_graceful_exit`: Feed EOF. Assert function returns without exception.
- `test_full_happy_path_mocked`: Application -> analyze_jd (mocked LLM) -> display_analysis (auto-confirm) -> assert confirmed record.
- `test_error_propagation_no_db_write`: Mock LLM error -> assert no analysis in DB.

## Files to Create/Modify
- `tests/unit/test_analyzer.py` -- Add comprehensive analyzer tests including cross-component happy path and edge cases (modify)
- `tests/unit/test_hitl.py` -- Add comprehensive HITL gate tests including edit flows, EOF handling, section ordering (modify)
- `tests/fixtures/jd_analysis_invalid.json` -- Invalid mock LLM response with multiple validation failures (create)
