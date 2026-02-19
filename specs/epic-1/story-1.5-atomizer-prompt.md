---
id: "1.5"
epic: 1
title: "Create Versioned Atomizer Prompt File"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: small
depends_on: []
---

# Story 1.5 — Create Versioned Atomizer Prompt File

## User Story
As a pipeline developer, I want a versioned, self-documenting atomizer prompt file so that the LLM consistently extracts structured atoms from document segments, the output conforms to the validated JSON schema, and prompt changes are tracked over time.

## Technical Context
The atomizer prompt is a Markdown file stored at `prompts/atomizer_v1.md`. It is read at runtime by the atomizer stage and passed to `claude -p` (Claude CLI in pipe mode) along with the segment text. The prompt is not executable code -- it is a structured instruction document.

The file has a YAML-style header block containing:
- `purpose`: One-line description of what this prompt does
- `version`: Semantic version (1.0.0)
- `date`: Creation date
- `input_variables`: List of variables the caller injects (segment_text, segment_id, artifact_id)
- `output_schema`: The exact JSON schema that the LLM must produce (matching `AtomizerOutput` from Story 1.4)

The prompt body instructs the LLM to:
1. Read the provided segment text (a chunk from a resume, cover letter, or career document).
2. Identify and extract 1-3 atom candidates per segment, or return an explicit empty `candidates` array if the segment contains no extractable career evidence (e.g., contact info, formatting-only content).
3. Classify each atom into exactly one of the six `AtomType` categories.
4. Normalize the text into a canonical, third-person, context-independent statement.
5. Never introduce facts, metrics, or claims not present in the source text.
6. Provide `evidence_refs` linking back to the exact source location (artifact_id, segment_id, character offsets, verbatim quote).
7. Assign a confidence score (0.0-1.0) reflecting extraction certainty.

The prompt includes the full JSON schema inline and provides 2-3 few-shot examples covering: a segment with multiple atoms, a segment with one atom, and a segment yielding an empty array.

## Acceptance Criteria

### AC1: Prompt File Exists with Required Header
- **Given** the file `prompts/atomizer_v1.md` exists
- **When** the header block is parsed
- **Then** it contains `purpose`, `version` (1.0.0), `date`, `input_variables` (segment_text, segment_id, artifact_id), and `output_schema` matching the `AtomizerOutput` JSON schema

### AC2: Prompt Instructs Correct Atom Extraction Behavior
- **Given** the prompt body is read
- **When** inspected for key instructions
- **Then** it explicitly states: extract 1-3 candidates per segment, return empty array when no evidence exists, classify into one of the six AtomType values, normalize to third-person canonical form, and never introduce new facts

### AC3: Output Schema Matches AtomizerOutput Pydantic Model
- **Given** the JSON schema embedded in the prompt
- **When** compared to `AtomizerOutput.model_json_schema()`
- **Then** the field names, types, constraints (non-empty text, offset ordering, confidence range, valid atom_type values) are consistent

### AC4: Few-Shot Examples Are Valid AtomizerOutput JSON
- **Given** the few-shot examples embedded in the prompt
- **When** each example JSON is parsed and validated against `AtomizerOutput.model_validate()`
- **Then** all examples pass validation without errors, including the empty-candidates example

### AC5: No-Hallucination Guardrail Is Explicit
- **Given** the prompt body
- **When** searched for hallucination prevention language
- **Then** it contains an explicit instruction (e.g., "Do not introduce any facts, metrics, numbers, or claims that are not directly stated in the source text") and an instruction to prefer omission over fabrication

## Test Definition

### Unit Tests
- `test_prompt_file_exists` — Assert `prompts/atomizer_v1.md` exists and is non-empty.
- `test_prompt_header_has_required_fields` — Parse the header; assert `purpose`, `version`, `date`, `input_variables`, `output_schema` keys are present.
- `test_prompt_version_is_semver` — Assert `version` matches `\d+\.\d+\.\d+` pattern.
- `test_prompt_input_variables_complete` — Assert `input_variables` contains `segment_text`, `segment_id`, `artifact_id`.
- `test_prompt_mentions_all_atom_types` — Assert the prompt body contains all six AtomType string values.
- `test_prompt_few_shot_examples_valid` — Extract JSON blocks from the prompt; validate each against `AtomizerOutput`.
- `test_prompt_contains_no_hallucination_guardrail` — Assert the prompt contains language prohibiting introduction of new facts.
- `test_prompt_specifies_empty_array_behavior` — Assert the prompt explicitly instructs returning an empty `candidates` array for non-evidence segments.

### Integration/E2E Tests (if applicable)
- `test_prompt_schema_sync_with_pydantic` — Generate `AtomizerOutput.model_json_schema()` and compare key structural elements (field names, required fields, enum values) against the schema in the prompt header to detect drift.

## Files to Create/Modify
- `prompts/atomizer_v1.md` — Versioned atomizer prompt with header (purpose, version, date, input variables, output schema), extraction instructions, atom type definitions, normalization rules, no-hallucination guardrail, and 2-3 few-shot examples (create)
