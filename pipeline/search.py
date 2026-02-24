"""Application search functionality with optional filter combinators."""

from __future__ import annotations

import json
import sqlite3
from typing import Optional


def search_applications(
    conn: sqlite3.Connection,
    company: Optional[str] = None,
    role: Optional[str] = None,
    status: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    atom_id: Optional[str] = None,
    limit: int = 50,
) -> list[dict]:
    """Search applications with optional AND-combined filters.

    Args:
        conn: Open SQLite connection.
        company: Case-insensitive LIKE match on company column.
        role: Case-insensitive LIKE match on job_title column.
        status: Exact match on status.
        since: ISO date/timestamp lower bound on captured_at (inclusive).
        until: ISO date/timestamp upper bound on captured_at (inclusive).
        atom_id: Filter to applications whose runs selected this atom.
        limit: Maximum number of results to return (default 50).

    Returns:
        List of dicts with keys: application_id, company, job_title,
        status, captured_at, lint_score.
    """
    conditions: list[str] = []
    params: list = []

    if company is not None:
        conditions.append("a.company LIKE ?")
        params.append(f"%{company}%")

    if role is not None:
        conditions.append("a.job_title LIKE ?")
        params.append(f"%{role}%")

    if status is not None:
        conditions.append("a.status = ?")
        params.append(status)

    if since is not None:
        conditions.append("a.captured_at >= ?")
        params.append(since)

    if until is not None:
        conditions.append("a.captured_at <= ?")
        params.append(until)

    if atom_id is not None:
        conditions.append(
            """EXISTS (
                SELECT 1 FROM runs r
                JOIN run_selections rs ON rs.run_id = r.run_id
                WHERE r.application_id = a.application_id
                  AND rs.atom_id = ?
            )"""
        )
        params.append(atom_id)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    params.append(limit)

    rows = conn.execute(
        f"""
        SELECT
            a.application_id,
            COALESCE(a.company, '') AS company,
            COALESCE(a.job_title, '') AS job_title,
            a.status,
            a.captured_at,
            (
                SELECT ro.lint_report_json
                FROM runs r2
                JOIN run_outputs ro ON ro.run_id = r2.run_id
                WHERE r2.application_id = a.application_id
                  AND r2.status = 'success'
                  AND ro.lint_report_json IS NOT NULL
                ORDER BY r2.started_at DESC
                LIMIT 1
            ) AS lint_report_json
        FROM applications a
        {where_clause}
        ORDER BY a.captured_at DESC
        LIMIT ?
        """,
        params,
    ).fetchall()

    results: list[dict] = []
    for row in rows:
        application_id, company_val, job_title, status_val, captured_at, lint_json = row
        lint_score: Optional[float] = None
        if lint_json:
            try:
                report = json.loads(lint_json)
                score = report.get("overall_score")
                if score is not None:
                    lint_score = float(score)
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
        results.append({
            "application_id": application_id,
            "company": company_val,
            "job_title": job_title,
            "status": status_val,
            "captured_at": captured_at,
            "lint_score": lint_score,
        })

    return results
