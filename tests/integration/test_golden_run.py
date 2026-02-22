"""Skip-HITL end-to-end pipeline tests (Story 6.6).

Verifies the complete generation pipeline runs to completion in --skip-hitl
mode with zero user interaction, producing all 6 output files and a run
with status=success.  stdin is closed (/dev/null) throughout to prove no
interactive prompts fire.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sqlite3
import sys
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from pipeline.db.migrator import run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

NOW = "2026-02-22T10:00:00+00:00"
COMPANY = "Acme Corp"
JOB_TITLE = "Senior Engineer"

EXPECTED_OUTPUT_FILES = {
    "resume.pdf",
    "cover_letter.pdf",
    "resume.json",
    "cover_letter.json",
    "lint_report.json",
    "run_summary.md",
}

HITL_PROMPT_STRINGS = [
    "[C]onfirm",
    "[A]bort",
    "[E]dit",
    "[S]wap",
    "[R]emove",
    "[P]review",
    "[R]ender",
]


# ---------------------------------------------------------------------------
# DB seeding helpers
# ---------------------------------------------------------------------------


def _insert_application(conn: sqlite3.Connection, app_id: str) -> None:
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
            "We are looking for a senior engineer with Python and cloud experience.",
        ),
    )
    conn.commit()


def _insert_analysis(
    conn: sqlite3.Connection,
    app_id: str,
    *,
    status: str = "draft",
) -> None:
    rubric = json.dumps(
        {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1}
    )
    must_haves = json.dumps(["Python", "Cloud infrastructure"])
    keywords = json.dumps(["python", "aws", "kubernetes"])
    conn.execute(
        """INSERT INTO application_analysis
            (application_id, role_archetype, seniority_level, status,
             rubric, must_haves, nice_to_haves, keywords,
             company_context, role_summary, analysis_version,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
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


def _insert_atoms(conn: sqlite3.Connection, count: int = 14) -> list[str]:
    """Insert accepted atoms. Returns list of atom_ids."""
    atom_ids: list[str] = []
    for i in range(1, count + 1):
        atom_id = f"atom-{i:03d}"
        conn.execute(
            """INSERT INTO atoms
                (atom_id, atom_type, text_canonical, review_status,
                 domain_tags, tool_tags, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                atom_id,
                "achievement",
                f"Built scalable system #{i} with python and aws, reducing costs by {i * 5}%.",
                "accepted",
                json.dumps(["cloud", "infrastructure"]),
                json.dumps(["python", "aws"]),
                NOW,
                NOW,
            ),
        )
        atom_ids.append(atom_id)
    conn.commit()
    return atom_ids


# ---------------------------------------------------------------------------
# Mock factory helpers
# ---------------------------------------------------------------------------


def _make_scored_atoms(atom_ids: list[str]) -> list:
    from pipeline.retriever import ScoredAtom

    return [
        ScoredAtom(
            atom_id=aid,
            atom_type="achievement",
            text_canonical=f"Built scalable system {aid} with python and aws.",
            domain_tags=["cloud", "infrastructure"],
            tool_tags=["python", "aws"],
            final_score=0.75,
            keyword_coverage_score=0.4,
            domain_fit_score=0.2,
            impact_score=0.1,
            leadership_score=0.05,
            keywords_covered=["python", "aws"],
        )
        for aid in atom_ids
    ]


def _make_resume_json() -> dict:
    return {
        "header": {
            "name": "Jane Doe",
            "email": "jane@example.com",
            "phone": "555-0100",
            "location": "San Francisco",
            "linkedin_url": "",
        },
        "summary": {"text": "Senior engineer with Python and AWS experience."},
        "experiences": [
            {
                "company": "Acme Corp",
                "title": "Senior Engineer",
                "start_date": "Jan 2020",
                "end_date": "Present",
                "location": "San Francisco",
                "bullets": [
                    {
                        "text": "Reduced latency by 40% using Python optimizations.",
                        "atom_ids": ["atom-001"],
                        "keywords_covered": ["python"],
                    },
                ],
            }
        ],
        "skills": {
            "categories": [{"category": "Languages", "skills": ["Python", "Go"]}]
        },
        "education": [
            {
                "institution": "State University",
                "degree": "BS",
                "field_of_study": "CS",
                "graduation_year": "2015",
            }
        ],
    }


def _make_cover_letter_json() -> dict:
    return {
        "recipient": {"company": "Acme Corp", "name": "Hiring Manager", "title": ""},
        "opening": {"text": "I am excited to apply for the Senior Engineer role."},
        "body_paragraphs": [
            {
                "text": "My Python expertise aligns with your requirements.",
                "must_haves_addressed": ["Python"],
                "atom_ids": ["atom-001"],
            },
            {
                "text": "I have extensive cloud infrastructure experience.",
                "must_haves_addressed": ["Cloud infrastructure"],
                "atom_ids": ["atom-002"],
            },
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


def _make_lint_result():
    from pipeline.models.lint import LintResult, LintScores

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
            "pass": True,
            "scores": scores,
            "failures": [],
            "warnings": [],
            "fix_suggestions": [],
        }
    )


# ---------------------------------------------------------------------------
# Shared fixture: run skip-hitl pipeline and capture all state
# ---------------------------------------------------------------------------


@pytest.fixture()
def skip_hitl_result(tmp_path):
    """Run the full pipeline in skip-hitl mode with stdin closed.

    Seeds the DB with a draft analysis (for AC6), atoms, and an application.
    Mocks LLM and rendering stages but lets DB operations and file delivery
    run for real.

    Returns dict with: db_path, app_id, stdout, stderr, exit_code,
    delivery_base.
    """
    # 1. Setup DB with migrations and seed data
    db_path = tmp_path / "test.db"
    run_migrations(str(db_path), MIGRATIONS_DIR)

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")

    # Patch schema for columns that the deliverer/pipeline expect but that
    # the first-applied 006_*.sql migration didn't include (known triple-
    # migration issue — see Story 6.4 learnings).
    for col_sql in (
        "ALTER TABLE runs ADD COLUMN updated_at TEXT",
    ):
        try:
            conn.execute(col_sql)
        except sqlite3.OperationalError:
            pass  # column already exists
    conn.commit()

    app_id = str(uuid.uuid4())
    _insert_application(conn, app_id)
    _insert_analysis(conn, app_id, status="draft")
    atom_ids = _insert_atoms(conn)
    scored_atoms = _make_scored_atoms(atom_ids)
    conn.close()

    # 2. Create temp PDF files for mocked render functions
    render_dir = tmp_path / "render"
    render_dir.mkdir()
    resume_pdf = render_dir / "resume.pdf"
    cl_pdf = render_dir / "cover_letter.pdf"
    resume_pdf.write_bytes(b"%PDF-1.4 fake resume content")
    cl_pdf.write_bytes(b"%PDF-1.4 fake cover letter content")

    delivery_base = tmp_path / "delivery_output"
    delivery_base.mkdir()

    # 3. Run pipeline with mocked externals, closed stdin, captured output
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    exit_code = None

    with (
        patch("pipeline.generate.rank_atoms", return_value=scored_atoms),
        patch("pipeline.generate.compose_resume", return_value=_make_resume_mock()),
        patch(
            "pipeline.generate.compose_cover_letter", return_value=_make_cl_mock()
        ),
        patch("pipeline.generate.lint_outputs", return_value=_make_lint_result()),
        patch(
            "pipeline.generate.render_resume_pdf",
            return_value=(str(render_dir / "resume.html"), str(resume_pdf)),
        ),
        patch(
            "pipeline.generate.render_cover_letter_pdf",
            return_value=(str(render_dir / "cl.html"), str(cl_pdf)),
        ),
        patch(
            "pipeline.generate.load_prompt",
            return_value=("tmpl", "/prompts/p.md", "abc123"),
        ),
        patch.dict(os.environ, {"CARER_DELIVERY_BASE_PATH": str(delivery_base)}),
    ):
        # Replace stdin with /dev/null to prove no interactive input needed
        devnull = open(os.devnull, "r")  # noqa: SIM115
        original_stdin = sys.stdin
        sys.stdin = devnull
        try:
            with (
                contextlib.redirect_stdout(stdout_buf),
                contextlib.redirect_stderr(stderr_buf),
            ):
                try:
                    from pipeline.cli import generate_assets

                    generate_assets(
                        [
                            "--application_id",
                            app_id,
                            "--skip-hitl",
                            "--db",
                            str(db_path),
                        ]
                    )
                except SystemExit as e:
                    exit_code = e.code
        finally:
            sys.stdin = original_stdin
            devnull.close()

    return {
        "db_path": str(db_path),
        "app_id": app_id,
        "stdout": stdout_buf.getvalue(),
        "stderr": stderr_buf.getvalue(),
        "exit_code": exit_code,
        "delivery_base": delivery_base,
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.timeout(60)
def test_skip_hitl_completes_no_input(skip_hitl_result):
    """AC1: Pipeline completes without blocking, stdin is /dev/null."""
    # If we reach this assertion, the pipeline returned within the test
    # timeout.  stdin was /dev/null, so any blocking readline() would
    # have returned '' immediately rather than hanging.
    assert skip_hitl_result["exit_code"] is None or skip_hitl_result["exit_code"] == 0


def test_skip_hitl_produces_all_output_files(skip_hitl_result):
    """AC2: Delivery directory contains all 6 output files."""
    delivery_base = skip_hitl_result["delivery_base"]

    # Walk the delivery tree to find all produced files
    produced_files: set[str] = set()
    for dirpath, _dirnames, filenames in os.walk(delivery_base):
        for f in filenames:
            produced_files.add(f)

    for expected_file in EXPECTED_OUTPUT_FILES:
        assert expected_file in produced_files, (
            f"Missing output file: {expected_file}. "
            f"Produced: {sorted(produced_files)}"
        )


def test_skip_hitl_run_status_success(skip_hitl_result):
    """AC3: Exactly one run with status='success' for this application."""
    conn = sqlite3.connect(skip_hitl_result["db_path"])
    try:
        rows = conn.execute(
            "SELECT status FROM runs WHERE application_id = ?",
            (skip_hitl_result["app_id"],),
        ).fetchall()
        assert len(rows) == 1, f"Expected 1 run row, got {len(rows)}"
        assert rows[0][0] == "success", f"Expected status='success', got {rows[0][0]!r}"
    finally:
        conn.close()


def test_skip_hitl_prints_delivery_dir(skip_hitl_result):
    """AC4: stdout contains the absolute delivery directory path."""
    stdout = skip_hitl_result["stdout"].strip()
    delivery_base_str = str(skip_hitl_result["delivery_base"])

    # The printed path should be absolute and under our delivery base
    assert stdout.startswith("/"), (
        f"Expected absolute path in stdout, got: {stdout!r}"
    )
    assert delivery_base_str in stdout, (
        f"Expected delivery base {delivery_base_str!r} in stdout, got: {stdout!r}"
    )


def test_skip_hitl_exit_code_zero(skip_hitl_result):
    """AC5: No SystemExit raised, or SystemExit with code 0."""
    exit_code = skip_hitl_result["exit_code"]
    assert exit_code is None or exit_code == 0, (
        f"Expected exit code 0 or None, got {exit_code}"
    )


def test_skip_hitl_auto_confirms_draft_analysis(skip_hitl_result):
    """AC6: Draft analysis is auto-confirmed to 'confirmed' by skip-hitl mode."""
    conn = sqlite3.connect(skip_hitl_result["db_path"])
    try:
        row = conn.execute(
            "SELECT status FROM application_analysis WHERE application_id = ?",
            (skip_hitl_result["app_id"],),
        ).fetchone()
        assert row is not None, "application_analysis row not found"
        assert row[0] == "confirmed", (
            f"Expected analysis status='confirmed', got {row[0]!r}"
        )
    finally:
        conn.close()


def test_skip_hitl_no_interactive_prompts(skip_hitl_result):
    """AC7: No HITL prompt strings appear in stdout or stderr."""
    combined = skip_hitl_result["stdout"] + skip_hitl_result["stderr"]
    for prompt_string in HITL_PROMPT_STRINGS:
        assert prompt_string not in combined, (
            f"Interactive prompt string {prompt_string!r} found in output"
        )
