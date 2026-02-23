"""Tests for pipeline.dashboard — status dashboard queries and formatting."""

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from pipeline.dashboard import archetype_analytics, dashboard_summary, format_dashboard


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _setup_db(tmp_path) -> str:
    """Create a temp DB with all migrations applied; return path string."""
    from pipeline.db.migrator import run_migrations

    db_path = tmp_path / "test.db"
    run_migrations(str(db_path))
    return str(db_path)


def _open(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_application(
    conn: sqlite3.Connection,
    app_id: str | None = None,
    status: str = "captured",
    company: str = "Acme Corp",
    job_title: str = "Senior Engineer",
    captured_at: str = "2026-02-22T00:00:00",
) -> str:
    if app_id is None:
        app_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO applications
            (application_id, source, source_url, captured_at, company,
             job_title, description, status)
        VALUES (?, 'manual', 'https://example.com', ?,
                ?, ?, 'JD text', ?)
        """,
        (app_id, captured_at, company, job_title, status),
    )
    conn.commit()
    return app_id


def _insert_analysis(
    conn: sqlite3.Connection,
    application_id: str,
    role_archetype: str = "engineering",
    seniority_level: str = "senior",
    status: str = "confirmed",
) -> None:
    """Insert an application_analysis record for a given application."""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute(
        """
        INSERT INTO application_analysis
            (application_id, role_archetype, seniority_level, status,
             rubric, must_haves, nice_to_haves, keywords,
             company_context, role_summary, analysis_version,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, '{}', '[]', '[]', '[]', '', '', 'test-v1', ?, ?)
        """,
        (application_id, role_archetype, seniority_level, status, now_iso, now_iso),
    )
    conn.commit()


def _insert_run(
    conn: sqlite3.Connection,
    run_id: str,
    app_id: str,
    status: str = "success",
    started_at: str = "2026-02-22T14:30:00",
) -> None:
    conn.execute(
        """
        INSERT INTO runs
            (run_id, application_id, started_at, pipeline_version, status)
        VALUES (?, ?, ?, 'test', ?)
        """,
        (run_id, app_id, started_at, status),
    )
    conn.commit()


def _insert_run_output(
    conn: sqlite3.Connection,
    run_id: str,
    lint_report_json: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO run_outputs (run_id, lint_report_json)
        VALUES (?, ?)
        """,
        (run_id, lint_report_json),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# dashboard_summary tests (from Story 15.1)
# ---------------------------------------------------------------------------


def test_dashboard_summary_counts(tmp_path):
    """Seed a temp DB with applications in each status. Assert correct counts."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    for _ in range(3):
        _insert_application(conn, status="captured")
    for _ in range(2):
        _insert_application(conn, status="drafted")
    for _ in range(4):
        _insert_application(conn, status="applied")
    for _ in range(2):
        _insert_application(conn, status="rejected")
    for _ in range(1):
        _insert_application(conn, status="offer")

    summary = dashboard_summary(conn)
    conn.close()

    counts = summary["status_counts"]
    assert counts.get("captured", 0) == 3
    assert counts.get("drafted", 0) == 2
    assert counts.get("applied", 0) == 4
    assert counts.get("rejected", 0) == 2
    assert counts.get("offer", 0) == 1
    assert summary["total_applications"] == 12


def test_dashboard_summary_last_application(tmp_path):
    """Seed applications at known timestamps. Assert last_application_at matches most recent."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    _insert_application(conn, captured_at="2026-02-10T00:00:00")
    _insert_application(conn, captured_at="2026-02-20T12:00:00")
    _insert_application(conn, captured_at="2026-02-15T00:00:00")

    summary = dashboard_summary(conn)
    conn.close()

    assert summary["last_application_at"] == "2026-02-20T12:00:00"


def test_dashboard_summary_weekly_monthly(tmp_path):
    """Seed applications spanning current week and month. Assert counts are correct."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    now = datetime.now(timezone.utc)

    today_iso = now.strftime("%Y-%m-%dT%H:%M:%S")
    _insert_application(conn, captured_at=today_iso)
    _insert_application(conn, captured_at=today_iso)

    earlier_this_month = now.replace(day=1, hour=1, minute=0, second=0)
    if (now - earlier_this_month).days >= 8:
        for _ in range(3):
            _insert_application(conn, captured_at=earlier_this_month.strftime("%Y-%m-%dT%H:%M:%S"))

    last_month = now.replace(day=1) - timedelta(days=1)
    _insert_application(conn, captured_at=last_month.strftime("%Y-%m-%dT%H:%M:%S"))

    summary = dashboard_summary(conn)
    conn.close()

    assert summary["this_week_count"] >= 2
    assert summary["this_month_count"] >= 2
    assert summary["this_month_count"] <= summary["total_applications"] - 1


def test_dashboard_summary_avg_lint_score(tmp_path):
    """Seed 10 completed runs with known lint scores. Assert average matches."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    scores = [0.75, 0.80, 0.85, 0.90, 0.78, 0.82, 0.88, 0.79, 0.81, 0.82]
    expected_avg = round(sum(scores) / len(scores), 2)

    for i, score in enumerate(scores):
        app_id = _insert_application(conn, captured_at=f"2026-02-{10+i:02d}T00:00:00")
        run_id = str(uuid.uuid4())
        _insert_run(conn, run_id, app_id, status="success",
                    started_at=f"2026-02-{10+i:02d}T14:00:00")
        lint_json = json.dumps({"overall_score": score})
        _insert_run_output(conn, run_id, lint_report_json=lint_json)

    summary = dashboard_summary(conn)
    conn.close()

    assert summary["avg_lint_score"] is not None
    assert abs(summary["avg_lint_score"] - expected_avg) < 0.01


def test_dashboard_summary_intermediate_states(tmp_path):
    """Seed captured apps with no runs and drafted apps with no outputs."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    cap_id_1 = _insert_application(conn, status="captured", company="NoCo1", job_title="Role1")
    cap_id_2 = _insert_application(conn, status="captured", company="NoCo2", job_title="Role2")

    cap_with_run = _insert_application(conn, status="captured", company="HasRun", job_title="Role3")
    run_id = str(uuid.uuid4())
    _insert_run(conn, run_id, cap_with_run)

    drafted_id = _insert_application(conn, status="drafted", company="DraftCo", job_title="Role4")
    draft_run_id = str(uuid.uuid4())
    _insert_run(conn, draft_run_id, drafted_id, status="success")

    drafted_with_out = _insert_application(conn, status="drafted", company="DraftDone", job_title="Role5")
    done_run_id = str(uuid.uuid4())
    _insert_run(conn, done_run_id, drafted_with_out, status="success")
    _insert_run_output(conn, done_run_id)

    summary = dashboard_summary(conn)
    conn.close()

    intermediate_ids = [a["application_id"] for a in summary["intermediate_state_applications"]]
    assert cap_id_1 in intermediate_ids
    assert cap_id_2 in intermediate_ids
    assert drafted_id in intermediate_ids
    assert cap_with_run not in intermediate_ids
    assert drafted_with_out not in intermediate_ids


def test_dashboard_summary_empty_db(tmp_path):
    """Call dashboard_summary on empty DB. Assert all counts are 0."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    summary = dashboard_summary(conn)
    conn.close()

    assert summary["total_applications"] == 0
    assert summary["status_counts"] == {}
    assert summary["last_application_at"] is None
    assert summary["last_application_ago"] is None
    assert summary["this_week_count"] == 0
    assert summary["this_month_count"] == 0
    assert summary["avg_lint_score"] is None
    assert summary["intermediate_state_applications"] == []


def test_format_dashboard_output():
    """Call format_dashboard with a known summary dict. Assert expected sections."""
    summary = {
        "status_counts": {"captured": 3, "drafted": 2, "applied": 4},
        "total_applications": 9,
        "last_application_at": "2026-02-20T12:00:00",
        "last_application_ago": "3 days ago",
        "this_week_count": 2,
        "this_month_count": 5,
        "avg_lint_score": 0.82,
        "lint_score_count": 10,
        "intermediate_state_applications": [
            {
                "application_id": "app-1",
                "company": "Acme Corp",
                "job_title": "Engineer",
                "status": "captured",
                "reason": "captured with no runs",
            },
        ],
    }

    output = format_dashboard(summary)

    assert "Job Search Status" in output
    assert "captured" in output
    assert "drafted" in output
    assert "applied" in output
    assert "3 days ago" in output
    assert "This week: 2" in output
    assert "This month: 5" in output
    assert "Avg lint score (last 10): 0.82" in output
    assert "Needs Attention" in output
    assert "Acme Corp" in output


def test_format_dashboard_empty():
    """format_dashboard with zero applications shows 'No applications yet.'"""
    summary = {
        "status_counts": {},
        "total_applications": 0,
        "last_application_at": None,
        "last_application_ago": None,
        "this_week_count": 0,
        "this_month_count": 0,
        "avg_lint_score": None,
        "lint_score_count": 0,
        "intermediate_state_applications": [],
    }

    output = format_dashboard(summary)
    assert "No applications yet" in output


def test_format_dashboard_no_lint():
    """format_dashboard with no lint scores shows N/A."""
    summary = {
        "status_counts": {"captured": 1},
        "total_applications": 1,
        "last_application_at": "2026-02-20T12:00:00",
        "last_application_ago": "1 day ago",
        "this_week_count": 1,
        "this_month_count": 1,
        "avg_lint_score": None,
        "lint_score_count": 0,
        "intermediate_state_applications": [],
    }

    output = format_dashboard(summary)
    assert "N/A" in output
    assert "No applications need attention" in output


# ---------------------------------------------------------------------------
# archetype_analytics tests (Story 15.4)
# ---------------------------------------------------------------------------


def _seed_confirmed_analysis(
    conn: sqlite3.Connection,
    role_archetype: str = "engineering",
    seniority_level: str = "senior",
) -> str:
    """Insert an application + confirmed analysis, return app_id."""
    app_id = _insert_application(conn)
    _insert_analysis(conn, app_id, role_archetype=role_archetype,
                     seniority_level=seniority_level, status="confirmed")
    return app_id


def test_archetype_counts(tmp_path):
    """Seed 5 confirmed analyses with known archetypes. Assert archetype_counts."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    # 3 engineering, 1 product, 1 data
    for _ in range(3):
        _seed_confirmed_analysis(conn, role_archetype="engineering")
    _seed_confirmed_analysis(conn, role_archetype="product")
    _seed_confirmed_analysis(conn, role_archetype="data")

    result = archetype_analytics(conn)
    conn.close()

    assert result["archetype_counts"] == {"engineering": 3, "product": 1, "data": 1}
    assert result["total"] == 5


def test_seniority_counts(tmp_path):
    """Seed 5 confirmed analyses with known seniority levels. Assert seniority_counts."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    # 2 senior, 2 staff, 1 lead
    for _ in range(2):
        _seed_confirmed_analysis(conn, seniority_level="senior")
    for _ in range(2):
        _seed_confirmed_analysis(conn, seniority_level="staff")
    _seed_confirmed_analysis(conn, seniority_level="lead")

    result = archetype_analytics(conn)
    conn.close()

    assert result["seniority_counts"] == {"senior": 2, "staff": 2, "lead": 1}


def test_cross_tabulation(tmp_path):
    """Seed 4 confirmed analyses with known archetype/seniority combos. Assert matrix."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    # 2 engineering/senior, 1 engineering/staff, 1 product/senior
    for _ in range(2):
        _seed_confirmed_analysis(conn, role_archetype="engineering", seniority_level="senior")
    _seed_confirmed_analysis(conn, role_archetype="engineering", seniority_level="staff")
    _seed_confirmed_analysis(conn, role_archetype="product", seniority_level="senior")

    result = archetype_analytics(conn)
    conn.close()

    matrix = result["matrix"]
    assert matrix["engineering"]["senior"] == 2
    assert matrix["engineering"]["staff"] == 1
    assert matrix["product"]["senior"] == 1
    # Other cells should not exist (sparse representation)
    assert "staff" not in matrix.get("product", {})


def test_concentration_flag_above_threshold(tmp_path):
    """Seed 10 confirmed analyses with 7 in one archetype (70% > 60%). Assert warning."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    # 7 engineering, 2 product, 1 data
    for _ in range(7):
        _seed_confirmed_analysis(conn, role_archetype="engineering")
    for _ in range(2):
        _seed_confirmed_analysis(conn, role_archetype="product")
    _seed_confirmed_analysis(conn, role_archetype="data")

    result = archetype_analytics(conn)
    conn.close()

    assert len(result["concentration_warnings"]) == 1
    assert "heavily concentrated in engineering" in result["concentration_warnings"][0]


def test_concentration_flag_below_threshold(tmp_path):
    """Seed 10 confirmed analyses with none exceeding 60%. Assert no warnings."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    # 5 engineering, 3 product, 2 data (50% max)
    for _ in range(5):
        _seed_confirmed_analysis(conn, role_archetype="engineering")
    for _ in range(3):
        _seed_confirmed_analysis(conn, role_archetype="product")
    for _ in range(2):
        _seed_confirmed_analysis(conn, role_archetype="data")

    result = archetype_analytics(conn)
    conn.close()

    assert result["concentration_warnings"] == []


def test_archetype_excludes_draft(tmp_path):
    """Seed 3 confirmed + 2 draft analyses. Assert only 3 are counted."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    # 3 confirmed
    for _ in range(3):
        _seed_confirmed_analysis(conn, role_archetype="engineering")

    # 2 draft
    for _ in range(2):
        app_id = _insert_application(conn)
        _insert_analysis(conn, app_id, role_archetype="product", status="draft")

    result = archetype_analytics(conn)
    conn.close()

    assert result["total"] == 3
    assert result["archetype_counts"] == {"engineering": 3}
    assert "product" not in result["archetype_counts"]


def test_archetype_empty_db(tmp_path):
    """Call on empty DB. Assert all counts are 0 and no exceptions."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    result = archetype_analytics(conn)
    conn.close()

    assert result["archetype_counts"] == {}
    assert result["seniority_counts"] == {}
    assert result["matrix"] == {}
    assert result["concentration_warnings"] == []
    assert result["total"] == 0
