"""Application status management with validated state machine transitions.

Provides:
- VALID_TRANSITIONS: dict mapping current status -> list of valid next statuses.
- validate_transition(): Pure function for transition validation.
- update_application_status(): Performs UPDATE + INSERT in a single transaction.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

# Valid transitions for the application state machine.
# Keys are current statuses; values are lists of allowed next statuses.
# Merged from both HEAD (broader set) and story-15.2 (structured list form).
VALID_TRANSITIONS: dict[str, list[str]] = {
    "captured": ["drafted", "applied", "rejected"],
    "drafted": ["captured", "applied", "rejected"],
    "applied": ["interviewing", "rejected", "offer"],
    "interviewing": ["offer", "rejected"],
    "rejected": [],
    "offer": [],
}

TERMINAL_STATUSES = {s for s, targets in VALID_TRANSITIONS.items() if not targets}


def validate_transition(current_status: str, new_status: str) -> bool:
    """Check whether a status transition is valid.

    Returns True if the transition is allowed, False otherwise.
    """
    allowed = VALID_TRANSITIONS.get(current_status, [])
    return new_status in allowed


def update_application_status(
    conn,
    application_id: str,
    new_status: str,
    note: Optional[str] = None,
) -> dict:
    """Validate and perform a status transition in a single transaction.

    Args:
        conn: sqlite3.Connection with foreign keys enabled.
        application_id: UUID of the application to update.
        new_status: Target status value.
        note: Optional note to record with the transition.

    Returns:
        Dict with keys: application_id, old_status, new_status, history_id, changed_at, note.

    Raises:
        ValueError: If the application doesn't exist or the transition is invalid.
    """
    row = conn.execute(
        "SELECT status FROM applications WHERE application_id = ?",
        (application_id,),
    ).fetchone()

    if row is None:
        raise ValueError(f"Application not found: {application_id}")

    current_status = row[0]

    if not validate_transition(current_status, new_status):
        if current_status in TERMINAL_STATUSES:
            raise ValueError(
                f"Invalid transition: {current_status} -> {new_status}. "
                f"'{current_status}' is a terminal status with no outbound transitions."
            )
        valid = ", ".join(VALID_TRANSITIONS[current_status])
        raise ValueError(
            f"Invalid transition: {current_status} -> {new_status}. "
            f"Valid transitions from '{current_status}': {valid}"
        )

    history_id = str(uuid.uuid4())
    changed_at = datetime.now(timezone.utc).isoformat()

    try:
        conn.execute(
            "UPDATE applications SET status = ? WHERE application_id = ?",
            (new_status, application_id),
        )
        conn.execute(
            "INSERT INTO application_status_history "
            "(history_id, application_id, old_status, new_status, changed_at, changed_by, note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (history_id, application_id, current_status, new_status, changed_at, "user", note or ""),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return {
        "application_id": application_id,
        "old_status": current_status,
        "new_status": new_status,
        "history_id": history_id,
        "changed_at": changed_at,
        "note": note,
    }
