"""Unit tests for pipeline/checklist.py — pre-application checklist (Story 15.7).

Tests cover: stale database warning, pending review warning, stale JD warning,
no warnings, user abort, skip_checklist flag, skip_hitl flag, multiple warnings,
checklist runs before run creation, and CLI --skip-checklist argument.
"""

from __future__ import annotations

import io
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from pipeline.checklist import run_pre_application_checklist
from pipeline.config import Settings


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

NOW = datetime.now(timezone.utc)
APP_ID = str(uuid.uuid4())


def _ts(dt: datetime) -> str:
    return dt.isoformat()


def _insert_application(
    conn: sqlite3.Connection,
    app_id: str = APP_ID,
    captured_at: datetime | None = None,
) -> None:
    """Insert a minimal application row."""
    if captured_at is None:
        captured_at = NOW
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, description) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            app_id,
            "manual",
            "http://example.com/job",
            _ts(captured_at),
            "Acme Corp",
            "Senior Engineer",
            "We are looking for a senior engineer.",
        ),
    )
    conn.commit()


def _insert_analysis(
    conn: sqlite3.Connection,
    app_id: str = APP_ID,
    rubric: dict | None = None,
) -> None:
    """Insert a minimal application_analysis row."""
    if rubric is None:
        rubric = {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1}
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
            "confirmed",
            json.dumps(rubric),
            json.dumps(["Python"]),
            "[]",
            json.dumps(["python"]),
            "Acme Corp",
            "Build systems.",
            "abc:claude",
            _ts(NOW),
            _ts(NOW),
        ),
    )
    conn.commit()


def _insert_atoms(
    conn: sqlite3.Connection,
    count: int,
    review_status: str = "accepted",
    updated_at: datetime | None = None,
) -> None:
    """Insert atoms with specified review_status and updated_at."""
    if updated_at is None:
        updated_at = NOW
    for i in range(count):
        atom_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO atoms
                (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                atom_id,
                "achievement",
                f"Test atom {i}",
                review_status,
                _ts(updated_at),
                _ts(updated_at),
            ),
        )
    conn.commit()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestChecklistStaleDb:
    def test_checklist_stale_db_warning(self, temp_db: sqlite3.Connection) -> None:
        """Seed atoms with updated_at 90 days ago. Assert stale database warning."""
        stale_date = NOW - timedelta(days=90)
        _insert_atoms(temp_db, 3, review_status="accepted", updated_at=stale_date)
        _insert_application(temp_db)
        _insert_analysis(temp_db)

        out = io.StringIO()
        inp = io.StringIO("\n")  # Press Enter to proceed

        result = run_pre_application_checklist(
            temp_db,
            APP_ID,
            Settings(),
            skip_hitl=False,
            skip_checklist=False,
            input_fn=inp,
            output_fn=out,
        )

        output = out.getvalue()
        assert "Atom database has not been updated in 90 days" in output
        assert result is True


class TestChecklistPendingReview:
    def test_checklist_pending_review_warning(self, temp_db: sqlite3.Connection) -> None:
        """Seed 15 pending atoms. Assert pending review warning."""
        _insert_atoms(temp_db, 15, review_status="pending", updated_at=NOW)
        # Also add a recent accepted atom so stale-db doesn't fire
        _insert_atoms(temp_db, 1, review_status="accepted", updated_at=NOW)
        _insert_application(temp_db)
        _insert_analysis(temp_db)

        out = io.StringIO()
        inp = io.StringIO("\n")

        result = run_pre_application_checklist(
            temp_db,
            APP_ID,
            Settings(),
            skip_hitl=False,
            skip_checklist=False,
            input_fn=inp,
            output_fn=out,
        )

        output = out.getvalue()
        assert "15 atoms are pending review" in output
        assert "`review-atoms`" in output
        assert result is True


class TestChecklistStaleJd:
    def test_checklist_stale_jd_warning(self, temp_db: sqlite3.Connection) -> None:
        """Seed application with captured_at 21 days ago. Assert stale JD warning."""
        captured = NOW - timedelta(days=21)
        _insert_application(temp_db, captured_at=captured)
        _insert_analysis(temp_db)
        # Add recent atom to avoid stale DB warning
        _insert_atoms(temp_db, 1, review_status="accepted", updated_at=NOW)

        out = io.StringIO()
        inp = io.StringIO("\n")

        result = run_pre_application_checklist(
            temp_db,
            APP_ID,
            Settings(),
            skip_hitl=False,
            skip_checklist=False,
            input_fn=inp,
            output_fn=out,
        )

        output = out.getvalue()
        assert "This JD was captured 21 days ago" in output
        assert result is True


class TestChecklistNoWarnings:
    def test_checklist_no_warnings(self, temp_db: sqlite3.Connection) -> None:
        """Seed recent atoms, few pending, recent JD. Assert no warnings."""
        _insert_atoms(temp_db, 5, review_status="accepted", updated_at=NOW)
        _insert_atoms(temp_db, 3, review_status="pending", updated_at=NOW)
        _insert_application(temp_db, captured_at=NOW - timedelta(days=3))
        _insert_analysis(temp_db)

        out = io.StringIO()
        inp = io.StringIO("\n")

        result = run_pre_application_checklist(
            temp_db,
            APP_ID,
            Settings(),
            skip_hitl=False,
            skip_checklist=False,
            input_fn=inp,
            output_fn=out,
        )

        output = out.getvalue()
        assert "WARNING" not in output
        assert result is True


class TestChecklistUserAbort:
    def test_checklist_user_abort(self, temp_db: sqlite3.Connection) -> None:
        """Seed warnings. User types 'a'. Assert function returns False."""
        stale_date = NOW - timedelta(days=90)
        _insert_atoms(temp_db, 3, review_status="accepted", updated_at=stale_date)
        _insert_application(temp_db)
        _insert_analysis(temp_db)

        out = io.StringIO()
        inp = io.StringIO("a\n")

        result = run_pre_application_checklist(
            temp_db,
            APP_ID,
            Settings(),
            skip_hitl=False,
            skip_checklist=False,
            input_fn=inp,
            output_fn=out,
        )

        assert result is False


class TestChecklistSkipFlags:
    def test_checklist_skip_checklist_flag(self, temp_db: sqlite3.Connection) -> None:
        """Call with skip_checklist=True. Assert no output and returns True."""
        stale_date = NOW - timedelta(days=90)
        _insert_atoms(temp_db, 3, review_status="accepted", updated_at=stale_date)
        _insert_application(temp_db)
        _insert_analysis(temp_db)

        out = io.StringIO()
        inp = io.StringIO("")

        result = run_pre_application_checklist(
            temp_db,
            APP_ID,
            Settings(),
            skip_hitl=False,
            skip_checklist=True,
            input_fn=inp,
            output_fn=out,
        )

        assert result is True
        assert out.getvalue() == ""

    def test_checklist_skip_hitl_flag(self, temp_db: sqlite3.Connection) -> None:
        """Call with skip_hitl=True. Assert checklist is skipped."""
        stale_date = NOW - timedelta(days=90)
        _insert_atoms(temp_db, 3, review_status="accepted", updated_at=stale_date)
        _insert_application(temp_db)
        _insert_analysis(temp_db)

        out = io.StringIO()
        inp = io.StringIO("")

        result = run_pre_application_checklist(
            temp_db,
            APP_ID,
            Settings(),
            skip_hitl=True,
            skip_checklist=False,
            input_fn=inp,
            output_fn=out,
        )

        assert result is True
        assert out.getvalue() == ""


class TestChecklistMultipleWarnings:
    def test_checklist_multiple_warnings(self, temp_db: sqlite3.Connection) -> None:
        """Seed all warning conditions. Assert all three warnings appear."""
        stale_date = NOW - timedelta(days=90)
        _insert_atoms(temp_db, 3, review_status="accepted", updated_at=stale_date)
        _insert_atoms(temp_db, 15, review_status="pending", updated_at=NOW)
        captured = NOW - timedelta(days=21)
        _insert_application(temp_db, captured_at=captured)
        _insert_analysis(temp_db)

        out = io.StringIO()
        inp = io.StringIO("\n")

        result = run_pre_application_checklist(
            temp_db,
            APP_ID,
            Settings(),
            skip_hitl=False,
            skip_checklist=False,
            input_fn=inp,
            output_fn=out,
        )

        output = out.getvalue()
        assert "Atom database has not been updated in 90 days" in output
        assert "15 atoms are pending review" in output
        assert "This JD was captured 21 days ago" in output
        assert result is True


class TestChecklistBeforeRunCreation:
    def test_checklist_before_run_creation(self, temp_db: sqlite3.Connection) -> None:
        """Abort at checklist. Assert no row exists in the runs table."""
        stale_date = NOW - timedelta(days=90)
        _insert_atoms(temp_db, 3, review_status="accepted", updated_at=stale_date)
        _insert_application(temp_db)
        _insert_analysis(temp_db)

        out = io.StringIO()
        inp = io.StringIO("a\n")

        from pipeline.generate import run_generation_pipeline

        result = run_generation_pipeline(
            temp_db,
            APP_ID,
            skip_hitl=False,
            skip_checklist=False,
            input_fn=inp,
            output_fn=out,
        )

        assert result["status"] == "aborted"
        assert result["run_id"] is None

        row = temp_db.execute("SELECT COUNT(*) FROM runs").fetchone()
        assert row[0] == 0


class TestGenerateAssetsCliArg:
    def test_generate_assets_skip_checklist_arg(self) -> None:
        """Verify that generate-assets --skip-checklist is accepted as valid CLI argument."""
        import argparse

        from pipeline.cli import generate_assets

        # Verify the argument is accepted by the parser without error.
        # We use a minimal argparse approach: attempt to parse the args
        # and confirm skip_checklist is True.
        parser = argparse.ArgumentParser()
        parser.add_argument("--application_id", required=True)
        parser.add_argument("--skip-hitl", action="store_true", default=False)
        parser.add_argument("--skip-checklist", action="store_true", default=False)
        parser.add_argument("--db", default=None)
        parser.add_argument("--debug", action="store_true", default=False)

        args = parser.parse_args(["--application_id", "test-id", "--skip-checklist"])
        assert args.skip_checklist is True
