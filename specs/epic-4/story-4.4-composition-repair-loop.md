---
id: "4.4"
epic: 4
title: "Composition Repair Loop"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["4.1", "4.3"]
batch: 5
---

# Story 4.4 --- Composition Repair Loop

## User Story
As a job applicant, I want the pipeline to attempt a single automatic repair when composition output fails validation so that transient LLM formatting errors are recovered without manual intervention, while persistent failures are clearly surfaced.

## Technical Context

The composition repair loop is a single-pass retry mechanism. When `compose_resume()` or `compose_cover_letter()` produces output that fails Pydantic validation or citation audit, the repair prompt is invoked exactly once via `claude -p`. If the repaired output passes, composition continues. If it also fails, the run is marked `failed` and all errors are surfaced.

### Architecture decisions

- **`repair_composition()` function** in `pipeline/composer.py`. Accepts:
  - `failing_output` (str) --- the raw JSON string that failed validation
  - `target_schema` (dict) --- the JSON schema the output must conform to (from `ResumeJSON.model_json_schema()` or `CoverLetterJSON.model_json_schema()`)
  - `errors` (list[dict]) --- structured list of validation/citation errors, each with `location`, `error_type`, and `message`
  - `claude_cli` (optional str) --- CLI override for testing
- **Returns** the parsed dict from the repair LLM call. The caller (`compose_resume` / `compose_cover_letter`) re-validates with Pydantic and citation audit. `repair_composition()` itself does NOT validate --- it only invokes the repair prompt and returns the raw parsed result.
- **Max one repair attempt**: the repair loop is NOT recursive. `compose_resume()` and `compose_cover_letter()` track whether a repair has already been attempted. If the first composition fails, repair is called once. If the repaired output also fails, `CompositionError` is raised with both the original and repair errors.
- **Prompt design**: `prompts/repair_v1.md` receives the failing JSON, the target schema, and the specific errors as structured inputs. It instructs the LLM to fix only the identified issues without changing content that already validates. The prompt must NOT re-generate from scratch --- it patches the existing output.
- **Error propagation on double failure**: `CompositionError` carries `original_errors` and `repair_errors` as separate attributes so the caller (CLI or HITL gate) can display both.
- **Run status update**: the caller (not `repair_composition()`) is responsible for updating `runs.status = 'failed'` on double failure. This happens at the CLI/orchestration layer in a later story.

### Key files

- `prompts/repair_v1.md` --- repair prompt with YAML frontmatter, input variables (failing_output, target_schema, errors), constraints (patch, don't regenerate), and few-shot example.
- `pipeline/composer.py` --- add `repair_composition()`, integrate repair into `compose_resume()` and `compose_cover_letter()`.
- `tests/fixtures/repair_response.json` --- valid repaired output fixture.

## Acceptance Criteria

### AC1: Repair prompt file created with correct structure
- **Given** the prompts directory exists
- **When** the developer inspects `prompts/repair_v1.md`
- **Then** it contains YAML frontmatter with `purpose`, `version`, `date`, `input_variables` (failing_output, target_schema, errors_json), and `output_schema`. The body instructs the LLM to fix specific errors without regenerating from scratch.

### AC2: repair_composition invokes claude -p with repair prompt
- **Given** a failing output string, a target schema, and a list of errors
- **When** `repair_composition(failing_output, target_schema, errors, claude_cli=shim)` is called
- **Then** it invokes `llm.invoke("repair_v1.md", ...)` with the failing output, schema, and errors interpolated into the prompt, and returns the parsed dict

### AC3: Successful repair on first composition failure
- **Given** `compose_resume()` is called and the initial LLM output fails validation
- **When** `repair_composition()` returns a fixed output that passes validation and citation audit
- **Then** `compose_resume()` returns the repaired `ResumeJSON` without raising `CompositionError`

### AC4: Double failure raises CompositionError with both error sets
- **Given** `compose_resume()` is called, the initial output fails, and the repair output also fails
- **When** both validation attempts fail
- **Then** `CompositionError` is raised with both `original_errors` and `repair_errors` populated

### AC5: Max one repair attempt enforced
- **Given** composition fails and repair also fails
- **When** `compose_resume()` handles the double failure
- **Then** `repair_composition()` was invoked exactly once (not recursively)

### AC6: Repair prompt receives structured error context
- **Given** an initial composition that fails with 2 specific validation errors
- **When** `repair_composition()` is invoked
- **Then** the `errors` variable interpolated into the prompt is a JSON array with each error's `location`, `error_type`, and `message`

### AC7: Cover letter repair follows the same pattern
- **Given** `compose_cover_letter()` is called and the initial output fails
- **When** `repair_composition()` returns a valid cover letter
- **Then** `compose_cover_letter()` returns the repaired `CoverLetterJSON`

## Test Definition

### Unit Tests

- `test_repair_composition_invokes_repair_prompt`: Mock `llm.invoke` and call `repair_composition()`. Assert it was called with `"repair_v1.md"` and the variables include `failing_output`, `target_schema`, and `errors_json`.
- `test_compose_resume_repair_on_first_failure`: Mock `llm.invoke` to return invalid output on first call, valid output on second call (repair). Assert `compose_resume()` returns a `ResumeJSON` without raising.
- `test_compose_resume_double_failure_raises`: Mock `llm.invoke` to return invalid output on both calls. Assert `CompositionError` is raised with both `original_errors` and `repair_errors`.
- `test_compose_resume_repair_called_exactly_once`: Mock `llm.invoke` to return invalid output on both calls. Assert `llm.invoke` was called exactly 2 times (initial + one repair).
- `test_compose_cover_letter_repair_on_first_failure`: Same pattern as resume: initial failure, repair succeeds. Assert `CoverLetterJSON` returned.
- `test_compose_cover_letter_double_failure_raises`: Same pattern: both fail. Assert `CompositionError`.
- `test_repair_composition_returns_raw_parsed_dict`: Mock `llm.invoke` to return a dict. Assert `repair_composition()` returns it without validation (validation is caller's job).
- `test_repair_errors_contain_location_and_type`: Trigger a double failure and inspect `CompositionError.repair_errors`. Assert each error dict has `location`, `error_type`, and `message` keys.

## Files to Create/Modify

- `prompts/repair_v1.md` --- Composition repair prompt with YAML frontmatter and structured error input (create)
- `pipeline/composer.py` --- Add `repair_composition()`, integrate single-pass repair into `compose_resume()` and `compose_cover_letter()` (modify)
- `tests/fixtures/repair_response.json` --- Valid repaired composition fixture for testing successful repair path (create)
