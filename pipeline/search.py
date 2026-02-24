"""Application search functionality with optional filter combinators."""

from __future__ import annotations

import json
import sqlite3
from typing import Optional


# Valid application statuses (from migration 011 CHECK constraint).
VALID_STATUSES = frozenset({"captured", "drafted", "applied", "interviewing", "rejected", "offer"})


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
    joins: list[str] = []

    if company is not None:
        conditions.append("a.company LIKE ? COLLATE NOCASE")
        params.append(f"%{company}%")

    if role is not None:
        conditions.append("a.job_title LIKE ? COLLATE NOCASE")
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
        joins.append(
            "JOIN runs r_atom ON r_atom.application_id = a.application_id "
            "JOIN run_selections rs ON rs.run_id = r_atom.run_id"
        )
        conditions.append("rs.atom_id = ?")
        params.append(atom_id)

    where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    join_clause = " ".join(joins)
    params.append(limit)

    sql = f"""
        SELECT DISTINCT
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
        {join_clause}
        {where_clause}
        ORDER BY a.captured_at DESC
        LIMIT ?
    """

    rows = conn.execute(sql, params).fetchall()

    results: list[dict] = []
    for row in rows:
        application_id, company_val, job_title, status_val, captured_at, lint_json = row
        lint_score = _extract_lint_score(lint_json)
        results.append({
            "application_id": application_id,
            "company": company_val,
            "job_title": job_title,
            "status": status_val,
            "captured_at": captured_at,
            "lint_score": lint_score,
        })

    return results


def _extract_lint_score(lint_report_json: str | None) -> str | None:
    """Extract overall_score from a lint_report_json string."""
    if not lint_report_json:
        return None
    try:
        report = json.loads(lint_report_json)
        score = report.get("overall_score")
        if score is not None:
            return str(score)
    except (json.JSONDecodeError, TypeError, AttributeError):
        pass
    return None


def format_search_results(results: list[dict]) -> str:
    """Format search results as a table string."""
    if not results:
        return "No applications found."

    col_widths = (13, 16, 20, 10, 19, 6)
    headers = ("App ID", "Company", "Role", "Status", "Captured", "Score")

    header_line = "  ".join(h.ljust(col_widths[i]) for i, h in enumerate(headers))
    sep = "  ".join("-" * w for w in col_widths)

    lines = [header_line, sep]

    for r in results:
        app_id = (r["application_id"] or "")[:col_widths[0]]
        company = (r["company"] or "")[:col_widths[1]]
        role = (r["job_title"] or "")[:col_widths[2]]
        status = (r["status"] or "")[:col_widths[3]]
        captured = (r["captured_at"] or "")[:19].replace("T", " ")
        captured = captured[:col_widths[4]]
        score = (r["lint_score"] or "")[:col_widths[5]]

        line = "  ".join([
            app_id.ljust(col_widths[0]),
            company.ljust(col_widths[1]),
            role.ljust(col_widths[2]),
            status.ljust(col_widths[3]),
            captured.ljust(col_widths[4]),
            score.ljust(col_widths[5]),
        ])
        lines.append(line)

    return "\n".join(lines)
