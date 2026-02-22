"""Pydantic models for JD analysis output validation.

Defines the schema for LLM-produced job description analysis results.
All analysis output is validated against these models before database writes.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator


class RoleArchetype(StrEnum):
    """Broad role category derived from job description analysis."""

    ENGINEERING = "engineering"
    PRODUCT = "product"
    DATA = "data"
    DESIGN = "design"
    OPERATIONS = "operations"
    LEADERSHIP = "leadership"
    OTHER = "other"


class SeniorityLevel(StrEnum):
    """Seniority level of the target role."""

    JUNIOR = "junior"
    MID = "mid"
    SENIOR = "senior"
    STAFF = "staff"
    PRINCIPAL = "principal"
    LEAD = "lead"
    MANAGER = "manager"
    DIRECTOR = "director"
    VP = "vp"
    EXEC = "exec"


class AnalysisStatus(StrEnum):
    """Lifecycle status of an application analysis record."""

    DRAFT = "draft"
    CONFIRMED = "confirmed"


class Rubric(BaseModel):
    """Scoring weights for ranking atoms against a job description.

    All four weights must sum to 1.0 within a tolerance of 0.001.
    """

    keyword_coverage: float = Field(..., ge=0.0, le=1.0, description="Weight for keyword match coverage")
    domain_fit: float = Field(..., ge=0.0, le=1.0, description="Weight for domain/industry alignment")
    impact: float = Field(..., ge=0.0, le=1.0, description="Weight for measurable impact/outcomes")
    leadership: float = Field(..., ge=0.0, le=1.0, description="Weight for leadership and influence signals")

    @model_validator(mode="after")
    def validate_weights_sum_to_one(self) -> Rubric:
        total = self.keyword_coverage + self.domain_fit + self.impact + self.leadership
        if abs(total - 1.0) > 0.001:
            raise ValueError(
                f"Rubric weights must sum to 1.0 within tolerance 0.001; got {total:.6f}"
            )
        return self


class ApplicationAnalysis(BaseModel):
    """Structured analysis of a job description produced by the JD analyzer LLM."""

    application_id: str = Field(..., description="UUID of the source application record")
    role_archetype: RoleArchetype
    seniority_level: SeniorityLevel
    status: AnalysisStatus = Field(default=AnalysisStatus.DRAFT)
    rubric: Rubric
    must_haves: list[str] = Field(..., description="Required qualifications extracted from JD")
    nice_to_haves: list[str] = Field(default_factory=list, description="Optional qualifications")
    keywords: list[str] = Field(..., description="Keywords for atom retrieval scoring")
    company_context: str = Field(default="", description="Brief company/industry context")
    role_summary: str = Field(default="", description="One-paragraph role summary")

    @field_validator("must_haves")
    @classmethod
    def must_haves_nonempty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("must_haves must contain at least one item")
        return v

    @field_validator("keywords")
    @classmethod
    def keywords_nonempty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("keywords must contain at least one item")
        return v
