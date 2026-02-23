"""Tests for pipeline.status — status transitions, validation, and history tracking."""

from __future__ import annotations

import uuid

import pytest

from pipeline.status import VALID_TRANSITIONS, update_application_status, validate_transition


def _insert_application(conn, status: str = "captured") -> str:
    """Insert a minimal application row and return its ID."""
    app_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO applications (application_id, source, source_url, captured_at, "
        "company, job_title, description, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (app_id, "manual", "https://example.com", "2026-01-01T00:00:00Z",
         "Acme Corp", "Engineer", "Job description text", status),
    )
    conn.commit()
    return app_id


def test_valid_transitions_captured(temp_db):
    """Captured -> drafted succeeds and records history."""
    app_id = _insert_application(temp_db, "captured")

    result = update_application_status(temp_db, app_id, "drafted")

    assert result["old_status"] == "captured"
    assert result["new_status"] == "drafted"

    # Verify DB state
    row = temp_db.execute(
        "SELECT status FROM applications WHERE application_id = ?", (app_id,)
    ).fetchone()
    assert row[0] == "drafted"

    history = temp_db.execute(
        "SELECT old_status, new_status, changed_by FROM application_status_history "
        "WHERE application_id = ?",
        (app_id,),
    ).fetchone()
    assert history[0] == "captured"
    assert history[1] == "drafted"
    assert history[2] == "user"


def test_valid_transitions_applied_to_interviewing(temp_db):
    """Applied -> interviewing succeeds and records history."""
    app_id = _insert_application(temp_db, "applied")

    result = update_application_status(temp_db, app_id, "interviewing")

    assert result["old_status"] == "applied"
    assert result["new_status"] == "interviewing"

    row = temp_db.execute(
        "SELECT status FROM applications WHERE application_id = ?", (app_id,)
    ).fetchone()
    assert row[0] == "interviewing"


def test_valid_transitions_interviewing_to_offer(temp_db):
    """Interviewing -> offer succeeds."""
    app_id = _insert_application(temp_db, "interviewing")

    result = update_application_status(temp_db, app_id, "offer")

    assert result["old_status"] == "interviewing"
    assert result["new_status"] == "offer"


def test_invalid_transition_terminal(temp_db):
    """Offer -> captured is rejected with 'terminal' in the error message."""
    app_id = _insert_application(temp_db, "offer")

    with pytest.raises(ValueError, match="terminal"):
        update_application_status(temp_db, app_id, "captured")


def test_invalid_transition_wrong_direction(temp_db):
    """Drafted -> captured is rejected with valid transitions listed."""
    app_id = _insert_application(temp_db, "drafted")

    with pytest.raises(ValueError, match="Valid transitions from 'drafted'"):
        update_application_status(temp_db, app_id, "captured")


def test_note_recorded(temp_db):
    """Note is stored in the history row."""
    app_id = _insert_application(temp_db, "captured")

    update_application_status(temp_db, app_id, "drafted", note="Test note")

    history = temp_db.execute(
        "SELECT note FROM application_status_history WHERE application_id = ?",
        (app_id,),
    ).fetchone()
    assert history[0] == "Test note"


def test_nonexistent_application(temp_db):
    """Non-existent application ID raises ValueError with 'not found'."""
    with pytest.raises(ValueError, match="not found"):
        update_application_status(temp_db, "nonexistent", "drafted")


def test_validate_transition_pure_function():
    """validate_transition returns True/False without side effects."""
    assert validate_transition("captured", "drafted") is True
    assert validate_transition("offer", "captured") is False


def test_all_valid_transitions_exhaustive():
    """Every valid transition is accepted; every invalid transition is rejected."""
    all_statuses = list(VALID_TRANSITIONS.keys())

    for current, allowed in VALID_TRANSITIONS.items():
        for target in allowed:
            assert validate_transition(current, target) is True, (
                f"{current} -> {target} should be valid"
            )
        for target in all_statuses:
            if target not in allowed:
                assert validate_transition(current, target) is False, (
                    f"{current} -> {target} should be invalid"
                )


def test_update_status_cli_entry_point():
    """update_status_cli exists in pipeline.cli and is callable."""
    from pipeline.cli import update_status_cli

    assert callable(update_status_cli)


def test_transaction_atomicity(temp_db):
    """If the history INSERT fails, the status UPDATE is rolled back."""
    app_id = _insert_application(temp_db, "captured")

    # Drop the history table to force the INSERT to fail
    temp_db.execute("DROP TABLE application_status_history")
    temp_db.commit()

    with pytest.raises(Exception):
        update_application_status(temp_db, app_id, "drafted")

    # Status should NOT have changed
    row = temp_db.execute(
        "SELECT status FROM applications WHERE application_id = ?", (app_id,)
    ).fetchone()
    assert row[0] == "captured"
