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
        patch.dict(os.environ, {"CAREER_DELIVERY_BASE_PATH": str(delivery_base)}),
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


# ---------------------------------------------------------------------------
# Golden run integration tests (Story 6.5)
# ---------------------------------------------------------------------------

GOLDEN_BASE = Path(__file__).resolve().parent.parent / "golden"
GOLDEN_DIR = GOLDEN_BASE / "senior_data_engineer"

GOLDEN_COMPANY = "Acme Analytics Corp"
GOLDEN_JOB_TITLE = "Senior Data Engineer"


def _collect_resume_atom_ids(resume: dict) -> set[str]:
    """Extract all atom_ids from a resume JSON dict."""
    ids: set[str] = set()
    summary = resume.get("summary", {})
    if isinstance(summary, dict):
        ids.update(summary.get("atom_ids", []))
    for exp in resume.get("experiences", []):
        for bullet in exp.get("bullets", []):
            ids.update(bullet.get("atom_ids", []))
    skills = resume.get("skills", {})
    if isinstance(skills, dict):
        ids.update(skills.get("atom_ids", []))
    return ids


def _collect_cover_letter_atom_ids(cover_letter: dict) -> set[str]:
    """Extract all atom_ids from a cover letter JSON dict."""
    ids: set[str] = set()
    opening = cover_letter.get("opening", {})
    if isinstance(opening, dict):
        ids.update(opening.get("atom_ids", []))
    for para in cover_letter.get("body_paragraphs", []):
        ids.update(para.get("atom_ids", []))
    closing = cover_letter.get("closing", {})
    if isinstance(closing, dict):
        ids.update(closing.get("atom_ids", []))
    return ids


@pytest.fixture(scope="module")
def golden_result(tmp_path_factory):
    """Run the full pipeline with golden fixtures and LLM shim.

    Seeds the DB with atoms from golden/atoms.json and a confirmed analysis
    from golden/expected_analysis.json.  Uses golden_shim.py as the claude CLI
    replacement.  Mocks PDF rendering but lets all other pipeline stages
    (retrieval, composition, linting, delivery) run for real.

    Returns dict with: result, db_path, app_id, conn, delivery_dir,
    delivery_base, tmp_path, golden_shim_path.
    """
    from pipeline.generate import run_generation_pipeline

    tmp_path = tmp_path_factory.mktemp("golden")

    # 1. Create temp DB with migrations
    db_path = tmp_path / "golden.db"
    run_migrations(str(db_path), MIGRATIONS_DIR)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")

    # Patch schema for updated_at column (known triple-migration issue)
    for col_sql in ("ALTER TABLE runs ADD COLUMN updated_at TEXT",):
        try:
            conn.execute(col_sql)
        except sqlite3.OperationalError:
            pass
    conn.commit()

    # 2. Seed atoms from golden/atoms.json
    atoms_data = json.loads((GOLDEN_DIR / "atoms.json").read_text(encoding="utf-8"))
    now = NOW
    for atom in atoms_data:
        conn.execute(
            """INSERT INTO atoms
                (atom_id, atom_type, text_canonical, review_status,
                 domain_tags, tool_tags, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                atom["atom_id"],
                atom["atom_type"],
                atom["text_canonical"],
                atom["review_status"],
                json.dumps(atom["domain_tags"]),
                json.dumps(atom["tool_tags"]),
                now,
                now,
            ),
        )
    conn.commit()

    # 3. Insert application record
    app_id = str(uuid.uuid4())
    jd_text = (GOLDEN_DIR / "jd.txt").read_text(encoding="utf-8")
    conn.execute(
        """INSERT INTO applications
            (application_id, source, source_url, captured_at,
             company, job_title, description)
        VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            app_id,
            "manual",
            "http://example.com/golden-job",
            now,
            GOLDEN_COMPANY,
            GOLDEN_JOB_TITLE,
            jd_text,
        ),
    )
    conn.commit()

    # 4. Seed confirmed analysis from expected_analysis.json
    analysis = json.loads(
        (GOLDEN_DIR / "expected_analysis.json").read_text(encoding="utf-8")
    )
    conn.execute(
        """INSERT INTO application_analysis
            (application_id, role_archetype, seniority_level, status,
             rubric, must_haves, nice_to_haves, keywords,
             company_context, role_summary, analysis_version,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            app_id,
            analysis["role_archetype"],
            analysis["seniority_level"],
            "confirmed",
            json.dumps(analysis["rubric"]),
            json.dumps(analysis["must_haves"]),
            json.dumps(analysis.get("nice_to_haves", [])),
            json.dumps(analysis["keywords"]),
            analysis.get("company_context", ""),
            analysis.get("role_summary", ""),
            "golden:shim",
            now,
            now,
        ),
    )
    conn.commit()

    # 5. Setup mock PDF rendering (> 1000 bytes, %PDF-1.4 header)
    golden_shim_path = str(GOLDEN_BASE / "golden_shim.py")
    render_dir = tmp_path / "render"
    render_dir.mkdir()
    resume_pdf = render_dir / "resume.pdf"
    cl_pdf = render_dir / "cover_letter.pdf"
    resume_pdf.write_bytes(b"%PDF-1.4 " + b"R" * 2000)
    cl_pdf.write_bytes(b"%PDF-1.4 " + b"C" * 2000)

    delivery_base = tmp_path / "delivery"
    delivery_base.mkdir()

    # 6. Run the full pipeline
    with (
        patch(
            "pipeline.generate.render_resume_pdf",
            return_value=(str(render_dir / "resume.html"), str(resume_pdf)),
        ),
        patch(
            "pipeline.generate.render_cover_letter_pdf",
            return_value=(str(render_dir / "cl.html"), str(cl_pdf)),
        ),
        patch.dict(os.environ, {
            "CAREER_DELIVERY_BASE_PATH": str(delivery_base),
            "GOLDEN_FIXTURE_DIR": str(GOLDEN_DIR),
        }),
    ):
        result = run_generation_pipeline(
            conn,
            app_id,
            skip_hitl=True,
            claude_cli=golden_shim_path,
        )

    yield {
        "result": result,
        "db_path": str(db_path),
        "app_id": app_id,
        "conn": conn,
        "delivery_dir": result.get("delivery_directory"),
        "delivery_base": delivery_base,
        "tmp_path": tmp_path,
        "golden_shim_path": golden_shim_path,
    }

    conn.close()


# ---------------------------------------------------------------------------
# Golden test: AC1 — fixture consistency
# ---------------------------------------------------------------------------


def test_golden_fixture_consistency():
    """AC1: Cross-validate atom_ids across all golden fixture files."""
    atoms = json.loads((GOLDEN_DIR / "atoms.json").read_text(encoding="utf-8"))
    ranking = json.loads(
        (GOLDEN_DIR / "expected_selection.json").read_text(encoding="utf-8")
    )
    resume = json.loads(
        (GOLDEN_DIR / "mock_resume_response.json").read_text(encoding="utf-8")
    )
    cover_letter = json.loads(
        (GOLDEN_DIR / "mock_cover_letter_response.json").read_text(encoding="utf-8")
    )

    # All atom_ids from atoms.json
    atom_ids = {a["atom_id"] for a in atoms}

    # All atom_ids in ranking must match atoms.json exactly
    ranked_ids = set(ranking["ranked_atom_ids"])
    assert ranked_ids == atom_ids, (
        f"Ranking vs atoms.json mismatch: "
        f"extra in ranking: {ranked_ids - atom_ids}, "
        f"missing from ranking: {atom_ids - ranked_ids}"
    )

    # All atom_ids in resume must be from the top-12 selection
    top_12 = set(ranking["ranked_atom_ids"][:12])
    resume_ids = _collect_resume_atom_ids(resume)
    assert resume_ids <= top_12, (
        f"Resume references atoms outside top-12: {resume_ids - top_12}"
    )

    # All atom_ids in cover letter must be from the top-5 selection
    top_5 = set(ranking["ranked_atom_ids"][:5])
    cl_ids = _collect_cover_letter_atom_ids(cover_letter)
    assert cl_ids <= top_5, (
        f"Cover letter references atoms outside top-5: {cl_ids - top_5}"
    )


# ---------------------------------------------------------------------------
# Golden test: AC2 — pipeline success
# ---------------------------------------------------------------------------


def test_golden_run_success(golden_result):
    """AC2: Pipeline completes with status=success and produces 6 output files."""
    result = golden_result["result"]
    assert result["status"] == "success", (
        f"Expected status=success, got {result['status']!r}"
    )

    delivery_dir = golden_result["delivery_dir"]
    assert delivery_dir is not None, "delivery_directory is None"

    produced_files = {f.name for f in Path(delivery_dir).iterdir()}
    for expected_file in EXPECTED_OUTPUT_FILES:
        assert expected_file in produced_files, (
            f"Missing output file: {expected_file}. Produced: {sorted(produced_files)}"
        )


# ---------------------------------------------------------------------------
# Golden test: AC3 — ranking order
# ---------------------------------------------------------------------------


def test_golden_run_ranking_order(golden_result):
    """AC3: Atom ranking matches expected_selection.json order and scores."""
    from pipeline.retriever import rank_atoms

    conn = golden_result["conn"]
    analysis = json.loads(
        (GOLDEN_DIR / "expected_analysis.json").read_text(encoding="utf-8")
    )
    analysis["application_id"] = golden_result["app_id"]

    ranked = rank_atoms(conn, analysis)
    actual_order = [a.atom_id for a in ranked]

    expected = json.loads(
        (GOLDEN_DIR / "expected_selection.json").read_text(encoding="utf-8")
    )
    expected_order = expected["ranked_atom_ids"]

    assert actual_order == expected_order, (
        f"Ranking order mismatch:\n"
        f"  Expected: {expected_order}\n"
        f"  Actual:   {actual_order}"
    )

    # Verify individual scores within 0.001 tolerance
    for atom in ranked:
        expected_score = expected["scores"][atom.atom_id]["final_score"]
        assert abs(atom.final_score - expected_score) < 0.001, (
            f"{atom.atom_id}: expected score {expected_score}, "
            f"got {atom.final_score}"
        )


# ---------------------------------------------------------------------------
# Golden test: AC4 — citation integrity
# ---------------------------------------------------------------------------


def test_golden_run_citation_integrity(golden_result):
    """AC4: All atom_ids in delivered outputs exist in run_selections."""
    conn = golden_result["conn"]
    result = golden_result["result"]
    run_id = result["run_id"]

    # Get selection atom_ids from DB
    rows = conn.execute(
        "SELECT atom_id FROM run_selections WHERE run_id = ?",
        (run_id,),
    ).fetchall()
    selection_ids = {row[0] for row in rows}
    assert len(selection_ids) > 0, "No run_selections found for this run"

    # Read delivered resume and cover letter JSON
    delivery_dir = Path(golden_result["delivery_dir"])
    resume = json.loads(
        (delivery_dir / "resume.json").read_text(encoding="utf-8")
    )
    cl = json.loads(
        (delivery_dir / "cover_letter.json").read_text(encoding="utf-8")
    )

    resume_ids = _collect_resume_atom_ids(resume)
    cl_ids = _collect_cover_letter_atom_ids(cl)

    all_cited = resume_ids | cl_ids
    outside = all_cited - selection_ids
    assert not outside, (
        f"Atom IDs in output but not in run_selections: {outside}"
    )


# ---------------------------------------------------------------------------
# Golden test: AC5 — lint scores
# ---------------------------------------------------------------------------


def test_golden_run_lint_scores(golden_result):
    """AC5: Lint scores meet threshold minimums from thresholds.json."""
    delivery_dir = Path(golden_result["delivery_dir"])
    lint_report = json.loads(
        (delivery_dir / "lint_report.json").read_text(encoding="utf-8")
    )
    thresholds = json.loads(
        (GOLDEN_DIR / "thresholds.json").read_text(encoding="utf-8")
    )

    assert lint_report["pass"] is True, (
        f"Expected lint pass=True, got {lint_report['pass']}"
    )

    scores = lint_report["scores"]
    assert scores["keyword_coverage"] >= thresholds["min_keyword_coverage"], (
        f"keyword_coverage {scores['keyword_coverage']} below threshold "
        f"{thresholds['min_keyword_coverage']}"
    )
    assert scores["quantification_rate"] >= thresholds["min_quantification_rate"], (
        f"quantification_rate {scores['quantification_rate']} below threshold "
        f"{thresholds['min_quantification_rate']}"
    )
    assert scores["repetition_count"] == 0, (
        f"repetition_count: expected 0, got {scores['repetition_count']}"
    )
    assert lint_report["failures"] == [], (
        f"Expected no lint failures, got {lint_report['failures']}"
    )


# ---------------------------------------------------------------------------
# Golden test: AC6 — delivery structure
# ---------------------------------------------------------------------------


def test_golden_run_delivery_structure(golden_result):
    """AC6: Delivery path matches {base}/acme_analytics_corp/senior_data_engineer/YYYY-MM-DD/."""
    import re as _re

    delivery_dir = golden_result["delivery_dir"]
    assert delivery_dir is not None

    parts = Path(delivery_dir).parts
    assert "acme_analytics_corp" in parts, (
        f"Expected 'acme_analytics_corp' in delivery path: {delivery_dir}"
    )
    assert "senior_data_engineer" in parts, (
        f"Expected 'senior_data_engineer' in delivery path: {delivery_dir}"
    )

    # Last path component should be a date string (YYYY-MM-DD)
    date_part = parts[-1]
    assert _re.match(r"\d{4}-\d{2}-\d{2}", date_part), (
        f"Expected date folder (YYYY-MM-DD), got {date_part!r}"
    )


# ---------------------------------------------------------------------------
# Golden test: AC7 — PDF validity
# ---------------------------------------------------------------------------


def test_golden_run_pdfs_valid(golden_result):
    """AC7: PDFs start with %%PDF magic bytes and are > 1000 bytes."""
    delivery_dir = Path(golden_result["delivery_dir"])

    for pdf_name in ("resume.pdf", "cover_letter.pdf"):
        pdf_path = delivery_dir / pdf_name
        assert pdf_path.exists(), f"Missing PDF: {pdf_name}"
        content = pdf_path.read_bytes()
        assert content[:5] == b"%PDF-", (
            f"{pdf_name} does not start with %%PDF magic bytes"
        )
        assert len(content) > 1000, (
            f"{pdf_name} is only {len(content)} bytes (expected > 1000)"
        )


# ---------------------------------------------------------------------------
# Golden test: AC8 — summary fields
# ---------------------------------------------------------------------------


def test_golden_run_summary_fields(golden_result):
    """AC8: run_summary.md contains all required reporting fields."""
    delivery_dir = Path(golden_result["delivery_dir"])
    summary_path = delivery_dir / "run_summary.md"
    assert summary_path.exists(), "run_summary.md not found"

    content = summary_path.read_text(encoding="utf-8")

    required_fields = [
        "Run ID",
        "Keyword Coverage",
        "Must-Haves Coverage",
        "Lint Scores",
        "Atoms Selected",
        "Versions",
    ]
    for field_name in required_fields:
        assert field_name in content, (
            f"run_summary.md missing required field: {field_name!r}"
        )


# ---------------------------------------------------------------------------
# Golden test: AC9 — deterministic
# ---------------------------------------------------------------------------


def test_golden_run_deterministic(golden_result):
    """AC9: Second run produces identical resume.json, cover_letter.json, and lint_report.json."""
    from pipeline.generate import run_generation_pipeline

    conn = golden_result["conn"]
    app_id = golden_result["app_id"]
    first_dir = Path(golden_result["delivery_dir"])
    delivery_base = golden_result["delivery_base"]
    tmp_path = golden_result["tmp_path"]
    golden_shim_path = golden_result["golden_shim_path"]

    # Read first run outputs
    first_resume = json.loads(
        (first_dir / "resume.json").read_text(encoding="utf-8")
    )
    first_cl = json.loads(
        (first_dir / "cover_letter.json").read_text(encoding="utf-8")
    )
    first_lint = json.loads(
        (first_dir / "lint_report.json").read_text(encoding="utf-8")
    )

    # Setup for second run
    render_dir = tmp_path / "render2"
    render_dir.mkdir()
    resume_pdf = render_dir / "resume.pdf"
    cl_pdf = render_dir / "cover_letter.pdf"
    resume_pdf.write_bytes(b"%PDF-1.4 " + b"R" * 2000)
    cl_pdf.write_bytes(b"%PDF-1.4 " + b"C" * 2000)

    with (
        patch(
            "pipeline.generate.render_resume_pdf",
            return_value=(str(render_dir / "resume.html"), str(resume_pdf)),
        ),
        patch(
            "pipeline.generate.render_cover_letter_pdf",
            return_value=(str(render_dir / "cl.html"), str(cl_pdf)),
        ),
        patch.dict(os.environ, {
            "CAREER_DELIVERY_BASE_PATH": str(delivery_base),
            "GOLDEN_FIXTURE_DIR": str(GOLDEN_DIR),
        }),
    ):
        result2 = run_generation_pipeline(
            conn,
            app_id,
            skip_hitl=True,
            claude_cli=golden_shim_path,
        )

    assert result2["status"] == "success", (
        f"Second run failed: {result2['status']}"
    )
    second_dir = Path(result2["delivery_directory"])

    second_resume = json.loads(
        (second_dir / "resume.json").read_text(encoding="utf-8")
    )
    second_cl = json.loads(
        (second_dir / "cover_letter.json").read_text(encoding="utf-8")
    )
    second_lint = json.loads(
        (second_dir / "lint_report.json").read_text(encoding="utf-8")
    )

    assert first_resume == second_resume, "Resume JSON differs between runs"
    assert first_cl == second_cl, "Cover letter JSON differs between runs"
    assert first_lint == second_lint, "Lint report differs between runs"
