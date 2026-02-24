"""Application status management and state machine transitions."""

from __future__ import annotations

import datetime
import sqlite3
from typing import Optional

# Valid transitions for the application state machine.
# Keys are current statuses; values are sets of allowed next statuses.
VALID_TRANSITIONS: dict[str, set[str]] = {
    "captured": {"drafted", "applied"},
    "drafted": {"captured", "applied"},
    "applied": {"interviewing", "rejected"},
    "interviewing": {"offer", "rejected"},
    "rejected": set(),
    "offer": set(),
}


def update_application_status(
    conn: sqlite3.Connection,
    application_id: str,
    new_status: str,
    note: Optional[str] = None,
) -> dict:
    """Update an application's status.

    Validates the transition against the state machine, performs the UPDATE
    and INSERT in a transaction, and returns a summary dict.

    Args:
        conn: Open SQLite connection.
        application_id: The application to update.
        new_status: The desired new status value.
        note: Optional note for the status history record.

    Returns:
        Dict with keys: application_id, old_status, new_status, changed_at, note.

    Raises:
        ValueError: If the application is not found, or the transition is invalid.
    """
    row = conn.execute(
        "SELECT status FROM applications WHERE application_id = ?",
        (application_id,),
    ).fetchone()

    if row is None:
        raise ValueError(f"Application not found: {application_id}")

    old_status = row[0]
    allowed = VALID_TRANSITIONS.get(old_status, set())

    if new_status not in allowed:
        raise ValueError(
            f"Invalid transition: {old_status} \u2192 {new_status}"
        )

    changed_at = datetime.datetime.now(datetime.timezone.utc).isoformat()

    conn.execute(
        "UPDATE applications SET status = ? WHERE application_id = ?",
        (new_status, application_id),
    )
    conn.execute(
        """INSERT INTO application_status_history
               (application_id, old_status, new_status, changed_at, changed_by, note)
           VALUES (?, ?, ?, ?, 'api', ?)""",
        (application_id, old_status, new_status, changed_at, note),
    )
    conn.commit()

    return {
        "application_id": application_id,
        "old_status": old_status,
        "new_status": new_status,
        "changed_at": changed_at,
        "note": note,
    }
