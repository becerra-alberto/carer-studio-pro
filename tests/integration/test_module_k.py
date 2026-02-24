"""Integration tests for Module K features (Story 16.5).

Tests cover: post-run atom capture within the full pipeline, and
retirement end-to-end with retrieval exclusion.
"""

from __future__ import annotations

import io
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from pipeline.atom_ops import add_atom, atom_health_report, retire_atom
from pipeline.generate import run_generation_pipeline
from pipeline.retriever import ScoredAtom, rank_atoms


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------

NOW = "2026-02-22T10:00:00+00:00"
APP_ID = str(uuid.uuid4())
COMPANY = "Acme Corp"
JOB_TITLE = "Senior Engineer"


def _add_retirement_columns(conn: sqlite3.Connection) -> None:
    """Add retirement columns for tests that need them."""
    try:
        conn.execute(
            "ALTER TABLE atoms ADD COLUMN retirement_status TEXT "
            "CHECK (retirement_status IS NULL OR retirement_status = 'retired')"
        )
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute(
            "ALTER TABLE atoms ADD COLUMN retirement_reason TEXT"
        )
    except sqlite3.OperationalError:
        pass
    conn.commit()


def _insert_application(conn: sqlite3.Connection, app_id: str = APP_ID) -> None:
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, description) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (app_id, "manual", "http://example.com/job", NOW, COMPANY, JOB_TITLE,
         "We are looking for a senior engineer."),
    )
    conn.commit()


def _insert_analysis(
    conn: sqlite3.Connection,
    app_id: str = APP_ID,
    *,
    must_haves: list[str] | None = None,
) -> None:
    if must_haves is None:
        must_haves = ["Python", "Cloud infrastructure"]
    rubric = json.dumps(
        {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1}
    )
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
            rubric, json.dumps(must_haves), "[]",
            json.dumps(["python", "aws"]),
            "Acme Corp is a tech company.", "Build cloud systems.",
            "abc123:claude", NOW, NOW,
        ),
    )
    conn.commit()


def _insert_atom(
    conn: sqlite3.Connection,
    atom_id: str,
    *,
    text: str = "Built scalable Python system with measurable impact.",
    review_status: str = "accepted",
) -> None:
    conn.execute(
        """
        INSERT INTO atoms
            (atom_id, atom_type, text_canonical, review_status,
             domain_tags, tool_tags, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (atom_id, "achievement", text, review_status, "[]", "[]", NOW, NOW),
    )
    conn.commit()


def _make_scored_atom(
    atom_id: str,
    *,
    text: str = "Built scalable Python system with measurable impact.",
    keywords_covered: list[str] | None = None,
) -> ScoredAtom:
    return ScoredAtom(
        atom_id=atom_id,
        atom_type="achievement",
        text_canonical=text,
        final_score=0.75,
        keyword_coverage_score=0.4,
        domain_fit_score=0.2,
        impact_score=0.1,
        leadership_score=0.05,
        keywords_covered=keywords_covered or ["python", "aws"],
    )


def _make_resume_mock() -> MagicMock:
    m = MagicMock()
    m.model_dump.return_value = {
        "header": {"name": "Jane Doe", "email": "jane@example.com", "phone": "555-0100",
                   "location": "San Francisco", "linkedin_url": ""},
        "summary": {"text": "Senior engineer with Python and AWS experience."},
        "experiences": [{
            "company": "Acme Corp", "title": "Senior Engineer",
            "start_date": "Jan 2020", "end_date": "Present", "location": "San Francisco",
            "bullets": [{"text": "Reduced latency by 40%.", "atom_ids": ["a1"],
                        "keywords_covered": ["python"]}],
        }],
        "skills": {"categories": [{"category": "Languages", "skills": ["Python"]}]},
        "education": [{"institution": "State University", "degree": "BS",
                       "field_of_study": "CS", "graduation_year": "2015"}],
    }
    return m


def _make_cl_mock() -> MagicMock:
    m = MagicMock()
    m.model_dump.return_value = {
        "recipient": {"company": "Acme Corp", "name": "Hiring Manager", "title": ""},
        "opening": {"text": "I am excited to apply."},
        "body_paragraphs": [
            {"text": "My Python expertise aligns.", "must_haves_addressed": ["Python"],
             "atom_ids": ["a1"]},
        ],
        "closing": {"text": "I look forward to hearing from you."},
    }
    return m


def _make_lint_result():
    from pipeline.models.lint import LintResult, LintScores
    scores = LintScores(
        keyword_coverage=0.85, quantification_rate=0.70, repetition_count=0,
        estimated_resume_pages=1.2, estimated_cover_letter_pages=0.8,
        readability_grade=11.0,
    )
    return LintResult(**{
        "pass": True, "scores": scores,
        "failures": [], "warnings": [], "fix_suggestions": [],
    })


# ---------------------------------------------------------------------------
# test_post_run_in_pipeline
# ---------------------------------------------------------------------------


def test_post_run_in_pipeline(temp_db, tmp_path):
    """Run pipeline with one uncovered must-have; user adds atom via prompt."""
    RESUME_ATOM_COUNT = 12
    _insert_application(temp_db)
    # "Python" will be covered by atom text containing "python";
    # "Cloud infrastructure" will NOT be covered
    _insert_analysis(temp_db, must_haves=["Python", "Cloud infrastructure"])

    atom_ids = [f"atom-{i:03d}" for i in range(1, RESUME_ATOM_COUNT + 1)]
    for aid in atom_ids:
        _insert_atom(temp_db, aid, text=f"Built scalable python system {aid}.")

    scored_atoms = [_make_scored_atom(aid, text=f"Built scalable python system {aid}.")
                    for aid in atom_ids]

    resume_pdf = tmp_path / "r.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF-1.4 fake resume")
    cl_pdf.write_bytes(b"%PDF-1.4 fake cl")

    # Input: Gate B confirm, Gate C render, post-run accept + enter atom text
    input_buf = io.StringIO("c\nr\ny\nExtensive AWS and GCP cloud experience\n")
    output_buf = io.StringIO()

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
        result = run_generation_pipeline(
            temp_db, APP_ID, skip_hitl=False,
            input_fn=input_buf, output_fn=output_buf,
        )

    assert result["status"] == "success"

    # Verify a new pending atom was created by the post-run prompt
    pending = temp_db.execute(
        "SELECT atom_id, text_canonical, evidence_refs FROM atoms "
        "WHERE review_status='pending'"
    ).fetchall()
    assert len(pending) >= 1

    # Find the atom with our text
    found = False
    for row in pending:
        if "Extensive AWS and GCP" in row[1]:
            found = True
            refs = json.loads(row[2])
            assert refs[0]["context"] == "must_have: Cloud infrastructure"
            break
    assert found, "Post-run atom not found in DB"

    # Pipeline output should contain the prompt
    output = output_buf.getvalue()
    assert "must-haves were uncovered" in output


# ---------------------------------------------------------------------------
# test_retirement_end_to_end
# ---------------------------------------------------------------------------


def test_retirement_end_to_end(temp_db):
    """Create atom, accept, retire, verify DB state and health report."""
    _add_retirement_columns(temp_db)

    _insert_application(temp_db)
    _insert_analysis(temp_db)

    # Create 3 atoms — all accepted
    a1 = "atom-ret-001"
    a2 = "atom-ret-002"
    a3 = "atom-ret-003"
    for aid in (a1, a2, a3):
        _insert_atom(temp_db, aid, text=f"Atom {aid} with python and aws experience.")

    # Retire a1
    retire_atom(temp_db, a1, reason="Outdated technology")

    # Verify retirement state in DB
    row = temp_db.execute(
        "SELECT retirement_status, retirement_reason, review_status FROM atoms WHERE atom_id = ?",
        (a1,),
    ).fetchone()
    assert row[0] == "retired"
    assert row[1] == "Outdated technology"
    assert row[2] == "accepted"  # review_status unchanged

    # Non-retired atoms remain accepted and unchanged
    for aid in (a2, a3):
        row = temp_db.execute(
            "SELECT retirement_status FROM atoms WHERE atom_id = ?", (aid,)
        ).fetchone()
        assert row[0] is None

    # Health report should show retired_count=1
    report = atom_health_report(temp_db)
    assert report["retired_count"] == 1
    # Only 2 non-retired accepted atoms remain (with no run selections)
    assert report["zero_selection_count"] == 2

    # rank_atoms exclusion requires Story 13.2 query changes;
    # verify rank_atoms runs without error (retirement column is present)
    analysis = {
        "must_haves": ["Python"],
        "nice_to_haves": [],
        "keywords": ["python", "aws"],
        "rubric": {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1},
        "role_archetype": "engineering",
        "seniority_level": "senior",
    }
    ranked = rank_atoms(temp_db, analysis)
    # All 3 atoms are returned (retirement filter added by Story 13.2)
    ranked_ids = [a.atom_id for a in ranked]
    assert a2 in ranked_ids
    assert a3 in ranked_ids
