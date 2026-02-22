"""Pydantic models for pipeline run tracking.

Defines schema for run lifecycle records, atom selection decisions,
and final output paths/content produced by a generation run.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, field_validator


class RunStatus(StrEnum):
    """Lifecycle status of a generation run."""

    IN_PROGRESS = "in_progress"
    SUCCESS = "success"
    FAILED = "failed"
    ABORTED = "aborted"


class Run(BaseModel):
    """Tracks a single end-to-end generation run for one application."""

    run_id: str = Field(..., description="UUID of the run")
    application_id: str = Field(..., description="UUID of the target application")
    created_at: str = Field(..., description="ISO-8601 timestamp when run started")
    updated_at: str = Field(..., description="ISO-8601 timestamp of last status update")
    prompt_versions: dict[str, str] = Field(
        default_factory=dict,
        description="Mapping of prompt name to version used (e.g. {'analyzer': 'v1'})",
    )
    model_versions: dict[str, str] = Field(
        default_factory=dict,
        description="Mapping of step name to model ID used",
    )
    status: RunStatus
    failure_reason: str | None = Field(default=None, description="Human-readable failure description")
    hitl_overrides: dict = Field(
        default_factory=dict,
        description="Keyed overrides applied by the human reviewer",
    )
    timing_breakdown: dict = Field(
        default_factory=dict,
        description="Per-step timing in seconds (e.g. {'analyzer': 12.3})",
    )


class RunSelection(BaseModel):
    """Records an atom selected for inclusion in a generation run."""

    run_id: str = Field(..., description="UUID of the parent run")
    atom_id: str = Field(..., description="UUID of the selected atom")
    rank_score: float = Field(..., ge=0.0, le=1.0, description="Normalized relevance score")
    rank_position: int = Field(..., description="1-based rank position within selected set")
    reason_codes: list[str] = Field(default_factory=list, description="Short codes explaining selection")
    keywords_covered: list[str] = Field(default_factory=list, description="JD keywords matched by this atom")

    @field_validator("rank_position")
    @classmethod
    def rank_position_positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("rank_position must be a positive integer (>= 1)")
        return v


class RunOutput(BaseModel):
    """Paths and serialized content of artifacts produced by a run."""

    run_id: str = Field(..., description="UUID of the parent run")
    resume_pdf_path: str | None = Field(default=None, description="Absolute path to rendered resume PDF")
    cover_letter_pdf_path: str | None = Field(
        default=None, description="Absolute path to rendered cover letter PDF"
    )
    resume_json: str | None = Field(default=None, description="Serialized ResumeJSON content")
    cover_letter_json: str | None = Field(default=None, description="Serialized CoverLetterJSON content")
