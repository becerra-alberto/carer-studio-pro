---
id: "1.4"
epic: 1
title: "Create Atom Type Taxonomy and Pydantic Models"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: critical
estimation: small
depends_on: []
---

# Story 1.4 — Create Atom Type Taxonomy and Pydantic Models

## User Story
As a pipeline developer, I want a canonical atom type taxonomy and strict Pydantic validation models so that every atom produced by the atomizer conforms to a known schema and invalid data is rejected before it reaches the database.

## Technical Context
Atoms are the core unit of the pipeline -- structured career evidence extracted from document segments. The atom type taxonomy is defined exactly once in `pipeline/models/atom_type.py` as a Python `StrEnum` (or `str, Enum` for 3.10 compatibility). This enum is the single source of truth referenced by the SQLite CHECK constraint, the atomizer prompt, and all validation logic.

The six atom types are:
- `achievement` — Quantified accomplishments with metrics
- `project` — Named initiatives with scope and outcome
- `responsibility` — Ongoing duties and ownership areas
- `leadership` — Team/org influence, mentoring, decision-making
- `skill_evidence` — Demonstrated technical or domain competency
- `process_system_design` — Systems, processes, or architectures created

Pydantic models in `pipeline/models/atom.py` define the JSON schema that the atomizer LLM must produce:

- `EvidenceRef` — Links an atom back to its source: `artifact_id` (UUID str), `segment_id` (UUID str), `char_offset_start` (int >= 0), `char_offset_end` (int > start), `quote` (non-empty str).
- `AtomCandidate` — A single extracted atom: `text_canonical` (non-empty str, max 500 chars), `atom_type` (AtomType), `confidence` (float 0.0-1.0), `domain_tags` (list of str, default empty), `tool_tags` (list of str, default empty), `strength_score` (float 0.0-1.0, optional), `evidence_refs` (list of EvidenceRef, min length 1).
- `AtomizerOutput` — The complete output for one segment: `segment_id` (UUID str), `candidates` (list of AtomCandidate, may be empty — explicit empty array for segments with no extractable atoms).

Validators enforce: `text_canonical` is stripped and non-empty, `char_offset_end > char_offset_start`, `confidence` is clamped to [0.0, 1.0], and `atom_type` is a valid enum member.

## Acceptance Criteria

### AC1: AtomType Enum Defines All Six Types
- **Given** `pipeline/models/atom_type.py` is imported
- **When** iterating over `AtomType`
- **Then** exactly six members exist with string values matching: `achievement`, `project`, `responsibility`, `leadership`, `skill_evidence`, `process_system_design`

### AC2: AtomCandidate Validates Non-Empty text_canonical
- **Given** an `AtomCandidate` is constructed with `text_canonical = ""`
- **When** Pydantic validation runs
- **Then** a `ValidationError` is raised indicating text_canonical must be non-empty

### AC3: EvidenceRef Validates Offset Ordering
- **Given** an `EvidenceRef` is constructed with `char_offset_start = 50` and `char_offset_end = 30`
- **When** Pydantic validation runs
- **Then** a `ValidationError` is raised indicating end must be greater than start

### AC4: AtomizerOutput Accepts Empty Candidates List
- **Given** an `AtomizerOutput` is constructed with `segment_id = "<valid-uuid>"` and `candidates = []`
- **When** Pydantic validation runs
- **Then** validation succeeds (empty array is explicitly allowed for segments with no extractable atoms)

### AC5: Full Round-Trip JSON Serialization
- **Given** a valid `AtomizerOutput` with two `AtomCandidate` entries each having one `EvidenceRef`
- **When** serialized to JSON via `.model_dump_json()` and deserialized back via `AtomizerOutput.model_validate_json()`
- **Then** the round-tripped object is equal to the original, and all enum values serialize as strings

## Test Definition

### Unit Tests
- `test_atom_type_enum_members` — Assert `AtomType` has exactly 6 members with correct string values.
- `test_atom_type_from_string` — Assert `AtomType("achievement")` returns the correct member; `AtomType("invalid")` raises ValueError.
- `test_atom_candidate_valid` — Construct a valid `AtomCandidate`; assert no errors.
- `test_atom_candidate_empty_text` — `text_canonical = ""`; assert `ValidationError`.
- `test_atom_candidate_whitespace_only_text` — `text_canonical = "   "`; assert `ValidationError` (stripped text is empty).
- `test_atom_candidate_text_max_length` — `text_canonical` with 501 chars; assert `ValidationError`.
- `test_atom_candidate_invalid_type` — `atom_type = "nonexistent"`; assert `ValidationError`.
- `test_atom_candidate_confidence_bounds` — `confidence = -0.1` and `confidence = 1.1`; assert `ValidationError` for both.
- `test_atom_candidate_no_evidence_refs` — `evidence_refs = []`; assert `ValidationError` (min length 1).
- `test_evidence_ref_valid` — Construct with valid UUIDs, offsets, and quote; assert no errors.
- `test_evidence_ref_offset_ordering` — `char_offset_end <= char_offset_start`; assert `ValidationError`.
- `test_evidence_ref_empty_quote` — `quote = ""`; assert `ValidationError`.
- `test_atomizer_output_empty_candidates` — `candidates = []`; assert valid.
- `test_atomizer_output_json_round_trip` — Serialize and deserialize; assert equality.
- `test_atomizer_output_enum_serializes_as_string` — Dump to dict; assert `atom_type` value is a string, not an enum object.

### Integration/E2E Tests (if applicable)
- `test_schema_json_generation` — Call `AtomizerOutput.model_json_schema()`; assert the output is valid JSON Schema with correct field types and constraints (useful for embedding in the atomizer prompt).

## Files to Create/Modify
- `pipeline/models/atom_type.py` — `AtomType` StrEnum with six members, single source of truth for atom taxonomy (create)
- `pipeline/models/atom.py` — Pydantic models: `EvidenceRef`, `AtomCandidate`, `AtomizerOutput` with validators (create)
- `pipeline/models/__init__.py` — Package init, re-exports `AtomType`, `AtomCandidate`, `AtomizerOutput`, `EvidenceRef` (create)
