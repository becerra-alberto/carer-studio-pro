"""Unit tests for Story 17.1 — Application Outcome Recording + Feedback Capture.

Covers all acceptance criteria:
  AC1: Feedback recorded on status update (feedback_text, feedback_source, application_id)
  AC2: Feedback source defaults to 'other' when omitted
  AC3: Feedback source validated against CHECK constraint values
  AC4: --feedback without --status is rejected
  AC5: Status update without feedback still works (no feedback row)
  AC6: Feedback queryable by application_id
  AC7: Transaction atomicity — feedback failure rolls back status + history
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone

import pytest

from pipeline.cli import _record_status_update, update_status_cli


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _uuid() -> str:
    return str(uuid.uuid4())


def _insert_application(conn: sqlite3.Connection, status: str, **kwargs) -> str:
    """Insert a minimal application row and return its application_id."""
    app_id = kwargs.get("application_id", _uuid())
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            app_id,
            kwargs.get("source", "manual"),
            kwargs.get("source_url", "https://example.com/job"),
            kwargs.get("captured_at", "2026-02-23T10:00:00Z"),
            kwargs.get("company", "Acme Corp"),
            kwargs.get("job_title", "Senior Engineer"),
            status,
        ),
    )
    conn.commit()
    return app_id


def _get_feedback_rows(conn: sqlite3.Connection, application_id: str) -> list[dict]:
    """Return all feedback rows for an application as dicts."""
    rows = conn.execute(
        "SELECT feedback_id, application_id, feedback_text, feedback_source, recorded_at "
        "FROM application_feedback WHERE application_id = ?",
        (application_id,),
    ).fetchall()
    keys = ("feedback_id", "application_id", "feedback_text", "feedback_source", "recorded_at")
    return [dict(zip(keys, row)) for row in rows]


def _get_history_rows(conn: sqlite3.Connection, application_id: str) -> list[dict]:
    """Return all history rows for an application as dicts."""
    rows = conn.execute(
        "SELECT old_status, new_status, changed_at, changed_by, note "
        "FROM application_status_history WHERE application_id = ?",
        (application_id,),
    ).fetchall()
    keys = ("old_status", "new_status", "changed_at", "changed_by", "note")
    return [dict(zip(keys, row)) for row in rows]


# ---------------------------------------------------------------------------
# AC1: Feedback recorded on status update
# ---------------------------------------------------------------------------


def test_feedback_recorded_on_status_update(temp_db):
    """AC1: _record_status_update inserts correct feedback_text, feedback_source,
    and application_id into application_feedback."""
    app_id = _insert_application(temp_db, "applied")

    _record_status_update(
        temp_db,
        app_id,
        "rejected",
        "applied",
        feedback="They wanted more cloud-native experience",
        feedback_source="recruiter",
    )

    # Status updated
    row = temp_db.execute(
        "SELECT status FROM applications WHERE application_id = ?", (app_id,)
    ).fetchone()
    assert row[0] == "rejected"

    # History recorded
    history = _get_history_rows(temp_db, app_id)
    assert len(history) == 1
    assert history[0]["old_status"] == "applied"
    assert history[0]["new_status"] == "rejected"

    # Feedback recorded
    feedback = _get_feedback_rows(temp_db, app_id)
    assert len(feedback) == 1
    assert feedback[0]["feedback_text"] == "They wanted more cloud-native experience"
    assert feedback[0]["feedback_source"] == "recruiter"
    assert feedback[0]["application_id"] == app_id


# ---------------------------------------------------------------------------
# AC2: Feedback source defaults to 'other'
# ---------------------------------------------------------------------------


def test_feedback_source_defaults_to_other(temp_db):
    """AC2: When feedback_source is omitted, it defaults to 'other'."""
    app_id = _insert_application(temp_db, "interviewing")

    _record_status_update(
        temp_db,
        app_id,
        "rejected",
        "interviewing",
        feedback="No follow-up after final round",
        # feedback_source omitted → defaults to 'other'
    )

    feedback = _get_feedback_rows(temp_db, app_id)
    assert len(feedback) == 1
    assert feedback[0]["feedback_source"] == "other"


# ---------------------------------------------------------------------------
# AC3: Feedback source validated (via CLI)
# ---------------------------------------------------------------------------


def test_feedback_source_validated(tmp_path):
    """AC3: update_status_cli rejects invalid --feedback-source with exit code 2
    and an error message listing valid sources."""
    db_path = str(tmp_path / "test.db")

    with pytest.raises(SystemExit) as exc_info:
        update_status_cli([
            "--application-id", "app-3",
            "--status", "rejected",
            "--feedback", "Some feedback",
            "--feedback-source", "invalid_source",
            "--db", db_path,
        ])

    assert exc_info.value.code == 2


# ---------------------------------------------------------------------------
# AC4: --feedback without --status is rejected
# ---------------------------------------------------------------------------


def test_feedback_without_status_rejected(tmp_path):
    """AC4: update_status_cli exits with error when --feedback is given without --status."""
    db_path = str(tmp_path / "test.db")

    with pytest.raises(SystemExit) as exc_info:
        update_status_cli([
            "--application-id", "app-1",
            "--feedback", "Some feedback",
            "--db", db_path,
        ])

    # argparse exits with code 2 for missing/invalid argument
    assert exc_info.value.code == 2


# ---------------------------------------------------------------------------
# AC5: Status update without feedback — no feedback row created
# ---------------------------------------------------------------------------


def test_status_update_without_feedback(temp_db, tmp_path):
    """AC5: Status update with no --feedback produces no application_feedback row."""
    db_path = str(tmp_path / "test.db")

    # Use the helper directly (avoids needing a real DB path via CLI)
    app_id = _insert_application(temp_db, "applied")

    _record_status_update(
        temp_db,
        app_id,
        "interviewing",
        "applied",
        # no feedback
    )

    # Status updated
    row = temp_db.execute(
        "SELECT status FROM applications WHERE application_id = ?", (app_id,)
    ).fetchone()
    assert row[0] == "interviewing"

    # History recorded
    history = _get_history_rows(temp_db, app_id)
    assert len(history) == 1

    # No feedback row
    feedback = _get_feedback_rows(temp_db, app_id)
    assert len(feedback) == 0


# ---------------------------------------------------------------------------
# Feedback has UUID and ISO timestamp
# ---------------------------------------------------------------------------


def test_feedback_has_uuid_and_timestamp(temp_db):
    """Verify feedback_id is a valid UUID and recorded_at is a valid ISO timestamp."""
    app_id = _insert_application(temp_db, "applied")

    _record_status_update(
        temp_db,
        app_id,
        "rejected",
        "applied",
        feedback="Great interview but no headcount",
        feedback_source="interviewer",
    )

    feedback = _get_feedback_rows(temp_db, app_id)
    assert len(feedback) == 1

    # feedback_id must be a valid UUID
    try:
        uuid.UUID(feedback[0]["feedback_id"])
    except ValueError:
        pytest.fail(f"feedback_id is not a valid UUID: {feedback[0]['feedback_id']!r}")

    # recorded_at must be parseable as an ISO timestamp
    ts = feedback[0]["recorded_at"]
    try:
        # Support both UTC-offset and Z-suffix formats
        datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        pytest.fail(f"recorded_at is not a valid ISO timestamp: {ts!r}")


# ---------------------------------------------------------------------------
# Multiple feedback per application
# ---------------------------------------------------------------------------


def test_multiple_feedback_per_application(temp_db):
    """Record feedback on two separate status transitions and verify both rows exist."""
    app_id = _insert_application(temp_db, "applied")

    _record_status_update(
        temp_db,
        app_id,
        "interviewing",
        "applied",
        feedback="Phone screen went well",
        feedback_source="recruiter",
    )
    _record_status_update(
        temp_db,
        app_id,
        "rejected",
        "interviewing",
        feedback="Candidate lacked systems design depth",
        feedback_source="interviewer",
    )

    feedback = _get_feedback_rows(temp_db, app_id)
    assert len(feedback) == 2

    sources = {row["feedback_source"] for row in feedback}
    assert sources == {"recruiter", "interviewer"}

    texts = {row["feedback_text"] for row in feedback}
    assert "Phone screen went well" in texts
    assert "Candidate lacked systems design depth" in texts


# ---------------------------------------------------------------------------
# AC6: Feedback queryable by application_id
# ---------------------------------------------------------------------------


def test_feedback_queryable_by_application(temp_db):
    """AC6: feedback rows for different applications don't cross-contaminate."""
    app_id_1 = _insert_application(temp_db, "applied")
    app_id_2 = _insert_application(temp_db, "applied")

    _record_status_update(
        temp_db,
        app_id_1,
        "rejected",
        "applied",
        feedback="Overqualified",
        feedback_source="recruiter",
    )
    _record_status_update(
        temp_db,
        app_id_2,
        "rejected",
        "applied",
        feedback="Wrong timezone",
        feedback_source="other",
    )

    rows_1 = _get_feedback_rows(temp_db, app_id_1)
    rows_2 = _get_feedback_rows(temp_db, app_id_2)

    assert len(rows_1) == 1
    assert rows_1[0]["feedback_text"] == "Overqualified"
    assert rows_1[0]["application_id"] == app_id_1

    assert len(rows_2) == 1
    assert rows_2[0]["feedback_text"] == "Wrong timezone"
    assert rows_2[0]["application_id"] == app_id_2


# ---------------------------------------------------------------------------
# AC7: Transaction atomicity
# ---------------------------------------------------------------------------


def test_transaction_atomicity(temp_db):
    """AC7: When feedback insertion fails, the status update and history record
    are also rolled back; application remains in original status."""
    app_id = _insert_application(temp_db, "applied")

    # Drop application_feedback to force an OperationalError on INSERT
    temp_db.execute("DROP TABLE IF EXISTS application_feedback")
    temp_db.commit()

    with pytest.raises(Exception):
        _record_status_update(
            temp_db,
            app_id,
            "rejected",
            "applied",
            feedback="Some feedback that triggers rollback",
            feedback_source="recruiter",
        )

    # Status must still be 'applied' (rollback occurred)
    row = temp_db.execute(
        "SELECT status FROM applications WHERE application_id = ?", (app_id,)
    ).fetchone()
    assert row[0] == "applied", f"Expected 'applied' but got {row[0]!r}"

    # No history record (rolled back)
    history_count = temp_db.execute(
        "SELECT COUNT(*) FROM application_status_history WHERE application_id = ?",
        (app_id,),
    ).fetchone()[0]
    assert history_count == 0, f"Expected 0 history rows but got {history_count}"


# ---------------------------------------------------------------------------
# CLI integration tests
# ---------------------------------------------------------------------------


def test_cli_update_status_help_exits_zero():
    """update-status --help exits with code 0."""
    with pytest.raises(SystemExit) as exc_info:
        update_status_cli(["--help"])
    assert exc_info.value.code == 0


def test_cli_update_status_requires_application_id(tmp_path):
    """update-status without --application-id exits with code 2."""
    db_path = str(tmp_path / "test.db")
    with pytest.raises(SystemExit) as exc_info:
        update_status_cli(["--status", "rejected", "--db", db_path])
    assert exc_info.value.code == 2
