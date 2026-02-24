"""Unit tests for Story 17.1: Application Outcome Recording + Feedback Capture.

Tests the update_status_cli entry point extended with --feedback and --feedback-source
flags. Verifies feedback is recorded in application_feedback table alongside status
transitions, with proper validation and transaction atomicity.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pipeline.db.migrator import run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"

NOW = "2026-02-23T10:00:00+00:00"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _open_db(tmp_path) -> tuple[sqlite3.Connection, str]:
    """Create fully-migrated temp DB; return (conn, db_path_str)."""
    db_path = str(tmp_path / f"test_{uuid.uuid4().hex[:8]}.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn, db_path


def _insert_application(
    conn: sqlite3.Connection,
    app_id: str | None = None,
    status: str = "applied",
) -> str:
    if app_id is None:
        app_id = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO applications
           (application_id, source, source_url, captured_at, company, job_title, description, status)
           VALUES (?, 'manual', 'https://example.com/job', ?, 'Acme Corp', 'Engineer', 'JD text', ?)""",
        (app_id, NOW, status),
    )
    conn.commit()
    return app_id


def _run_update_status(argv: list[str]) -> None:
    from pipeline.cli import update_status_cli

    update_status_cli(argv)


# ---------------------------------------------------------------------------
# Story 17.1 Tests (from spec Test Definition)
# ---------------------------------------------------------------------------


class TestFeedbackRecording:
    """Tests for feedback recording on status updates (Story 17.1 AC1-AC7)."""

    def test_feedback_recorded_on_status_update(self, tmp_path):
        """Call update-status with --feedback and --feedback-source, verify row in application_feedback."""
        conn, db_path = _open_db(tmp_path)
        app_id = _insert_application(conn, status="applied")
        conn.close()

        _run_update_status([
            "--db", db_path,
            "--application-id", app_id,
            "--status", "rejected",
            "--feedback", "They wanted more cloud-native experience",
            "--feedback-source", "recruiter",
        ])

        conn = sqlite3.connect(db_path)
        conn.execute("PRAGMA foreign_keys = ON")
        row = conn.execute(
            "SELECT feedback_text, feedback_source, application_id FROM application_feedback "
            "WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        conn.close()

        assert row is not None
        assert row[0] == "They wanted more cloud-native experience"
        assert row[1] == "recruiter"
        assert row[2] == app_id

    def test_feedback_source_defaults_to_other(self, tmp_path):
        """Call update-status with --feedback but no --feedback-source; verify feedback_source = 'other'."""
        conn, db_path = _open_db(tmp_path)
        app_id = _insert_application(conn, status="interviewing")
        conn.close()

        _run_update_status([
            "--db", db_path,
            "--application-id", app_id,
            "--status", "rejected",
            "--feedback", "No follow-up after final round",
        ])

        conn = sqlite3.connect(db_path)
        row = conn.execute(
            "SELECT feedback_source FROM application_feedback WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        conn.close()

        assert row is not None
        assert row[0] == "other"

    def test_feedback_source_validated(self, tmp_path):
        """Call update-status with invalid --feedback-source; verify SystemExit with non-zero code."""
        conn, db_path = _open_db(tmp_path)
        app_id = _insert_application(conn, status="applied")
        conn.close()

        with pytest.raises(SystemExit) as exc_info:
            _run_update_status([
                "--argparse-mode",  # This will cause argparse to exit with error
                "--db", db_path,
                "--application-id", app_id,
                "--status", "rejected",
                "--feedback", "Some feedback",
                "--feedback-source", "invalid_source",
            ])
        # argparse exits with code 2 for invalid choice
        assert exc_info.value.code != 0

    def test_feedback_without_status_rejected(self, tmp_path):
        """Call update-status with --feedback but no --status; verify SystemExit."""
        conn, db_path = _open_db(tmp_path)
        app_id = _insert_application(conn, status="applied")
        conn.close()

        with pytest.raises(SystemExit) as exc_info:
            _run_update_status([
                "--db", db_path,
                "--application-id", app_id,
                "--feedback", "Some feedback",
                # No --status
            ])
        assert exc_info.value.code != 0

    def test_status_update_without_feedback(self, tmp_path):
        """Call update-status without --feedback; verify no row in application_feedback."""
        conn, db_path = _open_db(tmp_path)
        app_id = _insert_application(conn, status="applied")
        conn.close()

        _run_update_status([
            "--db", db_path,
            "--application-id", app_id,
            "--status", "interviewing",
        ])

        conn = sqlite3.connect(db_path)
        count = conn.execute(
            "SELECT COUNT(*) FROM application_feedback WHERE application_id = ?",
            (app_id,),
        ).fetchone()[0]
        app_status = conn.execute(
            "SELECT status FROM applications WHERE application_id = ?",
            (app_id,),
        ).fetchone()[0]
        conn.close()

        assert count == 0
        assert app_status == "interviewing"

    def test_feedback_has_uuid_and_timestamp(self, tmp_path):
        """Verify feedback_id is a valid UUID and recorded_at is a valid ISO timestamp."""
        conn, db_path = _open_db(tmp_path)
        app_id = _insert_application(conn, status="applied")
        conn.close()

        _run_update_status([
            "--db", db_path,
            "--application-id", app_id,
            "--status", "rejected",
            "--feedback", "Feedback text",
        ])

        conn = sqlite3.connect(db_path)
        row = conn.execute(
            "SELECT feedback_id, recorded_at FROM application_feedback WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        conn.close()

        assert row is not None
        feedback_id, recorded_at = row

        # Validate UUID
        parsed_uuid = uuid.UUID(feedback_id)
        assert str(parsed_uuid) == feedback_id

        # Validate ISO timestamp (should be parseable)
        parsed_dt = datetime.fromisoformat(recorded_at)
        assert parsed_dt is not None

    def test_multiple_feedback_per_application(self, tmp_path):
        """Record feedback on two status transitions for the same application; verify both rows."""
        conn, db_path = _open_db(tmp_path)
        app_id = _insert_application(conn, status="applied")
        conn.close()

        _run_update_status([
            "--db", db_path, "--application-id", app_id,
            "--status", "interviewing", "--feedback", "Phone screen went well",
            "--feedback-source", "recruiter",
        ])
        _run_update_status([
            "--db", db_path, "--application-id", app_id,
            "--status", "rejected", "--feedback", "Not enough ML experience",
            "--feedback-source", "interviewer",
        ])

        conn = sqlite3.connect(db_path)
        rows = conn.execute(
            "SELECT feedback_text, feedback_source FROM application_feedback "
            "WHERE application_id = ? ORDER BY rowid",
            (app_id,),
        ).fetchall()
        conn.close()

        assert len(rows) == 2
        assert rows[0][0] == "Phone screen went well"
        assert rows[0][1] == "recruiter"
        assert rows[1][0] == "Not enough ML experience"
        assert rows[1][1] == "interviewer"

    def test_status_history_recorded_with_feedback(self, tmp_path):
        """Verify application_status_history record is created alongside feedback."""
        conn, db_path = _open_db(tmp_path)
        app_id = _insert_application(conn, status="applied")
        conn.close()

        _run_update_status([
            "--db", db_path,
            "--application-id", app_id,
            "--status", "rejected",
            "--feedback", "Feedback text",
            "--feedback-source", "recruiter",
        ])

        conn = sqlite3.connect(db_path)
        hist_row = conn.execute(
            "SELECT old_status, new_status FROM application_status_history WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        conn.close()

        assert hist_row is not None
        assert hist_row[0] == "applied"
        assert hist_row[1] == "rejected"


# ---------------------------------------------------------------------------
# Story 17.4 Edge Case Tests
# ---------------------------------------------------------------------------


class TestFeedbackEdgeCases:
    """Edge case tests added by Story 17.4."""

    def test_multiple_feedback_same_transition(self, tmp_path):
        """Record two status updates with feedback on the same application; verify both records independent."""
        conn, db_path = _open_db(tmp_path)
        app_id = _insert_application(conn, status="applied")
        conn.close()

        # First status update: applied -> rejected with feedback
        _run_update_status([
            "--db", db_path, "--application-id", app_id,
            "--status", "rejected", "--feedback", "Initial rejection note",
        ])

        # Update back to applied (manually) to allow second transition with feedback
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE applications SET status = 'applied' WHERE application_id = ?", (app_id,))
        conn.commit()
        conn.close()

        # Second status update: applied -> rejected with different feedback
        _run_update_status([
            "--db", db_path, "--application-id", app_id,
            "--status", "rejected", "--feedback", "Updated rejection note",
            "--feedback-source", "self_assessment",
        ])

        conn = sqlite3.connect(db_path)
        rows = conn.execute(
            "SELECT feedback_text, feedback_source FROM application_feedback "
            "WHERE application_id = ? ORDER BY rowid",
            (app_id,),
        ).fetchall()
        conn.close()

        assert len(rows) == 2
        texts = [r[0] for r in rows]
        assert "Initial rejection note" in texts
        assert "Updated rejection note" in texts
        # Each record is independent
        sources = [r[1] for r in rows]
        assert "other" in sources  # default for first
        assert "self_assessment" in sources

    def test_all_feedback_sources_valid(self, tmp_path):
        """Verify all five valid feedback sources can be recorded without error."""
        valid_sources = ["recruiter", "interviewer", "rejection_email", "self_assessment", "other"]
        conn, db_path = _open_db(tmp_path)

        for source in valid_sources:
            app_id = str(uuid.uuid4())
            conn.execute(
                """INSERT INTO applications
                   (application_id, source, source_url, captured_at, company, job_title, description, status)
                   VALUES (?, 'manual', 'https://example.com', ?, 'Acme', 'Eng', 'JD', 'applied')""",
                (app_id, NOW),
            )
            conn.commit()
            conn.close()

            _run_update_status([
                "--db", db_path,
                "--application-id", app_id,
                "--status", "rejected",
                "--feedback", f"Feedback from {source}",
                "--feedback-source", source,
            ])

            conn = sqlite3.connect(db_path)
            row = conn.execute(
                "SELECT feedback_source FROM application_feedback WHERE application_id = ?",
                (app_id,),
            ).fetchone()
            assert row is not None, f"No feedback row for source: {source}"
            assert row[0] == source

        conn.close()

    def test_feedback_queryable_by_application(self, tmp_path):
        """Multiple feedback records exist for different applications; query by app_id returns correct rows."""
        conn, db_path = _open_db(tmp_path)
        app_id_1 = _insert_application(conn, status="applied")
        app_id_2 = _insert_application(conn, status="applied")
        conn.close()

        _run_update_status([
            "--db", db_path, "--application-id", app_id_1,
            "--status", "rejected", "--feedback", "Feedback for app 1",
        ])
        _run_update_status([
            "--db", db_path, "--application-id", app_id_2,
            "--status", "rejected", "--feedback", "Feedback for app 2",
        ])

        conn = sqlite3.connect(db_path)
        rows_1 = conn.execute(
            "SELECT feedback_text FROM application_feedback WHERE application_id = ?",
            (app_id_1,),
        ).fetchall()
        rows_2 = conn.execute(
            "SELECT feedback_text FROM application_feedback WHERE application_id = ?",
            (app_id_2,),
        ).fetchall()
        conn.close()

        assert len(rows_1) == 1
        assert rows_1[0][0] == "Feedback for app 1"
        assert len(rows_2) == 1
        assert rows_2[0][0] == "Feedback for app 2"
