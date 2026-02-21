---
id: "1.1"
epic: 1
title: "Validate shim conformance with AtomizerOutput Pydantic model"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
priority: critical
estimation: small
depends_on: []
batch: 1
---

# Story 1.1 — Validate shim conformance with AtomizerOutput Pydantic model

## User Story

As a developer working on the ingestion pipeline,
I want the test shim (`claude_shim.py`) to produce output that is validated against the `AtomizerOutput` Pydantic model at test time,
so that any drift between the shim's canned responses and the real schema is caught immediately rather than causing false positives in downstream integration tests.

## Technical Context

The test infrastructure relies on `tests/fixtures/claude_shim.py` to simulate `claude -p` output during all pipeline tests. The shim has three modes:

1. **Default** — returns a valid `AtomizerOutput` JSON with two `AtomCandidate` entries (types `achievement` and `process_system_design`).
2. **`__TEST_INVALID__`** — returns malformed JSON (intentionally broken).
3. **`__TEST_EMPTY_FIELDS__`** — returns structurally valid JSON with empty required fields (should fail Pydantic validation).

The `AtomizerOutput` model lives at `pipeline/models/atom.py` and references:
- `AtomCandidate` — with `text_canonical` (non-blank, max 500), `atom_type` (must be a valid `AtomType` enum member), `confidence` (0.0-1.0), `evidence_refs` (min_length=1), and optional `domain_tags`, `tool_tags`, `strength_score`.
- `EvidenceRef` — with non-empty `quote` (min_length=1), valid offset ordering (`char_offset_end > char_offset_start`), and non-empty `artifact_id` / `segment_id`.
- `AtomType` (`pipeline/models/atom_type.py`) — a `StrEnum` with six members: `achievement`, `project`, `responsibility`, `leadership`, `skill_evidence`, `process_system_design`.

This story validates the contract between the shim and the schema. If the Pydantic model evolves (new required fields, tighter constraints), these tests will fail immediately, signaling that the shim must be updated.

**Key files:**
- `tests/fixtures/claude_shim.py` — the shim under test
- `tests/fixtures/__init__.py` — exports `CLAUDE_SHIM_PATH`
- `pipeline/models/atom.py` — `AtomizerOutput`, `AtomCandidate`, `EvidenceRef`
- `pipeline/models/atom_type.py` — `AtomType` enum

## Acceptance Criteria

### AC1: Shim valid response parses into AtomizerOutput

**Given** the `claude_shim.py` `_valid_atomizer_response()` function returns a JSON string,
**When** that JSON is parsed and passed to `AtomizerOutput.model_validate()`,
**Then** validation succeeds without errors and the resulting model instance has a non-empty `segment_id` and a non-empty `candidates` list.

### AC2: All atom_type values in the shim response are valid AtomType enum members

**Given** the validated `AtomizerOutput` from the shim's valid response,
**When** each candidate's `atom_type` is checked against `AtomType`,
**Then** every `atom_type` value is a member of the `AtomType` enum (no `KeyError` or `ValueError` when constructing `AtomType(value)`).

### AC3: All evidence_refs contain non-empty quotes

**Given** the validated `AtomizerOutput` from the shim's valid response,
**When** each `evidence_refs` entry across all candidates is inspected,
**Then** every `quote` field is a non-empty string (length >= 1 after stripping).

### AC4: Empty-fields response fails AtomizerOutput validation

**Given** the `claude_shim.py` `_empty_fields_response()` function returns a JSON string,
**When** that JSON is parsed and passed to `AtomizerOutput.model_validate()`,
**Then** a `ValidationError` is raised, confirming the model rejects empty required fields (empty `text_canonical`, empty `quote`, etc.).

### AC5: Invalid JSON response is not parseable

**Given** the `claude_shim.py` `_invalid_json_response()` function returns a string,
**When** `json.loads()` is called on that string,
**Then** a `json.JSONDecodeError` is raised, confirming the malformed response cannot even reach schema validation.

## Test Definition

### Unit Tests

File: `tests/unit/test_shim_conformance.py`

- `test_valid_response_parses_into_atomizer_output` — Calls `_valid_atomizer_response()`, parses JSON, runs `AtomizerOutput.model_validate()`. Asserts no exception. Asserts `segment_id` is non-empty. Asserts `candidates` has length >= 1. **(AC1)**

- `test_all_atom_types_are_valid_enum_members` — From the validated output, iterates `candidates` and asserts each `atom_type` is an instance of `AtomType`. Also verifies against the full enum member list to ensure coverage of at least two distinct types (the shim returns `achievement` and `process_system_design`). **(AC2)**

- `test_evidence_refs_have_nonempty_quotes` — From the validated output, iterates all `evidence_refs` across all candidates. Asserts each `quote` is a `str` with `len(quote.strip()) >= 1`. **(AC3)**

- `test_evidence_refs_have_valid_offset_ordering` — From the validated output, asserts each `EvidenceRef` has `char_offset_end > char_offset_start`. (Implicit from Pydantic validation, but explicit assertion provides clear failure messages.) **(AC3, supplementary)**

- `test_empty_fields_response_fails_validation` — Calls `_empty_fields_response()`, parses JSON, runs `AtomizerOutput.model_validate()`. Asserts `pydantic.ValidationError` is raised. **(AC4)**

- `test_invalid_json_response_fails_parse` — Calls `_invalid_json_response()`, runs `json.loads()`. Asserts `json.JSONDecodeError` is raised. **(AC5)**

## Files to Create/Modify

- `tests/unit/test_shim_conformance.py` — New test file with 6 unit tests validating shim output against `AtomizerOutput` Pydantic model (create)
