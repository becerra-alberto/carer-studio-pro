"""Unit tests for atom operations — Module K lifecycle tests (Story 16.5).

Tests cover: atom health report with manual atoms, edit-then-health,
retire-then-health, and full add/edit/retire lifecycle.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import pytest

from pipeline.atom_ops import add_atom, atom_health_report, edit_atom, retire_atom


NOW = "2026-02-22T10:00:00+00:00"


def _add_retirement_columns(conn: sqlite3.Connection) -> None:
    """Add retirement columns to atoms table for testing.

    These columns are added by migration 012 (Story 13.2) which may not
    yet exist in this branch. This helper ensures tests can exercise
    retirement functionality regardless.
    """
    try:
        conn.execute(
            "ALTER TABLE atoms ADD COLUMN retirement_status TEXT "
            "CHECK (retirement_status IS NULL OR retirement_status = 'retired')"
        )
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        conn.execute(
            "ALTER TABLE atoms ADD COLUMN retirement_reason TEXT"
        )
    except sqlite3.OperationalError:
        pass  # Column already exists
    conn.commit()


def _accept_atom(conn: sqlite3.Connection, atom_id: str) -> None:
    """Set atom review_status to accepted."""
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "UPDATE atoms SET review_status = 'accepted', updated_at = ? WHERE atom_id = ?",
        (now, atom_id),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# test_atom_health_with_manual_atoms
# ---------------------------------------------------------------------------


def test_atom_health_with_manual_atoms(temp_db):
    """Manual atoms counted correctly in health report pending_count and metrics."""
    a1 = add_atom(temp_db, "achievement", "Led team of 5 engineers")
    a2 = add_atom(temp_db, "project", "Built data pipeline")
    a3 = add_atom(temp_db, "skill_evidence", "Python expert")

    # Accept a1 and a2, leave a3 pending
    _accept_atom(temp_db, a1)
    _accept_atom(temp_db, a2)

    report = atom_health_report(temp_db)

    assert report["pending_count"] == 1  # a3 is still pending
    assert report["last_created_at"] is not None
    assert report["last_updated_at"] is not None
    # Both accepted atoms have no metrics → unquantified
    assert report["unquantified_count"] == 2
    # Both accepted atoms have never been selected
    assert report["zero_selection_count"] == 2


# ---------------------------------------------------------------------------
# test_edit_then_health
# ---------------------------------------------------------------------------


def test_edit_then_health(temp_db):
    """Edited atom remains accepted with updated text in health report."""
    atom_id = add_atom(temp_db, "achievement", "Original text")
    _accept_atom(temp_db, atom_id)

    # Edit the atom
    edit_atom(temp_db, atom_id, {"text_canonical": "Updated text"})

    # Verify still accepted with new text
    row = temp_db.execute(
        "SELECT review_status, text_canonical, updated_at FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "accepted"
    assert row[1] == "Updated text"
    assert row[2] is not None

    report = atom_health_report(temp_db)
    assert report["pending_count"] == 0
    # Still accepted → counted in unquantified (no metrics)
    assert report["unquantified_count"] == 1


# ---------------------------------------------------------------------------
# test_retire_then_health
# ---------------------------------------------------------------------------


def test_retire_then_health(temp_db):
    """Retired atom appears in retired_count, not in zero_selection_count."""
    _add_retirement_columns(temp_db)

    atom_id = add_atom(temp_db, "achievement", "Old achievement")
    _accept_atom(temp_db, atom_id)
    retire_atom(temp_db, atom_id, reason="No longer relevant")

    report = atom_health_report(temp_db)
    assert report["retired_count"] == 1
    # Retired atoms should NOT be in zero_selection_count
    assert report["zero_selection_count"] == 0


# ---------------------------------------------------------------------------
# test_full_lifecycle_add_edit_retire
# ---------------------------------------------------------------------------


def test_full_lifecycle_add_edit_retire(temp_db):
    """Complete atom lifecycle: add → accept → edit → retire."""
    _add_retirement_columns(temp_db)

    # Step 1: Add
    atom_id = add_atom(temp_db, "achievement", "Initial text")
    row = temp_db.execute(
        "SELECT review_status, atom_type, text_canonical FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "pending"
    assert row[1] == "achievement"
    assert row[2] == "Initial text"

    # Step 2: Accept (simulate review)
    _accept_atom(temp_db, atom_id)
    row = temp_db.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "accepted"

    # Step 3: Edit
    edit_atom(temp_db, atom_id, {"text_canonical": "Revised text"})
    row = temp_db.execute(
        "SELECT text_canonical FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "Revised text"

    # Step 4: Retire
    retire_atom(temp_db, atom_id, reason="Outdated")
    row = temp_db.execute(
        "SELECT retirement_status, retirement_reason, review_status FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "retired"
    assert row[1] == "Outdated"
    assert row[2] == "accepted"  # review_status unchanged
