"""Pydantic models for resume and cover letter composition output validation.

Defines the JSON schema that the Composer LLM must produce for both document types.
All word-count limits and atom_id requirements are enforced at validation time.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator, model_validator


def _word_count(text: str) -> int:
    """Return the number of whitespace-delimited words in *text*."""
    return len(text.split())


# ---------------------------------------------------------------------------
# Resume models
# ---------------------------------------------------------------------------


class ResumeHeader(BaseModel):
    """Contact and identity section at the top of the resume."""

    name: str = Field(..., min_length=1, description="Full name")
    email: str = Field(..., min_length=1, description="Contact email address")
    phone: str = Field(default="", description="Contact phone number")
    location: str = Field(default="", description="City, State or remote")
    linkedin_url: str = Field(default="", description="LinkedIn profile URL")
    portfolio_url: str = Field(default="", description="Portfolio or GitHub URL")


class ResumeSummary(BaseModel):
    """Professional summary paragraph (max 60 words)."""

    text: str = Field(..., min_length=1, description="Summary paragraph text")
    atom_ids: list[str] = Field(..., description="UUIDs of atoms used in the summary")

    @field_validator("text")
    @classmethod
    def text_within_word_limit(cls, v: str) -> str:
        count = _word_count(v)
        if count > 60:
            raise ValueError(f"ResumeSummary text must be at most 60 words; got {count}")
        return v

    @field_validator("atom_ids")
    @classmethod
    def atom_ids_nonempty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("atom_ids must not be empty")
        return v


class ResumeBullet(BaseModel):
    """A single achievement/responsibility bullet point (max 25 words)."""

    text: str = Field(..., min_length=1, description="Bullet point text")
    atom_ids: list[str] = Field(..., description="UUIDs of atoms substantiating this bullet")
    keywords_covered: list[str] = Field(default_factory=list, description="JD keywords present in this bullet")

    @field_validator("text")
    @classmethod
    def text_within_word_limit(cls, v: str) -> str:
        count = _word_count(v)
        if count > 25:
            raise ValueError(f"ResumeBullet text must be at most 25 words; got {count}")
        return v

    @field_validator("atom_ids")
    @classmethod
    def atom_ids_nonempty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("atom_ids must not be empty")
        return v


class ResumeExperience(BaseModel):
    """One work experience entry containing multiple bullets."""

    company: str = Field(..., min_length=1, description="Employer name")
    title: str = Field(..., min_length=1, description="Job title held")
    start_date: str = Field(..., description="Start date (e.g. 'Jan 2020')")
    end_date: str = Field(default="Present", description="End date or 'Present'")
    location: str = Field(default="", description="Office location or 'Remote'")
    bullets: list[ResumeBullet] = Field(..., min_length=1, description="Bullet points for this role")


class SkillCategory(BaseModel):
    """A named cluster of skills for the skills section."""

    category: str = Field(..., min_length=1, description="Category label (e.g. 'Languages')")
    skills: list[str] = Field(..., min_length=1, description="Skill items in this category")


class ResumeSkills(BaseModel):
    """Skills section derived from atom evidence."""

    atom_ids: list[str] = Field(..., description="UUIDs of atoms backing the skills listed")
    categories: list[SkillCategory] = Field(default_factory=list, description="Skill clusters")

    @field_validator("atom_ids")
    @classmethod
    def atom_ids_nonempty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("atom_ids must not be empty")
        return v


class ResumeEducation(BaseModel):
    """One education credential entry."""

    institution: str = Field(..., min_length=1, description="School or university name")
    degree: str = Field(..., min_length=1, description="Degree or certificate name")
    field_of_study: str = Field(default="", description="Major or field of study")
    graduation_year: str = Field(default="", description="Year of graduation or expected year")


class ResumeJSON(BaseModel):
    """Complete structured resume produced by the Composer LLM."""

    header: ResumeHeader
    summary: ResumeSummary
    experiences: list[ResumeExperience] = Field(..., min_length=1, description="Work experience entries")
    skills: ResumeSkills
    education: list[ResumeEducation] = Field(default_factory=list, description="Education entries")


# ---------------------------------------------------------------------------
# Cover letter models
# ---------------------------------------------------------------------------


class CoverLetterRecipient(BaseModel):
    """Addressee information for the cover letter."""

    name: str = Field(default="Hiring Manager", description="Recipient name")
    title: str = Field(default="", description="Recipient job title")
    company: str = Field(..., min_length=1, description="Company name")


class CoverLetterOpening(BaseModel):
    """Opening paragraph of the cover letter (max 80 words)."""

    text: str = Field(..., min_length=1, description="Opening paragraph text")
    atom_ids: list[str] = Field(..., description="UUIDs of atoms referenced in the opening")

    @field_validator("text")
    @classmethod
    def text_within_word_limit(cls, v: str) -> str:
        count = _word_count(v)
        if count > 80:
            raise ValueError(f"CoverLetterOpening text must be at most 80 words; got {count}")
        return v

    @field_validator("atom_ids")
    @classmethod
    def atom_ids_nonempty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("atom_ids must not be empty")
        return v


class CoverLetterBodyParagraph(BaseModel):
    """A body paragraph of the cover letter (max 100 words)."""

    text: str = Field(..., min_length=1, description="Body paragraph text")
    atom_ids: list[str] = Field(..., description="UUIDs of atoms cited in this paragraph")
    must_haves_addressed: list[str] = Field(
        default_factory=list, description="JD must-have requirements addressed"
    )

    @field_validator("text")
    @classmethod
    def text_within_word_limit(cls, v: str) -> str:
        count = _word_count(v)
        if count > 100:
            raise ValueError(f"CoverLetterBodyParagraph text must be at most 100 words; got {count}")
        return v

    @field_validator("atom_ids")
    @classmethod
    def atom_ids_nonempty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("atom_ids must not be empty")
        return v


class CoverLetterClosing(BaseModel):
    """Closing paragraph of the cover letter (max 60 words)."""

    text: str = Field(..., min_length=1, description="Closing paragraph text")
    atom_ids: list[str] = Field(..., description="UUIDs of atoms referenced in the closing")

    @field_validator("text")
    @classmethod
    def text_within_word_limit(cls, v: str) -> str:
        count = _word_count(v)
        if count > 60:
            raise ValueError(f"CoverLetterClosing text must be at most 60 words; got {count}")
        return v

    @field_validator("atom_ids")
    @classmethod
    def atom_ids_nonempty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("atom_ids must not be empty")
        return v


class CoverLetterJSON(BaseModel):
    """Complete structured cover letter produced by the Composer LLM."""

    recipient: CoverLetterRecipient
    opening: CoverLetterOpening
    body_paragraphs: list[CoverLetterBodyParagraph] = Field(
        ..., description="Body paragraphs (minimum 2 required)"
    )
    closing: CoverLetterClosing

    @model_validator(mode="after")
    def validate_min_body_paragraphs(self) -> CoverLetterJSON:
        if len(self.body_paragraphs) < 2:
            raise ValueError(
                f"CoverLetterJSON requires at least 2 body paragraphs; got {len(self.body_paragraphs)}"
            )
        return self
