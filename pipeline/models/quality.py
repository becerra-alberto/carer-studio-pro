"""Pydantic models for quality gate evaluation output.

Defines BulletQualityScore (per-bullet scoring) and QualityGateResult
(top-level envelope). These models are serialized to JSON for storage in
run_outputs.lint_report_json and used at HITL Gate C.

Score dimensions are each 0.0-5.0 floats. overall is the weighted mean.
Default pass/fail threshold: composition fails if more than 30% of bullets
score below 3.0.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class BulletQualityScore(BaseModel):
    """Per-bullet quality evaluation with dimension scores and repair guidance."""

    location: str = Field(
        ...,
        min_length=1,
        description="Bullet location string, e.g. 'experience[0].bullets[2]'",
    )
    technical_depth: float = Field(
        ..., ge=0.0, le=5.0, description="Technical depth score (0-5)"
    )
    commercial_relevance: float = Field(
        ..., ge=0.0, le=5.0, description="Commercial relevance score (0-5)"
    )
    seniority_signal: float = Field(
        ..., ge=0.0, le=5.0, description="Seniority signal score (0-5)"
    )
    evidence_quality: float = Field(
        ..., ge=0.0, le=5.0, description="Evidence quality score (0-5)"
    )
    clarity: float = Field(
        ..., ge=0.0, le=5.0, description="Clarity score (0-5)"
    )
    overall: float = Field(
        ..., ge=0.0, le=5.0, description="Weighted mean of all dimension scores (0-5)"
    )
    issues: list[str] = Field(
        default_factory=list,
        description="List of detected issues for this bullet",
    )
    revision_instruction: str | None = Field(
        default=None,
        description="Targeted repair instruction; populated only when bullet fails",
    )

    @field_validator("location")
    @classmethod
    def location_nonempty(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("location must be non-empty after stripping whitespace")
        return stripped


class QualityGateResult(BaseModel):
    """Top-level quality gate evaluation envelope for a composition run.

    quality_pass reflects whether the run passed at the threshold used during
    evaluation. Call is_passing(threshold) to re-evaluate against any threshold.
    """

    quality_pass: bool = Field(
        ..., description="True when bullet failure rate is within the configured threshold"
    )
    quality_provider: str = Field(
        ..., min_length=1, description="Provider name used for provenance logging"
    )
    overall_score: float = Field(
        ..., ge=0.0, le=5.0, description="Aggregate quality score across all bullets"
    )
    bullet_scores: list[BulletQualityScore] = Field(
        default_factory=list,
        description="Per-bullet quality scores",
    )
    quality_failures: list[str] = Field(
        default_factory=list,
        description="Hard failures that cause quality_pass=False",
    )
    quality_warnings: list[str] = Field(
        default_factory=list,
        description="Soft warnings for human review",
    )

    @field_validator("quality_provider")
    @classmethod
    def provider_nonempty(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("quality_provider must be non-empty after stripping whitespace")
        return stripped

    def is_passing(self, failure_threshold: float = 0.30) -> bool:
        """Return True when the bullet failure rate does not exceed failure_threshold.

        A bullet is considered failing when its overall score is below 3.0.

        Args:
            failure_threshold: Maximum allowed fraction of failing bullets (default 0.30).

        Returns:
            True if the fraction of failing bullets is <= failure_threshold.
        """
        if not self.bullet_scores:
            return True
        failing = sum(1 for b in self.bullet_scores if b.overall < 3.0)
        rate = failing / len(self.bullet_scores)
        return rate <= failure_threshold
