---
id: "2.1"
epic: 2
title: "JD Analysis Prompt and LLM Invocation"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: large
depends_on: ["1.1", "1.2"]
batch: 2
---

# Story 2.1 --- JD Analysis Prompt and LLM Invocation

## User Story
As a job seeker, I want the system to automatically extract structured requirements, keywords, and a scoring rubric from a captured job description so that subsequent pipeline stages (retrieval, composition) can operate on a deterministic, validated analysis rather than raw text.

## Technical Context

### Prompt Design
Create `prompts/jd_analyzer_v1.md` following the existing atomizer prompt pattern:
- YAML frontmatter with purpose, version, date, input_variables, output_schema
- Input variables: `{{jd_text}}`, `{{company}}`, `{{job_title}}`
- Output schema matching the `ApplicationAnalysis` Pydantic model
- Few-shot examples demonstrating extraction of must-haves, nice-to-haves, responsibilities, keywords, rubric weights, and dealbreakers
- Explicit instruction that rubric weights must sum to exactly 1.0
- Explicit instruction that empty arrays for required list fields are validation failures

### Pydantic Model
Create `pipeline/models/analysis.py` with the `ApplicationAnalysis` model:
- `must_haves: list[str]` (min_length=1)
- `nice_to_haves: list[str]`
- `responsibilities: list[str]` (min_length=1)
- `keywords: list[str]` (min_length=1)
- `role_archetype: RoleArchetype` (StrEnum: engineering, product, data, design, operations, leadership, other)
- `seniority_level: SeniorityLevel` (StrEnum: junior, mid, senior, staff, principal, lead, manager, director, vp, exec)
- `rubric: Rubric` with fields `keyword_coverage`, `domain_fit`, `impact`, `leadership` (all float 0.0-1.0)
- `dealbreakers: list[str]` (default_factory=list)
- Model-level validator ensuring rubric weights sum to 1.0 within tolerance of 0.001

### Analyzer Module
Create `pipeline/analyzer.py` with `analyze_jd(conn, application_id, *, claude_cli=None, skip_hitl=False)`:
1. Query the `applications` table for the given `application_id`. Raise `ValueError` if not found or if `description` is NULL/empty.
2. Load the JD analyzer prompt via `llm.load_prompt()`.
3. Interpolate `jd_text`, `company`, `job_title` into the prompt template.
4. Invoke `claude -p` via `llm.invoke()` with `--json-schema` set to `ApplicationAnalysis.model_json_schema()`.
5. Validate the parsed JSON against the `ApplicationAnalysis` Pydantic model.
6. Validate rubric weight sum (the Pydantic model validator handles this).
7. Compute `analysis_version` as SHA-256 of `f"{prompt_hash}:{model_identifier}"`. The model identifier is `"claude"` (hardcoded for now; no model selection in Phase 2).
8. Write the validated record to `application_analysis` table with `status = 'draft'`.
9. Return the analysis record dict.

On any failure (LLMInvocationError, LLMParseError, ValidationError): log the raw output and specific error, do not write to DB, raise the error to the caller.

### Database Migration
Create `db/migrations/005_application_analysis.sql`:
- `application_analysis` table with columns per PRD: `application_id` (PK, FK to applications), `must_haves` (json), `nice_to_haves` (json), `keywords` (json), `responsibilities` (json), `role_archetype` (text), `seniority_level` (text), `rubric` (json), `dealbreakers` (json), `analysis_version` (text), `status` (text, CHECK draft|confirmed), `created_at` (text), `updated_at` (text).

## Acceptance Criteria

### AC1: Versioned Prompt File Created
- **Given** the prompts directory exists
- **When** the developer opens `prompts/jd_analyzer_v1.md`
- **Then** it contains YAML frontmatter with purpose, version, date, input_variables (jd_text, company, job_title), and output_schema matching the ApplicationAnalysis model; the prompt body includes extraction instructions for all 8 output fields, rubric weight constraint, and at least 2 few-shot examples

### AC2: Valid JD Analysis Stored as Draft
- **Given** a captured application exists in the DB with a non-empty description
- **When** `analyze_jd()` is called with that application_id and the LLM returns a valid response
- **Then** an `application_analysis` record is created with `status = 'draft'`, all fields populated from the LLM response, and `analysis_version` computed as the SHA-256 hash of the prompt hash + model identifier

### AC3: Rubric Weight Validation Enforced
- **Given** an LLM response where rubric weights sum to 0.95 (outside the 0.001 tolerance)
- **When** the response is validated against the ApplicationAnalysis model
- **Then** a `ValidationError` is raised, no record is written to the DB, and the error message specifies the rubric weight sum discrepancy

### AC4: Empty Required Fields Rejected
- **Given** an LLM response where `must_haves` is an empty array
- **When** the response is validated against the ApplicationAnalysis model
- **Then** a `ValidationError` is raised, no record is written to the DB

### AC5: Non-Existent Application ID Raises Error
- **Given** no application exists with the provided ID
- **When** `analyze_jd()` is called
- **Then** a `ValueError` is raised with a message indicating the application was not found

### AC6: Fail-Closed on LLM Errors
- **Given** the `claude -p` subprocess returns a non-zero exit code or unparseable output
- **When** the analyzer processes the response
- **Then** no `application_analysis` record is created, the raw output is logged, and the appropriate error (LLMInvocationError or LLMParseError) is raised to the caller

### AC7: Analysis Version is Deterministic
- **Given** the same prompt file and model identifier
- **When** `analysis_version` is computed on two separate invocations
- **Then** the resulting hash is identical

## Test Definition

### Unit Tests
- `test_analyze_jd_valid_response_creates_draft`: Mock LLM returning valid fixture JSON. Assert `application_analysis` record exists in DB with `status = 'draft'` and all fields match.
- `test_analyze_jd_rubric_weights_invalid`: Mock LLM returning rubric summing to 0.8. Assert `ValidationError` raised. Assert zero rows in `application_analysis`.
- `test_analyze_jd_empty_must_haves_rejected`: Mock LLM returning empty `must_haves` array. Assert `ValidationError` raised.
- `test_analyze_jd_nonexistent_app_id`: Call with a UUID not in DB. Assert `ValueError` raised.
- `test_analyze_jd_null_description_raises`: Insert application with NULL description. Assert `ValueError` raised.
- `test_analyze_jd_llm_invocation_error`: Mock `llm.invoke` raising `LLMInvocationError`. Assert no DB record, error propagated.
- `test_analyze_jd_llm_parse_error`: Mock `llm.invoke` raising `LLMParseError`. Assert no DB record, error propagated.
- `test_analysis_version_deterministic`: Call `analyze_jd` twice with same prompt. Assert `analysis_version` identical both times.
- `test_application_analysis_model_valid`: Construct `ApplicationAnalysis` from valid data. Assert no errors. Assert rubric weights sum within tolerance.
- `test_application_analysis_model_rubric_tolerance`: Rubric weights summing to 1.0005 pass. Weights summing to 1.002 fail.
- `test_role_archetype_enum_values`: Assert all 7 values accepted, invalid string rejected.
- `test_seniority_level_enum_values`: Assert all 10 values accepted, invalid string rejected.

## Files to Create/Modify
- `prompts/jd_analyzer_v1.md` -- Versioned JD analysis prompt with YAML frontmatter, instructions, and few-shot examples (create)
- `pipeline/models/analysis.py` -- ApplicationAnalysis, Rubric, RoleArchetype, SeniorityLevel Pydantic models (create)
- `pipeline/models/__init__.py` -- Export new analysis models (modify)
- `pipeline/analyzer.py` -- analyze_jd() function: DB lookup, LLM invocation, validation, DB write (create)
- `db/migrations/005_application_analysis.sql` -- application_analysis table creation (create)
- `tests/unit/test_analyzer.py` -- Unit tests for analyzer module (create)
- `tests/fixtures/jd_analysis_response.json` -- Valid mock LLM response fixture (create)
