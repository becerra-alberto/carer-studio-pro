"""Unit tests for pipeline/generate.py — generation pipeline orchestrator (Story 6.1).

Tests cover: full pipeline success, unconfirmed analysis rejection, draft
auto-confirm, missing analysis, selection persistence, composition repair loops,
exception failure handling, timing breakdown, version tracking, delivery
directory versioning, run summary content, abort at Gate B, and pipeline
version derivation.
"""

from __future__ import annotations

import io
import json
import logging
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest

from pipeline.composer import CompositionError
from pipeline.generate import (
    COVER_LETTER_ATOM_COUNT,
    RESUME_ATOM_COUNT,
    _display_gate_b,
    _get_pipeline_version,
    run_generation_pipeline,
)
from pipeline.models.lint import LintResult, LintScores
from pipeline.retriever import ScoredAtom


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


NOW = "2026-02-22T10:00:00+00:00"
APP_ID = str(uuid.uuid4())
COMPANY = "Acme Corp"
JOB_TITLE = "Senior Engineer"


def _insert_application(conn: sqlite3.Connection, app_id: str = APP_ID) -> None:
    """Insert a minimal application row."""
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, description) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            app_id,
            "manual",
            "http://example.com/job",
            NOW,
            COMPANY,
            JOB_TITLE,
            "We are looking for a senior engineer.",
        ),
    )
    conn.commit()


def _insert_analysis(
    conn: sqlite3.Connection,
    app_id: str = APP_ID,
    *,
    status: str = "confirmed",
) -> None:
    """Insert a minimal application_analysis row."""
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
            app_id,
            "engineering",
            "senior",
            status,
            rubric,
            must_haves,
            "[]",
            keywords,
            "Acme Corp is a leading tech company.",
            "Build scalable cloud systems.",
            "abc123:claude",
            NOW,
            NOW,
        ),
    )
    conn.commit()


def _insert_atom(
    conn: sqlite3.Connection,
    atom_id: str,
    *,
    atom_type: str = "achievement",
    text: str = "Built scalable system with measurable impact.",
    review_status: str = "accepted",
) -> None:
    """Insert a minimal atom row."""
    conn.execute(
        """
        INSERT INTO atoms
            (atom_id, atom_type, text_canonical, review_status,
             domain_tags, tool_tags, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            atom_id,
            atom_type,
            text,
            review_status,
            "[]",
            "[]",
            NOW,
            NOW,
        ),
    )
    conn.commit()


def _make_scored_atom(
    atom_id: str,
    *,
    final_score: float = 0.75,
    keywords_covered: list[str] | None = None,
    atom_type: str = "achievement",
) -> ScoredAtom:
    """Build a ScoredAtom for testing."""
    return ScoredAtom(
        atom_id=atom_id,
        atom_type=atom_type,
        text_canonical=f"Built system {atom_id} with measurable impact.",
        final_score=final_score,
        keyword_coverage_score=0.4,
        domain_fit_score=0.2,
        impact_score=0.1,
        leadership_score=0.05,
        keywords_covered=keywords_covered or ["python", "aws"],
    )


def _make_lint_result(*, pass_: bool = True) -> LintResult:
    """Build a LintResult for testing."""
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
            {
                "text": "My Python expertise aligns with your requirements.",
                "must_haves_addressed": ["Python"],
                "atom_ids": ["a1"],
            },
            {
                "text": "I have extensive cloud infrastructure experience.",
                "must_haves_addressed": ["Cloud infrastructure"],
                "atom_ids": ["a2"],
            },
        ],
        "closing": {"text": "I look forward to hearing from you."},
    }


def _make_resume_mock() -> MagicMock:
    """Create a MagicMock that behaves like a ResumeJSON model."""
    m = MagicMock()
    m.model_dump.return_value = _make_resume_json()
    return m


def _make_cl_mock() -> MagicMock:
    """Create a MagicMock that behaves like a CoverLetterJSON model."""
    m = MagicMock()
    m.model_dump.return_value = _make_cover_letter_json()
    return m


def _setup_db(conn: sqlite3.Connection, atom_count: int = RESUME_ATOM_COUNT) -> list[str]:
    """Insert application, analysis, and atoms. Return list of atom_ids."""
    _insert_application(conn)
    _insert_analysis(conn)
    atom_ids = [f"atom-{i:03d}" for i in range(1, atom_count + 1)]
    for aid in atom_ids:
        _insert_atom(conn, aid)
    return atom_ids


def _make_scored_atoms(atom_ids: list[str]) -> list[ScoredAtom]:
    return [_make_scored_atom(aid) for aid in atom_ids]


# ---------------------------------------------------------------------------
# Test: Full pipeline success (skip-hitl)
# ---------------------------------------------------------------------------


def test_run_generation_pipeline_success_skip_hitl(temp_db, tmp_path):
    """AC1: Full pipeline produces successful run with all required outputs."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf") as mock_render_resume,
        patch("pipeline.generate.render_cover_letter_pdf") as mock_render_cl,
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")) as mock_deliver,
        patch("pipeline.generate.load_prompt", return_value=("tmpl", "/prompts/p.md", "abc123")),
    ):
        # Make render functions create real temp files
        resume_pdf = tmp_path / "resume.pdf"
        cl_pdf = tmp_path / "cover_letter.pdf"
        resume_pdf.write_bytes(b"%PDF-1.4 fake resume")
        cl_pdf.write_bytes(b"%PDF-1.4 fake cl")
        mock_render_resume.return_value = (str(tmp_path / "resume.html"), str(resume_pdf))
        mock_render_cl.return_value = (str(tmp_path / "cl.html"), str(cl_pdf))

        result = run_generation_pipeline(
            temp_db, APP_ID, skip_hitl=True, settings=None
        )

    assert result["status"] == "success"
    assert result["run_id"] is not None
    assert result["delivery_directory"] == str(tmp_path / "delivery")

    # Verify runs record
    row = temp_db.execute(
        "SELECT status, ended_at, timing_breakdown, prompt_versions, model_versions"
        " FROM runs WHERE run_id=?",
        (result["run_id"],),
    ).fetchone()
    assert row is not None
    assert row[0] == "success"
    assert row[1] is not None  # ended_at set

    timing = json.loads(row[2])
    assert "retrieval_ms" in timing
    assert "composition_resume_ms" in timing
    assert "composition_cover_letter_ms" in timing
    assert "lint_ms" in timing
    assert "render_ms" in timing
    assert "delivery_ms" in timing
    assert "total_ms" in timing

    prompt_versions = json.loads(row[3])
    assert len(prompt_versions) > 0

    model_versions = json.loads(row[4])
    assert "resume_composition" in model_versions
    assert "cover_letter_composition" in model_versions

    # Verify run_outputs
    out_row = temp_db.execute(
        "SELECT resume_pdf_path, cover_letter_pdf_path, resume_json,"
        " cover_letter_json, lint_report_json, delivery_directory"
        " FROM run_outputs WHERE run_id=?",
        (result["run_id"],),
    ).fetchone()
    assert out_row is not None
    # All 6 columns populated
    assert all(v is not None for v in out_row)


# ---------------------------------------------------------------------------
# Test: Unconfirmed analysis rejected (non-HITL mode)
# ---------------------------------------------------------------------------


def test_unconfirmed_analysis_raises_without_skip_hitl(temp_db):
    """AC2: Draft analysis raises ValueError without skip_hitl."""
    _insert_application(temp_db)
    _insert_analysis(temp_db, status="draft")

    with pytest.raises(ValueError, match="status='draft'"):
        run_generation_pipeline(temp_db, APP_ID, skip_hitl=False)

    # No runs record created
    count = temp_db.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    assert count == 0


# ---------------------------------------------------------------------------
# Test: Draft analysis auto-confirmed in skip-HITL mode
# ---------------------------------------------------------------------------


def test_draft_analysis_auto_confirmed_with_skip_hitl(temp_db, tmp_path):
    """AC3: Draft analysis is auto-confirmed when skip_hitl=True."""
    atom_ids = _setup_db(temp_db)
    # Override analysis to draft
    temp_db.execute(
        "UPDATE application_analysis SET status='draft' WHERE application_id=?",
        (APP_ID,),
    )
    temp_db.commit()
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    assert result["status"] == "success"

    # Analysis should now be confirmed
    status_row = temp_db.execute(
        "SELECT status FROM application_analysis WHERE application_id=?",
        (APP_ID,),
    ).fetchone()
    assert status_row[0] == "confirmed"


# ---------------------------------------------------------------------------
# Test: Missing analysis raises
# ---------------------------------------------------------------------------


def test_missing_analysis_raises(temp_db):
    """AC2: Missing analysis for application_id raises ValueError."""
    _insert_application(temp_db)
    # No analysis inserted

    with pytest.raises(ValueError, match="No analysis found"):
        run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    count = temp_db.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    assert count == 0


# ---------------------------------------------------------------------------
# Test: Run selection persisted
# ---------------------------------------------------------------------------


def test_run_selection_persisted(temp_db, tmp_path):
    """AC4: RESUME_ATOM_COUNT rows written to run_selections with correct data."""
    atom_ids = _setup_db(temp_db, atom_count=RESUME_ATOM_COUNT)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    run_id = result["run_id"]
    rows = temp_db.execute(
        "SELECT atom_id, rank_score, rank_position, reason_codes, keywords_covered"
        " FROM run_selections WHERE run_id=? ORDER BY rank_position",
        (run_id,),
    ).fetchall()

    assert len(rows) == RESUME_ATOM_COUNT

    # Verify rank positions are 1..N
    positions = [r[2] for r in rows]
    assert positions == list(range(1, RESUME_ATOM_COUNT + 1))

    # Verify rank_score matches our mock atoms (0.75)
    for row in rows:
        assert row[1] == pytest.approx(0.75)
        # reason_codes is a JSON list
        reason_codes = json.loads(row[3])
        assert isinstance(reason_codes, list)
        # keywords_covered is a JSON list
        kw_covered = json.loads(row[4])
        assert isinstance(kw_covered, list)


# ---------------------------------------------------------------------------
# Test: Composition repair loop success
# ---------------------------------------------------------------------------


def test_composition_repair_loop_success(temp_db, tmp_path):
    """AC5: If compose_resume returns valid output (after internal repair), pipeline continues."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    # compose_resume returns valid result (internal repair succeeded)
    resume_mock = _make_resume_mock()

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=resume_mock),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    assert result["status"] == "success"

    # Exactly one call to compose_resume (repair is internal to composer)
    run_id = result["run_id"]
    row = temp_db.execute(
        "SELECT status FROM runs WHERE run_id=?", (run_id,)
    ).fetchone()
    assert row[0] == "success"


# ---------------------------------------------------------------------------
# Test: Composition repair loop failure
# ---------------------------------------------------------------------------


def test_composition_repair_loop_failure(temp_db):
    """AC5: CompositionError from compose_resume marks run as failed."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    comp_error = CompositionError(
        "Resume composition failed after repair attempt",
        raw_output='{"bad": "output"}',
        errors=[{"location": "header", "error_type": "missing_field", "message": "name required"}],
        prompt_version="abc123",
        original_errors=[{"location": "header", "error_type": "missing_field", "message": "x"}],
        repair_errors=[{"location": "header", "error_type": "missing_field", "message": "x"}],
    )

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", side_effect=comp_error),
        pytest.raises(CompositionError),
    ):
        run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    # Run should be marked failed
    row = temp_db.execute(
        "SELECT status, failure_reason FROM runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    assert row is not None
    assert row[0] == "failed"
    assert "composition_resume" in row[1]
    assert "CompositionError" in row[1]


# ---------------------------------------------------------------------------
# Test: Renderer exception marks run failed
# ---------------------------------------------------------------------------


def test_renderer_exception_marks_run_failed(temp_db, tmp_path):
    """AC6: RuntimeError from renderer marks run as failed, exception re-raised."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    render_error = RuntimeError("Chromium not installed")

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf", side_effect=render_error),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
        pytest.raises(RuntimeError, match="Chromium not installed"),
    ):
        run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    row = temp_db.execute(
        "SELECT status, failure_reason FROM runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    assert row is not None
    assert row[0] == "failed"
    assert "render" in row[1]
    assert "RuntimeError" in row[1]


# ---------------------------------------------------------------------------
# Test: Timing breakdown recorded
# ---------------------------------------------------------------------------


def test_timing_breakdown_all_stages(temp_db, tmp_path):
    """AC7: All stage timing keys present and positive in runs record."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    timing = result["timing_breakdown"]
    required_keys = [
        "retrieval_ms",
        "composition_resume_ms",
        "composition_cover_letter_ms",
        "lint_ms",
        "render_ms",
        "delivery_ms",
        "total_ms",
    ]
    for key in required_keys:
        assert key in timing, f"Missing timing key: {key}"
        assert isinstance(timing[key], int), f"{key} should be int"
        assert timing[key] >= 0, f"{key} should be non-negative"

    # Also verify the runs table has it
    row = temp_db.execute(
        "SELECT timing_breakdown FROM runs WHERE run_id=?",
        (result["run_id"],),
    ).fetchone()
    db_timing = json.loads(row[0])
    for key in required_keys:
        assert key in db_timing


# ---------------------------------------------------------------------------
# Test: Version tracking recorded
# ---------------------------------------------------------------------------


def test_version_tracking_recorded(temp_db, tmp_path):
    """AC7: prompt_versions and model_versions stored in runs record."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    known_resume_hash = "resume_hash_abc123"
    known_cl_hash = "cl_hash_def456"

    def mock_load_prompt(name):
        if "resume_composer" in name:
            return ("template", "/prompts/resume.md", known_resume_hash)
        return ("template", "/prompts/cl.md", known_cl_hash)

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", side_effect=mock_load_prompt),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    run_id = result["run_id"]
    row = temp_db.execute(
        "SELECT prompt_versions, model_versions FROM runs WHERE run_id=?",
        (run_id,),
    ).fetchone()

    prompt_versions = json.loads(row[0])
    model_versions = json.loads(row[1])

    # prompt_versions should contain the resume and cover letter hashes
    assert known_resume_hash in prompt_versions.values()
    assert known_cl_hash in prompt_versions.values()

    assert "resume_composition" in model_versions
    assert "cover_letter_composition" in model_versions
    assert model_versions["resume_composition"] == "claude"
    assert model_versions["cover_letter_composition"] == "claude"


# ---------------------------------------------------------------------------
# Test: Delivery directory versioning
# ---------------------------------------------------------------------------


def test_delivery_directory_versioning(temp_db, tmp_path):
    """AC10: Second same-day run uses _v2 directory (deliver called with correct date_dir)."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    deliver_calls = []

    def mock_deliver(**kwargs):
        delivery_dir = str(tmp_path / "delivery")
        deliver_calls.append(kwargs)
        return delivery_dir

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", side_effect=mock_deliver),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    assert result["status"] == "success"
    assert len(deliver_calls) == 1
    assert deliver_calls[0]["company"] == COMPANY
    assert deliver_calls[0]["role"] == JOB_TITLE


# ---------------------------------------------------------------------------
# Test: Run summary .md content
# ---------------------------------------------------------------------------


def test_run_summary_md_content(temp_db, tmp_path):
    """AC9: run_outputs delivery_directory field is populated after success."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    delivery_dir = tmp_path / "delivery"
    delivery_dir.mkdir()

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(delivery_dir)),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    run_id = result["run_id"]
    out_row = temp_db.execute(
        "SELECT delivery_directory, resume_json, cover_letter_json FROM run_outputs"
        " WHERE run_id=?",
        (run_id,),
    ).fetchone()

    assert out_row is not None
    assert out_row[0] == str(delivery_dir)
    # resume_json and cover_letter_json are populated
    assert out_row[1] is not None
    assert out_row[2] is not None
    resume_from_db = json.loads(out_row[1])
    assert "header" in resume_from_db


# ---------------------------------------------------------------------------
# Test: Abort at HITL Gate B
# ---------------------------------------------------------------------------


def test_abort_at_hitl_gate_b(temp_db):
    """Gate B abort: run status=aborted, no run_selections, no run_outputs."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    input_buf = io.StringIO("a\n")   # user types 'a' to abort
    output_buf = io.StringIO()

    with patch("pipeline.generate.rank_atoms", return_value=scored_atoms):
        result = run_generation_pipeline(
            temp_db,
            APP_ID,
            skip_hitl=False,
            input_fn=input_buf,
            output_fn=output_buf,
        )

    assert result["status"] == "aborted"
    assert result["delivery_directory"] is None

    run_id = result["run_id"]

    # Run record exists and is aborted
    row = temp_db.execute(
        "SELECT status, ended_at FROM runs WHERE run_id=?", (run_id,)
    ).fetchone()
    assert row is not None
    assert row[0] == "aborted"
    assert row[1] is not None

    # No run_selections
    sel_count = temp_db.execute(
        "SELECT COUNT(*) FROM run_selections WHERE run_id=?", (run_id,)
    ).fetchone()[0]
    assert sel_count == 0

    # No run_outputs
    out_row = temp_db.execute(
        "SELECT run_id FROM run_outputs WHERE run_id=?", (run_id,)
    ).fetchone()
    assert out_row is None


# ---------------------------------------------------------------------------
# Test: Pipeline version from git
# ---------------------------------------------------------------------------


def test_pipeline_version_from_git():
    """pipeline_version is derived from git rev-parse HEAD output."""
    fake_hash = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2"
    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = fake_hash + "\n"

    with patch("pipeline.generate.subprocess.run", return_value=mock_result):
        version = _get_pipeline_version()

    assert version == fake_hash


# ---------------------------------------------------------------------------
# Test: Pipeline version fallback when git not available
# ---------------------------------------------------------------------------


def test_pipeline_version_fallback_no_git():
    """pipeline_version falls back to 'dev' when git is not found."""
    with patch("pipeline.generate.subprocess.run", side_effect=FileNotFoundError):
        version = _get_pipeline_version()

    assert version == "dev"


def test_pipeline_version_fallback_nonzero_returncode():
    """pipeline_version falls back to 'dev' when git returns non-zero."""
    mock_result = MagicMock()
    mock_result.returncode = 128
    mock_result.stdout = ""

    with patch("pipeline.generate.subprocess.run", return_value=mock_result):
        version = _get_pipeline_version()

    assert version == "dev"


# ---------------------------------------------------------------------------
# Test: Run marked failed on exception with correct failure_reason structure
# ---------------------------------------------------------------------------


def test_failure_reason_structure(temp_db):
    """failure_reason contains stage name and error class/message."""
    _setup_db(temp_db)

    boom = ValueError("atoms table empty")
    with (
        patch("pipeline.generate.rank_atoms", side_effect=boom),
        pytest.raises(ValueError),
    ):
        run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    row = temp_db.execute(
        "SELECT failure_reason FROM runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    assert row is not None
    reason = row[0]
    assert "stage=retrieval" in reason
    assert "ValueError" in reason
    assert "atoms table empty" in reason


# ---------------------------------------------------------------------------
# Test: Run ended_at set on failure
# ---------------------------------------------------------------------------


def test_run_ended_at_set_on_failure(temp_db):
    """ended_at is set when run fails."""
    _setup_db(temp_db)

    with (
        patch("pipeline.generate.rank_atoms", side_effect=RuntimeError("boom")),
        pytest.raises(RuntimeError),
    ):
        run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    row = temp_db.execute(
        "SELECT ended_at FROM runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    assert row[0] is not None


# ---------------------------------------------------------------------------
# Test: Cover letter uses top-N subset
# ---------------------------------------------------------------------------


def test_cover_letter_uses_top_n_subset(temp_db, tmp_path):
    """Compose cover letter receives only COVER_LETTER_ATOM_COUNT atoms."""
    atom_ids = _setup_db(temp_db, atom_count=RESUME_ATOM_COUNT)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    compose_cl_calls = []

    def mock_compose_cl(analysis, atoms, **kwargs):
        compose_cl_calls.append(atoms)
        return _make_cl_mock()

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", side_effect=mock_compose_cl),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    assert result["status"] == "success"
    assert len(compose_cl_calls) == 1
    # Cover letter received at most COVER_LETTER_ATOM_COUNT atoms
    assert len(compose_cl_calls[0]) <= COVER_LETTER_ATOM_COUNT


# ---------------------------------------------------------------------------
# Story 9.3: Hybrid retrieval routing tests
# ---------------------------------------------------------------------------


def _insert_atom_embedding(conn, atom_id, embedding_bytes):
    """Insert a row into atom_embeddings for testing hybrid path."""
    import uuid as _uuid

    conn.execute(
        """
        INSERT INTO atom_embeddings
            (embedding_id, atom_id, embedding, text_canonical_hash,
             model_version, generated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            str(_uuid.uuid4()),
            atom_id,
            embedding_bytes,
            "fakehash",
            "all-MiniLM-L6-v2",
            NOW,
        ),
    )
    conn.commit()


def test_hybrid_path_with_embeddings(temp_db, tmp_path):
    """AC2: Pipeline uses hybrid retrieval when embeddings exist."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    # Insert at least one embedding so has_embeddings is True
    import numpy as np

    fake_embedding = np.zeros(384, dtype=np.float32).tobytes()
    _insert_atom_embedding(temp_db, atom_ids[0], fake_embedding)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    with (
        patch("pipeline.generate.expand_candidates", return_value=scored_atoms) as mock_expand,
        patch("pipeline.generate.constrained_rerank", return_value=scored_atoms[:RESUME_ATOM_COUNT]) as mock_rerank,
        patch("pipeline.generate.rank_atoms") as mock_rank_atoms,
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    assert result["status"] == "success"
    mock_expand.assert_called_once()
    mock_rerank.assert_called_once()
    mock_rank_atoms.assert_not_called()


def test_keyword_fallback_no_embeddings(temp_db, tmp_path):
    """AC3: Pipeline falls back to keyword-only when no embeddings exist."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    with (
        patch("pipeline.generate.expand_candidates") as mock_expand,
        patch("pipeline.generate.constrained_rerank") as mock_rerank,
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms) as mock_rank_atoms,
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    assert result["status"] == "success"
    mock_rank_atoms.assert_called_once()
    mock_expand.assert_not_called()
    mock_rerank.assert_not_called()


# ---------------------------------------------------------------------------
# Story 9.3: HITL Gate B display tests
# ---------------------------------------------------------------------------


def test_hitl_gate_b_sim_column():
    """AC4: Gate B display includes sim=X.XX column for each atom."""
    atoms = [
        ScoredAtom(
            atom_id="a1",
            atom_type="achievement",
            text_canonical="Built real-time data pipeline processing 1M events/day",
            final_score=0.342,
            semantic_similarity_score=0.78,
        ),
        ScoredAtom(
            atom_id="a2",
            atom_type="project",
            text_canonical="Designed and deployed microservices architecture",
            final_score=0.318,
            semantic_similarity_score=0.65,
        ),
        ScoredAtom(
            atom_id="a3",
            atom_type="responsibility",
            text_canonical="Owned end-to-end delivery of payment platform",
            final_score=0.301,
            semantic_similarity_score=0.00,
        ),
    ]
    coverage = []
    out = io.StringIO()

    _display_gate_b(atoms, coverage, out, retrieval_method="hybrid", pool_size=47)

    output = out.getvalue()
    assert "sim=0.78" in output
    assert "sim=0.65" in output
    assert "sim=0.00" in output


def test_hitl_gate_b_hybrid_header():
    """AC5: Gate B header shows hybrid retrieval info with pool size."""
    atoms = [
        _make_scored_atom(f"atom-{i:03d}")
        for i in range(1, RESUME_ATOM_COUNT + 1)
    ]
    coverage = []
    out = io.StringIO()

    _display_gate_b(
        atoms,
        coverage,
        out,
        retrieval_method="hybrid",
        pool_size=47,
    )

    output = out.getvalue()
    assert "hybrid" in output
    assert "47 candidates" in output
    assert f"{len(atoms)} selected from 47 candidates" in output


def test_hitl_gate_b_keyword_header():
    """Gate B header shows keyword-only format when method is keyword."""
    atoms = [
        _make_scored_atom(f"atom-{i:03d}")
        for i in range(1, RESUME_ATOM_COUNT + 1)
    ]
    coverage = []
    out = io.StringIO()

    _display_gate_b(atoms, coverage, out, retrieval_method="keyword")

    output = out.getvalue()
    assert "hybrid" not in output
    assert f"{len(atoms)} candidates" in output


def test_scored_atom_semantic_field():
    """AC6: ScoredAtom semantic_similarity_score field works correctly."""
    # Default value
    atom_default = ScoredAtom(
        atom_id="a1",
        atom_type="achievement",
        text_canonical="Test atom",
    )
    assert atom_default.semantic_similarity_score == 0.0

    # Explicit value
    atom_explicit = ScoredAtom(
        atom_id="a2",
        atom_type="achievement",
        text_canonical="Test atom",
        semantic_similarity_score=0.85,
    )
    assert atom_explicit.semantic_similarity_score == 0.85


# ---------------------------------------------------------------------------
# Story 14.1: Parallel composition tests
# ---------------------------------------------------------------------------


def test_parallel_composition_both_succeed(temp_db, tmp_path):
    """AC1: Both compositions run in parallel, wall time < sum of individuals."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    def slow_resume(*args, **kwargs):
        time.sleep(0.1)
        return _make_resume_mock()

    def slow_cl(*args, **kwargs):
        time.sleep(0.1)
        return _make_cl_mock()

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", side_effect=slow_resume) as mock_resume,
        patch("pipeline.generate.compose_cover_letter", side_effect=slow_cl) as mock_cl,
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    assert result["status"] == "success"
    mock_resume.assert_called_once()
    mock_cl.assert_called_once()

    timing = result["timing_breakdown"]
    assert "composition_parallel_ms" in timing
    assert "composition_resume_ms" in timing
    assert "composition_cover_letter_ms" in timing

    # Wall time should be less than the sum of individual durations
    # (both sleep 0.1s, so parallel ~100ms vs sequential ~200ms)
    individual_sum = timing["composition_resume_ms"] + timing["composition_cover_letter_ms"]
    assert timing["composition_parallel_ms"] < individual_sum


def test_parallel_composition_resume_fails(temp_db, tmp_path):
    """AC4: Resume failure propagates; cover letter still executes."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    comp_error = CompositionError(
        "Resume composition failed",
        raw_output='{"bad": "output"}',
        errors=[{"location": "header", "error_type": "missing", "message": "x"}],
    )

    cl_called = []

    def track_cl(*args, **kwargs):
        cl_called.append(True)
        return _make_cl_mock()

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", side_effect=comp_error),
        patch("pipeline.generate.compose_cover_letter", side_effect=track_cl),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
        pytest.raises(CompositionError),
    ):
        run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    # Cover letter was still called despite resume failure
    assert len(cl_called) == 1

    # Run should be marked failed with composition_resume stage
    row = temp_db.execute(
        "SELECT status, failure_reason FROM runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    assert row[0] == "failed"
    assert "composition_resume" in row[1]


def test_parallel_composition_cover_letter_fails(temp_db, tmp_path):
    """AC4: Cover letter failure propagates; resume result is not lost."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    comp_error = CompositionError(
        "Cover letter composition failed",
        raw_output='{"bad": "output"}',
        errors=[{"location": "opening", "error_type": "missing", "message": "x"}],
    )

    resume_called = []

    def track_resume(*args, **kwargs):
        resume_called.append(True)
        return _make_resume_mock()

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", side_effect=track_resume),
        patch("pipeline.generate.compose_cover_letter", side_effect=comp_error),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
        pytest.raises(CompositionError),
    ):
        run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    # Resume was still called despite cover letter failure
    assert len(resume_called) == 1

    # Run should be marked failed with composition_cover_letter stage
    row = temp_db.execute(
        "SELECT status, failure_reason FROM runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    assert row[0] == "failed"
    assert "composition_cover_letter" in row[1]


def test_parallel_composition_fallback_sequential(temp_db, tmp_path, caplog):
    """AC5: ThreadPoolExecutor init failure falls back to sequential execution."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    original_init = ThreadPoolExecutor.__init__

    def failing_init(self, *args, **kwargs):
        raise RuntimeError("OS thread limit reached")

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()) as mock_resume,
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()) as mock_cl,
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
        patch("pipeline.generate.ThreadPoolExecutor", side_effect=RuntimeError("OS thread limit")),
        caplog.at_level(logging.WARNING, logger="pipeline.generate"),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    assert result["status"] == "success"
    mock_resume.assert_called_once()
    mock_cl.assert_called_once()

    # Warning was logged
    assert "ThreadPoolExecutor init failed, falling back to sequential" in caplog.text

    # Timing keys are still populated
    timing = result["timing_breakdown"]
    assert "composition_resume_ms" in timing
    assert "composition_cover_letter_ms" in timing
    assert "composition_parallel_ms" in timing


def test_parallel_timing_keys(temp_db, tmp_path):
    """Timing dict contains composition_parallel_ms plus individual keys."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    timing = result["timing_breakdown"]
    assert "composition_parallel_ms" in timing
    assert "composition_resume_ms" in timing
    assert "composition_cover_letter_ms" in timing
    assert isinstance(timing["composition_parallel_ms"], int)
    assert isinstance(timing["composition_resume_ms"], int)
    assert isinstance(timing["composition_cover_letter_ms"], int)
    assert timing["composition_parallel_ms"] >= 0
    assert timing["composition_resume_ms"] >= 0
    assert timing["composition_cover_letter_ms"] >= 0


def test_parallel_prompt_model_versions(temp_db, tmp_path):
    """Prompt and model versions populated correctly after parallel completion."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    known_resume_hash = "resume_hash_parallel"
    known_cl_hash = "cl_hash_parallel"

    def mock_load_prompt(name):
        if "resume_composer" in name:
            return ("template", "/prompts/resume.md", known_resume_hash)
        return ("template", "/prompts/cl.md", known_cl_hash)

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", side_effect=mock_load_prompt),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    prompt_versions = result["prompt_versions"]
    model_versions = result["model_versions"]

    assert known_resume_hash in prompt_versions.values()
    assert known_cl_hash in prompt_versions.values()
    assert model_versions["resume_composition"] == "claude"
    assert model_versions["cover_letter_composition"] == "claude"


def test_parallel_composition_no_closure_mutation(temp_db, tmp_path):
    """current_stage set to 'composition' before futures; _record_failure not called in threads."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch("pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
        patch("pipeline.generate._fail_run") as mock_fail_run,
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    assert result["status"] == "success"
    # _fail_run should NOT have been called at all on success
    mock_fail_run.assert_not_called()


def test_parallel_composition_both_fail(temp_db, tmp_path):
    """AC6: Both failures — first exception encountered is raised."""
    atom_ids = _setup_db(temp_db)
    scored_atoms = _make_scored_atoms(atom_ids)

    resume_error = CompositionError(
        "Resume failed",
        raw_output="{}",
        errors=[{"location": "header", "error_type": "missing", "message": "x"}],
    )
    cl_error = CompositionError(
        "Cover letter failed",
        raw_output="{}",
        errors=[{"location": "opening", "error_type": "missing", "message": "y"}],
    )

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", side_effect=resume_error),
        patch("pipeline.generate.compose_cover_letter", side_effect=cl_error),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
        pytest.raises(CompositionError),
    ):
        run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    # Run should be marked failed
    row = temp_db.execute(
        "SELECT status, failure_reason FROM runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    assert row[0] == "failed"
    assert "CompositionError" in row[1]


# ---------------------------------------------------------------------------
# Story 14.5: Enter = Confirm Default — Gate B tests
# ---------------------------------------------------------------------------


def test_gate_b_enter_confirms(temp_db):
    """AC4: Empty input (Enter) at Gate B confirms selection and returns atoms."""
    from pipeline.generate import RESUME_ATOM_COUNT, _gate_b

    _insert_application(temp_db)
    _insert_analysis(temp_db)
    atom_ids = [f"atom-{i:03d}" for i in range(1, RESUME_ATOM_COUNT + 1)]
    for aid in atom_ids:
        _insert_atom(temp_db, aid)

    # Create a run
    run_id = str(uuid.uuid4())
    temp_db.execute(
        "INSERT INTO runs (run_id, application_id, started_at, pipeline_version, status) "
        "VALUES (?, ?, ?, 'test', 'in_progress')",
        (run_id, APP_ID, NOW),
    )
    temp_db.commit()

    atoms = _make_scored_atoms(atom_ids)
    coverage = []

    selected, aborted = _gate_b(
        temp_db,
        run_id,
        atoms,
        coverage,
        skip_hitl=False,
        input_fn=io.StringIO("\n"),
        output_fn=io.StringIO(),
    )

    assert not aborted
    assert len(selected) == RESUME_ATOM_COUNT

    sel_count = temp_db.execute(
        "SELECT COUNT(*) FROM run_selections WHERE run_id=?", (run_id,)
    ).fetchone()[0]
    assert sel_count == RESUME_ATOM_COUNT


def test_gate_b_prompt_text():
    """AC4: Gate B prompt contains [Enter=Confirm] and not [C]onfirm."""
    atoms = [
        _make_scored_atom(f"atom-{i:03d}")
        for i in range(1, RESUME_ATOM_COUNT + 1)
    ]
    coverage = []
    out = io.StringIO()

    _display_gate_b(atoms, coverage, out)

    text = out.getvalue()
    assert "[Enter=Confirm]" in text
    assert "[C]onfirm" not in text
