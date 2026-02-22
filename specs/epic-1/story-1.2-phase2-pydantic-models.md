---
id: "1.2"
epic: 1
title: "Phase 2 Pydantic Models"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: large
depends_on: []
---

# Story 1.2 — Phase 2 Pydantic Models

## User Story
As a developer, I want Pydantic models for all Phase 2 data structures so that every LLM output and inter-module data exchange is schema-validated before database writes or downstream consumption, enforcing the fail-closed rule.

## Technical Context
Phase 1 established the pattern: Pydantic models in `pipeline/models/` validated against strict schemas with field validators and model validators. Phase 2 extends this with models for four domains: JD analysis, run tracking, document composition, and linting.

All models use Pydantic v2 (`BaseModel`, `Field`, `field_validator`, `model_validator`). Enums use `StrEnum` for SQLite compatibility (stored as plain strings). JSON arrays are typed as `list[str]`. UUIDs are typed as `str` (matching the Phase 1 TEXT UUID convention).

**Analysis models** (`pipeline/models/analysis.py`):
- `RoleArchetype` enum: engineering, product, data, design, operations, leadership, other.
- `SeniorityLevel` enum: junior, mid, senior, staff, principal, lead, manager, director, vp, exec.
- `AnalysisStatus` enum: draft, confirmed.
- `Rubric` model with four float fields (keyword_coverage, domain_fit, impact, leadership) and a model validator ensuring their sum equals 1.0 within tolerance of 0.001.
- `ApplicationAnalysis` model aggregating all JD analysis fields with non-empty list validators on must_haves and keywords.

**Run models** (`pipeline/models/run.py`):
- `RunStatus` enum: in_progress, success, failed, aborted.
- `Run` model with run_id, application_id, timestamps, version tracking dicts, status, optional failure_reason, hitl_overrides dict, timing_breakdown dict.
- `RunSelection` model with run_id, atom_id, rank_score (0-1 range), rank_position (positive int), reason_codes list, keywords_covered list.
- `RunOutput` model with run_id and optional paths/JSON content strings.

**Composition models** (`pipeline/models/composition.py`):
- `ResumeHeader`, `ResumeSummary` (text max 60 words, non-empty atom_ids), `ResumeBullet` (text max 25 words, non-empty atom_ids, keywords_covered), `ResumeExperience`, `SkillCategory`, `ResumeSkills` (non-empty atom_ids), `ResumeEducation`, `ResumeJSON` (wrapping all sections).
- `CoverLetterRecipient`, `CoverLetterOpening` (text max 80 words, non-empty atom_ids), `CoverLetterBodyParagraph` (text max 100 words, non-empty atom_ids, must_haves_addressed), `CoverLetterClosing` (text max 60 words, non-empty atom_ids), `CoverLetterJSON` (wrapping all sections, min 2 body paragraphs).
- Word count validators are field validators that split on whitespace and check length.

**Lint models** (`pipeline/models/lint.py`):
- `LintScores` with keyword_coverage (float), quantification_rate (float), repetition_count (int >= 0), estimated_resume_pages (float), estimated_cover_letter_pages (float), readability_grade (float).
- `FixSuggestion` with location, issue, suggestion strings (all non-empty).
- `LintResult` with pass_ (aliased as "pass" in JSON), scores (LintScores), failures (list[str]), warnings (list[str]), fix_suggestions (list[FixSuggestion]). A model validator enforces that `pass_` is True only when failures is empty.

All models re-exported from `pipeline/models/__init__.py`.

## Acceptance Criteria

### AC1: Analysis Enums and Rubric Validation
- **Given** a `Rubric` instance with weights keyword_coverage=0.4, domain_fit=0.3, impact=0.2, leadership=0.1
- **When** the model is instantiated
- **Then** it validates successfully because the weights sum to 1.0

- **Given** a `Rubric` with weights summing to 0.95
- **When** the model is instantiated
- **Then** a `ValidationError` is raised because the sum deviates from 1.0 by more than 0.001

### AC2: ApplicationAnalysis Enforces Non-Empty Required Lists
- **Given** an `ApplicationAnalysis` with `must_haves = []`
- **When** the model is instantiated
- **Then** a `ValidationError` is raised because must_haves must contain at least one item

- **Given** an `ApplicationAnalysis` with `keywords = []`
- **When** the model is instantiated
- **Then** a `ValidationError` is raised because keywords must contain at least one item

### AC3: Resume Composition Word Limits
- **Given** a `ResumeSummary` with text containing 61 words
- **When** the model is instantiated
- **Then** a `ValidationError` is raised for exceeding the 60-word summary limit

- **Given** a `ResumeBullet` with text containing 26 words
- **When** the model is instantiated
- **Then** a `ValidationError` is raised for exceeding the 25-word bullet limit

### AC4: All Composition Sections Require atom_ids
- **Given** a `ResumeSummary` with `atom_ids = []`
- **When** the model is instantiated
- **Then** a `ValidationError` is raised because atom_ids must not be empty

- **Given** a `CoverLetterBodyParagraph` with `atom_ids = []`
- **When** the model is instantiated
- **Then** a `ValidationError` is raised because atom_ids must not be empty

### AC5: Cover Letter Requires Minimum Two Body Paragraphs
- **Given** a `CoverLetterJSON` with only one body paragraph
- **When** the model is instantiated
- **Then** a `ValidationError` is raised because at least 2 body paragraphs are required

### AC6: LintResult Pass/Fail Consistency
- **Given** a `LintResult` with `pass_ = True` and `failures = ["keyword coverage below threshold"]`
- **When** the model is instantiated
- **Then** a `ValidationError` is raised because pass cannot be True when failures is non-empty

- **Given** a `LintResult` with `pass_ = False` and `failures = ["keyword coverage below threshold"]`
- **When** the model is instantiated
- **Then** it validates successfully

### AC7: Models Re-exported from Package Init
- **Given** the `pipeline/models/__init__.py` file has been updated
- **When** importing `from pipeline.models import ApplicationAnalysis, Rubric, ResumeJSON, CoverLetterJSON, LintResult, Run, RunSelection, RunOutput`
- **Then** all imports succeed without error

## Test Definition

### Unit Tests

**Analysis models:**
- `test_rubric_valid_weights` -- Rubric with weights summing to exactly 1.0 validates successfully.
- `test_rubric_within_tolerance` -- Rubric with weights summing to 1.0005 validates successfully (within 0.001 tolerance).
- `test_rubric_outside_tolerance` -- Rubric with weights summing to 0.95 raises ValidationError.
- `test_rubric_weights_sum_exceeds` -- Rubric with weights summing to 1.05 raises ValidationError.
- `test_role_archetype_valid_values` -- Each of the 7 valid RoleArchetype values can be used in ApplicationAnalysis.
- `test_role_archetype_invalid` -- An invalid archetype string raises ValidationError.
- `test_seniority_level_valid_values` -- Each of the 10 valid SeniorityLevel values can be used.
- `test_seniority_level_invalid` -- An invalid seniority string raises ValidationError.
- `test_analysis_must_haves_nonempty` -- ApplicationAnalysis with empty must_haves raises ValidationError.
- `test_analysis_keywords_nonempty` -- ApplicationAnalysis with empty keywords raises ValidationError.
- `test_analysis_valid_full` -- A fully populated ApplicationAnalysis with valid data validates successfully.
- `test_analysis_status_enum` -- Only 'draft' and 'confirmed' are accepted for AnalysisStatus.

**Run models:**
- `test_run_status_enum` -- Only 'in_progress', 'success', 'failed', 'aborted' are accepted.
- `test_run_valid` -- A fully populated Run model validates successfully.
- `test_run_selection_rank_score_range` -- rank_score below 0 or above 1 raises ValidationError.
- `test_run_selection_rank_position_positive` -- rank_position of 0 or negative raises ValidationError.
- `test_run_selection_valid` -- A valid RunSelection model validates successfully.
- `test_run_output_valid` -- A RunOutput with all optional fields as None validates successfully.

**Composition models:**
- `test_resume_summary_word_limit_pass` -- Summary with exactly 60 words validates.
- `test_resume_summary_word_limit_fail` -- Summary with 61 words raises ValidationError.
- `test_resume_summary_atom_ids_nonempty` -- Summary with empty atom_ids raises ValidationError.
- `test_resume_bullet_word_limit_pass` -- Bullet with exactly 25 words validates.
- `test_resume_bullet_word_limit_fail` -- Bullet with 26 words raises ValidationError.
- `test_resume_bullet_atom_ids_nonempty` -- Bullet with empty atom_ids raises ValidationError.
- `test_cover_letter_opening_word_limit` -- Opening with 81 words raises ValidationError.
- `test_cover_letter_body_paragraph_word_limit` -- Body paragraph with 101 words raises ValidationError.
- `test_cover_letter_closing_word_limit` -- Closing with 61 words raises ValidationError.
- `test_cover_letter_min_body_paragraphs` -- CoverLetterJSON with 1 body paragraph raises ValidationError.
- `test_cover_letter_valid_two_paragraphs` -- CoverLetterJSON with 2 body paragraphs validates.
- `test_resume_json_full_valid` -- A complete ResumeJSON with all sections validates.
- `test_cover_letter_json_full_valid` -- A complete CoverLetterJSON with all sections validates.
- `test_resume_skills_atom_ids_nonempty` -- ResumeSkills with empty atom_ids raises ValidationError.

**Lint models:**
- `test_lint_result_pass_true_no_failures` -- LintResult with pass_=True and failures=[] validates.
- `test_lint_result_pass_true_with_failures` -- LintResult with pass_=True and non-empty failures raises ValidationError.
- `test_lint_result_pass_false_with_failures` -- LintResult with pass_=False and non-empty failures validates.
- `test_lint_result_pass_false_no_failures` -- LintResult with pass_=False and failures=[] validates (conservative manual override scenario).
- `test_lint_scores_valid` -- LintScores with all valid numeric fields validates.
- `test_lint_scores_negative_repetition` -- LintScores with repetition_count < 0 raises ValidationError.
- `test_fix_suggestion_nonempty_fields` -- FixSuggestion with empty location raises ValidationError.
- `test_lint_result_json_alias` -- Serializing LintResult produces `"pass"` as the JSON key (not `"pass_"`).

### Integration/E2E Tests (if applicable)
- `test_analysis_roundtrip_json` -- Serialize an ApplicationAnalysis to JSON, deserialize back, assert equality. Confirms JSON field names match the database column expectations.
- `test_resume_json_from_fixture` -- Load a fixture JSON file matching the PRD resume schema; parse it into ResumeJSON; assert no validation errors and all atom_ids are preserved.

## Files to Create/Modify
- `pipeline/models/analysis.py` -- RoleArchetype, SeniorityLevel, AnalysisStatus enums; Rubric model with weight-sum validator; ApplicationAnalysis model with non-empty list validators (create)
- `pipeline/models/run.py` -- RunStatus enum; Run, RunSelection, RunOutput models (create)
- `pipeline/models/composition.py` -- ResumeHeader, ResumeSummary, ResumeBullet, ResumeExperience, SkillCategory, ResumeSkills, ResumeEducation, ResumeJSON, CoverLetterRecipient, CoverLetterOpening, CoverLetterBodyParagraph, CoverLetterClosing, CoverLetterJSON models with word-count validators and non-empty atom_ids validators (create)
- `pipeline/models/lint.py` -- LintScores, FixSuggestion, LintResult models with pass/fail consistency validator and JSON alias for "pass" field (create)
- `pipeline/models/__init__.py` -- Add re-exports for all new Phase 2 models (modify)
- `tests/unit/test_phase2_models.py` -- Comprehensive unit tests for all Phase 2 Pydantic models covering validation, enums, word limits, atom_ids, rubric weights, lint pass/fail consistency (create)
