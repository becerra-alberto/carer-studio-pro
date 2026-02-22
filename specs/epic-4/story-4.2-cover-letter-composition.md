---
id: "4.2"
epic: 4
title: "Cover Letter Composition Prompt and Invocation"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: medium
depends_on: ["4.1"]
batch: 4
---

# Story 4.2 --- Cover Letter Composition Prompt and Invocation

## User Story
As a job applicant, I want the pipeline to compose a schema-validated cover letter JSON from my confirmed JD analysis and selected atoms so that the letter addresses the job's must-haves with cited evidence from my career history.

## Technical Context

This story adds `compose_cover_letter()` to `pipeline/composer.py` and creates the cover letter prompt at `prompts/cover_letter_composer_v1.md`. It follows the identical invocation pattern as `compose_resume()` from story 4.1: load prompt, interpolate, invoke `claude -p --json-schema`, parse, validate with Pydantic.

### Architecture decisions

- **Separate prompt, separate invocation**: the cover letter is composed by its own `claude -p` call, independent of the resume. Both receive the same analysis and atom set but have different output schemas, constraints, and few-shot examples.
- **`compose_cover_letter()` signature**: accepts `analysis` (confirmed application_analysis dict), `atoms` (selected atom dicts), `claude_cli` override. Returns `CoverLetterJSON` or raises `CompositionError`.
- **Must-haves cross-reference**: at least one body paragraph must have a `must_haves_addressed` entry that matches an item in `analysis["must_haves"]`. The matching is case-insensitive substring containment --- the paragraph's `must_haves_addressed` entry does not need to be an exact string match, but must be a recognizable reference to a must-have from the analysis.
- **Word counting**: same `len(text.split())` approach as resume composition for consistency.
- **Pydantic models**: `CoverLetterJSON`, `CoverLetterRecipient`, `CoverLetterOpening`, `CoverLetterBodyParagraph`, `CoverLetterClosing`. All defined in `pipeline/models/composition.py` (created by Story 1.2). The `compose_cover_letter()` function in `pipeline/composer.py` imports these models — it does not redefine them.
- **Reuses `CompositionError`** from story 4.1 with the same diagnostic attributes.

### Key files

- `prompts/cover_letter_composer_v1.md` --- versioned prompt with YAML frontmatter, input variables, output schema, constraints, and few-shot example.
- `pipeline/composer.py` --- add `compose_cover_letter()`. Models imported from `pipeline.models.composition` (Story 1.2).
- `tests/fixtures/cover_letter_response.json` --- valid LLM response fixture.

## Acceptance Criteria

### AC1: Prompt file created with correct structure
- **Given** the prompts directory exists
- **When** the developer inspects `prompts/cover_letter_composer_v1.md`
- **Then** it contains YAML frontmatter with `purpose`, `version`, `date`, `input_variables` (analysis_json, atoms_json), and `output_schema` matching the CoverLetterJSON schema. The body includes hard constraints (word limits per section, citation requirement, must-haves addressing rule, no-new-facts), the full JSON schema, and at least one few-shot example.

### AC2: compose_cover_letter returns validated CoverLetterJSON on valid LLM output
- **Given** a confirmed application analysis with 3 must-haves and a set of 5 selected atoms
- **When** `compose_cover_letter(analysis, atoms, claude_cli=shim)` is called and the LLM returns a valid response
- **Then** it returns a `CoverLetterJSON` instance with: recipient (company, role_title), opening with atom_ids, at least 2 body paragraphs each with atom_ids, closing with atom_ids, and at least one body paragraph with `must_haves_addressed` matching an item in `analysis["must_haves"]`

### AC3: Opening word count validation
- **Given** an LLM response where the opening text exceeds 80 words
- **When** Pydantic validation runs
- **Then** validation fails with a clear error referencing the 80-word limit on the opening

### AC4: Body paragraph word count validation
- **Given** an LLM response where one body paragraph exceeds 100 words
- **When** Pydantic validation runs
- **Then** validation fails identifying the offending paragraph and the 100-word limit

### AC5: Closing word count validation
- **Given** an LLM response where the closing text exceeds 60 words
- **When** Pydantic validation runs
- **Then** validation fails referencing the 60-word limit on the closing

### AC6: Minimum two body paragraphs required
- **Given** an LLM response with only 1 body paragraph
- **When** Pydantic validation runs
- **Then** validation fails stating at least 2 body paragraphs are required

### AC7: Every section must cite at least one atom_id
- **Given** an LLM response where the closing has `atom_ids = []`
- **When** Pydantic validation runs
- **Then** validation fails referencing the empty atom_ids on the closing section

### AC8: Must-haves addressed cross-reference
- **Given** an analysis with `must_haves = ["Python", "distributed systems", "team leadership"]` and an LLM response where no body paragraph has any `must_haves_addressed` entry matching any must-have
- **When** `compose_cover_letter()` validates the response
- **Then** it raises `CompositionError` stating that at least one body paragraph must address a must-have from the analysis

### AC9: LLM invocation uses --json-schema flag
- **Given** `compose_cover_letter()` is called
- **When** it invokes `pipeline.llm.invoke()`
- **Then** the `json_schema` parameter is set to `CoverLetterJSON.model_json_schema()`

## Test Definition

### Unit Tests

- `test_compose_cover_letter_valid_response`: Mock `llm.invoke` to return `cover_letter_response.json` fixture. Assert returns `CoverLetterJSON` with correct structure.
- `test_compose_cover_letter_opening_over_80_words`: Modify fixture opening to 85 words. Assert `CompositionError` with word-count error.
- `test_compose_cover_letter_body_paragraph_over_100_words`: Modify one body paragraph to 110 words. Assert `CompositionError`.
- `test_compose_cover_letter_closing_over_60_words`: Modify closing to 65 words. Assert `CompositionError`.
- `test_compose_cover_letter_only_one_body_paragraph`: Modify fixture to have 1 body paragraph. Assert `CompositionError` referencing minimum 2 paragraphs.
- `test_compose_cover_letter_empty_atom_ids_on_opening`: Set `opening.atom_ids = []`. Assert `CompositionError`.
- `test_compose_cover_letter_empty_atom_ids_on_body`: Set one body paragraph's `atom_ids = []`. Assert `CompositionError`.
- `test_compose_cover_letter_empty_atom_ids_on_closing`: Set `closing.atom_ids = []`. Assert `CompositionError`.
- `test_compose_cover_letter_no_must_haves_addressed`: Remove all `must_haves_addressed` entries from body paragraphs. Assert `CompositionError` referencing must-haves.
- `test_compose_cover_letter_must_haves_case_insensitive`: Set `must_haves_addressed = ["python"]` when analysis has `must_haves = ["Python"]`. Assert validation passes (case-insensitive match).
- `test_compose_cover_letter_passes_json_schema`: Mock `llm.invoke` and assert `json_schema` kwarg matches `CoverLetterJSON.model_json_schema()`.

## Files to Create/Modify

- `prompts/cover_letter_composer_v1.md` --- Cover letter composition prompt with YAML frontmatter, constraints, schema, and few-shot example (create)
- `pipeline/composer.py` --- Add `compose_cover_letter()` function. Imports `CoverLetterJSON` and sub-models from `pipeline.models.composition` (Story 1.2). Does NOT redefine them (modify)
- `tests/fixtures/cover_letter_response.json` --- Valid cover letter composition LLM response fixture (create)
