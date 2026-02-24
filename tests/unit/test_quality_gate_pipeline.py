"""Unit tests for quality gate wiring in the generation pipeline (Story 4.3).

Tests cover:
- Quality gate runs after structural lint (AC1)
- Quality gate failure triggers single repair attempt (AC2)
- Repair failure proceeds to Gate C with quality failures visible (AC3)
- LintResult extended with quality fields (AC4)
- merged_pass logic (AC5)
- --skip-quality-gate bypasses quality gate (AC6)
- Serialized lint_report_json includes quality fields (AC8)
"""

from __future__ import annotations

import io
import json
import sqlite3
import uuid
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest

from pipeline.generate import (
    RESUME_ATOM_COUNT,
    _substitute_repaired_bullets,
    run_generation_pipeline,
)
from pipeline.linter import merge_quality_result
from pipeline.models.lint import LintResult, LintScores
from pipeline.models.quality import BulletQualityScore, QualityGateResult
from pipeline.retriever import ScoredAtom


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------

NOW = "2026-02-22T10:00:00+00:00"
APP_ID = str(uuid.uuid4())
COMPANY = "Acme Corp"
JOB_TITLE = "Senior Engineer"


def _insert_application(conn: sqlite3.Connection, app_id: str = APP_ID) -> None:
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, description) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (app_id, "manual", "http://example.com/job", NOW, COMPANY, JOB_TITLE,
         "Senior engineer with Python and AWS expertise."),
    )
    conn.commit()


def _insert_analysis(conn: sqlite3.Connection, app_id: str = APP_ID) -> None:
    rubric = json.dumps(
        {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1}
    )
    must_haves = json.dumps(["Python", "Cloud infrastructure"])
    keywords = json.dumps(["python", "aws", "kubernetes"])
    conn.execute(
        """
        INSERT INTO application_analysis
            (application_id, role_archetype, seniority_level, status,
             rubric, must_haves, nice_to_haves, keywords,
             company_context, role_summary, analysis_version,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            app_id, "engineering", "senior", "confirmed",
            rubric, must_haves, "[]", keywords,
            "Acme Corp is a leading tech company.",
            "Build scalable cloud systems.",
            "abc123:claude", NOW, NOW,
        ),
    )
    conn.commit()


def _insert_atom(conn: sqlite3.Connection, atom_id: str) -> None:
    conn.execute(
        """
        INSERT INTO atoms
            (atom_id, atom_type, text_canonical, review_status,
             domain_tags, tool_tags, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (atom_id, "achievement",
         f"Built scalable system {atom_id} with measurable impact.",
         "accepted", "[]", "[]", NOW, NOW),
    )
    conn.commit()


def _setup_db(conn: sqlite3.Connection) -> list[str]:
    _insert_application(conn)
    _insert_analysis(conn)
    atom_ids = [f"atom-{i:03d}" for i in range(1, RESUME_ATOM_COUNT + 1)]
    for aid in atom_ids:
        _insert_atom(conn, aid)
    return atom_ids


def _make_scored_atom(atom_id: str) -> ScoredAtom:
    return ScoredAtom(
        atom_id=atom_id,
        atom_type="achievement",
        text_canonical=f"Built system {atom_id} with measurable impact.",
        final_score=0.75,
        keyword_coverage_score=0.4,
        domain_fit_score=0.2,
        impact_score=0.1,
        leadership_score=0.05,
        keywords_covered=["python", "aws"],
    )


def _make_lint_result(*, pass_: bool = True) -> LintResult:
    scores = LintScores(
        keyword_coverage=0.85,
        quantification_rate=0.70,
        repetition_count=0,
        estimated_resume_pages=1.2,
        estimated_cover_letter_pages=0.8,
        readability_grade=11.0,
    )
    return LintResult(
        **{
            "pass": pass_,
            "scores": scores,
            "failures": [] if pass_ else ["Keyword coverage too low"],
            "warnings": [],
            "fix_suggestions": [],
        }
    )


def _make_resume_json() -> dict:
    return {
        "header": {"name": "Jane Doe", "email": "jane@example.com", "phone": "555-0100",
                   "location": "San Francisco", "linkedin_url": ""},
        "summary": {"text": "Senior engineer with Python and AWS experience."},
        "experiences": [
            {
                "company": "Acme Corp",
                "title": "Senior Engineer",
                "start_date": "Jan 2020",
                "end_date": "Present",
                "location": "San Francisco",
                "bullets": [
                    {"text": "Reduced latency by 40% using Python optimizations.",
                     "atom_ids": ["a1"], "keywords_covered": ["python"]},
                    {"text": "Led cloud migration to AWS for 20 microservices.",
                     "atom_ids": ["a2"], "keywords_covered": ["aws"]},
                ],
            }
        ],
        "skills": {"categories": [{"category": "Languages", "skills": ["Python", "Go"]}]},
        "education": [{"institution": "State University", "degree": "BS",
                        "field_of_study": "CS", "graduation_year": "2015"}],
    }


def _make_cover_letter_json() -> dict:
    return {
        "recipient": {"company": "Acme Corp", "name": "Hiring Manager", "title": ""},
        "opening": {"text": "I am excited to apply for the Senior Engineer role."},
        "body_paragraphs": [
            {"text": "My Python expertise aligns with your requirements.",
             "must_haves_addressed": ["Python"], "atom_ids": ["a1"]},
            {"text": "I have extensive cloud infrastructure experience.",
             "must_haves_addressed": ["Cloud infrastructure"], "atom_ids": ["a2"]},
        ],
        "closing": {"text": "I look forward to hearing from you."},
    }


def _make_resume_mock() -> MagicMock:
    m = MagicMock()
    m.model_dump.return_value = _make_resume_json()
    return m


def _make_cl_mock() -> MagicMock:
    m = MagicMock()
    m.model_dump.return_value = _make_cover_letter_json()
    return m


def _make_passing_quality_result() -> QualityGateResult:
    return QualityGateResult(
        quality_pass=True,
        quality_provider="mock-provider",
        overall_score=4.2,
        bullet_scores=[
            BulletQualityScore(
                location="experience[0].bullets[0]",
                technical_depth=4.0,
                commercial_relevance=4.5,
                seniority_signal=4.0,
                evidence_quality=4.5,
                clarity=4.0,
                overall=4.2,
            )
        ],
        quality_failures=[],
        quality_warnings=[],
    )


def _make_failing_quality_result() -> QualityGateResult:
    return QualityGateResult(
        quality_pass=False,
        quality_provider="mock-provider",
        overall_score=2.0,
        bullet_scores=[
            BulletQualityScore(
                location="experience[0].bullets[0]",
                technical_depth=2.0,
                commercial_relevance=2.0,
                seniority_signal=2.0,
                evidence_quality=2.0,
                clarity=2.0,
                overall=2.0,
                issues=["Lacks specific metrics", "Too vague"],
                revision_instruction="Add quantified outcome and specific technology stack.",
            )
        ],
        quality_failures=["Too many weak bullets (1/1 = 100% > 30% threshold)"],
        quality_warnings=["experience[0].bullets[0]: overall=2.0 — Lacks specific metrics; Too vague"],
    )


def _run_pipeline_with_mocks(
    conn: sqlite3.Connection,
    atom_ids: list[str],
    tmp_path: Path,
    *,
    quality_results: list[QualityGateResult],
    skip_quality_gate: bool = False,
    repair_return_value: list[str] | None = None,
) -> tuple[dict, MagicMock, MagicMock]:
    """Run pipeline with all external calls mocked. Returns (result, mock_evaluate, mock_repair)."""
    scored_atoms = [_make_scored_atom(aid) for aid in atom_ids]
    resume_pdf = tmp_path / "resume.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    mock_evaluate = MagicMock(side_effect=quality_results)
    repair_val = repair_return_value or ["Improved bullet text with 40% metric impact."]
    mock_repair = MagicMock(return_value=repair_val)

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.evaluate_quality", mock_evaluate),
        patch("pipeline.generate.repair_quality", mock_repair),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(
            conn,
            APP_ID,
            skip_hitl=True,
            skip_quality_gate=skip_quality_gate,
        )

    return result, mock_evaluate, mock_repair


# ---------------------------------------------------------------------------
# AC1: Quality gate runs after structural lint (passing case)
# ---------------------------------------------------------------------------


def test_quality_gate_runs_on_structural_lint_pass(temp_db, tmp_path):
    """AC1: evaluate_quality is called when structural lint passes."""
    atom_ids = _setup_db(temp_db)
    passing_quality = _make_passing_quality_result()

    result, mock_evaluate, mock_repair = _run_pipeline_with_mocks(
        temp_db, atom_ids, tmp_path,
        quality_results=[passing_quality],
    )

    assert result["status"] == "success"
    assert mock_evaluate.call_count == 1
    mock_repair.assert_not_called()


# ---------------------------------------------------------------------------
# AC2: Quality gate failure triggers single repair, then re-evaluate
# ---------------------------------------------------------------------------


def test_quality_gate_failure_triggers_repair_and_reevaluation(temp_db, tmp_path):
    """AC2: repair_quality called once on failure, second evaluate_quality uses repaired output."""
    atom_ids = _setup_db(temp_db)
    failing_quality = _make_failing_quality_result()
    passing_after_repair = _make_passing_quality_result()

    result, mock_evaluate, mock_repair = _run_pipeline_with_mocks(
        temp_db, atom_ids, tmp_path,
        quality_results=[failing_quality, passing_after_repair],
        repair_return_value=["Improved bullet with 40% latency reduction via Python optimizations."],
    )

    assert result["status"] == "success"
    # evaluate_quality called twice: initial + post-repair
    assert mock_evaluate.call_count == 2
    # repair_quality called once
    assert mock_repair.call_count == 1


def test_quality_gate_repair_called_with_failing_bullets(temp_db, tmp_path):
    """AC2: repair_quality receives only bullets that scored below 3.0."""
    atom_ids = _setup_db(temp_db)
    failing_quality = _make_failing_quality_result()
    passing_after_repair = _make_passing_quality_result()

    _result, mock_evaluate, mock_repair = _run_pipeline_with_mocks(
        temp_db, atom_ids, tmp_path,
        quality_results=[failing_quality, passing_after_repair],
        repair_return_value=["Fixed bullet text."],
    )

    # repair_quality should have received the failing bullet
    repair_call_args = mock_repair.call_args[0][0]
    assert len(repair_call_args) == 1
    assert repair_call_args[0].location == "experience[0].bullets[0]"
    assert repair_call_args[0].overall == 2.0


# ---------------------------------------------------------------------------
# AC3: Repair failure proceeds to Gate C with quality failures visible
# ---------------------------------------------------------------------------


def test_quality_gate_still_fails_after_repair_proceeds_to_gate_c(temp_db, tmp_path):
    """AC3: When quality still fails after repair, pipeline proceeds with quality failures in lint."""
    atom_ids = _setup_db(temp_db)
    failing_quality = _make_failing_quality_result()
    # Both calls return failing result
    failing_quality_2 = _make_failing_quality_result()

    result, mock_evaluate, mock_repair = _run_pipeline_with_mocks(
        temp_db, atom_ids, tmp_path,
        quality_results=[failing_quality, failing_quality_2],
        repair_return_value=["Still weak bullet."],
    )

    # Pipeline should still succeed (proceeds to Gate C, which auto-renders in skip_hitl mode)
    assert result["status"] == "success"
    assert mock_evaluate.call_count == 2
    assert mock_repair.call_count == 1

    # Verify quality failures are stored in lint_report_json
    out_row = temp_db.execute(
        "SELECT lint_report_json FROM run_outputs WHERE run_id=?",
        (result["run_id"],),
    ).fetchone()
    assert out_row is not None
    lint_report = json.loads(out_row[0])
    assert lint_report["quality_pass"] is False
    assert len(lint_report["quality_failures"]) > 0


# ---------------------------------------------------------------------------
# AC4: LintResult extended with quality fields
# ---------------------------------------------------------------------------


def test_lint_result_quality_fields_populated_after_merge():
    """AC4: LintResult contains all quality fields after merge_quality_result."""
    lint = _make_lint_result()
    quality = _make_passing_quality_result()

    merged = merge_quality_result(lint, quality)

    assert merged.quality_pass is True
    assert merged.quality_provider == "mock-provider"
    assert merged.overall_quality_score == pytest.approx(4.2)
    assert merged.quality_scores is not None
    assert len(merged.quality_scores) == 1
    assert merged.quality_scores[0]["location"] == "experience[0].bullets[0]"
    assert merged.quality_failures == []
    assert merged.quality_warnings == []


def test_lint_result_quality_fields_populated_for_failing_result():
    """AC4: LintResult quality fields include failures when quality gate fails."""
    lint = _make_lint_result()
    quality = _make_failing_quality_result()

    merged = merge_quality_result(lint, quality)

    assert merged.quality_pass is False
    assert len(merged.quality_failures) == 1
    assert len(merged.quality_warnings) == 1
    assert merged.overall_quality_score == pytest.approx(2.0)


# ---------------------------------------------------------------------------
# AC5: merged_pass logic
# ---------------------------------------------------------------------------


def test_merged_pass_true_when_both_pass():
    """AC5: merged_pass returns True when pass_=True and quality_pass=True."""
    lint = _make_lint_result(pass_=True)
    merged = merge_quality_result(lint, _make_passing_quality_result())
    assert merged.merged_pass() is True


def test_merged_pass_false_when_quality_fails():
    """AC5: merged_pass returns False when pass_=True and quality_pass=False."""
    lint = _make_lint_result(pass_=True)
    merged = merge_quality_result(lint, _make_failing_quality_result())
    assert merged.merged_pass() is False


def test_merged_pass_false_when_structural_fails():
    """AC5: merged_pass returns False when pass_=False regardless of quality_pass."""
    scores = LintScores(
        keyword_coverage=0.5,
        quantification_rate=0.5,
        repetition_count=0,
        estimated_resume_pages=1.0,
        estimated_cover_letter_pages=0.5,
        readability_grade=10.0,
    )
    lint = LintResult(
        **{
            "pass": False,
            "scores": scores,
            "failures": ["Structural failure"],
        }
    )
    merged = merge_quality_result(lint, _make_passing_quality_result())
    assert merged.merged_pass() is False


def test_merged_pass_true_when_quality_skipped():
    """AC5: merged_pass returns True when pass_=True and quality_pass=None (quality skipped)."""
    lint = _make_lint_result(pass_=True)
    # quality_pass=None means quality gate was not run
    assert lint.quality_pass is None
    assert lint.merged_pass() is True


def test_merged_pass_false_when_structural_fails_quality_skipped():
    """AC5: merged_pass returns False when pass_=False and quality_pass=None."""
    scores = LintScores(
        keyword_coverage=0.5,
        quantification_rate=0.5,
        repetition_count=0,
        estimated_resume_pages=1.0,
        estimated_cover_letter_pages=0.5,
        readability_grade=10.0,
    )
    lint = LintResult(
        **{"pass": False, "scores": scores, "failures": ["Structural failure"]}
    )
    assert lint.quality_pass is None
    assert lint.merged_pass() is False


# ---------------------------------------------------------------------------
# AC6: --skip-quality-gate bypasses quality gate entirely
# ---------------------------------------------------------------------------


def test_skip_quality_gate_bypasses_evaluate_quality(temp_db, tmp_path):
    """AC6: evaluate_quality never called when skip_quality_gate=True."""
    atom_ids = _setup_db(temp_db)

    result, mock_evaluate, mock_repair = _run_pipeline_with_mocks(
        temp_db, atom_ids, tmp_path,
        quality_results=[],
        skip_quality_gate=True,
    )

    assert result["status"] == "success"
    mock_evaluate.assert_not_called()
    mock_repair.assert_not_called()


def test_skip_quality_gate_leaves_quality_fields_none(temp_db, tmp_path):
    """AC6: quality fields in lint_report_json are None when quality gate is skipped."""
    atom_ids = _setup_db(temp_db)

    result, _mock_evaluate, _mock_repair = _run_pipeline_with_mocks(
        temp_db, atom_ids, tmp_path,
        quality_results=[],
        skip_quality_gate=True,
    )

    out_row = temp_db.execute(
        "SELECT lint_report_json FROM run_outputs WHERE run_id=?",
        (result["run_id"],),
    ).fetchone()
    assert out_row is not None
    lint_report = json.loads(out_row[0])
    assert lint_report.get("quality_pass") is None
    assert lint_report.get("quality_scores") is None
    assert lint_report.get("quality_failures") is None
    assert lint_report.get("quality_warnings") is None
    assert lint_report.get("quality_provider") is None
    assert lint_report.get("overall_quality_score") is None


# ---------------------------------------------------------------------------
# AC8: Serialized lint_report_json includes quality fields
# ---------------------------------------------------------------------------


def test_lint_report_json_includes_quality_fields(temp_db, tmp_path):
    """AC8: run_outputs.lint_report_json contains both structural and quality data."""
    atom_ids = _setup_db(temp_db)
    passing_quality = _make_passing_quality_result()

    result, _mock_evaluate, _mock_repair = _run_pipeline_with_mocks(
        temp_db, atom_ids, tmp_path,
        quality_results=[passing_quality],
    )

    assert result["status"] == "success"

    out_row = temp_db.execute(
        "SELECT lint_report_json FROM run_outputs WHERE run_id=?",
        (result["run_id"],),
    ).fetchone()
    assert out_row is not None
    lint_report = json.loads(out_row[0])

    # Structural fields
    assert "pass" in lint_report
    assert "scores" in lint_report
    assert "failures" in lint_report
    assert "warnings" in lint_report

    # Quality fields
    assert "quality_pass" in lint_report
    assert lint_report["quality_pass"] is True
    assert "overall_quality_score" in lint_report
    assert lint_report["overall_quality_score"] == pytest.approx(4.2)
    assert "quality_provider" in lint_report
    assert lint_report["quality_provider"] == "mock-provider"
    assert "quality_scores" in lint_report
    assert isinstance(lint_report["quality_scores"], list)
    assert len(lint_report["quality_scores"]) == 1


# ---------------------------------------------------------------------------
# _substitute_repaired_bullets unit tests
# ---------------------------------------------------------------------------


def test_substitute_repaired_bullets_updates_text():
    """Bullet substitution correctly updates resume_dict in-place."""
    resume = _make_resume_json()
    failing = [
        BulletQualityScore(
            location="experience[0].bullets[0]",
            technical_depth=2.0,
            commercial_relevance=2.0,
            seniority_signal=2.0,
            evidence_quality=2.0,
            clarity=2.0,
            overall=2.0,
        )
    ]
    repaired = ["Reduced p99 latency by 40% via Python async I/O refactor."]

    _substitute_repaired_bullets(resume, failing, repaired)

    assert resume["experiences"][0]["bullets"][0]["text"] == repaired[0]


def test_substitute_repaired_bullets_invalid_location_skips_gracefully():
    """Bullet substitution skips entries with unparseable location strings."""
    resume = _make_resume_json()
    original_text = resume["experiences"][0]["bullets"][0]["text"]

    failing = [
        BulletQualityScore(
            location="summary.text",  # not a valid bullet location
            technical_depth=2.0,
            commercial_relevance=2.0,
            seniority_signal=2.0,
            evidence_quality=2.0,
            clarity=2.0,
            overall=2.0,
        )
    ]
    repaired = ["Some repair."]

    _substitute_repaired_bullets(resume, failing, repaired)

    # Original bullet should be unchanged
    assert resume["experiences"][0]["bullets"][0]["text"] == original_text
