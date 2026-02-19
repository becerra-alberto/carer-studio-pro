"""Tests for atom type taxonomy and Pydantic models (Story 1.4)."""

import json
import uuid

import pytest
from pydantic import ValidationError

from pipeline.models import AtomCandidate, AtomizerOutput, AtomType, EvidenceRef


# --- Helpers ---

def _uuid() -> str:
    return str(uuid.uuid4())


def _valid_evidence_ref(**overrides) -> dict:
    defaults = {
        "artifact_id": _uuid(),
        "segment_id": _uuid(),
        "char_offset_start": 0,
        "char_offset_end": 50,
        "quote": "Led migration of 3 services to Kubernetes",
    }
    defaults.update(overrides)
    return defaults


def _valid_atom_candidate(**overrides) -> dict:
    defaults = {
        "text_canonical": "Led migration of 3 microservices to Kubernetes, reducing deploy time by 40%",
        "atom_type": "achievement",
        "confidence": 0.92,
        "domain_tags": ["cloud", "infrastructure"],
        "tool_tags": ["kubernetes", "docker"],
        "strength_score": 0.85,
        "evidence_refs": [_valid_evidence_ref()],
    }
    defaults.update(overrides)
    return defaults


# --- AtomType Enum Tests ---

class TestAtomTypeEnum:
    def test_atom_type_enum_members(self):
        expected = {
            "achievement", "project", "responsibility",
            "leadership", "skill_evidence", "process_system_design",
        }
        assert {m.value for m in AtomType} == expected
        assert len(AtomType) == 6

    def test_atom_type_from_string(self):
        assert AtomType("achievement") is AtomType.ACHIEVEMENT
        assert AtomType("process_system_design") is AtomType.PROCESS_SYSTEM_DESIGN

    def test_atom_type_from_invalid_string(self):
        with pytest.raises(ValueError):
            AtomType("invalid")


# --- AtomCandidate Tests ---

class TestAtomCandidate:
    def test_atom_candidate_valid(self):
        candidate = AtomCandidate(**_valid_atom_candidate())
        assert candidate.atom_type == AtomType.ACHIEVEMENT
        assert candidate.confidence == 0.92

    def test_atom_candidate_empty_text(self):
        with pytest.raises(ValidationError, match="text_canonical"):
            AtomCandidate(**_valid_atom_candidate(text_canonical=""))

    def test_atom_candidate_whitespace_only_text(self):
        with pytest.raises(ValidationError, match="text_canonical"):
            AtomCandidate(**_valid_atom_candidate(text_canonical="   "))

    def test_atom_candidate_text_max_length(self):
        with pytest.raises(ValidationError):
            AtomCandidate(**_valid_atom_candidate(text_canonical="x" * 501))

    def test_atom_candidate_invalid_type(self):
        with pytest.raises(ValidationError):
            AtomCandidate(**_valid_atom_candidate(atom_type="nonexistent"))

    def test_atom_candidate_confidence_too_low(self):
        with pytest.raises(ValidationError):
            AtomCandidate(**_valid_atom_candidate(confidence=-0.1))

    def test_atom_candidate_confidence_too_high(self):
        with pytest.raises(ValidationError):
            AtomCandidate(**_valid_atom_candidate(confidence=1.1))

    def test_atom_candidate_no_evidence_refs(self):
        with pytest.raises(ValidationError):
            AtomCandidate(**_valid_atom_candidate(evidence_refs=[]))


# --- EvidenceRef Tests ---

class TestEvidenceRef:
    def test_evidence_ref_valid(self):
        ref = EvidenceRef(**_valid_evidence_ref())
        assert ref.char_offset_start == 0
        assert ref.char_offset_end == 50

    def test_evidence_ref_offset_ordering(self):
        with pytest.raises(ValidationError, match="char_offset_end"):
            EvidenceRef(**_valid_evidence_ref(char_offset_start=50, char_offset_end=30))

    def test_evidence_ref_equal_offsets(self):
        with pytest.raises(ValidationError, match="char_offset_end"):
            EvidenceRef(**_valid_evidence_ref(char_offset_start=50, char_offset_end=50))

    def test_evidence_ref_empty_quote(self):
        with pytest.raises(ValidationError):
            EvidenceRef(**_valid_evidence_ref(quote=""))


# --- AtomizerOutput Tests ---

class TestAtomizerOutput:
    def test_atomizer_output_empty_candidates(self):
        output = AtomizerOutput(segment_id=_uuid(), candidates=[])
        assert output.candidates == []

    def test_atomizer_output_json_round_trip(self):
        seg_id = _uuid()
        original = AtomizerOutput(
            segment_id=seg_id,
            candidates=[
                AtomCandidate(**_valid_atom_candidate()),
                AtomCandidate(**_valid_atom_candidate(
                    text_canonical="Designed CI/CD pipeline for 12-person team",
                    atom_type="process_system_design",
                    confidence=0.88,
                )),
            ],
        )
        json_str = original.model_dump_json()
        restored = AtomizerOutput.model_validate_json(json_str)
        assert restored == original

    def test_atomizer_output_enum_serializes_as_string(self):
        output = AtomizerOutput(
            segment_id=_uuid(),
            candidates=[AtomCandidate(**_valid_atom_candidate())],
        )
        dumped = output.model_dump()
        atom_type_val = dumped["candidates"][0]["atom_type"]
        assert isinstance(atom_type_val, str)
        assert atom_type_val == "achievement"

    def test_schema_json_generation(self):
        schema = AtomizerOutput.model_json_schema()
        assert isinstance(schema, dict)
        schema_json = json.dumps(schema)
        reparsed = json.loads(schema_json)
        assert "properties" in reparsed
        assert "segment_id" in reparsed["properties"]
