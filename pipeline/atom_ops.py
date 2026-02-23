"""Atom lifecycle operations.

Provides functions for managing atom state beyond the review workflow:
retirement, reactivation, and related queries.
"""

from __future__ import annotations

import datetime
import sqlite3


def retire_atom(
    conn: sqlite3.Connection,
    atom_id: str,
    reason: str | None = None,
) -> None:
    """Mark an atom as retired so it is excluded from retrieval.

    Retirement is orthogonal to review_status: the atom's review_status
    is not changed. Historical data (run_selections, atom_sources) is
    preserved.

    Args:
        conn: Open SQLite connection with migrations applied.
        atom_id: The atom_id to retire.
        reason: Optional human-readable reason for retirement.

    Raises:
        ValueError: If no atom exists with the given atom_id.
    """
    row = conn.execute(
        "SELECT atom_id FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()

    if row is None:
        raise ValueError(f"Atom not found: {atom_id}")

    now = datetime.datetime.now(datetime.timezone.utc).isoformat()

    conn.execute(
        """UPDATE atoms
           SET retirement_status = 'retired',
               retirement_reason = ?,
               updated_at = ?
           WHERE atom_id = ?""",
        (reason, now, atom_id),
    )
    conn.commit()
