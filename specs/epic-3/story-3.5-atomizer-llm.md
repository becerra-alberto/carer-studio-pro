---
id: "3.5"
epic: 3
title: "Implement Atomizer: LLM Invocation, Schema Validation, and Fail-Closed Handling"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: critical
estimation: large
depends_on: ["1.1", "1.3", "1.4", "1.5", "3.2"]
---

# Story 3.5 — Implement Atomizer: LLM Invocation, Schema Validation, and Fail-Closed Handling

## User Story
As a job seeker, I want my career document segments automatically decomposed into structured, validated career atoms by an LLM so that I have a library of reusable, schema-conformant career claims with full provenance — and any LLM failures are safely quarantined without corrupting my data.

## Technical Context
Two modules collaborate:

**`pipeline/llm.py`** — Generic LLM invocation wrapper:
1. Load prompt template from `prompts/` directory by name
2. Interpolate variables (segment text, atom type hints, etc.) into the template
3. Invoke `claude -p "{interpolated_prompt}"` as a subprocess
4. Write raw LLM output to a temp file (for audit/debugging)
5. Read back the temp file content
6. Parse as JSON
7. Return parsed dict or raise `LLMInvocationError` on subprocess failure, `LLMParseError` on JSON parse failure
8. Log: prompt file path, prompt version (file hash), temp output file path, invocation duration

**`pipeline/atomizer.py`** — Atomization orchestrator:
1. Query non-boilerplate segments (`bullet`, `paragraph`, `unique_claim` types)
2. For each segment, load the atomizer prompt, interpolate the segment text
3. Invoke LLM via `llm.py`
4. Validate the returned JSON against the atom Pydantic schema (text_canonical, atom_type, domain_tags, tool_tags, strength_score, evidence_refs)
5. **Valid output**: Store atom candidate with `review_status="pending"` and link `evidence_refs` back to source segment/artifact/page/offset
6. **Invalid output**: Log the raw LLM output and validation error, add entry to `failed_atomization` queue with segment_id, raw_output, error_message, timestamp
7. Continue to next segment regardless of per-segment success or failure

Fail-closed principle: the pipeline never stores an atom that fails schema validation. Invalid LLM output is quarantined, not silently dropped.

## Acceptance Criteria

### AC1: LLM Invocation via claude -p Subprocess
- **Given** a prompt template file in `prompts/` and a segment text string
- **When** `llm.py` invokes the LLM
- **Then** the prompt is interpolated, `claude -p` is called as a subprocess, raw output is written to a temp file, and the parsed JSON is returned

### AC2: Valid LLM Output Stored as Pending Atom
- **Given** an LLM response that conforms to the atom Pydantic schema
- **When** the atomizer validates and stores the result
- **Then** an atom record is created with `review_status="pending"`, all schema fields populated, and `evidence_refs` linking to the source segment's artifact_id, segment_id, page number, and character offsets

### AC3: Invalid LLM Output Quarantined in Failed Atomization Queue
- **Given** an LLM response that is valid JSON but fails Pydantic schema validation (e.g., missing `atom_type`)
- **When** the atomizer processes the response
- **Then** no atom record is created, and a `failed_atomization` entry is stored with the segment_id, raw LLM output, validation error message, and timestamp

### AC4: Non-JSON LLM Output Handled Gracefully
- **Given** an LLM response that is not valid JSON (e.g., markdown-wrapped or free text)
- **When** `llm.py` attempts to parse the output
- **Then** an `LLMParseError` is raised, the atomizer logs the error, stores a `failed_atomization` entry, and continues to the next segment

### AC5: Invocation Metadata Logged for Audit
- **Given** any LLM invocation (successful or failed)
- **When** the invocation completes
- **Then** the log contains: prompt file path, prompt file hash (version), temp output file path, and invocation duration in seconds

## Test Definition

### Unit Tests
- `test_llm_prompt_interpolation`: Template with `{segment_text}` placeholder correctly substituted
- `test_llm_subprocess_invocation`: Mock subprocess, verify `claude -p` called with interpolated prompt
- `test_llm_output_written_to_temp_file`: After invocation, temp file exists with raw output
- `test_llm_valid_json_parsed`: Valid JSON string returns parsed dict
- `test_llm_invalid_json_raises_parse_error`: Non-JSON output raises `LLMParseError`
- `test_llm_subprocess_failure_raises_invocation_error`: Non-zero exit code raises `LLMInvocationError`
- `test_atomizer_valid_output_stores_atom`: Valid schema-conformant output creates pending atom record
- `test_atomizer_atom_has_evidence_refs`: Stored atom links back to source segment and artifact
- `test_atomizer_invalid_schema_quarantined`: Missing required field triggers failed_atomization entry
- `test_atomizer_no_atom_on_failure`: Failed validation creates zero atom records
- `test_atomizer_continues_after_failure`: One failed segment does not block subsequent segments
- `test_atomizer_skips_boilerplate_segments`: Segments typed as boilerplate_generic are not sent to LLM
- `test_invocation_metadata_logged`: Log output contains prompt path, hash, temp path, duration

### Integration/E2E Tests (if applicable)
- `test_atomize_bullet_segment_end_to_end`: Create a real bullet segment in DB, run atomizer with mocked LLM returning valid JSON, verify atom in DB with correct evidence_refs
- `test_atomize_with_mixed_results`: 3 segments — 1 valid, 1 invalid schema, 1 non-JSON — verify 1 atom + 2 failed_atomization entries
- `test_failed_atomization_queryable`: Failed entries can be queried by segment_id for retry/debugging

## Files to Create/Modify
- `pipeline/llm.py` — LLM subprocess wrapper: prompt loading, interpolation, `claude -p` invocation, temp file management, JSON parsing, error types (create)
- `pipeline/atomizer.py` — Atomization orchestrator: segment querying, LLM invocation, schema validation, atom storage, failed_atomization queue (create)
