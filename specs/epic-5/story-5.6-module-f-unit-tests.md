---
id: "5.6"
epic: 5
title: "Module F Unit Tests"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["5.1", "5.3", "5.4"]
batch: 6
---

# Story 5.6 — Module F Unit Tests

## User Story
As a developer, I want comprehensive unit tests covering Module F edge cases and cross-module interactions so that the linter, renderer, and deliverer are verified against boundary conditions, regression scenarios, and integration points before the golden run integration test.

## Technical Context
Stories 5.1, 5.3, and 5.4 each define their own initial unit tests alongside implementation. This story adds targeted edge-case and cross-cutting tests that exercise Module F's components in scenarios that span story boundaries or test subtle failure modes not covered by the per-story tests.

This story modifies existing test files created by previous stories rather than creating entirely new test modules. The focus is on:

1. **Linter edge cases** -- Boundary values at exact thresholds, empty inputs, and combined failure modes where multiple checks fail simultaneously.
2. **Renderer edge cases** -- PDF generation with Playwright when available (graceful skip when not), template population with edge-case data (empty arrays, very long strings, Unicode).
3. **Deliverer edge cases** -- Slugification of extreme inputs, versioned paths with high version numbers, run_summary.md completeness validation against all required fields.

**Playwright test strategy:** PDF rendering tests that exercise real Playwright/Chromium are guarded with `pytest.importorskip("playwright")`. If Playwright is not installed in the test environment, these tests skip gracefully rather than failing. Mock-based tests cover the rendering logic without Playwright. This dual strategy ensures CI environments without Chromium can still run the test suite.

**Fixture files:** Tests use the fixtures created in earlier stories:
- `tests/fixtures/linter_resume.json` (from Story 5.1) -- Known resume JSON with specific characteristics
- Inline fixture dicts are used for edge-case tests that require specific malformed or boundary-case data

**Key convention:** All test functions follow the pattern `test_{module}_{behavior_under_test}` and are placed in the existing test file for the respective module.

## Acceptance Criteria

### AC1: Linter Threshold Boundary Tests
- **Given** a resume with exactly 70% keyword coverage (7/10 keywords) and a 70% threshold
- **When** `lint_outputs()` is called
- **Then** keyword coverage does NOT appear in failures (at-threshold is a pass)

### AC2: Linter Combined Failures
- **Given** a resume that fails keyword coverage, quantification rate, and has over-length bullets simultaneously
- **When** `lint_outputs()` is called
- **Then** `failures` contains exactly 3 entries (one for each failing check), `pass` is False, and each failure message correctly identifies its check

### AC3: Linter with Empty Resume
- **Given** a resume JSON with empty `experience: []` and empty `skills: {categories: []}`
- **When** `lint_outputs()` is called
- **Then** section completeness failures are reported for both experience and skills, quantification rate is reported as 0%, and the function does not raise an unhandled exception

### AC4: Repetition Check with Normalized Whitespace
- **Given** a resume with "led the team to deliver" and "led  the  team  to  deliver" (extra spaces) in two bullets
- **When** the repetition check runs
- **Then** the whitespace-normalized phrases are detected as duplicates

### AC5: Deliverer Correct Slugified Path
- **Given** company "McKinsey & Company" and role "Associate (Data & Analytics)"
- **When** the delivery path is computed
- **Then** the path is `{base}/mckinsey_company/associate_data_analytics/{date}/`

### AC6: Deliverer Re-Run Creates v2
- **Given** a base date directory already exists
- **When** `deliver()` is called for the same company/role/date
- **Then** the output goes to a `_v2` directory and all 6 files are present

### AC7: Template Population Correct
- **Given** a fixture resume JSON with 2 experience entries, 3 bullets each, and 2 education entries
- **When** `populate_template("resume_v1.html", resume_json)` is called
- **Then** the HTML contains all 2 company names, all 6 bullet texts, and all 2 institution names in the correct order

### AC8: run_summary.md Contains All Required Fields
- **Given** a completed delivery
- **When** `run_summary.md` is read and parsed
- **Then** it contains: run_id, each atom_id with a text preview, keyword coverage percentage, each must-have with covered/uncovered status, all lint scores (keyword_coverage, quantification_rate, repetition_count, estimated pages, readability grade), prompt version(s), model version(s), template version(s), and the delivery directory path

### AC9: PDF Test Uses Playwright If Available
- **Given** the test environment has Playwright and Chromium installed
- **When** `test_render_pdf_produces_valid_file` runs
- **Then** it produces a real PDF file with `%PDF` magic bytes and non-zero size

### AC10: PDF Test Skips Gracefully Without Playwright
- **Given** the test environment does not have Playwright installed
- **When** `test_render_pdf_produces_valid_file` runs
- **Then** the test is skipped with a `pytest.skip` message mentioning Playwright, and no test failure is reported

## Test Definition

### Unit Tests (Linter Edge Cases -- `tests/unit/test_linter.py`)

- `test_keyword_coverage_at_exact_threshold_passes` -- 7/10 keywords present, 70% threshold. Assert no keyword failure. (AC1)
- `test_keyword_coverage_one_below_threshold_fails` -- 6.9/10 effective keywords (use 69 out of 100 to test boundary). Assert failure. (AC1)
- `test_combined_failures_all_independent` -- Resume failing keyword (60%), quantification (30%), and bullet length (one 35-word bullet). Assert exactly 3+ distinct failure entries and `pass` is False. (AC2)
- `test_empty_experience_section_completeness` -- `experience: []`. Assert section completeness failure for experience. (AC3)
- `test_empty_skills_section_completeness` -- `skills: {"categories": []}`. Assert section completeness failure for skills. (AC3)
- `test_quantification_rate_zero_bullets` -- Resume with zero experience bullets. Assert `quantification_rate` is 0.0 and either a section completeness failure or a graceful 0% score (no division-by-zero crash). (AC3)
- `test_repetition_normalized_whitespace` -- Two bullets with the same phrase differing only in whitespace. Assert repetition detected. (AC4)
- `test_repetition_case_insensitive` -- "Led the team to deliver" and "led the team to deliver". Assert repetition detected (if case normalization is applied).
- `test_lint_with_unicode_text` -- Resume containing accented characters (e.g., "resume" with e-acute) and CJK characters. Assert no crash and all checks complete.
- `test_readability_with_very_short_text` -- Cover letter body with 5 words. Assert readability calculation does not crash and returns a numeric grade.
- `test_readability_with_single_sentence` -- One sentence cover letter body. Assert grade is computed without error.

### Unit Tests (Renderer Edge Cases -- `tests/unit/test_renderer.py`)

- `test_populate_template_empty_experience_array` -- Resume JSON with `experience: []`. Assert template renders without error, experience section is empty but present. (AC7)
- `test_populate_template_long_strings` -- Resume with a 500-character bullet text. Assert no truncation in output HTML.
- `test_populate_template_unicode_in_fields` -- Name with accented characters, skills with special Unicode. Assert correct rendering in HTML.
- `test_populate_template_correct_order` -- 3 experience entries. Assert they appear in the HTML in the same order as the JSON array. (AC7)
- `test_render_pdf_valid_file_with_playwright` -- `pytest.importorskip("playwright")`. Render a simple HTML string. Assert output file starts with `%PDF` and size > 0. (AC9)
- `test_render_pdf_skip_without_playwright` -- If Playwright is not available, this test is the `importorskip` guard that causes the skip. (AC10)
- `test_render_pdf_mock_chromium_launch` -- Mock Playwright entirely. Assert `chromium.launch()` is called with `headless=True`, `page.pdf()` is called with correct margin and format args.

### Unit Tests (Deliverer Edge Cases -- `tests/unit/test_deliverer.py`)

- `test_slugify_unicode_chars` -- `_slugify("Munchen Analytik GmbH")` (with u-umlaut). Assert produces valid ASCII slug with umlaut stripped or transliterated.
- `test_slugify_empty_string` -- `_slugify("")`. Assert returns empty string or raises ValueError (document behavior).
- `test_slugify_all_special_chars` -- `_slugify("@#$%^&*")`. Assert returns empty string or raises ValueError.
- `test_next_versioned_path_high_version` -- Directories up to `_v9` exist. Assert returns `_v10`. (not just single-digit support)
- `test_deliver_correct_slugified_path_complex` -- "McKinsey & Company" / "Associate (Data & Analytics)". Assert `mckinsey_company/associate_data_analytics/`. (AC5)
- `test_deliver_rerun_v2` -- Create base directory, run deliver. Assert output in `_v2` dir with all 6 files. (AC6)
- `test_run_summary_contains_all_fields` -- After delivery, read `run_summary.md`. Assert presence of: run_id, at least one atom_id, keyword coverage %, at least one must-have item, lint scores (keyword_coverage, quantification_rate, repetition_count, estimated pages, readability_grade), prompt version, model version, template version, delivery path. (AC8)
- `test_run_summary_atom_previews` -- Assert each atom in run_selection has its ID and a text preview (first N characters) in run_summary.md.
- `test_run_summary_uncovered_must_haves_listed` -- With 2 uncovered must-haves, assert both appear under an "Uncovered" heading in run_summary.md.
- `test_deliver_creates_parent_directories` -- Delivery to a base path that does not yet exist (nested). Assert all intermediate directories are created (equivalent to `mkdir -p`).

## Files to Create/Modify
- `tests/unit/test_linter.py` -- Add edge-case tests: exact threshold boundary, combined failures, empty inputs, whitespace normalization, Unicode, readability edge cases (modify)
- `tests/unit/test_renderer.py` -- Add edge-case tests: empty arrays, long strings, Unicode, correct order, Playwright real/mock/skip tests (modify)
- `tests/unit/test_deliverer.py` -- Add edge-case tests: Unicode slugification, empty/special-char slugs, high version numbers, complex slugified paths, run_summary field completeness (modify)
