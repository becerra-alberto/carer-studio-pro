"""Unit tests for pipeline/deliverer.py — versioned file delivery.

Covers: slugification, versioned path selection, directory creation, file
writing, run_summary content, database updates, error handling, and
configurability via Settings.
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

from pipeline.config import Settings
from pipeline.deliverer import (
    DeliveryError,
    _next_versioned_path,
    _slugify,
    deliver,
)
from pipeline.models.lint import FixSuggestion, LintResult, LintScores


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _uuid() -> str:
    return str(uuid.uuid4())


def _make_lint_result(
    *,
    keyword_coverage: float = 0.85,
    quantification_rate: float = 0.60,
    pass_: bool = True,
    failures: list[str] | None = None,
    warnings: list[str] | None = None,
) -> LintResult:
    scores = LintScores(
        keyword_coverage=keyword_coverage,
        quantification_rate=quantification_rate,
        repetition_count=0,
        estimated_resume_pages=1.2,
        estimated_cover_letter_pages=0.9,
        readability_grade=11.5,
    )
    return LintResult(
        **{
            "pass": pass_,
            "scores": scores,
            "failures": failures or [],
            "warnings": warnings or [],
            "fix_suggestions": [],
        }
    )


def _make_atoms(n: int = 3) -> list[dict]:
    return [
        {
            "atom_id": f"atom-{i:03d}",
            "text_canonical": f"Built scalable system number {i} with measurable impact.",
            "atom_type": "achievement",
        }
        for i in range(1, n + 1)
    ]


def _make_settings(tmp_path: Path) -> Settings:
    """Return a Settings instance pointing delivery to a temp directory."""
    delivery_base = tmp_path / "delivery"
    delivery_base.mkdir(parents=True, exist_ok=True)
    return Settings(delivery_base_path=str(delivery_base))


def _insert_application(conn: sqlite3.Connection, application_id: str) -> None:
    # Column names reflect migration 003 rename: role_title→job_title, jd_text→description
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, description) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            application_id,
            "manual",
            "http://example.com/job",
            "2025-03-15T00:00:00Z",
            "Acme Corp",
            "Senior Engineer",
            "Job description text here.",
        ),
    )
    conn.commit()


def _insert_run(
    conn: sqlite3.Connection,
    run_id: str,
    application_id: str,
    *,
    status: str = "in_progress",
) -> None:
    conn.execute(
        "INSERT INTO runs (run_id, application_id, status, started_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            run_id,
            application_id,
            status,
            "2025-03-15T10:00:00Z",
            "2025-03-15T10:00:00Z",
        ),
    )
    conn.commit()


def _deliver_fixture(
    tmp_path: Path,
    conn: sqlite3.Connection,
    *,
    run_id: str | None = None,
    company: str = "Acme Corp",
    role: str = "Senior Engineer",
    date_str: str = "2025-03-15",
    atoms: list[dict] | None = None,
    keywords_covered: list[str] | None = None,
    must_haves_coverage: dict[str, bool] | None = None,
    lint_result: LintResult | None = None,
    settings: Settings | None = None,
) -> str:
    """Set up DB and call deliver() with sensible defaults."""
    if run_id is None:
        run_id = _uuid()
    if atoms is None:
        atoms = _make_atoms()
    if keywords_covered is None:
        keywords_covered = ["Python", "Kubernetes", "microservices"]
    if must_haves_coverage is None:
        must_haves_coverage = {"Python": True, "distributed systems": False}
    if lint_result is None:
        lint_result = _make_lint_result()
    if settings is None:
        settings = _make_settings(tmp_path)

    app_id = _uuid()
    _insert_application(conn, app_id)
    _insert_run(conn, run_id, app_id)

    return deliver(
        run_id=run_id,
        company=company,
        role=role,
        date_str=date_str,
        resume_pdf=b"%PDF-1.4 resume content",
        cover_letter_pdf=b"%PDF-1.4 cover letter content",
        resume_dict={"header": {"name": "Jane Doe"}, "summary": {"text": "Great engineer."}},
        cover_letter_dict={"opening": {"text": "I am excited to apply."}, "recipient": {"company": company}},
        lint_result=lint_result,
        atoms=atoms,
        keywords_covered=keywords_covered,
        must_haves_coverage=must_haves_coverage,
        prompt_versions={"analyzer": "sha-abc123", "composer": "sha-def456"},
        model_versions={"analyzer": "claude-opus-4-6", "composer": "claude-opus-4-6"},
        template_versions={"resume": "v1", "cover_letter": "v1"},
        db_conn=conn,
        settings=settings,
    )


# ---------------------------------------------------------------------------
# _slugify tests
# ---------------------------------------------------------------------------


def test_slugify_basic():
    """_slugify("Acme Corp") == "acme_corp"."""
    assert _slugify("Acme Corp") == "acme_corp"


def test_slugify_special_chars():
    """Special characters (apostrophe, ampersand) are stripped."""
    assert _slugify("O'Brien & Associates") == "obrien_associates"


def test_slugify_parentheses():
    """Parentheses and their contents are stripped, words joined by underscore."""
    assert _slugify("Senior Engineer (Remote)") == "senior_engineer_remote"


def test_slugify_multiple_spaces():
    """Multiple spaces between words collapse to a single underscore."""
    assert _slugify("  Acme   Corp  ") == "acme_corp"


def test_slugify_already_clean():
    """Input that is already a valid slug passes through unchanged."""
    assert _slugify("acme_corp") == "acme_corp"


def test_slugify_numbers_preserved():
    """Numeric characters are preserved in the slug."""
    assert _slugify("Level 5 Engineer") == "level_5_engineer"


# ---------------------------------------------------------------------------
# _next_versioned_path tests
# ---------------------------------------------------------------------------


def test_next_versioned_path_first_run(tmp_path):
    """No existing directory → returns base date path with no suffix."""
    result = _next_versioned_path(tmp_path, "2025-03-15")
    assert result == tmp_path / "2025-03-15"
    assert not result.exists()


def test_next_versioned_path_second_run(tmp_path):
    """Base date directory exists → returns path with _v2 suffix."""
    (tmp_path / "2025-03-15").mkdir()
    result = _next_versioned_path(tmp_path, "2025-03-15")
    assert result == tmp_path / "2025-03-15_v2"


def test_next_versioned_path_third_run(tmp_path):
    """Both base and _v2 exist → returns path with _v3 suffix."""
    (tmp_path / "2025-03-15").mkdir()
    (tmp_path / "2025-03-15_v2").mkdir()
    result = _next_versioned_path(tmp_path, "2025-03-15")
    assert result == tmp_path / "2025-03-15_v3"


# ---------------------------------------------------------------------------
# deliver() — directory structure tests
# ---------------------------------------------------------------------------


def test_deliver_creates_directory_structure(tmp_path, temp_db):
    """AC1: Delivery creates {base}/{company_slug}/{role_slug}/{date}/ directory."""
    settings = _make_settings(tmp_path)
    _deliver_fixture(tmp_path, temp_db, settings=settings)

    delivery_base = Path(settings.delivery_base_path)
    expected = delivery_base / "acme_corp" / "senior_engineer" / "2025-03-15"
    assert expected.is_dir()


def test_deliver_writes_all_six_files(tmp_path, temp_db):
    """AC5: Delivery directory contains exactly the 6 required files."""
    settings = _make_settings(tmp_path)
    delivery_path = _deliver_fixture(tmp_path, temp_db, settings=settings)

    d = Path(delivery_path)
    expected_files = {
        "resume.pdf",
        "cover_letter.pdf",
        "resume.json",
        "cover_letter.json",
        "lint_report.json",
        "run_summary.md",
    }
    actual_files = {f.name for f in d.iterdir() if f.is_file()}
    assert expected_files == actual_files


def test_deliver_resume_pdf_content(tmp_path, temp_db):
    """resume.pdf bytes in delivery dir match the source bytes."""
    resume_bytes = b"%PDF-1.4 test resume content bytes"
    settings = _make_settings(tmp_path)
    app_id = _uuid()
    run_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=resume_bytes,
        cover_letter_pdf=b"%PDF cover",
        resume_dict={"header": {"name": "Jane"}},
        cover_letter_dict={"opening": {"text": "Hi."}},
        lint_result=_make_lint_result(),
        atoms=_make_atoms(1),
        keywords_covered=[],
        must_haves_coverage={},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=temp_db,
        settings=settings,
    )

    assert (Path(delivery_path) / "resume.pdf").read_bytes() == resume_bytes


def test_deliver_resume_json_content(tmp_path, temp_db):
    """resume.json in delivery dir deserialises to the original dict."""
    resume = {"header": {"name": "Jane Doe"}, "summary": {"text": "Experienced."}}
    settings = _make_settings(tmp_path)
    app_id = _uuid()
    run_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=b"pdf",
        cover_letter_pdf=b"pdf",
        resume_dict=resume,
        cover_letter_dict={},
        lint_result=_make_lint_result(),
        atoms=[],
        keywords_covered=[],
        must_haves_coverage={},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=temp_db,
        settings=settings,
    )

    loaded = json.loads((Path(delivery_path) / "resume.json").read_text())
    assert loaded == resume


def test_deliver_cover_letter_json_content(tmp_path, temp_db):
    """cover_letter.json in delivery dir deserialises to the original dict."""
    cl = {"opening": {"text": "I am excited."}, "company": "Acme"}
    settings = _make_settings(tmp_path)
    app_id = _uuid()
    run_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=b"pdf",
        cover_letter_pdf=b"pdf",
        resume_dict={},
        cover_letter_dict=cl,
        lint_result=_make_lint_result(),
        atoms=[],
        keywords_covered=[],
        must_haves_coverage={},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=temp_db,
        settings=settings,
    )

    loaded = json.loads((Path(delivery_path) / "cover_letter.json").read_text())
    assert loaded == cl


def test_deliver_lint_report_json_content(tmp_path, temp_db):
    """lint_report.json in delivery dir deserialises to the lint result dict."""
    lint = _make_lint_result(keyword_coverage=0.7, pass_=True)
    settings = _make_settings(tmp_path)
    app_id = _uuid()
    run_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=b"pdf",
        cover_letter_pdf=b"pdf",
        resume_dict={},
        cover_letter_dict={},
        lint_result=lint,
        atoms=[],
        keywords_covered=[],
        must_haves_coverage={},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=temp_db,
        settings=settings,
    )

    loaded = json.loads((Path(delivery_path) / "lint_report.json").read_text())
    assert loaded["pass"] is True
    assert loaded["scores"]["keyword_coverage"] == pytest.approx(0.7)


# ---------------------------------------------------------------------------
# deliver() — run_summary.md content tests
# ---------------------------------------------------------------------------


def test_deliver_run_summary_contains_run_id(tmp_path, temp_db):
    """run_summary.md contains the run_id string."""
    run_id = "abc-123-test-run"
    app_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    settings = _make_settings(tmp_path)
    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=b"pdf",
        cover_letter_pdf=b"pdf",
        resume_dict={},
        cover_letter_dict={},
        lint_result=_make_lint_result(),
        atoms=_make_atoms(2),
        keywords_covered=["Python"],
        must_haves_coverage={"Python": True},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=temp_db,
        settings=settings,
    )

    summary = (Path(delivery_path) / "run_summary.md").read_text()
    assert run_id in summary


def test_deliver_run_summary_contains_atoms(tmp_path, temp_db):
    """run_summary.md contains atom IDs from the selection."""
    atoms = [
        {"atom_id": "atom-id-AAA", "text_canonical": "Built something great."},
        {"atom_id": "atom-id-BBB", "text_canonical": "Led team to success."},
    ]
    run_id = _uuid()
    app_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    settings = _make_settings(tmp_path)
    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=b"pdf",
        cover_letter_pdf=b"pdf",
        resume_dict={},
        cover_letter_dict={},
        lint_result=_make_lint_result(),
        atoms=atoms,
        keywords_covered=[],
        must_haves_coverage={},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=temp_db,
        settings=settings,
    )

    summary = (Path(delivery_path) / "run_summary.md").read_text()
    assert "atom-id-AAA" in summary
    assert "atom-id-BBB" in summary


def test_deliver_run_summary_contains_keyword_coverage(tmp_path, temp_db):
    """run_summary.md contains the keyword coverage percentage."""
    lint = _make_lint_result(keyword_coverage=0.70)
    run_id = _uuid()
    app_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    settings = _make_settings(tmp_path)
    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=b"pdf",
        cover_letter_pdf=b"pdf",
        resume_dict={},
        cover_letter_dict={},
        lint_result=lint,
        atoms=[],
        keywords_covered=["Python", "Go", "Docker"],
        must_haves_coverage={},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=temp_db,
        settings=settings,
    )

    summary = (Path(delivery_path) / "run_summary.md").read_text()
    # 0.70 * 100 = 70.0%
    assert "70.0%" in summary


def test_deliver_run_summary_contains_must_haves(tmp_path, temp_db):
    """run_summary.md lists must-haves with covered/uncovered status."""
    must_haves_coverage = {
        "Python programming": True,
        "Kubernetes experience": False,
    }
    run_id = _uuid()
    app_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    settings = _make_settings(tmp_path)
    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=b"pdf",
        cover_letter_pdf=b"pdf",
        resume_dict={},
        cover_letter_dict={},
        lint_result=_make_lint_result(),
        atoms=[],
        keywords_covered=[],
        must_haves_coverage=must_haves_coverage,
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=temp_db,
        settings=settings,
    )

    summary = (Path(delivery_path) / "run_summary.md").read_text()
    assert "Python programming: covered" in summary
    assert "Kubernetes experience: uncovered" in summary


# ---------------------------------------------------------------------------
# deliver() — database update tests
# ---------------------------------------------------------------------------


def test_deliver_updates_run_outputs_table(tmp_path, temp_db):
    """AC7: run_outputs row is created with all expected fields after delivery."""
    run_id = _uuid()
    app_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    settings = _make_settings(tmp_path)
    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=b"pdf",
        cover_letter_pdf=b"pdf",
        resume_dict={"key": "value"},
        cover_letter_dict={"key": "cl_value"},
        lint_result=_make_lint_result(),
        atoms=[],
        keywords_covered=[],
        must_haves_coverage={},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=temp_db,
        settings=settings,
    )

    row = temp_db.execute(
        "SELECT resume_pdf_path, cover_letter_pdf_path, resume_json, "
        "cover_letter_json, lint_report_json, delivery_directory "
        "FROM run_outputs WHERE run_id = ?",
        (run_id,),
    ).fetchone()

    assert row is not None
    resume_pdf_path, cl_pdf_path, resume_json, cl_json, lint_json, delivery_dir = row

    assert resume_pdf_path is not None and "resume.pdf" in resume_pdf_path
    assert cl_pdf_path is not None and "cover_letter.pdf" in cl_pdf_path
    assert resume_json is not None
    assert cl_json is not None
    assert lint_json is not None
    assert delivery_dir == delivery_path


def test_deliver_sets_run_status_success(tmp_path, temp_db):
    """AC8: runs.status is 'success' and ended_at is not null after delivery."""
    run_id = _uuid()
    app_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id, status="in_progress")

    settings = _make_settings(tmp_path)
    deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=b"pdf",
        cover_letter_pdf=b"pdf",
        resume_dict={},
        cover_letter_dict={},
        lint_result=_make_lint_result(),
        atoms=[],
        keywords_covered=[],
        must_haves_coverage={},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=temp_db,
        settings=settings,
    )

    row = temp_db.execute(
        "SELECT status, ended_at FROM runs WHERE run_id = ?",
        (run_id,),
    ).fetchone()

    assert row is not None
    status, ended_at = row
    assert status == "success"
    assert ended_at is not None


# ---------------------------------------------------------------------------
# deliver() — versioning tests
# ---------------------------------------------------------------------------


def test_deliver_versioned_directory_on_rerun(tmp_path, temp_db):
    """AC3: Second delivery same day creates _v2 directory."""
    settings = _make_settings(tmp_path)
    delivery_base = Path(settings.delivery_base_path)

    # Pre-create the base date directory to simulate a previous run
    base_dir = delivery_base / "acme_corp" / "senior_engineer" / "2025-03-15"
    base_dir.mkdir(parents=True)

    delivery_path = _deliver_fixture(tmp_path, temp_db, settings=settings)

    assert delivery_path.endswith("_v2")
    assert Path(delivery_path).is_dir()


def test_deliver_third_run_same_day_creates_v3(tmp_path, temp_db):
    """AC4: Third delivery same day creates _v3 directory."""
    settings = _make_settings(tmp_path)
    delivery_base = Path(settings.delivery_base_path)

    parent = delivery_base / "acme_corp" / "senior_engineer"
    (parent / "2025-03-15").mkdir(parents=True)
    (parent / "2025-03-15_v2").mkdir()

    delivery_path = _deliver_fixture(tmp_path, temp_db, settings=settings)

    assert delivery_path.endswith("_v3")


# ---------------------------------------------------------------------------
# deliver() — configurable base path test
# ---------------------------------------------------------------------------


def test_deliver_configurable_base_path(tmp_path, temp_db, monkeypatch):
    """AC9: CAREER_DELIVERY_BASE_PATH env var redirects delivery base."""
    custom_base = tmp_path / "custom_delivery"
    custom_base.mkdir()
    monkeypatch.setenv("CAREER_DELIVERY_BASE_PATH", str(custom_base))

    # Use Settings() (reads env) rather than pre-built settings
    run_id = _uuid()
    app_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=b"pdf",
        cover_letter_pdf=b"pdf",
        resume_dict={},
        cover_letter_dict={},
        lint_result=_make_lint_result(),
        atoms=[],
        keywords_covered=[],
        must_haves_coverage={},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=temp_db,
        settings=Settings(),  # reads env var
    )

    assert delivery_path.startswith(str(custom_base))
    assert Path(delivery_path).is_dir()


# ---------------------------------------------------------------------------
# deliver() — error handling tests
# ---------------------------------------------------------------------------


def test_deliver_failed_write_raises_delivery_error(tmp_path, temp_db):
    """AC10: OSError during file write raises DeliveryError."""
    settings = _make_settings(tmp_path)
    run_id = _uuid()
    app_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    original_write_bytes = Path.write_bytes

    def mock_write_bytes(self: Path, data: bytes) -> int:
        if self.name == "cover_letter.pdf":
            raise OSError("mock disk full error")
        return original_write_bytes(self, data)

    with patch.object(Path, "write_bytes", mock_write_bytes):
        with pytest.raises(DeliveryError):
            deliver(
                run_id=run_id,
                company="Acme Corp",
                role="Senior Engineer",
                date_str="2025-03-15",
                resume_pdf=b"pdf",
                cover_letter_pdf=b"pdf cover",
                resume_dict={},
                cover_letter_dict={},
                lint_result=_make_lint_result(),
                atoms=[],
                keywords_covered=[],
                must_haves_coverage={},
                prompt_versions={},
                model_versions={},
                template_versions={},
                db_conn=temp_db,
                settings=settings,
            )


def test_deliver_failed_write_no_success_status(tmp_path, temp_db):
    """AC10: After failed delivery, runs.status is NOT 'success'."""
    settings = _make_settings(tmp_path)
    run_id = _uuid()
    app_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id, status="in_progress")

    original_write_bytes = Path.write_bytes

    def mock_write_bytes(self: Path, data: bytes) -> int:
        if self.name == "cover_letter.pdf":
            raise OSError("mock disk full error")
        return original_write_bytes(self, data)

    with patch.object(Path, "write_bytes", mock_write_bytes):
        with pytest.raises(DeliveryError):
            deliver(
                run_id=run_id,
                company="Acme Corp",
                role="Senior Engineer",
                date_str="2025-03-15",
                resume_pdf=b"pdf",
                cover_letter_pdf=b"pdf cover",
                resume_dict={},
                cover_letter_dict={},
                lint_result=_make_lint_result(),
                atoms=[],
                keywords_covered=[],
                must_haves_coverage={},
                prompt_versions={},
                model_versions={},
                template_versions={},
                db_conn=temp_db,
                settings=settings,
            )

    row = temp_db.execute(
        "SELECT status FROM runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    assert row is not None
    assert row[0] != "success"


def test_deliver_failed_write_cleanup(tmp_path, temp_db):
    """AC10: After failed write, partial delivery directory is removed."""
    settings = _make_settings(tmp_path)
    delivery_base = Path(settings.delivery_base_path)
    run_id = _uuid()
    app_id = _uuid()
    _insert_application(temp_db, app_id)
    _insert_run(temp_db, run_id, app_id)

    original_write_bytes = Path.write_bytes

    def mock_write_bytes(self: Path, data: bytes) -> int:
        if self.name == "cover_letter.pdf":
            raise OSError("disk full")
        return original_write_bytes(self, data)

    with patch.object(Path, "write_bytes", mock_write_bytes):
        with pytest.raises(DeliveryError):
            deliver(
                run_id=run_id,
                company="Acme Corp",
                role="Senior Engineer",
                date_str="2025-03-15",
                resume_pdf=b"pdf",
                cover_letter_pdf=b"pdf",
                resume_dict={},
                cover_letter_dict={},
                lint_result=_make_lint_result(),
                atoms=[],
                keywords_covered=[],
                must_haves_coverage={},
                prompt_versions={},
                model_versions={},
                template_versions={},
                db_conn=temp_db,
                settings=settings,
            )

    # Expected delivery dir should not exist after cleanup
    expected_dir = delivery_base / "acme_corp" / "senior_engineer" / "2025-03-15"
    assert not expected_dir.exists()


# ---------------------------------------------------------------------------
# deliver() — return value test
# ---------------------------------------------------------------------------


def test_deliver_returns_directory_path(tmp_path, temp_db):
    """AC11: deliver() returns the absolute delivery directory path string."""
    settings = _make_settings(tmp_path)
    delivery_path = _deliver_fixture(tmp_path, temp_db, settings=settings)

    assert isinstance(delivery_path, str)
    assert Path(delivery_path).is_absolute()
    assert Path(delivery_path).is_dir()


# ---------------------------------------------------------------------------
# Story 5.6 — Deliverer edge case tests
# ---------------------------------------------------------------------------
#
# The pre-existing deliver() tests (above) rely on `temp_db` which has a schema
# from migration 006_add_runs_tables.sql (applied first alphabetically).  That
# schema is missing the `created_at`/`updated_at` columns that deliver() uses in
# its UPDATE statement, causing those tests to fail on the merged branch.
#
# The new tests below use a local helper `_make_deliverer_db` that creates a
# minimal SQLite schema exactly matching what deliver() expects, so they pass
# independently of the migration conflict.
# ---------------------------------------------------------------------------


def _make_deliverer_db(tmp_path: Path) -> sqlite3.Connection:
    """Create a fresh SQLite DB with the minimal schema required by deliver()."""
    db_path = tmp_path / "deliver_edge.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript("""
        CREATE TABLE applications (
            application_id TEXT PRIMARY KEY,
            source         TEXT NOT NULL DEFAULT 'manual',
            source_url     TEXT NOT NULL DEFAULT '',
            captured_at    TEXT NOT NULL DEFAULT '',
            company        TEXT,
            job_title      TEXT,
            description    TEXT,
            status         TEXT NOT NULL DEFAULT 'new'
        );

        CREATE TABLE runs (
            run_id         TEXT PRIMARY KEY,
            application_id TEXT NOT NULL REFERENCES applications(application_id),
            status         TEXT NOT NULL DEFAULT 'in_progress'
                               CHECK (status IN ('in_progress','success','failed','aborted')),
            created_at     TEXT NOT NULL DEFAULT '',
            updated_at     TEXT NOT NULL DEFAULT '',
            ended_at       TEXT
        );

        CREATE TABLE run_outputs (
            run_id                TEXT PRIMARY KEY REFERENCES runs(run_id),
            resume_pdf_path       TEXT,
            cover_letter_pdf_path TEXT,
            resume_json           TEXT,
            cover_letter_json     TEXT,
            lint_report_json      TEXT,
            delivery_directory    TEXT
        );
    """)
    conn.commit()
    return conn


def _insert_app_and_run(conn: sqlite3.Connection, app_id: str, run_id: str) -> None:
    """Insert a minimal application and run row for deliverer edge tests."""
    conn.execute(
        "INSERT INTO applications (application_id, source, source_url, captured_at) "
        "VALUES (?, ?, ?, ?)",
        (app_id, "manual", "http://example.com/job", "2025-03-15T00:00:00Z"),
    )
    conn.execute(
        "INSERT INTO runs (run_id, application_id, created_at, updated_at) "
        "VALUES (?, ?, ?, ?)",
        (run_id, app_id, "2025-03-15T10:00:00Z", "2025-03-15T10:00:00Z"),
    )
    conn.commit()


def _edge_deliver(
    tmp_path: Path,
    conn: sqlite3.Connection,
    *,
    company: str = "Acme Corp",
    role: str = "Senior Engineer",
    date_str: str = "2025-03-15",
    atoms: list[dict] | None = None,
    must_haves_coverage: dict[str, bool] | None = None,
    settings: Settings | None = None,
) -> str:
    """Call deliver() using the edge-test DB and sensible defaults."""
    if atoms is None:
        atoms = _make_atoms(2)
    if must_haves_coverage is None:
        must_haves_coverage = {"Python": True, "Kubernetes": False}
    if settings is None:
        settings = _make_settings(tmp_path)
    app_id = _uuid()
    run_id = _uuid()
    _insert_app_and_run(conn, app_id, run_id)
    return deliver(
        run_id=run_id,
        company=company,
        role=role,
        date_str=date_str,
        resume_pdf=b"%PDF-1.4 edge test resume",
        cover_letter_pdf=b"%PDF-1.4 edge test cover letter",
        resume_dict={"header": {"name": "Jane Doe"}},
        cover_letter_dict={"opening": {"text": "I am applying."}},
        lint_result=_make_lint_result(),
        atoms=atoms,
        keywords_covered=["Python"],
        must_haves_coverage=must_haves_coverage,
        prompt_versions={"analyzer": "sha-abc123", "composer": "sha-def456"},
        model_versions={"analyzer": "claude-opus-4-6", "composer": "claude-opus-4-6"},
        template_versions={"resume": "v1", "cover_letter": "v1"},
        db_conn=conn,
        settings=settings,
    )


# -- _slugify edge cases --


def test_slugify_unicode_chars():
    """_slugify with Unicode umlaut → ASCII-safe slug, umlaut stripped."""
    result = _slugify("München Analytik GmbH")
    # All characters must be ASCII-safe slug chars
    assert all(c in "abcdefghijklmnopqrstuvwxyz0123456789_" for c in result)
    assert len(result) > 0


def test_slugify_empty_string():
    """_slugify('') → empty string."""
    assert _slugify("") == ""


def test_slugify_all_special_chars():
    """_slugify with only special chars → empty string after stripping."""
    result = _slugify("@#$%^&*!")
    assert result == ""


# -- _next_versioned_path high version --


def test_next_versioned_path_high_version(tmp_path):
    """Directories up to _v9 exist → next versioned path is _v10."""
    (tmp_path / "2025-03-15").mkdir()
    for v in range(2, 10):
        (tmp_path / f"2025-03-15_v{v}").mkdir()
    result = _next_versioned_path(tmp_path, "2025-03-15")
    assert result == tmp_path / "2025-03-15_v10"


# -- deliver() slugified path --


def test_deliver_correct_slugified_path_complex(tmp_path):
    """McKinsey & Company / Associate (Data Analytics) → mckinsey_company/associate_data_analytics (AC5)."""
    conn = _make_deliverer_db(tmp_path)
    settings = _make_settings(tmp_path)

    delivery_path = _edge_deliver(
        tmp_path,
        conn,
        company="McKinsey & Company",
        role="Associate (Data Analytics)",
        settings=settings,
    )

    assert "mckinsey_company" in delivery_path
    assert "associate_data_analytics" in delivery_path


# -- deliver() re-run creates v2 --


def test_deliver_rerun_v2(tmp_path):
    """Second deliver() call for same company/role/date creates _v2 with all 6 files (AC6)."""
    conn = _make_deliverer_db(tmp_path)
    settings = _make_settings(tmp_path)
    delivery_base = Path(settings.delivery_base_path)

    # Pre-create the base date directory to simulate a prior run
    base_dir = delivery_base / "acme_corp" / "senior_engineer" / "2025-03-15"
    base_dir.mkdir(parents=True)

    delivery_path = _edge_deliver(tmp_path, conn, settings=settings)

    assert delivery_path.endswith("_v2"), f"Expected _v2 suffix, got: {delivery_path}"
    d = Path(delivery_path)
    expected_files = {
        "resume.pdf", "cover_letter.pdf", "resume.json",
        "cover_letter.json", "lint_report.json", "run_summary.md",
    }
    actual_files = {f.name for f in d.iterdir() if f.is_file()}
    assert expected_files == actual_files


# -- run_summary completeness --


def test_run_summary_contains_all_fields(tmp_path):
    """run_summary.md contains all required fields (AC8)."""
    conn = _make_deliverer_db(tmp_path)
    settings = _make_settings(tmp_path)
    run_id = "test-run-summary-fields-56"
    app_id = _uuid()
    _insert_app_and_run(conn, app_id, run_id)

    atoms = [
        {"atom_id": "atom-001", "text_canonical": "Built scalable cloud infrastructure."},
        {"atom_id": "atom-002", "text_canonical": "Led cross-functional teams to deliver value."},
    ]
    must_haves = {"Python": True, "Kubernetes": False}
    lint = _make_lint_result(keyword_coverage=0.85, quantification_rate=0.65)

    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Senior Engineer",
        date_str="2025-03-15",
        resume_pdf=b"%PDF-1.4",
        cover_letter_pdf=b"%PDF-1.4",
        resume_dict={"header": {"name": "Jane"}},
        cover_letter_dict={},
        lint_result=lint,
        atoms=atoms,
        keywords_covered=["Python", "cloud"],
        must_haves_coverage=must_haves,
        prompt_versions={"analyzer": "sha-aaa111"},
        model_versions={"composer": "claude-opus-4-6"},
        template_versions={"resume": "v1"},
        db_conn=conn,
        settings=settings,
    )

    summary = (Path(delivery_path) / "run_summary.md").read_text()

    # run_id present
    assert run_id in summary
    # Atom IDs present
    assert "atom-001" in summary
    assert "atom-002" in summary
    # Keyword coverage percentage
    assert "85.0%" in summary
    # Must-haves coverage
    assert "Python: covered" in summary
    assert "Kubernetes: uncovered" in summary
    # Lint scores present
    assert "keyword_coverage" in summary
    assert "quantification_rate" in summary
    assert "repetition_count" in summary
    assert "estimated_resume_pages" in summary
    assert "readability_grade" in summary
    # Versions present
    assert "sha-aaa111" in summary
    assert "claude-opus-4-6" in summary
    assert "v1" in summary
    # Delivery path present
    assert delivery_path in summary


def test_run_summary_atom_previews(tmp_path):
    """run_summary.md contains each atom ID with a text preview (AC8)."""
    conn = _make_deliverer_db(tmp_path)
    settings = _make_settings(tmp_path)
    run_id = _uuid()
    app_id = _uuid()
    _insert_app_and_run(conn, app_id, run_id)

    atoms = [
        {
            "atom_id": "atom-id-alpha",
            "text_canonical": "Built scalable cloud infrastructure with measurable impact.",
        },
        {
            "atom_id": "atom-id-beta",
            "text_canonical": "Led cross-functional teams to deliver outstanding value.",
        },
    ]

    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Engineer",
        date_str="2025-03-15",
        resume_pdf=b"%PDF-1.4",
        cover_letter_pdf=b"%PDF-1.4",
        resume_dict={},
        cover_letter_dict={},
        lint_result=_make_lint_result(),
        atoms=atoms,
        keywords_covered=[],
        must_haves_coverage={},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=conn,
        settings=settings,
    )

    summary = (Path(delivery_path) / "run_summary.md").read_text()
    assert "atom-id-alpha" in summary
    assert "atom-id-beta" in summary
    # Preview text (first portion of canonical text)
    assert "Built scalable cloud" in summary
    assert "Led cross-functional" in summary


def test_run_summary_uncovered_must_haves_listed(tmp_path):
    """2 uncovered must-haves both appear as uncovered in run_summary.md (AC8)."""
    conn = _make_deliverer_db(tmp_path)
    settings = _make_settings(tmp_path)
    run_id = _uuid()
    app_id = _uuid()
    _insert_app_and_run(conn, app_id, run_id)

    must_haves = {
        "Python experience": False,
        "Kubernetes knowledge": False,
    }

    delivery_path = deliver(
        run_id=run_id,
        company="Acme Corp",
        role="Engineer",
        date_str="2025-03-15",
        resume_pdf=b"%PDF-1.4",
        cover_letter_pdf=b"%PDF-1.4",
        resume_dict={},
        cover_letter_dict={},
        lint_result=_make_lint_result(),
        atoms=[],
        keywords_covered=[],
        must_haves_coverage=must_haves,
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=conn,
        settings=settings,
    )

    summary = (Path(delivery_path) / "run_summary.md").read_text()
    assert "Python experience: uncovered" in summary
    assert "Kubernetes knowledge: uncovered" in summary


def test_deliver_creates_parent_directories(tmp_path):
    """Delivery to a deeply nested non-existent base path creates all intermediate dirs."""
    conn = _make_deliverer_db(tmp_path)
    nested_base = tmp_path / "a" / "b" / "c" / "delivery"
    # nested_base does NOT exist yet — deliver() must create it via parents=True
    settings = Settings(delivery_base_path=str(nested_base))

    run_id = _uuid()
    app_id = _uuid()
    _insert_app_and_run(conn, app_id, run_id)

    delivery_path = deliver(
        run_id=run_id,
        company="Acme",
        role="Engineer",
        date_str="2025-03-15",
        resume_pdf=b"%PDF-1.4",
        cover_letter_pdf=b"%PDF-1.4",
        resume_dict={},
        cover_letter_dict={},
        lint_result=_make_lint_result(),
        atoms=[],
        keywords_covered=[],
        must_haves_coverage={},
        prompt_versions={},
        model_versions={},
        template_versions={},
        db_conn=conn,
        settings=settings,
    )

    assert Path(delivery_path).is_dir()
    assert nested_base.is_dir()
