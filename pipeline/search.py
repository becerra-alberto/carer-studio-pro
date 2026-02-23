"""Search and filter applications by company, role, status, date range, or atom used."""

from __future__ import annotations

import json
import sqlite3


# Valid application statuses (from migration 003 CHECK constraint).
VALID_STATUSES = frozenset({"captured", "drafted", "applied", "rejected", "offer"})


def search_applications(
    conn: sqlite3.Connection,
    *,
    company: str | None = None,
    role: str | None = None,
    status: str | None = None,
    since: str | None = None,
    until: str | None = None,
    atom_id: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """Search applications with optional, combinable WHERE clauses (AND logic).

    Returns a list of dicts with keys: application_id, company, job_title,
    status, captured_at, lint_score.
    """
    conditions: list[str] = []
    params: list[object] = []
    joins: list[str] = []

    if company:
        conditions.append("a.company LIKE ? COLLATE NOCASE")
        params.append(f"%{company}%")

    if role:
        conditions.append("a.job_title LIKE ? COLLATE NOCASE")
        params.append(f"%{role}%")

    if status:
        conditions.append("a.status = ?")
        params.append(status)

    if since:
        conditions.append("a.captured_at >= ?")
        params.append(since)

    if until:
        conditions.append("a.captured_at <= ?")
        params.append(until)

    if atom_id:
        joins.append(
            "JOIN runs r_atom ON r_atom.application_id = a.application_id "
            "JOIN run_selections rs ON rs.run_id = r_atom.run_id"
        )
        conditions.append("rs.atom_id = ?")
        params.append(atom_id)

    where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    join_clause = " ".join(joins)

    # Use a subquery for the latest lint score per application.
    sql = f"""
        SELECT DISTINCT
            a.application_id,
            a.company,
            a.job_title,
            a.status,
            a.captured_at,
            (
                SELECT ro.lint_report_json
                FROM runs r2
                JOIN run_outputs ro ON ro.run_id = r2.run_id
                WHERE r2.application_id = a.application_id
                ORDER BY r2.started_at DESC
                LIMIT 1
            ) AS lint_report_json
        FROM applications a
        {join_clause}
        {where_clause}
        ORDER BY a.captured_at DESC
        LIMIT ?
    """
    params.append(limit)

    rows = conn.execute(sql, params).fetchall()

    results: list[dict] = []
    for row in rows:
        app_id, comp, title, stat, captured, lint_json = row
        lint_score = _extract_lint_score(lint_json)
        results.append({
            "application_id": app_id,
            "company": comp,
            "job_title": title,
            "status": stat,
            "captured_at": captured,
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
