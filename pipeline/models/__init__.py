"""Pipeline data models — re-exports for convenient imports."""

from .analysis import AnalysisStatus, ApplicationAnalysis, RoleArchetype, Rubric, SeniorityLevel
from .enrichment import AtomScore, EnrichedAtom
from .atom import AtomCandidate, AtomizerOutput, EvidenceRef
from .atom_type import AtomType
from .composition import (
    CoverLetterBodyParagraph,
    CoverLetterClosing,
    CoverLetterJSON,
    CoverLetterOpening,
    CoverLetterRecipient,
    ResumeEducation,
    ResumeExperience,
    ResumeHeader,
    ResumeJSON,
    ResumeSkills,
    ResumeSummary,
    ResumeBullet,
    SkillCategory,
)
from .lint import FixSuggestion, LintResult, LintScores
from .run import Run, RunOutput, RunSelection, RunStatus

__all__ = [
    # Phase 1 models
    "AtomType",
    "AtomCandidate",
    "AtomizerOutput",
    "EvidenceRef",
    # Phase 2 — analysis
    "RoleArchetype",
    "SeniorityLevel",
    "AnalysisStatus",
    "Rubric",
    "ApplicationAnalysis",
    # Phase 2 — run
    "RunStatus",
    "Run",
    "RunSelection",
    "RunOutput",
    # Phase 2 — composition (resume)
    "ResumeHeader",
    "ResumeSummary",
    "ResumeBullet",
    "ResumeExperience",
    "SkillCategory",
    "ResumeSkills",
    "ResumeEducation",
    "ResumeJSON",
    # Phase 2 — composition (cover letter)
    "CoverLetterRecipient",
    "CoverLetterOpening",
    "CoverLetterBodyParagraph",
    "CoverLetterClosing",
    "CoverLetterJSON",
    # Phase 2 — lint
    "LintScores",
    "FixSuggestion",
    "LintResult",
    # Phase 4.5 — enrichment
    "EnrichedAtom",
    "AtomScore",
]
