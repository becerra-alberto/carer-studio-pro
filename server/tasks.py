"""Reusable helpers for the background_tasks table.

Provides create/update/read operations for managing long-running background
tasks (embedding builds, regression runs) tracked in SQLite.
"""

from __future__ import annotations

import datetime
import json
import sqlite3
import uuid
from typing import Any, Optional


def create_task(
    conn: sqlite3.Connection,
    task_type: str,
    params: dict | None = None,
) -> str:
    """Insert a new background_tasks row with status='pending'.

    Args:
        conn: Open SQLite connection.
        task_type: One of 'build_embeddings', 'run_regressions'.
        params: Optional dict serialized to params_json.

    Returns:
        The generated task_id (UUID string).
    """
    task_id = str(uuid.uuid4())
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    params_json = json.dumps(params) if params else None

    conn.execute(
        """INSERT INTO background_tasks
               (task_id, task_type, status, started_at, params_json)
           VALUES (?, ?, 'pending', ?, ?)""",
        (task_id, task_type, now, params_json),
    )
    conn.commit()
    return task_id


def update_task_status(
    conn: sqlite3.Connection,
    task_id: str,
    status: str,
    result: Optional[dict] = None,
) -> None:
    """Update the status (and optionally result_json/completed_at) of a task.

    Args:
        conn: Open SQLite connection.
        task_id: The task to update.
        status: New status ('running', 'completed', 'failed').
        result: Optional dict serialized to result_json.
    """
    result_json = json.dumps(result) if result is not None else None

    if status in ("completed", "failed"):
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute(
            """UPDATE background_tasks
                  SET status = ?, result_json = ?, completed_at = ?
                WHERE task_id = ?""",
            (status, result_json, now, task_id),
        )
    else:
        conn.execute(
            """UPDATE background_tasks
                  SET status = ?, result_json = ?
                WHERE task_id = ?""",
            (status, result_json, task_id),
        )
    conn.commit()


def get_task(conn: sqlite3.Connection, task_id: str) -> dict[str, Any] | None:
    """Read a background_tasks row and return it as a dict.

    JSON columns (result_json, params_json) are parsed into Python objects.

    Returns:
        Dict with task fields, or None if not found.
    """
    row = conn.execute(
        """SELECT task_id, task_type, status, started_at, completed_at,
                  result_json, params_json
             FROM background_tasks
            WHERE task_id = ?""",
        (task_id,),
    ).fetchone()

    if row is None:
        return None

    return {
        "task_id": row[0],
        "task_type": row[1],
        "status": row[2],
        "started_at": row[3],
        "completed_at": row[4],
        "result_json": json.loads(row[5]) if row[5] else None,
        "params_json": json.loads(row[6]) if row[6] else None,
    }
