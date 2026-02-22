---
id: "4.5"
epic: 4
title: "Module E Unit Tests"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["4.1", "4.2", "4.3", "4.4"]
batch: 6
---

# Story 4.5 --- Module E Unit Tests

## User Story
As a developer, I want a comprehensive unit test suite for the Composer module so that all validation rules, citation auditing, repair logic, and edge cases are covered by automated tests that run without any real LLM calls.

## Technical Context

This story consolidates and extends the unit tests introduced incrementally in stories 4.1--4.4. While each prior story defines its own test cases, this story ensures the full test suite is coherent, complete, and covers cross-cutting edge cases that only emerge when all components are integrated.

### Architecture decisions

- **All tests in `tests/unit/test_composer.py`**: a single test file for the entire Composer module. Tests are organized into classes by component: `TestComposeResume`, `TestComposeCoverLetter`, `TestCitationAudit`, `TestRepairLoop`, `TestEdgeCases`.
- **No real LLM calls**: all tests mock `pipeline.llm.invoke` or use the `claude_shim.py` test fixture. Fixtures in `tests/fixtures/` provide pre-defined valid and invalid LLM responses.
- **Fixture manipulation pattern**: tests load a valid base fixture (e.g., `resume_response.json`) and then mutate specific fields to trigger validation failures. This avoids maintaining dozens of separate fixture files for every edge case.
- **Additional invalid fixtures**: two new fixture files (`composer_invalid_citation.json`, `composer_missing_atom_ids.json`) provide canonical examples of specific failure modes for readability and documentation.
- **Test isolation**: each test uses fresh Pydantic model instances. No shared mutable state between tests. Database interactions are not tested here --- those belong in integration tests.

### Key files

- `tests/unit/test_composer.py` --- complete test suite for Module E.
- `tests/fixtures/resume_response.json` --- valid resume fixture (from 4.1).
- `tests/fixtures/cover_letter_response.json` --- valid cover letter fixture (from 4.2).
- `tests/fixtures/repair_response.json` --- valid repair fixture (from 4.4).
- `tests/fixtures/composer_invalid_citation.json` --- resume response with atom_ids not in selection set.
- `tests/fixtures/composer_missing_atom_ids.json` --- resume response with empty atom_ids on a bullet.

## Acceptance Criteria

### AC1: Valid responses pass all validation
- **Given** the `resume_response.json` and `cover_letter_response.json` fixtures
- **When** `compose_resume()` and `compose_cover_letter()` process them (via mocked LLM)
- **Then** both return validated Pydantic models without raising any errors

### AC2: Missing atom_ids fails validation
- **Given** a resume response where one bullet has `atom_ids: []`
- **When** validation runs
- **Then** `CompositionError` is raised with an error identifying the bullet with empty atom_ids

### AC3: Citation audit catches outside atom_ids
- **Given** a resume response citing atom_id `"outside-999"` and a selection set that does not contain it
- **When** `citation_audit()` runs
- **Then** the audit result has `passed=False` and `outside_ids` contains `"outside-999"`

### AC4: Repair invoked exactly once on failure
- **Given** a composition that fails initial validation
- **When** the repair loop executes
- **Then** `llm.invoke` is called exactly 2 times total (1 initial + 1 repair)

### AC5: Double failure marks composition as failed
- **Given** both initial and repair outputs fail validation
- **When** `compose_resume()` completes
- **Then** `CompositionError` is raised with both `original_errors` and `repair_errors` populated

### AC6: Word count limits enforced on resume
- **Given** a resume with summary > 60 words or a bullet > 25 words
- **When** validation runs
- **Then** `CompositionError` is raised with the specific word-count violation

### AC7: Word count limits enforced on cover letter
- **Given** a cover letter with opening > 80 words, body paragraph > 100 words, or closing > 60 words
- **When** validation runs
- **Then** `CompositionError` is raised with the specific section and word-count violation

### AC8: Cover letter requires at least 2 body paragraphs
- **Given** a cover letter response with only 1 body paragraph
- **When** validation runs
- **Then** `CompositionError` is raised stating minimum 2 body paragraphs required

### AC9: Must-haves cross-reference enforced
- **Given** a cover letter where no body paragraph has `must_haves_addressed` matching any analysis must-have
- **When** `compose_cover_letter()` validates
- **Then** `CompositionError` is raised referencing the must-haves requirement

### AC10: All tests pass without network or LLM access
- **Given** the test suite is run with `pytest tests/unit/test_composer.py`
- **When** no `claude` binary is available and no network is reachable
- **Then** all tests pass (all LLM calls are mocked)

## Test Definition

### Unit Tests

**Resume validation tests (TestComposeResume):**
- `test_valid_resume_passes_schema_and_citation`: Load `resume_response.json`, mock `llm.invoke`, call `compose_resume()`. Assert returns `ResumeJSON`.
- `test_resume_missing_atom_ids_on_bullet`: Modify fixture to have empty `atom_ids` on one bullet. Assert `CompositionError`.
- `test_resume_missing_atom_ids_on_summary`: Modify fixture to have empty `summary.atom_ids`. Assert `CompositionError`.
- `test_resume_summary_exceeds_60_words`: Modify fixture summary to 65 words. Assert `CompositionError` with word-count error.
- `test_resume_bullet_exceeds_25_words`: Modify fixture bullet to 30 words. Assert `CompositionError` with word-count error.
- `test_resume_fewer_experience_than_roles`: Set `distinct_role_count=5`, fixture has 3 entries. Assert `CompositionError`.
- `test_resume_empty_skills_section`: Set `skills.categories = []`. Assert `CompositionError`.

**Cover letter validation tests (TestComposeCoverLetter):**
- `test_valid_cover_letter_passes_schema_and_citation`: Load `cover_letter_response.json`, mock `llm.invoke`, call `compose_cover_letter()`. Assert returns `CoverLetterJSON`.
- `test_cover_letter_only_one_body_paragraph`: Modify fixture to 1 body paragraph. Assert `CompositionError`.
- `test_cover_letter_opening_exceeds_80_words`: Modify opening to 85 words. Assert `CompositionError`.
- `test_cover_letter_body_exceeds_100_words`: Modify one body paragraph to 110 words. Assert `CompositionError`.
- `test_cover_letter_closing_exceeds_60_words`: Modify closing to 65 words. Assert `CompositionError`.
- `test_cover_letter_empty_atom_ids_on_section`: Test each section (opening, body, closing) with empty atom_ids. Assert `CompositionError` for each.
- `test_cover_letter_no_must_haves_addressed`: Remove all `must_haves_addressed`. Assert `CompositionError`.

**Citation audit tests (TestCitationAudit):**
- `test_citation_audit_all_valid`: All cited atom_ids in selection. Assert `passed=True`.
- `test_citation_audit_outside_id_fails`: One cited id not in selection. Assert `passed=False`, `outside_ids` non-empty.
- `test_citation_audit_invalid_fixture`: Load `composer_invalid_citation.json`, run audit against selection missing the invalid id. Assert `passed=False`.
- `test_citation_audit_missing_atom_ids_fixture`: Load `composer_missing_atom_ids.json`. Assert Pydantic validation catches the empty array before audit runs.
- `test_citation_audit_uncited_selection_informational`: Selection has extra atoms not cited. Assert `passed=True`, `uncited_selection_ids` populated.
- `test_citation_audit_empty_selection`: Output cites one atom, selection is empty. Assert `passed=False`.
- `test_citation_audit_cover_letter_all_sections`: Cover letter with atom_ids in opening, 2 body paragraphs, closing. Assert all are collected.

**Repair loop tests (TestRepairLoop):**
- `test_repair_invoked_on_validation_failure`: Mock initial response as invalid, repair as valid. Assert 2 `llm.invoke` calls and valid return.
- `test_repair_invoked_on_citation_failure`: Mock initial response as passing schema but failing citation, repair as valid. Assert 2 calls and valid return.
- `test_double_failure_raises_composition_error`: Both responses invalid. Assert `CompositionError` with `original_errors` and `repair_errors`.
- `test_repair_not_invoked_on_success`: Mock valid response on first call. Assert `llm.invoke` called exactly once (no repair).
- `test_repair_called_at_most_once`: Both fail. Assert `llm.invoke` called exactly 2 times.
- `test_cover_letter_repair_on_failure`: Same repair pattern for cover letter. Assert `CoverLetterJSON` returned after successful repair.

**Edge cases (TestEdgeCases):**
- `test_compose_resume_llm_invocation_error_propagates`: Mock `llm.invoke` to raise `LLMInvocationError`. Assert it propagates without entering repair loop.
- `test_compose_resume_llm_parse_error_propagates`: Mock `llm.invoke` to raise `LLMParseError`. Assert it propagates without entering repair loop.
- `test_composition_error_attributes_populated`: Trigger a failure and inspect all attributes of `CompositionError` (raw_output, errors, prompt_version, original_errors, repair_errors).

## Files to Create/Modify

- `tests/unit/test_composer.py` --- Complete test suite for all Composer module components (modify, extends from story 4.3 creation)
- `tests/fixtures/composer_invalid_citation.json` --- Resume response with atom_id not in selection set (create)
- `tests/fixtures/composer_missing_atom_ids.json` --- Resume response with empty atom_ids on a bullet (create)
