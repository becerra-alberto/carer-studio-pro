"""Tests for pipeline.insights — lint score trends, atom freshness, and insights CLI."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from pipeline.insights import (
    _has_sufficient_traction_data,
    atom_freshness,
    compile_insights,
    format_insights,
    format_insights_report,
    lint_score_trends,
    low_traction_patterns,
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


# ---------------------------------------------------------------------------
# Low-Traction Pattern Detection (Story 17.2)
# ---------------------------------------------------------------------------


def _setup_traction_db(tmp_path):
    """Create a temp DB with all migrations applied and return an open connection."""
    import sqlite3 as _sqlite3

    from pipeline.db.migrator import get_connection, run_migrations

    db_path = tmp_path / "test.db"
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_traction_application(
    conn,
    status="applied",
    app_id=None,
):
    if app_id is None:
        app_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO applications
            (application_id, source, source_url, captured_at, status)
        VALUES (?, 'manual', 'https://example.com', '2026-01-01T00:00:00', ?)
        """,
        (app_id, status),
    )
    return app_id


def _insert_traction_analysis(
    conn,
    app_id,
    role_archetype="engineering",
    seniority_level="senior",
):
    conn.execute(
        """
        INSERT INTO application_analysis
            (application_id, role_archetype, seniority_level, status,
             rubric, must_haves, nice_to_haves, keywords, company_context,
             role_summary, analysis_version, created_at, updated_at)
        VALUES (?, ?, ?, 'confirmed',
                '{}', '[]', '[]', '[]', '', '', 'v1',
                '2026-01-01T00:00:00', '2026-01-01T00:00:00')
        """,
        (app_id, role_archetype, seniority_level),
    )


def _seed_traction_group(
    conn,
    role_archetype,
    seniority_level,
    statuses,
):
    """Insert applications + analysis records for a given group. Returns app IDs."""
    ids = []
    for status in statuses:
        app_id = _insert_traction_application(conn, status=status)
        _insert_traction_analysis(conn, app_id, role_archetype=role_archetype, seniority_level=seniority_level)
        ids.append(app_id)
    conn.commit()
    return ids


def test_low_traction_detected(tmp_path):
    """AC1: 4 rejected apps in same group -> pattern flagged."""
    conn = _setup_traction_db(tmp_path)
    _seed_traction_group(conn, "engineering", "senior", ["rejected", "rejected", "rejected", "rejected"])

    patterns = low_traction_patterns(conn)

    assert len(patterns) == 1
    p = patterns[0]
    assert p["role_archetype"] == "engineering"
    assert p["seniority_level"] == "senior"
    assert p["total_applications"] == 4
    assert p["progressed_count"] == 0


def test_no_traction_when_progressed(tmp_path):
    """AC2: 5 apps with 2 interviewing -> no pattern for that group."""
    conn = _setup_traction_db(tmp_path)
    _seed_traction_group(
        conn,
        "product",
        "mid",
        ["rejected", "rejected", "rejected", "interviewing", "interviewing"],
    )

    patterns = low_traction_patterns(conn)

    assert patterns == []


def test_insufficient_data_excluded(tmp_path):
    """AC3: only 2 rejected apps in a group -> not flagged (below minimum)."""
    conn = _setup_traction_db(tmp_path)
    _seed_traction_group(conn, "data", "senior", ["rejected", "rejected"])

    patterns = low_traction_patterns(conn)

    assert patterns == []


def test_multiple_groups_detected(tmp_path):
    """AC4: two low-traction groups and one passing group -> correct groups flagged."""
    conn = _setup_traction_db(tmp_path)
    # Low traction group 1
    _seed_traction_group(conn, "engineering", "senior", ["rejected", "rejected", "rejected"])
    # Low traction group 2 -- applied counts as outcome status
    _seed_traction_group(conn, "operations", "mid", ["applied", "applied", "applied", "applied"])
    # Passing group -- has interviews
    _seed_traction_group(conn, "product", "senior", ["rejected", "rejected", "rejected", "interviewing", "interviewing"])

    patterns = low_traction_patterns(conn)

    assert len(patterns) == 2
    archetypes = {(p["role_archetype"], p["seniority_level"]) for p in patterns}
    assert ("engineering", "senior") in archetypes
    assert ("operations", "mid") in archetypes
    assert ("product", "senior") not in archetypes


def test_in_progress_apps_excluded(tmp_path):
    """AC5: captured/drafted apps not counted toward minimum or in totals."""
    conn = _setup_traction_db(tmp_path)
    # 2 rejected (outcome) + 5 captured/drafted (in-progress) -> total_outcome=2 < 3 -> not flagged
    _seed_traction_group(
        conn,
        "design",
        "mid",
        ["rejected", "rejected", "captured", "captured", "drafted", "drafted", "drafted"],
    )

    patterns = low_traction_patterns(conn)

    assert patterns == []


def test_empty_database(tmp_path):
    """Empty DB -> empty list returned."""
    conn = _setup_traction_db(tmp_path)

    patterns = low_traction_patterns(conn)

    assert patterns == []


def test_warning_message_format(tmp_path):
    """AC1/AC6: warning string matches PRD-specified format."""
    conn = _setup_traction_db(tmp_path)
    _seed_traction_group(conn, "engineering", "senior", ["rejected", "rejected", "rejected"])

    patterns = low_traction_patterns(conn)

    assert len(patterns) == 1
    expected_prefix = "Low traction detected: 3 applications to engineering/senior roles with no interviews."
    assert patterns[0]["warning"].startswith(expected_prefix)
    assert "atom coverage" in patterns[0]["warning"]
    assert "targeting" in patterns[0]["warning"]


def test_mixed_statuses_in_group(tmp_path):
    """applied + rejected (none progressed) -> flagged; add interviewing -> no longer flagged."""
    conn = _setup_traction_db(tmp_path)

    # Seed 3 apps: applied + rejected, none progressed -> should flag
    _seed_traction_group(conn, "leadership", "manager", ["applied", "rejected", "applied"])
    patterns = low_traction_patterns(conn)
    assert len(patterns) == 1
    assert patterns[0]["role_archetype"] == "leadership"

    # Add an interviewing app to the same group -> should no longer flag
    app_id = _insert_traction_application(conn, status="interviewing")
    _insert_traction_analysis(conn, app_id, role_archetype="leadership", seniority_level="manager")
    conn.commit()

    patterns_after = low_traction_patterns(conn)
    assert patterns_after == []


def test_has_sufficient_data_false_when_empty(tmp_path):
    """_has_sufficient_traction_data returns False on empty DB."""
    conn = _setup_traction_db(tmp_path)
    assert _has_sufficient_traction_data(conn) is False


def test_has_sufficient_data_false_when_all_groups_below_threshold(tmp_path):
    """_has_sufficient_traction_data returns False when no group has 3+ outcome apps."""
    conn = _setup_traction_db(tmp_path)
    _seed_traction_group(conn, "data", "senior", ["rejected", "rejected"])

    assert _has_sufficient_traction_data(conn) is False


def test_has_sufficient_data_true_when_group_reaches_threshold(tmp_path):
    """_has_sufficient_traction_data returns True when any group has 3+ outcome apps."""
    conn = _setup_traction_db(tmp_path)
    _seed_traction_group(conn, "engineering", "mid", ["rejected", "rejected", "rejected"])

    assert _has_sufficient_traction_data(conn) is True


def test_insights_cli_displays_low_traction(tmp_path):
    """AC6: insights CLI prints low-traction warnings when patterns exist."""
    conn = _setup_traction_db(tmp_path)
    _seed_traction_group(conn, "engineering", "senior", ["rejected", "rejected", "rejected"])

    report = format_insights_report(conn)
    conn.close()

    assert "Low traction detected" in report
    assert "engineering/senior" in report


def test_insights_cli_no_output_when_no_patterns(tmp_path):
    """AC7: no warning section when all groups progress (no low-traction patterns)."""
    conn = _setup_traction_db(tmp_path)

    # All apps have progressed -> no low traction
    _seed_traction_group(conn, "product", "mid", ["rejected", "rejected", "interviewing"])

    report = format_insights_report(conn)
    conn.close()

    assert "Low traction detected" not in report
    assert "Low-Traction Warnings" not in report


def test_insights_cli_insufficient_data_note(tmp_path):
    """Insufficient data -> note printed instead of warnings."""
    conn = _setup_traction_db(tmp_path)

    # Only 2 apps -> insufficient data
    _seed_traction_group(conn, "data", "senior", ["rejected", "rejected"])

    report = format_insights_report(conn)
    conn.close()

    assert "Insufficient outcome data for traction analysis" in report
    assert "Low traction detected" not in report


# ---------------------------------------------------------------------------
# Story 17.4 Edge Case Tests
# ---------------------------------------------------------------------------


def test_no_feedback_in_traction_analysis(tmp_path):
    """Applications with status transitions but no feedback: traction analysis works correctly."""
    conn = _setup_traction_db(tmp_path)
    _seed_traction_group(conn, "engineering", "mid", ["rejected", "rejected", "rejected"])
    # No application_feedback records inserted

    patterns = low_traction_patterns(conn)
    conn.close()

    # Should detect pattern based on status alone
    assert len(patterns) == 1
    assert patterns[0]["role_archetype"] == "engineering"
    assert patterns[0]["seniority_level"] == "mid"


def test_application_without_analysis_excluded(tmp_path):
    """Applications with no analysis record are excluded from traction analysis."""
    conn = _setup_traction_db(tmp_path)
    # Insert apps without analysis records
    for _ in range(5):
        _insert_traction_application(conn, status="rejected")
    conn.commit()

    patterns = low_traction_patterns(conn)
    conn.close()

    # No analysis -> no archetype/seniority -> not included
    assert len(patterns) == 0


def test_feedback_plus_traction_independence(tmp_path):
    """Verify low_traction_patterns uses status data only; feedback does not affect detection."""
    conn = _setup_traction_db(tmp_path)
    app_ids = _seed_traction_group(conn, "product", "senior", ["rejected", "rejected", "rejected"])

    # Insert feedback records for these applications
    for app_id in app_ids:
        conn.execute(
            """INSERT INTO application_feedback
               (feedback_id, application_id, feedback_text, feedback_source, recorded_at)
               VALUES (?, ?, ?, ?, ?)""",
            (str(uuid.uuid4()), app_id, "Need more cloud experience", "recruiter", "2026-02-23T10:00:00+00:00"),
        )
    conn.commit()

    patterns = low_traction_patterns(conn)
    conn.close()

    # Traction is still detected (status-based)
    assert len(patterns) == 1
    p = patterns[0]
    assert p["role_archetype"] == "product"
    assert p["seniority_level"] == "senior"
    assert "cloud experience" not in p["warning"]
    assert "recruiter" not in p["warning"]


def test_empty_database_all_features_no_crash(tmp_path):
    """Run low_traction_patterns against completely empty DB; verify no crashes."""
    conn = _setup_traction_db(tmp_path)

    patterns = low_traction_patterns(conn)
    conn.close()

    assert patterns == []


def test_exactly_three_threshold(tmp_path):
    """Verify exactly 3 applications triggers analysis (boundary condition)."""
    conn = _setup_traction_db(tmp_path)
    _seed_traction_group(conn, "data", "mid", ["rejected", "rejected", "rejected"])

    patterns = low_traction_patterns(conn)
    conn.close()

    assert len(patterns) == 1
    assert patterns[0]["total_applications"] == 3


def test_offer_counts_as_progressed(tmp_path):
    """Applications with 'offer' status count as progressed (not low traction)."""
    conn = _setup_traction_db(tmp_path)
    _seed_traction_group(conn, "product", "mid", ["rejected", "rejected", "rejected"])
    app_id = _insert_traction_application(conn, status="offer")
    _insert_traction_analysis(conn, app_id, role_archetype="product", seniority_level="mid")
    conn.commit()

    patterns = low_traction_patterns(conn)
    conn.close()

    # 1 offer = progressed > 0 -> not low traction
    flagged = any(p["role_archetype"] == "product" and p["seniority_level"] == "mid" for p in patterns)
    assert not flagged


def test_mixed_statuses_not_flagged_when_one_progresses(tmp_path):
    """Add one interviewing to a previously low-traction group; verify no longer flagged."""
    conn = _setup_traction_db(tmp_path)
    _seed_traction_group(conn, "leadership", "director", ["applied", "rejected"])
    app_id = _insert_traction_application(conn, status="interviewing")
    _insert_traction_analysis(conn, app_id, role_archetype="leadership", seniority_level="director")
    conn.commit()

    patterns = low_traction_patterns(conn)
    conn.close()

    flagged = any(p["role_archetype"] == "leadership" and p["seniority_level"] == "director" for p in patterns)
    assert not flagged
