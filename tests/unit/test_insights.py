"""Tests for pipeline.insights — low-traction pattern detection."""

from __future__ import annotations

import sqlite3
import uuid

import pytest

from pipeline.insights import _has_sufficient_traction_data, low_traction_patterns


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _setup_db(tmp_path) -> sqlite3.Connection:
    """Create a temp DB with all migrations applied and return an open connection."""
    from pipeline.db.migrator import get_connection, run_migrations

    db_path = tmp_path / "test.db"
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_application(
    conn: sqlite3.Connection,
    status: str = "applied",
    app_id: str | None = None,
) -> str:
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


def _insert_analysis(
    conn: sqlite3.Connection,
    app_id: str,
    role_archetype: str = "engineering",
    seniority_level: str = "senior",
) -> None:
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


def _seed_group(
    conn: sqlite3.Connection,
    role_archetype: str,
    seniority_level: str,
    statuses: list[str],
) -> list[str]:
    """Insert applications + analysis records for a given group. Returns app IDs."""
    ids = []
    for status in statuses:
        app_id = _insert_application(conn, status=status)
        _insert_analysis(conn, app_id, role_archetype=role_archetype, seniority_level=seniority_level)
        ids.append(app_id)
    conn.commit()
    return ids


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_low_traction_detected(tmp_path):
    """AC1: 4 rejected apps in same group → pattern flagged."""
    conn = _setup_db(tmp_path)
    _seed_group(conn, "engineering", "senior", ["rejected", "rejected", "rejected", "rejected"])

    patterns = low_traction_patterns(conn)

    assert len(patterns) == 1
    p = patterns[0]
    assert p["role_archetype"] == "engineering"
    assert p["seniority_level"] == "senior"
    assert p["total_applications"] == 4
    assert p["progressed_count"] == 0


def test_no_traction_when_progressed(tmp_path):
    """AC2: 5 apps with 2 interviewing → no pattern for that group."""
    conn = _setup_db(tmp_path)
    _seed_group(
        conn,
        "product",
        "mid",
        ["rejected", "rejected", "rejected", "interviewing", "interviewing"],
    )

    patterns = low_traction_patterns(conn)

    assert patterns == []


def test_insufficient_data_excluded(tmp_path):
    """AC3: only 2 rejected apps in a group → not flagged (below minimum)."""
    conn = _setup_db(tmp_path)
    _seed_group(conn, "data", "senior", ["rejected", "rejected"])

    patterns = low_traction_patterns(conn)

    assert patterns == []


def test_multiple_groups_detected(tmp_path):
    """AC4: two low-traction groups and one passing group → correct groups flagged."""
    conn = _setup_db(tmp_path)
    # Low traction group 1
    _seed_group(conn, "engineering", "senior", ["rejected", "rejected", "rejected"])
    # Low traction group 2 — applied counts as outcome status
    _seed_group(conn, "operations", "mid", ["applied", "applied", "applied", "applied"])
    # Passing group — has interviews
    _seed_group(conn, "product", "senior", ["rejected", "rejected", "rejected", "interviewing", "interviewing"])

    patterns = low_traction_patterns(conn)

    assert len(patterns) == 2
    archetypes = {(p["role_archetype"], p["seniority_level"]) for p in patterns}
    assert ("engineering", "senior") in archetypes
    assert ("operations", "mid") in archetypes
    assert ("product", "senior") not in archetypes


def test_in_progress_apps_excluded(tmp_path):
    """AC5: captured/drafted apps not counted toward minimum or in totals."""
    conn = _setup_db(tmp_path)
    # 2 rejected (outcome) + 5 captured/drafted (in-progress) → total_outcome=2 < 3 → not flagged
    _seed_group(
        conn,
        "design",
        "mid",
        ["rejected", "rejected", "captured", "captured", "drafted", "drafted", "drafted"],
    )

    patterns = low_traction_patterns(conn)

    assert patterns == []


def test_empty_database(tmp_path):
    """Empty DB → empty list returned."""
    conn = _setup_db(tmp_path)

    patterns = low_traction_patterns(conn)

    assert patterns == []


def test_warning_message_format(tmp_path):
    """AC1/AC6: warning string matches PRD-specified format."""
    conn = _setup_db(tmp_path)
    _seed_group(conn, "engineering", "senior", ["rejected", "rejected", "rejected"])

    patterns = low_traction_patterns(conn)

    assert len(patterns) == 1
    expected_prefix = "Low traction detected: 3 applications to engineering/senior roles with no interviews."
    assert patterns[0]["warning"].startswith(expected_prefix)
    assert "atom coverage" in patterns[0]["warning"]
    assert "targeting" in patterns[0]["warning"]


def test_mixed_statuses_in_group(tmp_path):
    """applied + rejected (none progressed) → flagged; add interviewing → no longer flagged."""
    conn = _setup_db(tmp_path)

    # Seed 3 apps: applied + rejected, none progressed → should flag
    _seed_group(conn, "leadership", "manager", ["applied", "rejected", "applied"])
    patterns = low_traction_patterns(conn)
    assert len(patterns) == 1
    assert patterns[0]["role_archetype"] == "leadership"

    # Add an interviewing app to the same group → should no longer flag
    app_id = _insert_application(conn, status="interviewing")
    _insert_analysis(conn, app_id, role_archetype="leadership", seniority_level="manager")
    conn.commit()

    patterns_after = low_traction_patterns(conn)
    assert patterns_after == []


def test_has_sufficient_data_false_when_empty(tmp_path):
    """_has_sufficient_traction_data returns False on empty DB."""
    conn = _setup_db(tmp_path)
    assert _has_sufficient_traction_data(conn) is False


def test_has_sufficient_data_false_when_all_groups_below_threshold(tmp_path):
    """_has_sufficient_traction_data returns False when no group has 3+ outcome apps."""
    conn = _setup_db(tmp_path)
    _seed_group(conn, "data", "senior", ["rejected", "rejected"])

    assert _has_sufficient_traction_data(conn) is False


def test_has_sufficient_data_true_when_group_reaches_threshold(tmp_path):
    """_has_sufficient_traction_data returns True when any group has 3+ outcome apps."""
    conn = _setup_db(tmp_path)
    _seed_group(conn, "engineering", "mid", ["rejected", "rejected", "rejected"])

    assert _has_sufficient_traction_data(conn) is True


def test_insights_cli_displays_low_traction(tmp_path):
    """AC6: insights CLI prints low-traction warnings when patterns exist."""
    import sys
    from io import StringIO

    from pipeline.db.migrator import get_connection, run_migrations
    from pipeline.insights import format_insights_report

    db_path = tmp_path / "test.db"
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")

    _seed_group(conn, "engineering", "senior", ["rejected", "rejected", "rejected"])

    report = format_insights_report(conn)
    conn.close()

    assert "Low traction detected" in report
    assert "engineering/senior" in report


def test_insights_cli_no_output_when_no_patterns(tmp_path):
    """AC7: no warning section when all groups progress (no low-traction patterns)."""
    from pipeline.db.migrator import get_connection, run_migrations
    from pipeline.insights import format_insights_report

    db_path = tmp_path / "test.db"
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")

    # All apps have progressed → no low traction
    _seed_group(conn, "product", "mid", ["rejected", "rejected", "interviewing"])

    report = format_insights_report(conn)
    conn.close()

    assert "Low traction detected" not in report
    assert "Low-Traction Warnings" not in report


def test_insights_cli_insufficient_data_note(tmp_path):
    """Insufficient data → note printed instead of warnings."""
    from pipeline.db.migrator import get_connection, run_migrations
    from pipeline.insights import format_insights_report

    db_path = tmp_path / "test.db"
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")

    # Only 2 apps → insufficient data
    _seed_group(conn, "data", "senior", ["rejected", "rejected"])

    report = format_insights_report(conn)
    conn.close()

    assert "Insufficient outcome data for traction analysis" in report
    assert "Low traction detected" not in report
