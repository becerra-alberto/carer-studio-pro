---
id: "4.1"
epic: 4
title: "Resume Composition Prompt and Invocation"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: large
depends_on: ["1.2", "3.3"]
batch: 3
---

# Story 4.1 --- Resume Composition Prompt and Invocation

## User Story
As a job applicant, I want the pipeline to compose a schema-validated resume JSON from my confirmed JD analysis and selected atoms so that every bullet and summary traces back to my verified career claims with no fabricated content.

## Technical Context

This story introduces the Composer module (`pipeline/composer.py`) and the resume composition prompt (`prompts/resume_composer_v1.md`). The composer follows the same `claude -p` invocation pattern established by the atomizer: load versioned prompt, interpolate variables, invoke via subprocess with `--json-schema`, parse JSON, validate with Pydantic.

### Architecture decisions

- **`compose_resume()` is a pure function**: accepts a confirmed `application_analysis` dict, a list of selected atom dicts (from `run_selection`), and optional `claude_cli` override. Returns a validated `ResumeJSON` Pydantic model or raises `CompositionError`.
- **Prompt receives structured context**: the confirmed analysis (must-haves, keywords, rubric, role archetype, seniority), and each selected atom's `atom_id`, `text_canonical`, `atom_type`, `domain_tags`, `tool_tags`, and `metrics`. The atom set is serialized as a JSON array within the prompt.
- **Schema enforcement via `--json-schema`**: the `ResumeJSON.model_json_schema()` is passed to `claude -p --json-schema` to force structured output. The raw response is then re-validated with Pydantic for additional business-rule checks that JSON Schema alone cannot express.
- **`CompositionError`**: a new exception class in `pipeline/composer.py` carrying the raw LLM output, the specific validation errors, and the prompt version. This is consumed by the repair loop (story 4.4) and by the CLI for error display.
- **Word counting**: uses `len(text.split())` for consistency across all checks. No NLP library required.
- **Distinct role counting**: the caller passes a `distinct_role_count` integer (derived from the atom set's unique `role_id` values). `compose_resume()` uses this to enforce the "at least 3 experience entries if >= 3 distinct roles" rule.

### Key files

- `prompts/resume_composer_v1.md` --- versioned prompt with YAML frontmatter, input variables, output schema, few-shot examples.
- `pipeline/composer.py` --- module with `compose_resume()`, `CompositionError`, and Pydantic models `ResumeJSON`, `ResumeHeader`, `ResumeSummary`, `ResumeExperience`, `ResumeBullet`, `ResumeSkills`, `ResumeSkillCategory`, `ResumeEducation`.
- `tests/fixtures/resume_response.json` --- fixture of a valid LLM response for unit testing without real LLM calls.

## Acceptance Criteria

### AC1: Prompt file created with correct structure
- **Given** the prompts directory exists
- **When** the developer inspects `prompts/resume_composer_v1.md`
- **Then** it contains YAML frontmatter with `purpose`, `version`, `date`, `input_variables` (analysis_json, atoms_json, distinct_role_count), and `output_schema` matching the ResumeJSON schema. The body includes the hard constraints (word limits, citation requirement, no-new-facts rule), the full output JSON schema, and at least one few-shot example.

### AC2: compose_resume returns validated ResumeJSON on valid LLM output
- **Given** a confirmed application analysis and a set of 10 selected atoms spanning 3 distinct roles
- **When** `compose_resume(analysis, atoms, distinct_role_count=3, claude_cli=shim)` is called and the LLM returns a valid response
- **Then** it returns a `ResumeJSON` instance with all required fields populated: header, summary with non-empty atom_ids, at least 3 experience entries, every bullet with at least one atom_id, non-empty skills section

### AC3: Summary word count validation
- **Given** a valid LLM response where the summary text contains more than 60 words
- **When** Pydantic validation runs on the response
- **Then** validation fails with a clear error message referencing the 60-word limit

### AC4: Bullet word count validation
- **Given** a valid LLM response where one bullet's text exceeds 25 words
- **When** Pydantic validation runs on the response
- **Then** validation fails with a clear error identifying the offending bullet and the 25-word limit

### AC5: Non-empty atom_ids on summary and every bullet
- **Given** a valid LLM response where the summary has an empty `atom_ids` array
- **When** Pydantic validation runs on the response
- **Then** validation fails referencing the missing atom_ids on the summary

### AC6: Experience entry count matches distinct roles
- **Given** `distinct_role_count=3` and an LLM response with only 2 experience entries
- **When** `compose_resume()` validates the response
- **Then** it raises `CompositionError` with a message stating at least 3 experience entries are required

### AC7: Skills section required and non-empty
- **Given** an LLM response where `skills.categories` is an empty array
- **When** Pydantic validation runs on the response
- **Then** validation fails referencing the empty skills section

### AC8: CompositionError carries diagnostic context
- **Given** any validation failure
- **When** `CompositionError` is raised
- **Then** it carries attributes: `raw_output` (str), `errors` (list of error dicts), `prompt_version` (str hash)

### AC9: LLM invocation uses --json-schema flag
- **Given** `compose_resume()` is called
- **When** it invokes `pipeline.llm.invoke()`
- **Then** the `json_schema` parameter is set to `ResumeJSON.model_json_schema()`

## Test Definition

### Unit Tests

- `test_compose_resume_valid_response`: Mock `llm.invoke` to return the fixture `resume_response.json`. Assert `compose_resume()` returns a `ResumeJSON` instance with correct field counts.
- `test_compose_resume_summary_over_60_words`: Modify fixture to have a 65-word summary. Assert `CompositionError` is raised with word-count error.
- `test_compose_resume_bullet_over_25_words`: Modify fixture so one bullet has 30 words. Assert `CompositionError` with bullet word-count error.
- `test_compose_resume_empty_summary_atom_ids`: Modify fixture to set `summary.atom_ids = []`. Assert `CompositionError` referencing empty atom_ids.
- `test_compose_resume_empty_bullet_atom_ids`: Modify fixture so one bullet has `atom_ids = []`. Assert `CompositionError`.
- `test_compose_resume_fewer_experience_than_roles`: Pass `distinct_role_count=4` with a fixture having 2 experience entries. Assert `CompositionError`.
- `test_compose_resume_empty_skills`: Modify fixture to have `skills.categories = []`. Assert `CompositionError`.
- `test_compose_resume_passes_json_schema_to_invoke`: Mock `llm.invoke` and assert `json_schema` kwarg matches `ResumeJSON.model_json_schema()`.
- `test_composition_error_carries_context`: Trigger a validation failure and inspect the `CompositionError` attributes (`raw_output`, `errors`, `prompt_version`).
- `test_compose_resume_llm_invocation_error_propagates`: Mock `llm.invoke` to raise `LLMInvocationError`. Assert it propagates (not swallowed).

## Files to Create/Modify

- `prompts/resume_composer_v1.md` --- Resume composition prompt with YAML frontmatter, constraints, schema, and few-shot examples (create)
- `pipeline/composer.py` --- Module with `CompositionError` exception class and `compose_resume()` function. Imports Pydantic models (`ResumeJSON` and sub-models) from `pipeline/models/composition.py` (created by Story 1.2). Does NOT redefine the models (create)
- `tests/fixtures/resume_response.json` --- Valid resume composition LLM response fixture for unit tests (create)
