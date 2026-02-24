"""Integration test for quality gate wiring in the generation pipeline (Story 4.3).

Tests the end-to-end generation pipeline with mock LLM providers, asserting that
the final lint report contains both structural and quality sections.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from pipeline.generate import RESUME_ATOM_COUNT, run_generation_pipeline
from pipeline.models.quality import BulletQualityScore, QualityGateResult
from pipeline.retriever import ScoredAtom


NOW = "2026-02-22T10:00:00+00:00"
APP_ID = str(uuid.uuid4())


def _setup_db(conn: sqlite3.Connection) -> list[str]:
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, description) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (APP_ID, "manual", "http://example.com/job", NOW,
         "Acme Corp", "Senior Engineer", "Senior engineer needed with Python and AWS skills."),
    )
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
            APP_ID, "engineering", "senior", "confirmed",
            rubric, must_haves, "[]", keywords,
            "Acme Corp is a leading tech company.",
            "Build scalable cloud systems.",
            "abc123:claude", NOW, NOW,
        ),
    )
    atom_ids = [f"int-atom-{i:03d}" for i in range(1, RESUME_ATOM_COUNT + 1)]
    for aid in atom_ids:
        conn.execute(
            """
            INSERT INTO atoms
                (atom_id, atom_type, text_canonical, review_status,
                 domain_tags, tool_tags, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (aid, "achievement", f"Built system {aid}.", "accepted", "[]", "[]", NOW, NOW),
        )
    conn.commit()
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


def test_quality_gate_integration_lint_report_has_structural_and_quality_sections(
    temp_db, tmp_path
):
    """Integration: End-to-end generation with mock LLM; lint report contains both sections."""
    from pipeline.models.lint import LintResult, LintScores

    atom_ids = _setup_db(temp_db)
    scored_atoms = [_make_scored_atom(aid) for aid in atom_ids]

    resume_json = {
        "header": {"name": "Jane Doe", "email": "jane@example.com", "phone": "555-0100",
                   "location": "SF", "linkedin_url": ""},
        "summary": {"text": "Python and AWS expert."},
        "experiences": [
            {
                "company": "Acme Corp",
                "title": "Senior Engineer",
                "start_date": "Jan 2020",
                "end_date": "Present",
                "location": "SF",
                "bullets": [
                    {"text": "Reduced latency by 40% with Python.",
                     "atom_ids": ["a1"], "keywords_covered": ["python"]},
                ],
            }
        ],
        "skills": {"categories": [{"category": "Languages", "skills": ["Python", "AWS"]}]},
        "education": [{"institution": "State U", "degree": "BS",
                        "field_of_study": "CS", "graduation_year": "2015"}],
    }
    cl_json = {
        "recipient": {"company": "Acme Corp", "name": "Hiring Manager", "title": ""},
        "opening": {"text": "I am excited to apply."},
        "body_paragraphs": [
            {"text": "My Python expertise aligns with your needs.",
             "must_haves_addressed": ["Python"], "atom_ids": ["a1"]},
            {"text": "Cloud infrastructure experience.",
             "must_haves_addressed": ["Cloud infrastructure"], "atom_ids": ["a2"]},
        ],
        "closing": {"text": "Looking forward to hearing from you."},
    }

    resume_mock = MagicMock()
    resume_mock.model_dump.return_value = resume_json
    cl_mock = MagicMock()
    cl_mock.model_dump.return_value = cl_json

    scores = LintScores(
        keyword_coverage=0.85,
        quantification_rate=0.70,
        repetition_count=0,
        estimated_resume_pages=1.2,
        estimated_cover_letter_pages=0.8,
        readability_grade=11.0,
    )
    lint = LintResult(**{"pass": True, "scores": scores, "failures": [], "warnings": []})

    quality_result = QualityGateResult(
        quality_pass=True,
        quality_provider="integration-mock",
        overall_score=4.5,
        bullet_scores=[
            BulletQualityScore(
                location="experience[0].bullets[0]",
                technical_depth=4.5,
                commercial_relevance=4.5,
                seniority_signal=4.5,
                evidence_quality=4.5,
                clarity=4.5,
                overall=4.5,
            )
        ],
        quality_failures=[],
        quality_warnings=[],
    )

    resume_pdf = tmp_path / "resume.pdf"
    cl_pdf = tmp_path / "cl.pdf"
    resume_pdf.write_bytes(b"%PDF")
    cl_pdf.write_bytes(b"%PDF")

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=resume_mock),
        patch("pipeline.generate.compose_cover_letter", return_value=cl_mock),
        patch("pipeline.generate.lint_outputs", return_value=lint),
        patch("pipeline.generate.evaluate_quality", return_value=quality_result),
        patch("pipeline.generate.render_resume_pdf",
              return_value=(str(tmp_path / "r.html"), str(resume_pdf))),
        patch("pipeline.generate.render_cover_letter_pdf",
              return_value=(str(tmp_path / "cl.html"), str(cl_pdf))),
        patch("pipeline.generate.deliver", return_value=str(tmp_path / "delivery")),
        patch("pipeline.generate.load_prompt", return_value=("t", "/p.md", "abc")),
    ):
        result = run_generation_pipeline(temp_db, APP_ID, skip_hitl=True)

    assert result["status"] == "success"

    out_row = temp_db.execute(
        "SELECT lint_report_json FROM run_outputs WHERE run_id=?",
        (result["run_id"],),
    ).fetchone()
    assert out_row is not None
    lint_report = json.loads(out_row[0])

    # Structural section present
    assert "pass" in lint_report
    assert "scores" in lint_report
    assert "failures" in lint_report

    # Quality section present
    assert "quality_pass" in lint_report
    assert lint_report["quality_pass"] is True
    assert lint_report["quality_provider"] == "integration-mock"
    assert lint_report["overall_quality_score"] == pytest.approx(4.5)
    assert isinstance(lint_report["quality_scores"], list)
    assert len(lint_report["quality_scores"]) == 1
    assert lint_report["quality_scores"][0]["location"] == "experience[0].bullets[0]"
