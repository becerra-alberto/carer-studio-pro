"""Atom database health report.

Queries the atoms, roles, and run_selections tables to produce a structured
health summary covering freshness, coverage, and quality metrics.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone


def atom_health_report(conn: sqlite3.Connection) -> dict:
    """Generate a health report for the atom database.

    Args:
        conn: Open SQLite connection with all migrations applied.

    Returns:
        Dict with keys: last_created_at, last_updated_at, recency_buckets,
        pending_count, unquantified_count, zero_selection_count, retired_count,
        coverage_gaps.
    """
    now = datetime.now(timezone.utc)

    # Most recent timestamps
    row = conn.execute(
        "SELECT MAX(created_at), MAX(updated_at) FROM atoms"
    ).fetchone()
    last_created_at = row[0] if row else None
    last_updated_at = row[1] if row else None

    # Recency buckets for accepted, non-retired atoms
    accepted_rows = conn.execute(
        "SELECT created_at FROM atoms "
        "WHERE review_status = 'accepted' "
        "AND (retirement_status IS NULL)"
    ).fetchall()

    buckets = {"<6mo": 0, "6-18mo": 0, "18-36mo": 0, "3+yr": 0}
    for (created_at_str,) in accepted_rows:
        try:
            created_at = datetime.fromisoformat(created_at_str)
            # Ensure timezone-aware comparison
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            delta = now - created_at
            months = delta.days / 30.44  # average days per month
            if months < 6:
                buckets["<6mo"] += 1
            elif months < 18:
                buckets["6-18mo"] += 1
            elif months < 36:
                buckets["18-36mo"] += 1
            else:
                buckets["3+yr"] += 1
        except (ValueError, TypeError):
            # Unparseable timestamp — skip
            continue

    # Pending count
    row = conn.execute(
        "SELECT COUNT(*) FROM atoms WHERE review_status = 'pending'"
    ).fetchone()
    pending_count = row[0]

    # Unquantified count: accepted atoms with no meaningful metrics
    row = conn.execute(
        "SELECT COUNT(*) FROM atoms "
        "WHERE review_status = 'accepted' "
        "AND (metrics IS NULL OR metrics = '' OR metrics = '{}')"
    ).fetchone()
    unquantified_count = row[0]

    # Zero-selection count: accepted non-retired atoms never selected in any run
    row = conn.execute(
        "SELECT COUNT(*) FROM atoms a "
        "LEFT JOIN run_selections rs ON a.atom_id = rs.atom_id "
        "WHERE a.review_status = 'accepted' "
        "AND (a.retirement_status IS NULL) "
        "AND rs.atom_id IS NULL"
    ).fetchone()
    zero_selection_count = row[0]

    # Retired count
    row = conn.execute(
        "SELECT COUNT(*) FROM atoms WHERE retirement_status = 'retired'"
    ).fetchone()
    retired_count = row[0]

    # Coverage gaps: roles with no accepted non-retired atoms
    gap_rows = conn.execute(
        "SELECT r.role_id, r.company, r.title FROM roles r "
        "LEFT JOIN atoms a ON r.role_id = a.role_id "
        "AND a.review_status = 'accepted' "
        "AND (a.retirement_status IS NULL) "
        "GROUP BY r.role_id "
        "HAVING COUNT(a.atom_id) = 0"
    ).fetchall()
    coverage_gaps = [
        {"role_id": r[0], "company": r[1], "title": r[2]} for r in gap_rows
    ]

    return {
        "last_created_at": last_created_at,
        "last_updated_at": last_updated_at,
        "recency_buckets": buckets,
        "pending_count": pending_count,
        "unquantified_count": unquantified_count,
        "zero_selection_count": zero_selection_count,
        "retired_count": retired_count,
        "coverage_gaps": coverage_gaps,
    }


def format_health_report(report: dict) -> str:
    """Format a health report dict into human-readable terminal output.

    Args:
        report: Dict returned by atom_health_report().

    Returns:
        Multi-line formatted string.
    """
    lines: list[str] = []

    lines.append("=== Atom Health Report ===")
    lines.append("")

    # Freshness
    lines.append("Freshness")
    lines.append(f"  Last created:  {report['last_created_at'] or '(none)'}")
    lines.append(f"  Last updated:  {report['last_updated_at'] or '(none)'}")
    lines.append("")

    # Recency buckets
    lines.append("Recency (accepted, active atoms)")
    buckets = report["recency_buckets"]
    for label in ("<6mo", "6-18mo", "18-36mo", "3+yr"):
        lines.append(f"  {label:10s} {buckets.get(label, 0)}")
    lines.append("")

    # Counts
    lines.append("Counts")
    lines.append(f"  Pending review:    {report['pending_count']}")
    lines.append(f"  Unquantified:      {report['unquantified_count']}")
    lines.append(f"  Zero selections:   {report['zero_selection_count']}")
    lines.append(f"  Retired:           {report['retired_count']}")
    lines.append("")

    # Coverage gaps
    gaps = report["coverage_gaps"]
    lines.append(f"Coverage Gaps ({len(gaps)} role(s) with no accepted atoms)")
    if gaps:
        for gap in gaps:
            lines.append(f"  {gap['company']} — {gap['title']} ({gap['role_id']})")
    else:
        lines.append("  (none)")

    return "\n".join(lines)
