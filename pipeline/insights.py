"""Aggregated insights: lint score trends, atom freshness, and cross-module analytics.

Provides lint_score_trends(), atom_freshness(), compile_insights(), and format_insights()
for the `insights` CLI command. Lint score trends are computed from run_outputs.lint_report_json
joined with runs.started_at, grouped by ISO week. Atom freshness buckets atoms by recency of
their last update.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone


def lint_score_trends(conn: sqlite3.Connection) -> dict:
    """Compute weekly lint score averages and trend direction for the last 8 weeks.

    Returns a dict with keys:
        weeks: list of {"week": "YYYY-WNN", "average": float}
        trend: "improving" | "declining" | "flat" | None
        insufficient_data: bool
    """
    rows = conn.execute(
        """
        SELECT r.started_at, ro.lint_report_json
        FROM run_outputs ro
        JOIN runs r ON r.run_id = ro.run_id
        WHERE ro.lint_report_json IS NOT NULL
          AND r.started_at IS NOT NULL
        ORDER BY r.started_at
        """
    ).fetchall()

    if not rows:
        return {"weeks": [], "trend": None, "insufficient_data": True}

    scored_runs: list[tuple[str, float]] = []
    for started_at, lint_json in rows:
        score = _extract_overall_score(lint_json)
        if score is not None:
            scored_runs.append((started_at, score))

    if not scored_runs:
        return {"weeks": [], "trend": None, "insufficient_data": True}

    # Group by ISO week
    weekly: dict[str, list[float]] = {}
    for started_at, score in scored_runs:
        iso_week = _iso_week_key(started_at)
        if iso_week:
            weekly.setdefault(iso_week, []).append(score)

    # Last 8 weeks, sorted
    sorted_weeks = sorted(weekly.keys())[-8:]

    if len(sorted_weeks) < 2:
        week_data = [
            {"week": w, "average": round(sum(weekly[w]) / len(weekly[w]), 4)}
            for w in sorted_weeks
        ]
        return {"weeks": week_data, "trend": None, "insufficient_data": True}

    week_data = []
    y_values: list[float] = []
    for w in sorted_weeks:
        avg = sum(weekly[w]) / len(weekly[w])
        week_data.append({"week": w, "average": round(avg, 4)})
        y_values.append(avg)

    trend = _compute_trend(y_values)

    return {"weeks": week_data, "trend": trend, "insufficient_data": False}


def atom_freshness(conn: sqlite3.Connection) -> dict:
    """Compute the percentage of accepted atoms in each recency bucket.

    Buckets:
        < 6 months: created/updated within 182 days
        6-18 months: created/updated 182-548 days ago
        18+ months: created/updated more than 548 days ago

    Returns a dict with percentage values and total count.
    """
    now = datetime.now(timezone.utc)
    six_months_ago = (now - timedelta(days=182)).isoformat()
    eighteen_months_ago = (now - timedelta(days=548)).isoformat()

    total = conn.execute(
        "SELECT COUNT(*) FROM atoms WHERE review_status = 'accepted'"
    ).fetchone()[0]

    if total == 0:
        return {"< 6 months": 0.0, "6-18 months": 0.0, "18+ months": 0.0, "total": 0}

    recent = conn.execute(
        "SELECT COUNT(*) FROM atoms WHERE review_status = 'accepted' "
        "AND MAX(created_at, updated_at) >= ?",
        (six_months_ago,),
    ).fetchone()[0]

    mid = conn.execute(
        "SELECT COUNT(*) FROM atoms WHERE review_status = 'accepted' "
        "AND MAX(created_at, updated_at) < ? AND MAX(created_at, updated_at) >= ?",
        (six_months_ago, eighteen_months_ago),
    ).fetchone()[0]

    old = total - recent - mid

    return {
        "< 6 months": round(recent / total * 100, 1),
        "6-18 months": round(mid / total * 100, 1),
        "18+ months": round(old / total * 100, 1),
        "total": total,
    }


def compile_insights(conn: sqlite3.Connection) -> dict:
    """Aggregate all insights into a single dict.

    Includes lint trends, atom freshness, and optional dashboard analytics
    (company history, atom usage, archetype analytics) from Stories 15.3/15.4.
    """
    data: dict = {
        "lint_trends": lint_score_trends(conn),
        "atom_freshness": atom_freshness(conn),
    }

    # Try to import dashboard functions (from Stories 15.3, 15.4)
    try:
        from pipeline.dashboard import company_history
        data["company_history"] = company_history(conn)
    except (ImportError, AttributeError):
        data["company_history"] = None

    try:
        from pipeline.dashboard import atom_usage
        data["atom_usage"] = atom_usage(conn)
    except (ImportError, AttributeError):
        data["atom_usage"] = None

    try:
        from pipeline.dashboard import archetype_analytics
        data["archetype_analytics"] = archetype_analytics(conn)
    except (ImportError, AttributeError):
        data["archetype_analytics"] = None

    return data


def format_insights(data: dict) -> str:
    """Format compiled insights as a human-readable terminal report."""
    lines: list[str] = []
    lines.append("=== Insights Report ===")
    lines.append("")

    # Lint score trends
    lines.append("--- Lint Score Trends ---")
    lint = data.get("lint_trends", {})
    weeks = lint.get("weeks", [])
    if not weeks:
        lines.append("No data available")
    elif lint.get("insufficient_data"):
        lines.append("Insufficient data for trend analysis")
        for w in weeks:
            lines.append(f"  {w['week']}:  {w['average']:.4f}")
    else:
        for w in weeks:
            lines.append(f"  {w['week']}:  {w['average']:.4f}")
        lines.append(f"  Trend: {lint['trend']}")
    lines.append("")

    # Atom freshness
    lines.append("--- Atom Freshness ---")
    freshness = data.get("atom_freshness", {})
    if freshness.get("total", 0) == 0:
        lines.append("No data available")
    else:
        lines.append(f"  < 6 months:   {freshness.get('< 6 months', 0)}%")
        lines.append(f"  6-18 months:  {freshness.get('6-18 months', 0)}%")
        lines.append(f"  18+ months:   {freshness.get('18+ months', 0)}%")
    lines.append("")

    # Company history
    lines.append("--- Company History ---")
    _format_section(lines, data.get("company_history"))
    lines.append("")

    # Atom usage
    lines.append("--- Atom Usage ---")
    _format_section(lines, data.get("atom_usage"))
    lines.append("")

    # Archetype distribution
    lines.append("--- Archetype Distribution ---")
    _format_section(lines, data.get("archetype_analytics"))

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _format_section(lines: list[str], section_data: object) -> None:
    """Append formatted section content to lines."""
    if section_data is None or (isinstance(section_data, (list, dict)) and not section_data):
        lines.append("No data available")
    elif isinstance(section_data, list):
        for entry in section_data:
            lines.append(f"  {entry}")
    elif isinstance(section_data, dict):
        for key, val in section_data.items():
            lines.append(f"  {key}: {val}")
    else:
        lines.append(f"  {section_data}")


def _extract_overall_score(lint_json: str) -> float | None:
    """Extract overall score from lint report JSON.

    Tries 'overall_score' at the top level first, then computes
    from scores.keyword_coverage and scores.quantification_rate.
    """
    try:
        data = json.loads(lint_json)
    except (json.JSONDecodeError, TypeError):
        return None

    if "overall_score" in data:
        try:
            return float(data["overall_score"])
        except (ValueError, TypeError):
            pass

    scores = data.get("scores", {})
    if isinstance(scores, dict):
        kw = scores.get("keyword_coverage")
        quant = scores.get("quantification_rate")
        if kw is not None and quant is not None:
            try:
                return (float(kw) + float(quant)) / 2
            except (ValueError, TypeError):
                pass

    return None


def _iso_week_key(started_at: str) -> str | None:
    """Convert an ISO timestamp to 'YYYY-WNN' week key."""
    try:
        dt = datetime.fromisoformat(started_at[:19])
        iso_cal = dt.isocalendar()
        return f"{iso_cal[0]}-W{iso_cal[1]:02d}"
    except (ValueError, TypeError):
        return None


def _compute_trend(y_values: list[float]) -> str:
    """Compute trend direction from weekly averages using linear regression.

    Uses simple linear regression: slope = (n*sum(xy) - sum(x)*sum(y)) / (n*sum(x^2) - sum(x)^2).
    slope > 0.01 → improving, slope < -0.01 → declining, otherwise flat.
    """
    n = len(y_values)
    if n < 2:
        return "flat"

    x = list(range(n))
    sum_x = sum(x)
    sum_y = sum(y_values)
    sum_xy = sum(xi * yi for xi, yi in zip(x, y_values))
    sum_x2 = sum(xi * xi for xi in x)

    denominator = n * sum_x2 - sum_x * sum_x
    if denominator == 0:
        return "flat"

    slope = (n * sum_xy - sum_x * sum_y) / denominator

    if slope > 0.01:
        return "improving"
    elif slope < -0.01:
        return "declining"
    else:
        return "flat"
