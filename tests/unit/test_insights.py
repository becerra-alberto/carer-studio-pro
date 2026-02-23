"""Tests for pipeline.insights — lint score trends, atom freshness, and insights CLI."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from pipeline.insights import (
    atom_freshness,
    compile_insights,
    format_insights,
    lint_score_trends,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_application(conn, app_id=None):
    """Insert a minimal application row and return its ID."""
    app_id = app_id or str(uuid.uuid4())
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, location, description, status, notes) "
        "VALUES (?, 'manual', 'https://example.com', '2026-01-01T00:00:00', 'TestCo', 'Engineer', '', 'JD text', 'captured', '')",
        (app_id,),
    )
    conn.commit()
    return app_id


def _make_run_with_lint(conn, app_id, started_at, overall_score):
    """Insert a run + run_output with a lint_report_json containing overall_score."""
    run_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO runs (run_id, application_id, status, started_at) VALUES (?, ?, 'success', ?)",
        (run_id, app_id, started_at),
    )
    lint_json = json.dumps({"overall_score": overall_score, "pass": True, "scores": {}, "failures": [], "warnings": []})
    conn.execute(
        "INSERT INTO run_outputs (run_id, lint_report_json) VALUES (?, ?)",
        (run_id, lint_json),
    )
    conn.commit()
    return run_id


def _make_atom(conn, review_status, created_at, updated_at):
    """Insert a minimal atom row."""
    atom_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO atoms "
        "(atom_id, atom_type, text_canonical, review_status, created_at, updated_at) "
        "VALUES (?, 'achievement', 'Test atom text', ?, ?, ?)",
        (atom_id, review_status, created_at, updated_at),
    )
    conn.commit()
    return atom_id


# ---------------------------------------------------------------------------
# Lint Score Trends
# ---------------------------------------------------------------------------


def test_lint_score_trends_weekly_averages(temp_db):
    """Seed runs across 4 weeks with known lint scores. Assert weekly averages match."""
    app_id = _make_application(temp_db)

    # Week 1 (2026-W02): two runs, scores 0.70 and 0.80 → avg 0.75
    _make_run_with_lint(temp_db, app_id, "2026-01-05T10:00:00", 0.70)
    _make_run_with_lint(temp_db, app_id, "2026-01-06T10:00:00", 0.80)

    # Week 2 (2026-W03): one run, score 0.85 → avg 0.85
    _make_run_with_lint(temp_db, app_id, "2026-01-12T10:00:00", 0.85)

    # Week 3 (2026-W04): one run, score 0.90 → avg 0.90
    _make_run_with_lint(temp_db, app_id, "2026-01-19T10:00:00", 0.90)

    # Week 4 (2026-W05): one run, score 0.95 → avg 0.95
    _make_run_with_lint(temp_db, app_id, "2026-01-26T10:00:00", 0.95)

    result = lint_score_trends(temp_db)

    assert len(result["weeks"]) == 4
    assert result["weeks"][0]["average"] == 0.75
    assert result["weeks"][1]["average"] == 0.85
    assert result["weeks"][2]["average"] == 0.9
    assert result["weeks"][3]["average"] == 0.95
    assert result["insufficient_data"] is False


def test_lint_score_trends_improving(temp_db):
    """Seed monotonically increasing lint scores across 6 weeks. Assert trend is 'improving'."""
    app_id = _make_application(temp_db)

    scores = [0.70, 0.73, 0.76, 0.79, 0.82, 0.85]
    base = datetime(2026, 1, 5)  # Monday of week 2
    for i, score in enumerate(scores):
        started_at = (base + timedelta(weeks=i)).isoformat()
        _make_run_with_lint(temp_db, app_id, started_at, score)

    result = lint_score_trends(temp_db)

    assert result["trend"] == "improving"
    assert result["insufficient_data"] is False


def test_lint_score_trends_declining(temp_db):
    """Seed monotonically decreasing lint scores across 6 weeks. Assert trend is 'declining'."""
    app_id = _make_application(temp_db)

    scores = [0.85, 0.82, 0.79, 0.76, 0.73, 0.70]
    base = datetime(2026, 1, 5)
    for i, score in enumerate(scores):
        started_at = (base + timedelta(weeks=i)).isoformat()
        _make_run_with_lint(temp_db, app_id, started_at, score)

    result = lint_score_trends(temp_db)

    assert result["trend"] == "declining"
    assert result["insufficient_data"] is False


def test_lint_score_trends_flat(temp_db):
    """Seed constant lint scores across 6 weeks. Assert trend is 'flat'."""
    app_id = _make_application(temp_db)

    base = datetime(2026, 1, 5)
    for i in range(6):
        started_at = (base + timedelta(weeks=i)).isoformat()
        _make_run_with_lint(temp_db, app_id, started_at, 0.80)

    result = lint_score_trends(temp_db)

    assert result["trend"] == "flat"
    assert result["insufficient_data"] is False


def test_lint_score_trends_insufficient_data(temp_db):
    """Seed runs in only 1 week. Assert insufficient data."""
    app_id = _make_application(temp_db)

    _make_run_with_lint(temp_db, app_id, "2026-01-05T10:00:00", 0.80)
    _make_run_with_lint(temp_db, app_id, "2026-01-06T10:00:00", 0.85)

    result = lint_score_trends(temp_db)

    assert result["insufficient_data"] is True
    assert result["trend"] is None


# ---------------------------------------------------------------------------
# Atom Freshness
# ---------------------------------------------------------------------------


def test_atom_freshness_buckets(temp_db):
    """Seed 10 accepted atoms across three buckets. Assert percentages match."""
    now = datetime(2026, 2, 23, 12, 0, 0, tzinfo=timezone.utc)
    recent_date = (now - timedelta(days=30)).isoformat()
    mid_date = (now - timedelta(days=365)).isoformat()
    old_date = (now - timedelta(days=730)).isoformat()

    # 4 recent, 3 mid, 3 old
    for _ in range(4):
        _make_atom(temp_db, "accepted", recent_date, recent_date)
    for _ in range(3):
        _make_atom(temp_db, "accepted", mid_date, mid_date)
    for _ in range(3):
        _make_atom(temp_db, "accepted", old_date, old_date)

    with patch("pipeline.insights.datetime") as mock_dt:
        mock_dt.now.return_value = now
        mock_dt.side_effect = lambda *args, **kw: datetime(*args, **kw)
        result = atom_freshness(temp_db)

    assert result["< 6 months"] == 40.0
    assert result["6-18 months"] == 30.0
    assert result["18+ months"] == 30.0
    assert result["total"] == 10


def test_atom_freshness_all_recent(temp_db):
    """Seed all atoms within 6 months. Assert 100% in recent bucket."""
    now = datetime(2026, 2, 23, 12, 0, 0, tzinfo=timezone.utc)
    recent_date = (now - timedelta(days=30)).isoformat()

    for _ in range(5):
        _make_atom(temp_db, "accepted", recent_date, recent_date)

    with patch("pipeline.insights.datetime") as mock_dt:
        mock_dt.now.return_value = now
        mock_dt.side_effect = lambda *args, **kw: datetime(*args, **kw)
        result = atom_freshness(temp_db)

    assert result["< 6 months"] == 100.0
    assert result["6-18 months"] == 0.0
    assert result["18+ months"] == 0.0


def test_atom_freshness_empty_db(temp_db):
    """Call on empty DB. Assert no error and zero total."""
    result = atom_freshness(temp_db)

    assert result["total"] == 0
    assert result["< 6 months"] == 0.0
    assert result["6-18 months"] == 0.0
    assert result["18+ months"] == 0.0


# ---------------------------------------------------------------------------
# Format Insights
# ---------------------------------------------------------------------------


def test_insights_format_all_sections():
    """Call format_insights with a complete data dict. Assert all section headers present."""
    data = {
        "lint_trends": {
            "weeks": [
                {"week": "2026-W02", "average": 0.75},
                {"week": "2026-W03", "average": 0.85},
            ],
            "trend": "improving",
            "insufficient_data": False,
        },
        "atom_freshness": {
            "< 6 months": 50.0,
            "6-18 months": 30.0,
            "18+ months": 20.0,
            "total": 10,
        },
        "company_history": [{"company": "Acme Corp", "count": 3}],
        "atom_usage": [{"atom_id": "a1", "times_used": 5}],
        "archetype_analytics": [{"archetype": "technical", "count": 7}],
    }

    output = format_insights(data)

    assert "=== Insights Report ===" in output
    assert "--- Lint Score Trends ---" in output
    assert "--- Atom Freshness ---" in output
    assert "--- Company History ---" in output
    assert "--- Atom Usage ---" in output
    assert "--- Archetype Distribution ---" in output
    assert "improving" in output
    assert "50.0%" in output


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------


def test_insights_cli_entry_point():
    """Verify that insights_cli function exists in pipeline.cli and is callable."""
    from pipeline.cli import insights_cli

    assert callable(insights_cli)


def test_insights_cli_help():
    """insights --help exits with code 0."""
    from pipeline.cli import insights_cli

    with pytest.raises(SystemExit) as exc_info:
        insights_cli(["--help"])
    assert exc_info.value.code == 0
