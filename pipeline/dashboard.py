"""Status dashboard queries, formatting, and analytics.

Provides a read-only summary of the job search pipeline state:
application counts by status, recency metrics, lint score averages,
intermediate-state detection, company history, atom usage analytics,
and archetype/seniority analytics.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone


def dashboard_summary(conn: sqlite3.Connection) -> dict:
    """Query the database and return a dict with all dashboard metrics.

    Args:
        conn: Open SQLite connection (read-only queries only).

    Returns:
        Dict with keys:
            status_counts: dict mapping status string to int count
            total_applications: int
            last_application_at: ISO timestamp string or None
            last_application_ago: human-readable relative time string or None
            this_week_count: int (applications captured in current calendar week)
            this_month_count: int (applications captured in current calendar month)
            avg_lint_score: float or None (average of last 10 run lint scores)
            intermediate_state_applications: list of dicts with application details
    """
    now = datetime.now(timezone.utc)

    # --- Application counts by status ---
    rows = conn.execute(
        "SELECT status, COUNT(*) FROM applications GROUP BY status"
    ).fetchall()
    status_counts: dict[str, int] = {}
    for status, count in rows:
        status_counts[status] = count
    total_applications = sum(status_counts.values())

    # --- Last application timestamp ---
    row = conn.execute(
        "SELECT MAX(captured_at) FROM applications"
    ).fetchone()
    last_application_at = row[0] if row and row[0] else None

    last_application_ago: str | None = None
    if last_application_at:
        last_application_ago = _relative_time(last_application_at, now)

    # --- Weekly and monthly counts ---
    # Current ISO week: Monday = start of week
    from datetime import timedelta
    week_start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=now.weekday())
    week_start_iso = week_start.strftime("%Y-%m-%dT%H:%M:%S")

    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_start_iso = month_start.strftime("%Y-%m-%dT%H:%M:%S")

    row = conn.execute(
        "SELECT COUNT(*) FROM applications WHERE captured_at >= ?",
        (week_start_iso,),
    ).fetchone()
    this_week_count = row[0] if row else 0

    row = conn.execute(
        "SELECT COUNT(*) FROM applications WHERE captured_at >= ?",
        (month_start_iso,),
    ).fetchone()
    this_month_count = row[0] if row else 0

    # --- Average lint score (last 10 completed runs) ---
    lint_rows = conn.execute(
        """
        SELECT ro.lint_report_json
        FROM runs r
        JOIN run_outputs ro ON ro.run_id = r.run_id
        WHERE r.status = 'success' AND ro.lint_report_json IS NOT NULL
        ORDER BY r.started_at DESC
        LIMIT 10
        """
    ).fetchall()

    lint_scores: list[float] = []
    for (lint_json_raw,) in lint_rows:
        try:
            lint_report = json.loads(lint_json_raw)
            score = lint_report.get("overall_score")
            if score is not None:
                lint_scores.append(float(score))
        except (json.JSONDecodeError, TypeError, ValueError):
            continue

    avg_lint_score: float | None = None
    if lint_scores:
        avg_lint_score = round(sum(lint_scores) / len(lint_scores), 2)

    # --- Intermediate-state applications ---
    # captured apps with no runs
    captured_no_runs = conn.execute(
        """
        SELECT a.application_id, a.company, a.job_title, a.status
        FROM applications a
        WHERE a.status = 'captured'
          AND NOT EXISTS (
              SELECT 1 FROM runs r WHERE r.application_id = a.application_id
          )
        ORDER BY a.captured_at DESC
        """
    ).fetchall()

    # drafted apps with no run_outputs
    drafted_no_outputs = conn.execute(
        """
        SELECT a.application_id, a.company, a.job_title, a.status
        FROM applications a
        WHERE a.status = 'drafted'
          AND NOT EXISTS (
              SELECT 1 FROM runs r
              JOIN run_outputs ro ON ro.run_id = r.run_id
              WHERE r.application_id = a.application_id
          )
        ORDER BY a.captured_at DESC
        """
    ).fetchall()

    intermediate_state_applications: list[dict] = []
    for app_id, company, job_title, status in captured_no_runs:
        intermediate_state_applications.append({
            "application_id": app_id,
            "company": company,
            "job_title": job_title,
            "status": status,
            "reason": "captured with no runs",
        })
    for app_id, company, job_title, status in drafted_no_outputs:
        intermediate_state_applications.append({
            "application_id": app_id,
            "company": company,
            "job_title": job_title,
            "status": status,
            "reason": "drafted with no outputs",
        })

    return {
        "status_counts": status_counts,
        "total_applications": total_applications,
        "last_application_at": last_application_at,
        "last_application_ago": last_application_ago,
        "this_week_count": this_week_count,
        "this_month_count": this_month_count,
        "avg_lint_score": avg_lint_score,
        "lint_score_count": len(lint_scores),
        "intermediate_state_applications": intermediate_state_applications,
    }


def archetype_analytics(conn: sqlite3.Connection) -> dict:
    """Compute role archetype and seniority analytics from confirmed analyses.

    Queries application_analysis (joined with applications) where
    status = 'confirmed' to produce:
    - Count by role archetype
    - Count by seniority level
    - Cross-tabulation matrix (archetype x seniority)
    - Concentration warnings (any archetype > 60% of total)

    Args:
        conn: Open SQLite connection (read-only queries only).

    Returns:
        Dict with keys:
            archetype_counts: dict mapping archetype string to int count
            seniority_counts: dict mapping seniority string to int count
            matrix: dict of {archetype: {seniority: count}}
            concentration_warnings: list of warning strings
            total: int total confirmed analyses
    """
    # --- Count by role archetype ---
    archetype_rows = conn.execute(
        """
        SELECT aa.role_archetype, COUNT(*)
        FROM application_analysis aa
        WHERE aa.status = 'confirmed'
        GROUP BY aa.role_archetype
        """
    ).fetchall()
    archetype_counts: dict[str, int] = {}
    for archetype, count in archetype_rows:
        archetype_counts[archetype] = count

    # --- Count by seniority level ---
    seniority_rows = conn.execute(
        """
        SELECT aa.seniority_level, COUNT(*)
        FROM application_analysis aa
        WHERE aa.status = 'confirmed'
        GROUP BY aa.seniority_level
        """
    ).fetchall()
    seniority_counts: dict[str, int] = {}
    for seniority, count in seniority_rows:
        seniority_counts[seniority] = count

    # --- Cross-tabulation matrix ---
    matrix_rows = conn.execute(
        """
        SELECT aa.role_archetype, aa.seniority_level, COUNT(*)
        FROM application_analysis aa
        WHERE aa.status = 'confirmed'
        GROUP BY aa.role_archetype, aa.seniority_level
        """
    ).fetchall()
    matrix: dict[str, dict[str, int]] = {}
    for archetype, seniority, count in matrix_rows:
        if archetype not in matrix:
            matrix[archetype] = {}
        matrix[archetype][seniority] = count

    # --- Total confirmed ---
    total = sum(archetype_counts.values())

    # --- Concentration warnings ---
    concentration_warnings: list[str] = []
    if total > 0:
        for archetype, count in archetype_counts.items():
            pct = count / total
            if pct > 0.60:
                concentration_warnings.append(
                    f"heavily concentrated in {archetype} "
                    f"({count}/{total}, {pct:.0%})"
                )

    return {
        "archetype_counts": archetype_counts,
        "seniority_counts": seniority_counts,
        "matrix": matrix,
        "concentration_warnings": concentration_warnings,
        "total": total,
    }


def format_dashboard(summary: dict) -> str:
    """Render a dashboard summary dict as a formatted terminal string.

    Args:
        summary: Dict returned by dashboard_summary().

    Returns:
        Multi-line string suitable for printing to stdout.
    """
    lines: list[str] = []

    lines.append("=== Job Search Status ===")
    lines.append("")

    total = summary.get("total_applications", 0)
    if total == 0:
        lines.append("No applications yet.")
        return "\n".join(lines)

    # Application counts by status
    lines.append("Applications by Status:")
    status_counts = summary.get("status_counts", {})
    # Display in a consistent order
    status_order = ["captured", "drafted", "applied", "interviewing", "rejected", "offer"]
    for status in status_order:
        count = status_counts.get(status, 0)
        if count > 0:
            lines.append(f"  {status:14s} {count}")
    # Any statuses not in the predefined order
    for status, count in sorted(status_counts.items()):
        if status not in status_order and count > 0:
            lines.append(f"  {status:14s} {count}")
    lines.append(f"  {'total':14s} {total}")
    lines.append("")

    # Recency
    last_ago = summary.get("last_application_ago")
    if last_ago:
        lines.append(f"Last application: {last_ago}")

    this_week = summary.get("this_week_count", 0)
    this_month = summary.get("this_month_count", 0)
    lines.append(f"This week: {this_week}")
    lines.append(f"This month: {this_month}")
    lines.append("")

    # Lint score
    avg_lint = summary.get("avg_lint_score")
    lint_count = summary.get("lint_score_count", 0)
    if avg_lint is not None:
        lines.append(f"Avg lint score (last {lint_count}): {avg_lint:.2f}")
    else:
        lines.append("Avg lint score: N/A (no completed runs)")
    lines.append("")

    # Intermediate-state applications
    intermediate = summary.get("intermediate_state_applications", [])
    if intermediate:
        lines.append("Needs Attention:")
        for app in intermediate:
            company = app.get("company", "Unknown")
            job_title = app.get("job_title", "Unknown")
            reason = app.get("reason", "")
            lines.append(f"  {company} - {job_title} ({reason})")
    else:
        lines.append("No applications need attention.")

    return "\n".join(lines)


def _relative_time(iso_timestamp: str, now: datetime) -> str:
    """Convert an ISO timestamp to a human-readable relative time string.

    Args:
        iso_timestamp: ISO 8601 timestamp string.
        now: Current datetime (UTC).

    Returns:
        String like "3 days ago", "2 hours ago", "just now".
    """
    try:
        # Parse the timestamp — handle both with and without timezone
        ts_str = iso_timestamp.replace("Z", "+00:00")
        if "+" not in ts_str and ts_str.count("-") <= 2:
            # Naive timestamp, assume UTC
            dt = datetime.fromisoformat(ts_str).replace(tzinfo=timezone.utc)
        else:
            dt = datetime.fromisoformat(ts_str)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return "unknown"

    diff = now - dt
    total_seconds = int(diff.total_seconds())

    if total_seconds < 0:
        return "just now"
    if total_seconds < 60:
        return "just now"
    if total_seconds < 3600:
        minutes = total_seconds // 60
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    if total_seconds < 86400:
        hours = total_seconds // 3600
        return f"{hours} hour{'s' if hours != 1 else ''} ago"

    days = diff.days
    if days == 1:
        return "1 day ago"
    return f"{days} days ago"


# ---------------------------------------------------------------------------
# Analytics queries (Story 15.3)
# ---------------------------------------------------------------------------


def company_history(conn: sqlite3.Connection) -> list[dict]:
    """Return application history grouped by company.

    Each entry contains:
        company: str
        count: int — number of applications
        last_applied: str — most recent captured_at timestamp
        statuses: list[str] — status of each application
        repeat: bool — True if count > 1

    Results are ordered by count descending, then company name ascending.
    """
    rows = conn.execute(
        """
        SELECT company, COUNT(*) AS cnt, MAX(captured_at) AS last_applied
        FROM applications
        GROUP BY company
        ORDER BY cnt DESC, company ASC
        """
    ).fetchall()

    if not rows:
        return []

    result = []
    for company, count, last_applied in rows:
        statuses_rows = conn.execute(
            "SELECT status FROM applications WHERE company = ? ORDER BY captured_at DESC",
            (company,),
        ).fetchall()
        statuses = [r[0] for r in statuses_rows]

        result.append(
            {
                "company": company,
                "count": count,
                "last_applied": last_applied,
                "statuses": statuses,
                "repeat": count > 1,
            }
        )

    return result


def atom_usage(conn: sqlite3.Connection) -> list[dict]:
    """Return atom usage statistics across generation runs.

    Only atoms with review_status = 'accepted' are included.

    Each entry contains:
        atom_id: str
        atom_type: str
        text_canonical: str
        selection_count: int — number of runs that selected this atom
        dead_weight: bool — True if selection_count == 0

    Results are ordered by selection_count descending, then atom_id ascending.
    """
    rows = conn.execute(
        """
        SELECT
            a.atom_id,
            a.atom_type,
            a.text_canonical,
            COUNT(rs.run_id) AS selection_count
        FROM atoms a
        LEFT JOIN run_selections rs ON a.atom_id = rs.atom_id
        WHERE a.review_status = 'accepted'
        GROUP BY a.atom_id
        ORDER BY selection_count DESC, a.atom_id ASC
        """
    ).fetchall()

    return [
        {
            "atom_id": atom_id,
            "atom_type": atom_type,
            "text_canonical": text_canonical,
            "selection_count": selection_count,
            "dead_weight": selection_count == 0,
        }
        for atom_id, atom_type, text_canonical, selection_count in rows
    ]


def atom_company_matrix(conn: sqlite3.Connection) -> list[dict]:
    """Return a matrix of atom usage per company.

    Joins run_selections -> runs -> applications to determine which atoms
    were used for which companies and how many times.

    Only atoms with review_status = 'accepted' are included.

    Each entry contains:
        atom_id: str
        atom_type: str
        text_canonical: str
        companies: dict[str, int] — company name -> selection count

    Results are ordered by total usage descending, then atom_id ascending.
    """
    rows = conn.execute(
        """
        SELECT
            a.atom_id,
            a.atom_type,
            a.text_canonical,
            app.company,
            COUNT(*) AS usage_count
        FROM atoms a
        JOIN run_selections rs ON a.atom_id = rs.atom_id
        JOIN runs r ON rs.run_id = r.run_id
        JOIN applications app ON r.application_id = app.application_id
        WHERE a.review_status = 'accepted'
        GROUP BY a.atom_id, app.company
        ORDER BY a.atom_id, app.company
        """
    ).fetchall()

    if not rows:
        return []

    # Aggregate into per-atom entries
    atoms: dict[str, dict] = {}
    for atom_id, atom_type, text_canonical, company, usage_count in rows:
        if atom_id not in atoms:
            atoms[atom_id] = {
                "atom_id": atom_id,
                "atom_type": atom_type,
                "text_canonical": text_canonical,
                "companies": {},
                "_total": 0,
            }
        atoms[atom_id]["companies"][company] = usage_count
        atoms[atom_id]["_total"] += usage_count

    # Sort by total usage descending, then atom_id ascending
    sorted_atoms = sorted(
        atoms.values(), key=lambda x: (-x["_total"], x["atom_id"])
    )

    # Remove internal _total key
    for entry in sorted_atoms:
        del entry["_total"]

    return sorted_atoms
