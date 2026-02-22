---
id: "5.1"
epic: 5
title: "Deterministic Linter"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: large
depends_on: ["1.2", "1.3"]
batch: 3
---

# Story 5.1 — Deterministic Linter

## User Story
As a pipeline operator, I want a fully deterministic linter that validates composed resume and cover letter JSON against configurable quality thresholds so that structurally deficient or low-quality outputs are caught before rendering, without any LLM involvement.

## Technical Context
The linter runs after Module E composition and before Module F rendering. It is the first deterministic quality gate in the generation pipeline. No LLM calls are made -- all checks are pure Python operating on the composed JSON structures and the confirmed `application_analysis` record.

The linter implements `lint_outputs()` which accepts a resume JSON dict, a cover letter JSON dict, and an `application_analysis` record (for keyword list). It returns a `LintResult` Pydantic model instance (defined in `pipeline/models/lint.py` by Story 1.2) matching the PRD schema: `pass` (bool), `scores` (LintScores), `failures` (list[str]), `warnings` (list[str]), and `fix_suggestions` (list[FixSuggestion]).

**Note:** The `LintResult`, `LintScores`, and `FixSuggestion` Pydantic models are created by Story 1.2 in `pipeline/models/lint.py`. This story imports them — it does not recreate them. The linter module (`pipeline/linter.py`) imports from `pipeline.models.lint`.

**Lint checks implemented:**

1. **Keyword coverage** -- Counts what percentage of `application_analysis.keywords` appear (case-insensitive substring match) in the concatenation of all resume text fields (summary, bullets, skills items). Default threshold: 70%. Below threshold = failure.

2. **Quantification rate** -- Percentage of experience bullets containing at least one numeric token (digit sequence, percentage, dollar amount). Default threshold: 50%. Below threshold = failure.

3. **Repetition check** -- Extracts all 5-word sliding window phrases from the resume body (summary + all bullets). Any phrase appearing 2+ times across the document = warning (not failure). The count of repeated phrases is reported.

4. **Length estimate** -- Estimates page count from word count using a heuristic: ~300 words per US Letter page with 0.75in margins and standard resume formatting. Resume > 2 pages = failure. Cover letter > 1 page = failure. No external dependencies for this calculation.

5. **Section completeness** -- Verifies all required sections exist and are non-empty. Resume requires: header (with name), summary, experience (>0 entries), skills (>0 categories). Cover letter requires: recipient, opening, body (>=2 paragraphs), closing. Missing/empty section = failure.

6. **Bullet length** -- Flags any experience bullet exceeding 25 words. Each over-length bullet = failure with a fix_suggestion pointing to the specific location (e.g., `experience[1].bullets[3]`).

7. **Readability** -- Flesch-Kincaid grade level computed on the cover letter body text (all paragraphs concatenated). Uses a syllable-counting heuristic (vowel group counting with common English adjustments -- no external NLP dependencies). Grade > 14 = warning. The syllable heuristic counts consecutive vowel groups in each word, adjusts for silent-e endings, and ensures a minimum of 1 syllable per word.

All threshold values are read from `Settings` (via `pipeline/config.py`). The linter never hardcodes thresholds -- it reads them from the settings dataclass, which sources from environment variables with sensible defaults.

`pass` is `True` only when `failures` is empty. Warnings do not affect `pass`.

**Key files:**
- `pipeline/config.py` -- Settings dataclass extended with lint threshold fields
- `pipeline/linter.py` -- New module with `lint_outputs()`, `LintResult`, and all check functions
- `tests/fixtures/linter_resume.json` -- Fixture resume JSON with known characteristics for deterministic testing

## Acceptance Criteria

### AC1: Keyword Coverage Below Threshold Fails
- **Given** a resume JSON and an `application_analysis` with 10 keywords, where the resume text contains only 6 of those keywords
- **When** `lint_outputs()` is called with the default 70% threshold
- **Then** `LintResult.pass` is `False`, `scores.keyword_coverage` is `0.6`, and `failures` contains a message mentioning "keyword coverage" and "60%" and "70%"

### AC2: Keyword Coverage At or Above Threshold Passes
- **Given** a resume JSON containing 8 of 10 analysis keywords
- **When** `lint_outputs()` is called with the default 70% threshold
- **Then** `scores.keyword_coverage` is `0.8` and no keyword-related entry appears in `failures`

### AC3: Quantification Rate Below Threshold Fails
- **Given** a resume with 10 experience bullets, of which only 4 contain numeric metrics
- **When** `lint_outputs()` is called with the default 50% threshold
- **Then** `LintResult.pass` is `False`, `scores.quantification_rate` is `0.4`, and `failures` contains a message about quantification rate

### AC4: Repetition Check Detects Repeated Phrases
- **Given** a resume where the exact 5-word phrase "managed cross functional engineering teams" appears in two different bullets
- **When** `lint_outputs()` is called
- **Then** `scores.repetition_count` is >= 1, and `warnings` contains a message identifying the repeated phrase

### AC5: Length Estimate Flags Over-Length Resume
- **Given** a resume with total word count exceeding 600 words (estimated > 2 pages)
- **When** `lint_outputs()` is called
- **Then** `failures` contains a message about estimated page count exceeding 2 pages, and `scores.estimated_resume_pages` is > 2.0

### AC6: Length Estimate Flags Over-Length Cover Letter
- **Given** a cover letter with total word count exceeding 300 words (estimated > 1 page)
- **When** `lint_outputs()` is called
- **Then** `failures` contains a message about cover letter exceeding 1 page, and `scores.estimated_cover_letter_pages` is > 1.0

### AC7: Section Completeness Detects Missing Sections
- **Given** a resume JSON missing the `skills` section entirely
- **When** `lint_outputs()` is called
- **Then** `LintResult.pass` is `False` and `failures` contains a message about missing "skills" section

### AC8: Bullet Length Flags Over-Length Bullets
- **Given** a resume with one bullet at 30 words in `experience[0].bullets[2]`
- **When** `lint_outputs()` is called
- **Then** `failures` contains a bullet length message and `fix_suggestions` contains an entry with `location: "experience[0].bullets[2]"` and an `issue` mentioning "exceeds 25 words"

### AC9: Readability Score Computed and Flagged
- **Given** a cover letter body with highly complex academic prose (Flesch-Kincaid grade > 14)
- **When** `lint_outputs()` is called
- **Then** `scores.readability_grade` is > 14 and `warnings` contains a readability message (does not cause failure)

### AC10: All Thresholds Read from Settings
- **Given** environment variable `CARER_KEYWORD_COVERAGE_THRESHOLD` set to `0.50`
- **When** `lint_outputs()` is called with a resume achieving 55% keyword coverage
- **Then** the lint passes on keyword coverage (55% >= 50% custom threshold)

### AC11: Pass Is True Only When Failures Is Empty
- **Given** a resume and cover letter that meet all thresholds with zero failures but have repetition warnings
- **When** `lint_outputs()` is called
- **Then** `LintResult.pass` is `True`, `warnings` is non-empty, and `failures` is empty

## Test Definition

### Unit Tests

- `test_keyword_coverage_below_threshold_fails` -- Construct a resume with 6/10 keywords present and analysis with 10 keywords. Assert `lint_result.pass` is False, `scores["keyword_coverage"]` == 0.6, and failures mention keyword coverage.
- `test_keyword_coverage_above_threshold_passes` -- Construct a resume with 8/10 keywords. Assert no keyword-related failure.
- `test_keyword_coverage_case_insensitive` -- Verify that "Python" in the resume matches "python" in the keyword list.
- `test_quantification_rate_below_threshold` -- 4/10 bullets with numbers. Assert `scores["quantification_rate"]` == 0.4 and failure present.
- `test_quantification_rate_at_threshold` -- 5/10 bullets with numbers (exactly 50%). Assert no quantification failure.
- `test_quantification_detects_percentages_and_dollars` -- Bullets with "40%", "$2M", "3x" are all counted as quantified.
- `test_repetition_detects_five_word_repeat` -- Two bullets sharing "managed cross functional engineering teams". Assert warning present and `repetition_count` >= 1.
- `test_repetition_ignores_four_word_overlap` -- Two bullets sharing a 4-word phrase. Assert no repetition warning.
- `test_length_estimate_resume_over_two_pages` -- Resume with 650 words. Assert failure for > 2 pages.
- `test_length_estimate_resume_under_two_pages` -- Resume with 500 words. Assert no length failure.
- `test_length_estimate_cover_letter_over_one_page` -- Cover letter with 350 words. Assert failure.
- `test_section_completeness_missing_skills` -- Resume JSON with `skills` key absent. Assert failure.
- `test_section_completeness_empty_experience` -- Resume JSON with `experience: []`. Assert failure.
- `test_section_completeness_cover_letter_one_paragraph` -- Cover letter with only 1 body paragraph. Assert failure (minimum 2 required).
- `test_bullet_length_flags_long_bullets` -- Bullet with 30 words at known index. Assert failure and correct fix_suggestion location.
- `test_bullet_length_passes_at_limit` -- Bullet with exactly 25 words. Assert no failure.
- `test_readability_high_grade_warns` -- Cover letter body with complex text. Assert warning and `readability_grade` > 14.
- `test_readability_normal_grade_no_warning` -- Cover letter body with simple text. Assert no readability warning.
- `test_syllable_count_heuristic` -- Verify `_count_syllables("experience")` == 4, `_count_syllables("the")` == 1, `_count_syllables("area")` == 3.
- `test_thresholds_from_settings` -- Set `CARER_KEYWORD_COVERAGE_THRESHOLD=0.50` in environment, construct Settings, call lint_outputs with 55% coverage. Assert pass on keyword check.
- `test_pass_true_only_when_no_failures` -- Resume with warnings but no failures. Assert `pass` is True.
- `test_pass_false_with_any_failure` -- Resume with one failure. Assert `pass` is False regardless of other checks passing.
- `test_lint_result_schema_matches_prd` -- Assert `LintResult` output dict has keys: `pass`, `scores`, `failures`, `warnings`, `fix_suggestions` with correct types.
- `test_fixture_resume_lints_deterministically` -- Load `tests/fixtures/linter_resume.json` and run lint twice. Assert identical results both times.

## Files to Create/Modify
- `pipeline/linter.py` -- New module: `lint_outputs()` function and all check functions (`_check_keyword_coverage`, `_check_quantification_rate`, `_check_repetition`, `_check_length_estimate`, `_check_section_completeness`, `_check_bullet_length`, `_check_readability`), syllable heuristic `_count_syllables()`, Flesch-Kincaid calculator. Imports `LintResult`, `LintScores`, `FixSuggestion` from `pipeline.models.lint` (Story 1.2) — does NOT redefine them (create)
- `pipeline/config.py` -- Uses threshold fields already defined by Story 1.3: `keyword_coverage_threshold` (0.70), `quantification_rate_threshold` (0.50), `max_resume_pages` (2), `max_cover_letter_pages` (1), `readability_max_grade` (14.0). Add two new fields not in Story 1.3: `lint_max_bullet_words` (int, default 25, env `CARER_LINT_MAX_BULLET_WORDS`), `lint_words_per_page` (int, default 300, env `CARER_LINT_WORDS_PER_PAGE`) (modify)
- `tests/unit/test_linter.py` -- Unit tests for all lint checks and edge cases (create)
- `tests/fixtures/linter_resume.json` -- Fixture resume JSON with known keyword coverage, quantification rate, bullet lengths, and word count for deterministic test assertions (create)
