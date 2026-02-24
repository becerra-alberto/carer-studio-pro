"""Analytics and insights queries for the job application pipeline.

Provides analytics queries over the pipeline database including company history,
atom usage, archetype distribution, lint trends, and low-traction pattern detection.
"""

from __future__ import annotations

import sqlite3
from typing import Any


def low_traction_patterns(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Identify archetype+seniority combinations with no interview progression.

    Joins applications with application_analysis to group by role_archetype and
    seniority_level. For each group, counts total applications that have reached
    an outcome status (applied, interviewing, rejected, or offer) and how many
    have progressed (interviewing or offer). Groups with fewer than 3 outcome-status
    applications are excluded (insufficient data). Groups with 3+ outcome applications
    and zero progression are flagged as low traction.

    Returns a list of dicts with keys:
        role_archetype, seniority_level, total_applications, progressed_count, warning
    """
    rows = conn.execute(
        """
        SELECT
            aa.role_archetype,
            aa.seniority_level,
            COUNT(*) AS total_applications,
            SUM(CASE WHEN a.status IN ('interviewing', 'offer') THEN 1 ELSE 0 END)
                AS progressed_count
        FROM applications a
        JOIN application_analysis aa ON aa.application_id = a.application_id
        WHERE a.status IN ('applied', 'interviewing', 'rejected', 'offer')
        GROUP BY aa.role_archetype, aa.seniority_level
        HAVING
            COUNT(*) >= 3
            AND SUM(CASE WHEN a.status IN ('interviewing', 'offer') THEN 1 ELSE 0 END) = 0
        ORDER BY aa.role_archetype, aa.seniority_level
        """
    ).fetchall()

    patterns: list[dict[str, Any]] = []
    for archetype, seniority, total, progressed in rows:
        warning = (
            f"Low traction detected: {total} applications to {archetype}/{seniority} "
            f"roles with no interviews. Consider reviewing your atom coverage for this "
            f"archetype or adjusting your targeting."
        )
        patterns.append(
            {
                "role_archetype": archetype,
                "seniority_level": seniority,
                "total_applications": total,
                "progressed_count": progressed,
                "warning": warning,
            }
        )

    return patterns


def _has_sufficient_traction_data(conn: sqlite3.Connection) -> bool:
    """Return True if at least one archetype/seniority group has 3+ outcome apps."""
    result = conn.execute(
        """
        SELECT MAX(cnt) FROM (
            SELECT COUNT(*) AS cnt
            FROM applications a
            JOIN application_analysis aa ON aa.application_id = a.application_id
            WHERE a.status IN ('applied', 'interviewing', 'rejected', 'offer')
            GROUP BY aa.role_archetype, aa.seniority_level
        )
        """
    ).fetchone()
    max_count = result[0] if result and result[0] is not None else 0
    return max_count >= 3


def format_insights_report(conn: sqlite3.Connection) -> str:
    """Build a formatted insights report including low-traction pattern warnings.

    Appends low-traction warnings at the end of the report. When no patterns
    exist and there is sufficient data, no warning section is shown (silent
    success). When insufficient data exists, a note is printed.
    """
    lines: list[str] = []

    # --- Archetype distribution ---
    archetype_rows = conn.execute(
        """
        SELECT aa.role_archetype, COUNT(*) AS cnt
        FROM application_analysis aa
        GROUP BY aa.role_archetype
        ORDER BY cnt DESC
        """
    ).fetchall()

    lines.append("=== Archetype Distribution ===")
    if archetype_rows:
        for archetype, cnt in archetype_rows:
            lines.append(f"  {archetype}: {cnt}")
    else:
        lines.append("  No analysis data yet.")
    lines.append("")

    # --- Application status summary ---
    status_rows = conn.execute(
        """
        SELECT status, COUNT(*) AS cnt
        FROM applications
        GROUP BY status
        ORDER BY cnt DESC
        """
    ).fetchall()

    lines.append("=== Application Status Summary ===")
    if status_rows:
        for status, cnt in status_rows:
            lines.append(f"  {status}: {cnt}")
    else:
        lines.append("  No applications yet.")
    lines.append("")

    # --- Low-traction pattern detection ---
    if _has_sufficient_traction_data(conn):
        patterns = low_traction_patterns(conn)
        if patterns:
            lines.append("=== Low-Traction Warnings ===")
            for p in patterns:
                lines.append(f"  {p['warning']}")
            lines.append("")
    else:
        lines.append(
            "Insufficient outcome data for traction analysis "
            "(need 3+ completed applications per archetype/seniority group)."
        )
        lines.append("")

    return "\n".join(lines).rstrip()
