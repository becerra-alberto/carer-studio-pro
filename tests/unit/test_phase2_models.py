"""Comprehensive unit tests for Phase 2 Pydantic models (Story 1.2).

Covers: analysis, run, composition, and lint models.
"""

from __future__ import annotations

import json
import pathlib
import uuid

import pytest
from pydantic import ValidationError

from pipeline.models import (
    AnalysisStatus,
    ApplicationAnalysis,
    CoverLetterBodyParagraph,
    CoverLetterClosing,
    CoverLetterJSON,
    CoverLetterOpening,
    CoverLetterRecipient,
    FixSuggestion,
    LintResult,
    LintScores,
    ResumeEducation,
    ResumeExperience,
    ResumeHeader,
    ResumeJSON,
    ResumeSkills,
    ResumeSummary,
    ResumeBullet,
    RoleArchetype,
    Rubric,
    Run,
    RunOutput,
    RunSelection,
    RunStatus,
    SeniorityLevel,
    SkillCategory,
)

FIXTURES_DIR = pathlib.Path(__file__).parent.parent / "fixtures"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _uuid() -> str:
    return str(uuid.uuid4())


def _valid_rubric(**overrides) -> dict:
    defaults = {
        "keyword_coverage": 0.4,
        "domain_fit": 0.3,
        "impact": 0.2,
        "leadership": 0.1,
    }
    defaults.update(overrides)
    return defaults


def _valid_application_analysis(**overrides) -> dict:
    defaults = {
        "application_id": _uuid(),
        "role_archetype": "engineering",
        "seniority_level": "senior",
        "status": "draft",
        "rubric": _valid_rubric(),
        "must_haves": ["Python", "distributed systems"],
        "nice_to_haves": ["Go"],
        "keywords": ["Python", "Kubernetes", "microservices"],
        "company_context": "Mid-stage fintech startup.",
        "role_summary": "Build and scale core payment infrastructure.",
    }
    defaults.update(overrides)
    return defaults


def _valid_lint_scores(**overrides) -> dict:
    defaults = {
        "keyword_coverage": 0.85,
        "quantification_rate": 0.6,
        "repetition_count": 2,
        "estimated_resume_pages": 1.2,
        "estimated_cover_letter_pages": 0.9,
        "readability_grade": 11.5,
    }
    defaults.update(overrides)
    return defaults


def _valid_lint_result(**overrides) -> dict:
    defaults = {
        "pass": True,
        "scores": _valid_lint_scores(),
        "failures": [],
        "warnings": ["keyword coverage below ideal"],
        "fix_suggestions": [],
    }
    defaults.update(overrides)
    return defaults


def _valid_resume_bullet(**overrides) -> dict:
    defaults = {
        "text": "Led migration of twelve microservices cutting deploy time by forty percent.",
        "atom_ids": [_uuid()],
        "keywords_covered": ["microservices"],
    }
    defaults.update(overrides)
    return defaults


def _valid_resume_experience(**overrides) -> dict:
    defaults = {
        "company": "Acme Corp",
        "title": "Senior Engineer",
        "start_date": "Jan 2020",
        "end_date": "Present",
        "location": "Remote",
        "bullets": [_valid_resume_bullet()],
    }
    defaults.update(overrides)
    return defaults


def _valid_resume_json(**overrides) -> dict:
    defaults = {
        "header": {
            "name": "Jane Doe",
            "email": "jane@example.com",
        },
        "summary": {
            "text": "Senior engineer with eight years building distributed infrastructure systems.",
            "atom_ids": [_uuid()],
        },
        "experiences": [_valid_resume_experience()],
        "skills": {
            "atom_ids": [_uuid()],
            "categories": [{"category": "Languages", "skills": ["Python"]}],
        },
        "education": [
            {
                "institution": "State University",
                "degree": "B.S. Computer Science",
            }
        ],
    }
    defaults.update(overrides)
    return defaults


def _valid_cl_opening(**overrides) -> dict:
    defaults = {
        "text": "I am excited to apply for this senior engineering role where I can leverage my decade of distributed systems experience.",
        "atom_ids": [_uuid()],
    }
    defaults.update(overrides)
    return defaults


def _valid_cl_body(**overrides) -> dict:
    defaults = {
        "text": "At Acme Corp I led the migration of twelve microservices to Kubernetes reducing deploy time by forty percent and improving reliability significantly.",
        "atom_ids": [_uuid()],
        "must_haves_addressed": ["Kubernetes experience"],
    }
    defaults.update(overrides)
    return defaults


def _valid_cl_closing(**overrides) -> dict:
    defaults = {
        "text": "I look forward to discussing how my background aligns with your team's goals.",
        "atom_ids": [_uuid()],
    }
    defaults.update(overrides)
    return defaults


def _valid_cover_letter_json(**overrides) -> dict:
    defaults = {
        "recipient": {"company": "Acme Corp"},
        "opening": _valid_cl_opening(),
        "body_paragraphs": [_valid_cl_body(), _valid_cl_body()],
        "closing": _valid_cl_closing(),
    }
    defaults.update(overrides)
    return defaults


# ===========================================================================
# Analysis Models
# ===========================================================================

class TestRubric:
    def test_rubric_valid_weights(self):
        rubric = Rubric(**_valid_rubric())
        assert rubric.keyword_coverage == 0.4

    def test_rubric_within_tolerance(self):
        # 0.4 + 0.3 + 0.2 + 0.1005 = 1.0005 — within 0.001
        rubric = Rubric(keyword_coverage=0.4, domain_fit=0.3, impact=0.2, leadership=0.1005)
        assert rubric is not None

    def test_rubric_outside_tolerance(self):
        with pytest.raises(ValidationError, match="sum"):
            Rubric(keyword_coverage=0.3, domain_fit=0.3, impact=0.2, leadership=0.15)

    def test_rubric_weights_sum_exceeds(self):
        with pytest.raises(ValidationError, match="sum"):
            Rubric(keyword_coverage=0.4, domain_fit=0.3, impact=0.25, leadership=0.15)


class TestRoleArchetype:
    VALID_ARCHETYPES = [
        "engineering", "product", "data", "design", "operations", "leadership", "other"
    ]

    def test_role_archetype_valid_values(self):
        for archetype in self.VALID_ARCHETYPES:
            analysis = ApplicationAnalysis(**_valid_application_analysis(role_archetype=archetype))
            assert analysis.role_archetype == RoleArchetype(archetype)

    def test_role_archetype_invalid(self):
        with pytest.raises(ValidationError):
            ApplicationAnalysis(**_valid_application_analysis(role_archetype="finance"))


class TestSeniorityLevel:
    VALID_LEVELS = [
        "junior", "mid", "senior", "staff", "principal",
        "lead", "manager", "director", "vp", "exec",
    ]

    def test_seniority_level_valid_values(self):
        for level in self.VALID_LEVELS:
            analysis = ApplicationAnalysis(**_valid_application_analysis(seniority_level=level))
            assert analysis.seniority_level == SeniorityLevel(level)

    def test_seniority_level_invalid(self):
        with pytest.raises(ValidationError):
            ApplicationAnalysis(**_valid_application_analysis(seniority_level="guru"))


class TestApplicationAnalysis:
    def test_analysis_must_haves_nonempty(self):
        with pytest.raises(ValidationError, match="must_haves"):
            ApplicationAnalysis(**_valid_application_analysis(must_haves=[]))

    def test_analysis_keywords_nonempty(self):
        with pytest.raises(ValidationError, match="keywords"):
            ApplicationAnalysis(**_valid_application_analysis(keywords=[]))

    def test_analysis_valid_full(self):
        analysis = ApplicationAnalysis(**_valid_application_analysis())
        assert analysis.status == AnalysisStatus.DRAFT
        assert len(analysis.must_haves) >= 1
        assert len(analysis.keywords) >= 1

    def test_analysis_status_enum(self):
        for status in ("draft", "confirmed"):
            analysis = ApplicationAnalysis(**_valid_application_analysis(status=status))
            assert analysis.status == AnalysisStatus(status)

        with pytest.raises(ValidationError):
            ApplicationAnalysis(**_valid_application_analysis(status="pending"))


# ===========================================================================
# Run Models
# ===========================================================================

class TestRunStatus:
    def test_run_status_enum(self):
        valid = ["in_progress", "success", "failed", "aborted"]
        for s in valid:
            assert RunStatus(s) == s

        with pytest.raises(ValueError):
            RunStatus("cancelled")


class TestRun:
    def _valid_run(self, **overrides) -> dict:
        defaults = {
            "run_id": _uuid(),
            "application_id": _uuid(),
            "created_at": "2026-02-22T10:00:00Z",
            "updated_at": "2026-02-22T10:01:00Z",
            "prompt_versions": {"analyzer": "v1", "composer": "v1"},
            "model_versions": {"analyzer": "claude-sonnet-4-6"},
            "status": "in_progress",
            "failure_reason": None,
            "hitl_overrides": {},
            "timing_breakdown": {"analyzer": 12.3},
        }
        defaults.update(overrides)
        return defaults

    def test_run_valid(self):
        run = Run(**self._valid_run())
        assert run.status == RunStatus.IN_PROGRESS
        assert run.failure_reason is None

    def test_run_with_failure(self):
        run = Run(**self._valid_run(status="failed", failure_reason="LLM output failed schema validation"))
        assert run.status == RunStatus.FAILED
        assert run.failure_reason is not None


class TestRunSelection:
    def test_run_selection_valid(self):
        sel = RunSelection(
            run_id=_uuid(),
            atom_id=_uuid(),
            rank_score=0.85,
            rank_position=1,
            reason_codes=["keyword_match", "domain_fit"],
            keywords_covered=["Python"],
        )
        assert sel.rank_score == 0.85
        assert sel.rank_position == 1

    def test_run_selection_rank_score_range(self):
        with pytest.raises(ValidationError):
            RunSelection(run_id=_uuid(), atom_id=_uuid(), rank_score=-0.1, rank_position=1)

        with pytest.raises(ValidationError):
            RunSelection(run_id=_uuid(), atom_id=_uuid(), rank_score=1.1, rank_position=1)

    def test_run_selection_rank_position_positive(self):
        with pytest.raises(ValidationError, match="positive"):
            RunSelection(run_id=_uuid(), atom_id=_uuid(), rank_score=0.5, rank_position=0)

        with pytest.raises(ValidationError, match="positive"):
            RunSelection(run_id=_uuid(), atom_id=_uuid(), rank_score=0.5, rank_position=-1)


class TestRunOutput:
    def test_run_output_valid(self):
        output = RunOutput(run_id=_uuid())
        assert output.resume_pdf_path is None
        assert output.cover_letter_pdf_path is None
        assert output.resume_json is None
        assert output.cover_letter_json is None

    def test_run_output_with_paths(self):
        output = RunOutput(
            run_id=_uuid(),
            resume_pdf_path="/tmp/resume.pdf",
            cover_letter_pdf_path="/tmp/cl.pdf",
        )
        assert output.resume_pdf_path == "/tmp/resume.pdf"


# ===========================================================================
# Composition Models — Resume
# ===========================================================================

class TestResumeSummary:
    def _make_text(self, n_words: int) -> str:
        return " ".join(["word"] * n_words)

    def test_resume_summary_word_limit_pass(self):
        text = self._make_text(60)
        summary = ResumeSummary(text=text, atom_ids=[_uuid()])
        assert summary is not None

    def test_resume_summary_word_limit_fail(self):
        text = self._make_text(61)
        with pytest.raises(ValidationError, match="60 words"):
            ResumeSummary(text=text, atom_ids=[_uuid()])

    def test_resume_summary_atom_ids_nonempty(self):
        with pytest.raises(ValidationError, match="atom_ids"):
            ResumeSummary(text="Valid summary text.", atom_ids=[])


class TestResumeBullet:
    def _make_text(self, n_words: int) -> str:
        return " ".join(["word"] * n_words)

    def test_resume_bullet_word_limit_pass(self):
        text = self._make_text(25)
        bullet = ResumeBullet(text=text, atom_ids=[_uuid()])
        assert bullet is not None

    def test_resume_bullet_word_limit_fail(self):
        text = self._make_text(26)
        with pytest.raises(ValidationError, match="25 words"):
            ResumeBullet(text=text, atom_ids=[_uuid()])

    def test_resume_bullet_atom_ids_nonempty(self):
        with pytest.raises(ValidationError, match="atom_ids"):
            ResumeBullet(text="Valid bullet text.", atom_ids=[])


class TestResumeSkills:
    def test_resume_skills_atom_ids_nonempty(self):
        with pytest.raises(ValidationError, match="atom_ids"):
            ResumeSkills(atom_ids=[])


class TestResumeJSON:
    def test_resume_json_full_valid(self):
        resume = ResumeJSON(**_valid_resume_json())
        assert resume.header.name == "Jane Doe"
        assert len(resume.experiences) >= 1


# ===========================================================================
# Composition Models — Cover Letter
# ===========================================================================

class TestCoverLetterOpening:
    def _make_text(self, n_words: int) -> str:
        return " ".join(["word"] * n_words)

    def test_cover_letter_opening_word_limit(self):
        text = self._make_text(81)
        with pytest.raises(ValidationError, match="80 words"):
            CoverLetterOpening(text=text, atom_ids=[_uuid()])

    def test_cover_letter_opening_valid(self):
        text = self._make_text(80)
        opening = CoverLetterOpening(text=text, atom_ids=[_uuid()])
        assert opening is not None


class TestCoverLetterBodyParagraph:
    def _make_text(self, n_words: int) -> str:
        return " ".join(["word"] * n_words)

    def test_cover_letter_body_paragraph_word_limit(self):
        text = self._make_text(101)
        with pytest.raises(ValidationError, match="100 words"):
            CoverLetterBodyParagraph(text=text, atom_ids=[_uuid()])

    def test_cover_letter_body_paragraph_valid(self):
        text = self._make_text(100)
        para = CoverLetterBodyParagraph(text=text, atom_ids=[_uuid()])
        assert para is not None

    def test_cover_letter_body_atom_ids_nonempty(self):
        with pytest.raises(ValidationError, match="atom_ids"):
            CoverLetterBodyParagraph(text="Some text.", atom_ids=[])


class TestCoverLetterClosing:
    def _make_text(self, n_words: int) -> str:
        return " ".join(["word"] * n_words)

    def test_cover_letter_closing_word_limit(self):
        text = self._make_text(61)
        with pytest.raises(ValidationError, match="60 words"):
            CoverLetterClosing(text=text, atom_ids=[_uuid()])

    def test_cover_letter_closing_valid(self):
        text = self._make_text(60)
        closing = CoverLetterClosing(text=text, atom_ids=[_uuid()])
        assert closing is not None


class TestCoverLetterJSON:
    def test_cover_letter_min_body_paragraphs(self):
        data = _valid_cover_letter_json()
        data["body_paragraphs"] = [_valid_cl_body()]  # only 1
        with pytest.raises(ValidationError, match="2 body paragraphs"):
            CoverLetterJSON(**data)

    def test_cover_letter_valid_two_paragraphs(self):
        cl = CoverLetterJSON(**_valid_cover_letter_json())
        assert len(cl.body_paragraphs) == 2

    def test_cover_letter_json_full_valid(self):
        cl = CoverLetterJSON(**_valid_cover_letter_json())
        assert cl.recipient.company == "Acme Corp"
        assert cl.closing is not None


# ===========================================================================
# Lint Models
# ===========================================================================

class TestLintScores:
    def test_lint_scores_valid(self):
        scores = LintScores(**_valid_lint_scores())
        assert scores.keyword_coverage == 0.85
        assert scores.repetition_count == 2

    def test_lint_scores_negative_repetition(self):
        with pytest.raises(ValidationError):
            LintScores(**_valid_lint_scores(repetition_count=-1))


class TestFixSuggestion:
    def test_fix_suggestion_nonempty_fields(self):
        with pytest.raises(ValidationError):
            FixSuggestion(location="", issue="Something wrong", suggestion="Fix it")

        with pytest.raises(ValidationError):
            FixSuggestion(location="Summary", issue="", suggestion="Fix it")

        with pytest.raises(ValidationError):
            FixSuggestion(location="Summary", issue="Something wrong", suggestion="")

    def test_fix_suggestion_valid(self):
        fs = FixSuggestion(
            location="Summary",
            issue="Exceeds word limit",
            suggestion="Reduce to 60 words",
        )
        assert fs.location == "Summary"


class TestLintResult:
    def test_lint_result_pass_true_no_failures(self):
        result = LintResult(**_valid_lint_result(**{"pass": True, "failures": []}))
        assert result.pass_ is True
        assert result.failures == []

    def test_lint_result_pass_true_with_failures(self):
        with pytest.raises(ValidationError, match="pass cannot be True"):
            LintResult(
                **_valid_lint_result(**{
                    "pass": True,
                    "failures": ["keyword coverage below threshold"],
                })
            )

    def test_lint_result_pass_false_with_failures(self):
        result = LintResult(
            **_valid_lint_result(**{
                "pass": False,
                "failures": ["keyword coverage below threshold"],
            })
        )
        assert result.pass_ is False
        assert len(result.failures) == 1

    def test_lint_result_pass_false_no_failures(self):
        result = LintResult(**_valid_lint_result(**{"pass": False, "failures": []}))
        assert result.pass_ is False
        assert result.failures == []

    def test_lint_result_json_alias(self):
        """Serializing LintResult must produce 'pass' key (not 'pass_') in JSON."""
        result = LintResult(**_valid_lint_result(**{"pass": True, "failures": []}))
        serialized = result.model_dump(by_alias=True)
        assert "pass" in serialized
        assert "pass_" not in serialized
        assert serialized["pass"] is True

        # Also verify JSON round-trip uses the alias
        json_str = result.model_dump_json(by_alias=True)
        parsed = json.loads(json_str)
        assert "pass" in parsed
        assert "pass_" not in parsed


# ===========================================================================
# AC7 — Import validation
# ===========================================================================

class TestImports:
    def test_all_phase2_models_importable(self):
        """Importing all Phase 2 models from pipeline.models must succeed."""
        from pipeline.models import (  # noqa: F401
            ApplicationAnalysis,
            CoverLetterJSON,
            LintResult,
            ResumeJSON,
            Rubric,
            Run,
            RunOutput,
            RunSelection,
        )


# ===========================================================================
# Integration Tests
# ===========================================================================

class TestAnalysisRoundtripJSON:
    def test_analysis_roundtrip_json(self):
        original = ApplicationAnalysis(**_valid_application_analysis())
        json_str = original.model_dump_json()
        restored = ApplicationAnalysis.model_validate_json(json_str)
        assert restored == original
        assert restored.role_archetype == original.role_archetype
        assert restored.rubric.keyword_coverage == original.rubric.keyword_coverage


class TestResumeJSONFromFixture:
    def test_resume_json_from_fixture(self):
        fixture_path = FIXTURES_DIR / "resume_fixture.json"
        assert fixture_path.exists(), f"Fixture not found: {fixture_path}"

        data = json.loads(fixture_path.read_text())
        resume = ResumeJSON.model_validate(data)

        assert resume.header.name == "Jane Doe"
        assert resume.header.email == "jane.doe@example.com"

        # All atom_ids preserved from fixture
        assert resume.summary.atom_ids == ["atom-uuid-001", "atom-uuid-002"]
        assert "atom-uuid-001" in resume.experiences[0].bullets[0].atom_ids
        assert resume.skills.atom_ids == ["atom-uuid-003"]
