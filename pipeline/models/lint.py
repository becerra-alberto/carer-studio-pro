"""Pydantic models for document lint/quality check output validation.

Defines the schema that the Linter produces after evaluating a generated resume
and cover letter. Enforces the pass/fail consistency invariant.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel, Field, field_validator, model_validator

if TYPE_CHECKING:
    from pipeline.models.quality import BulletQualityScore


class LintScores(BaseModel):
    """Quantitative quality metrics from the linting pass."""

    keyword_coverage: float = Field(..., ge=0.0, le=1.0, description="Fraction of JD keywords present")
    quantification_rate: float = Field(..., ge=0.0, le=1.0, description="Fraction of bullets with metrics")
    repetition_count: int = Field(..., ge=0, description="Number of repeated phrases detected")
    estimated_resume_pages: float = Field(..., gt=0, description="Estimated rendered page count for resume")
    estimated_cover_letter_pages: float = Field(
        ..., gt=0, description="Estimated rendered page count for cover letter"
    )
    readability_grade: float = Field(..., description="Flesch-Kincaid or similar grade level")


class FixSuggestion(BaseModel):
    """A single actionable suggestion from the linter."""

    location: str = Field(..., min_length=1, description="Section or field where the issue occurs")
    issue: str = Field(..., min_length=1, description="Description of the detected problem")
    suggestion: str = Field(..., min_length=1, description="Recommended correction")

    @field_validator("location", "issue", "suggestion")
    @classmethod
    def field_nonempty(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Field must be non-empty after stripping whitespace")
        return stripped


class LintResult(BaseModel):
    """Complete lint evaluation result for one generation run.

    The ``pass_`` field is serialized as ``"pass"`` in JSON to match the
    database column name.  A result may only be marked passing when there
    are no failures.

    Quality gate fields (quality_pass through overall_quality_score) are
    populated after evaluate_quality() runs. They remain None when the quality
    gate is skipped (--skip-quality-gate).
    """

    pass_: bool = Field(..., alias="pass", description="True only when failures is empty")
    scores: LintScores
    failures: list[str] = Field(default_factory=list, description="Hard failures that block delivery")
    warnings: list[str] = Field(default_factory=list, description="Soft warnings for human review")
    fix_suggestions: list[FixSuggestion] = Field(default_factory=list, description="Actionable fix items")

    # Quality gate fields — None when quality gate was skipped
    quality_pass: bool | None = Field(
        default=None,
        description="True when quality gate passed; None when skipped",
    )
    quality_scores: list[dict] | None = Field(
        default=None,
        description="Per-bullet quality scores from the quality gate; None when skipped",
    )
    quality_failures: list[str] | None = Field(
        default=None,
        description="Quality gate hard failures; None when skipped",
    )
    quality_warnings: list[str] | None = Field(
        default=None,
        description="Quality gate soft warnings; None when skipped",
    )
    quality_provider: str | None = Field(
        default=None,
        description="Intelligence provider used for quality evaluation; None when skipped",
    )
    overall_quality_score: float | None = Field(
        default=None,
        description="Aggregate quality score across all bullets; None when skipped",
    )

    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def validate_pass_consistency(self) -> LintResult:
        if self.pass_ and self.failures:
            raise ValueError(
                "LintResult pass cannot be True when failures is non-empty; "
                f"found {len(self.failures)} failure(s)"
            )
        return self

    def merged_pass(self) -> bool:
        """Return True only when both structural and quality checks pass.

        - If quality_pass is None (gate was skipped), only structural pass_ is checked.
        - If quality_pass is False, returns False regardless of structural pass_.
        """
        if self.quality_pass is None:
            return self.pass_
        return self.pass_ and self.quality_pass
