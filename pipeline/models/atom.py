"""Pydantic models for atomizer input/output validation.

Defines the JSON schema that the atomizer LLM must produce.
All LLM output is validated against these models before database writes.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator, model_validator

from .atom_type import AtomType


class EvidenceRef(BaseModel):
    """Links an atom back to its source segment."""

    artifact_id: str = Field(..., description="UUID of the source artifact")
    segment_id: str = Field(..., description="UUID of the source segment")
    char_offset_start: int = Field(..., ge=0, description="Start character offset")
    char_offset_end: int = Field(..., gt=0, description="End character offset")
    quote: str = Field(..., min_length=1, description="Verbatim quote from source")

    @model_validator(mode="after")
    def validate_offset_ordering(self) -> EvidenceRef:
        if self.char_offset_end <= self.char_offset_start:
            raise ValueError("char_offset_end must be greater than char_offset_start")
        return self


class AtomCandidate(BaseModel):
    """A single extracted atom from a document segment."""

    text_canonical: str = Field(..., max_length=500, description="Canonical text of the atom")
    atom_type: AtomType
    confidence: float = Field(..., ge=0.0, le=1.0)
    domain_tags: list[str] = Field(default_factory=list)
    tool_tags: list[str] = Field(default_factory=list)
    strength_score: float | None = Field(default=None, ge=0.0, le=1.0)
    evidence_refs: list[EvidenceRef] = Field(..., min_length=1)

    @field_validator("text_canonical")
    @classmethod
    def text_canonical_not_blank(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("text_canonical must be non-empty after stripping whitespace")
        return stripped


class AtomizerOutput(BaseModel):
    """Complete atomizer output for one segment."""

    segment_id: str = Field(..., description="UUID of the processed segment")
    candidates: list[AtomCandidate] = Field(default_factory=list)
