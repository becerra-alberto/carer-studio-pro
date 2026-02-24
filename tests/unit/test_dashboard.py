"""Tests for pipeline.dashboard — status dashboard queries, formatting, and analytics."""

from __future__ import annotations

import datetime
import json
import sqlite3
import uuid
from datetime import timedelta, timezone

import pytest

from pipeline.dashboard import (
    archetype_analytics,
    atom_company_matrix,
    atom_usage,
    company_history,
    dashboard_summary,
    format_dashboard,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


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
    *,
    application_id: str | None = None,
) -> str:
    """Insert an application. Supports both positional and keyword-only styles."""
    if app_id is None:
        app_id = application_id or str(uuid.uuid4())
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


def _insert_application_kw(
    conn,
    *,
    company: str = "Acme Corp",
    captured_at: str | None = None,
    status: str = "captured",
    application_id: str | None = None,
) -> str:
    """Keyword-only insert for story 15.3 tests using temp_db fixture."""
    app_id = application_id or str(uuid.uuid4())
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (app_id, "manual", "", captured_at or _now(), company, "Engineer", status),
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
    now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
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


def _insert_atom(
    conn,
    *,
    atom_id: str | None = None,
    atom_type: str = "achievement",
    text_canonical: str = "Did something great",
    review_status: str = "accepted",
) -> str:
    aid = atom_id or str(uuid.uuid4())
    now = _now()
    conn.execute(
        "INSERT INTO atoms "
        "(atom_id, atom_type, text_canonical, review_status, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (aid, atom_type, text_canonical, review_status, now, now),
    )
    conn.commit()
    return aid


def _insert_run(
    conn: sqlite3.Connection,
    run_id: str,
    app_id: str,
    status: str = "success",
    started_at: str = "2026-02-22T14:30:00",
    *,
    application_id: str | None = None,
) -> str:
    """Insert a run. Supports both positional and keyword-only styles."""
    actual_app_id = application_id or app_id
    conn.execute(
        """
        INSERT INTO runs
            (run_id, application_id, started_at, pipeline_version, status)
        VALUES (?, ?, ?, 'test', ?)
        """,
        (run_id, actual_app_id, started_at, status),
    )
    conn.commit()
    return run_id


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


def _insert_run_selection(conn, *, run_id: str, atom_id: str, rank_score: float = 1.0) -> None:
    conn.execute(
        "INSERT INTO run_selections (run_id, atom_id, rank_score, rank_position) "
        "VALUES (?, ?, ?, ?)",
        (run_id, atom_id, rank_score, 1),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Dashboard Summary Tests (Story 15.1)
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

    now = datetime.datetime.now(timezone.utc)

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
    """Seed captured apps with no runs and drafted apps with no outputs.
    Assert intermediate_state_applications contains expected IDs."""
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
    """Call dashboard_summary on empty DB. Assert all counts are 0 and no exceptions."""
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


def test_status_cli_entry_point():
    """Verify that status_cli function exists in pipeline.cli and is callable."""
    from pipeline.cli import status_cli

    assert callable(status_cli)


def test_status_cli_help():
    """status --help exits with code 0 and shows expected options."""
    from pipeline.cli import status_cli

    with pytest.raises(SystemExit) as exc_info:
        status_cli(["--help"])
    assert exc_info.value.code == 0


def test_status_cli_runs_on_empty_db(tmp_path, capsys):
    """status command on empty DB prints without errors."""
    from pipeline.cli import status_cli

    db_path = _setup_db(tmp_path)

    status_cli(["--db", db_path])

    captured = capsys.readouterr()
    assert "No applications yet" in captured.out


def test_status_cli_with_data(tmp_path, capsys):
    """status command with seeded data shows counts."""
    from pipeline.cli import status_cli

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, status="captured")
    _insert_application(conn, status="applied")
    conn.close()

    status_cli(["--db", db_path])

    captured = capsys.readouterr()
    assert "captured" in captured.out
    assert "applied" in captured.out


def test_status_registered_in_pyproject():
    """status is registered in pyproject.toml [project.scripts]."""
    import tomllib
    from pathlib import Path

    pyproject_path = Path(__file__).resolve().parent.parent.parent / "pyproject.toml"
    with open(pyproject_path, "rb") as f:
        data = tomllib.load(f)

    scripts = data.get("project", {}).get("scripts", {})
    assert "status" in scripts, "status not in [project.scripts]"
    assert scripts["status"] == "pipeline.cli:status_cli"


# ---------------------------------------------------------------------------
# Company History Tests (Story 15.3)
# ---------------------------------------------------------------------------


class TestCompanyHistoryCounts:
    """AC1+AC2: Correct counts, sorted by count descending."""

    def test_company_history_counts(self, temp_db):
        _insert_application_kw(temp_db, company="Acme Corp")
        _insert_application_kw(temp_db, company="Acme Corp")
        _insert_application_kw(temp_db, company="Acme Corp")
        _insert_application_kw(temp_db, company="Beta Inc")

        result = company_history(temp_db)

        assert len(result) == 2
        assert result[0]["company"] == "Acme Corp"
        assert result[0]["count"] == 3
        assert result[0]["repeat"] is True
        assert result[1]["company"] == "Beta Inc"
        assert result[1]["count"] == 1
        assert result[1]["repeat"] is False

    def test_company_history_sorted_descending(self, temp_db):
        _insert_application_kw(temp_db, company="Alpha")
        _insert_application_kw(temp_db, company="Alpha")
        _insert_application_kw(temp_db, company="Alpha")
        _insert_application_kw(temp_db, company="Gamma")
        _insert_application_kw(temp_db, company="Gamma")
        _insert_application_kw(temp_db, company="Beta")

        result = company_history(temp_db)

        counts = [r["count"] for r in result]
        assert counts == [3, 2, 1]


class TestCompanyHistoryLastApplied:
    """AC1: last_applied matches most recent timestamp."""

    def test_company_history_last_applied(self, temp_db):
        _insert_application_kw(temp_db, company="Acme Corp", captured_at="2025-01-01T00:00:00Z")
        _insert_application_kw(temp_db, company="Acme Corp", captured_at="2025-06-15T12:00:00Z")

        result = company_history(temp_db)

        assert len(result) == 1
        assert result[0]["last_applied"] == "2025-06-15T12:00:00Z"


class TestCompanyHistoryEmpty:
    """AC7: Empty database returns empty list."""

    def test_company_history_empty_db(self, temp_db):
        result = company_history(temp_db)
        assert result == []


# ---------------------------------------------------------------------------
# Atom Usage Tests (Story 15.3)
# ---------------------------------------------------------------------------


class TestAtomUsageRanking:
    """AC4: Atoms ranked by selection count, dead weight flagged."""

    def test_atom_usage_ranking(self, temp_db):
        atom_a = _insert_atom(temp_db, atom_id="atom-a", text_canonical="Atom A")
        atom_b = _insert_atom(temp_db, atom_id="atom-b", text_canonical="Atom B")
        atom_c = _insert_atom(temp_db, atom_id="atom-c", text_canonical="Atom C")

        for i in range(5):
            app_id = _insert_application_kw(temp_db, company=f"Co-{i}")
            run_id = f"run-a-{i}"
            _insert_run(temp_db, run_id, app_id)
            _insert_run_selection(temp_db, run_id=run_id, atom_id=atom_a)

        for i in range(2):
            app_id = _insert_application_kw(temp_db, company=f"Co-b-{i}")
            run_id = f"run-b-{i}"
            _insert_run(temp_db, run_id, app_id)
            _insert_run_selection(temp_db, run_id=run_id, atom_id=atom_b)

        result = atom_usage(temp_db)

        assert len(result) == 3
        assert result[0]["atom_id"] == "atom-a"
        assert result[0]["selection_count"] == 5
        assert result[0]["dead_weight"] is False
        assert result[1]["atom_id"] == "atom-b"
        assert result[1]["selection_count"] == 2
        assert result[1]["dead_weight"] is False
        assert result[2]["atom_id"] == "atom-c"
        assert result[2]["selection_count"] == 0
        assert result[2]["dead_weight"] is True


class TestAtomUsageExcludesRejected:
    """AC5: Rejected atoms excluded from results."""

    def test_atom_usage_excludes_rejected(self, temp_db):
        accepted_id = _insert_atom(temp_db, atom_id="atom-accepted", review_status="accepted")
        rejected_id = _insert_atom(temp_db, atom_id="atom-rejected", review_status="rejected")

        app_id = _insert_application_kw(temp_db, company="TestCo")
        run_id = "run-mixed"
        _insert_run(temp_db, run_id, app_id)
        _insert_run_selection(temp_db, run_id=run_id, atom_id=accepted_id)
        _insert_run_selection(temp_db, run_id=run_id, atom_id=rejected_id)

        result = atom_usage(temp_db)

        atom_ids = [r["atom_id"] for r in result]
        assert "atom-accepted" in atom_ids
        assert "atom-rejected" not in atom_ids


class TestAtomUsageEmpty:
    """AC7: Empty database returns empty list."""

    def test_atom_usage_empty_db(self, temp_db):
        result = atom_usage(temp_db)
        assert result == []


# ---------------------------------------------------------------------------
# Atom-Company Matrix Tests (Story 15.3)
# ---------------------------------------------------------------------------


class TestAtomCompanyMatrix:
    """AC6: Correct atom-to-company-to-count mapping."""

    def test_atom_company_matrix(self, temp_db):
        atom_a = _insert_atom(temp_db, atom_id="atom-a", text_canonical="Atom A")
        atom_b = _insert_atom(temp_db, atom_id="atom-b", text_canonical="Atom B")

        acme_app_1 = _insert_application_kw(temp_db, company="Acme Corp")
        acme_app_2 = _insert_application_kw(temp_db, company="Acme Corp")
        beta_app = _insert_application_kw(temp_db, company="Beta Inc")

        _insert_run(temp_db, "run-acme-1", acme_app_1)
        _insert_run_selection(temp_db, run_id="run-acme-1", atom_id=atom_a)
        _insert_run_selection(temp_db, run_id="run-acme-1", atom_id=atom_b)

        _insert_run(temp_db, "run-acme-2", acme_app_2)
        _insert_run_selection(temp_db, run_id="run-acme-2", atom_id=atom_a)

        _insert_run(temp_db, "run-beta-1", beta_app)
        _insert_run_selection(temp_db, run_id="run-beta-1", atom_id=atom_a)

        result = atom_company_matrix(temp_db)

        assert len(result) == 2

        atom_a_entry = next(r for r in result if r["atom_id"] == "atom-a")
        atom_b_entry = next(r for r in result if r["atom_id"] == "atom-b")

        assert atom_a_entry["companies"] == {"Acme Corp": 2, "Beta Inc": 1}
        assert atom_b_entry["companies"] == {"Acme Corp": 1}

        assert result[0]["atom_id"] == "atom-a"
        assert result[1]["atom_id"] == "atom-b"

    def test_atom_company_matrix_empty(self, temp_db):
        result = atom_company_matrix(temp_db)
        assert result == []

    def test_atom_company_matrix_excludes_rejected(self, temp_db):
        _insert_atom(temp_db, atom_id="atom-accepted", review_status="accepted")
        _insert_atom(temp_db, atom_id="atom-rejected", review_status="rejected")

        app_id = _insert_application_kw(temp_db, company="TestCo")
        _insert_run(temp_db, "run-1", app_id)
        _insert_run_selection(temp_db, run_id="run-1", atom_id="atom-accepted")
        _insert_run_selection(temp_db, run_id="run-1", atom_id="atom-rejected")

        result = atom_company_matrix(temp_db)

        atom_ids = [r["atom_id"] for r in result]
        assert "atom-accepted" in atom_ids
        assert "atom-rejected" not in atom_ids


# ---------------------------------------------------------------------------
# Archetype Analytics Tests (Story 15.4)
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
    assert "staff" not in matrix.get("product", {})


def test_concentration_flag_above_threshold(tmp_path):
    """Seed 10 confirmed analyses with 7 in one archetype (70% > 60%). Assert warning."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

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

    for _ in range(3):
        _seed_confirmed_analysis(conn, role_archetype="engineering")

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
