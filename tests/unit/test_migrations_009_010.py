"""Tests for migrations 009 (background_tasks) and 010 (regression tables).

Story 10.2 — Verifies table creation, CHECK constraints, foreign keys,
composite primary keys, and full migration sequence compatibility.
"""

import sqlite3
import uuid
from pathlib import Path

import pytest

from pipeline.db.migrator import get_connection, run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


def _uuid() -> str:
    return str(uuid.uuid4())


# ---- Fixtures ----


@pytest.fixture
def tmp_db(tmp_path) -> str:
    """Path to a temporary database file."""
    return str(tmp_path / "test.db")


@pytest.fixture
def migrated_db(tmp_db) -> str:
    """Fully-migrated database (all migrations applied)."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    return tmp_db


@pytest.fixture
def migrated_conn(migrated_db) -> sqlite3.Connection:
    """Connection to a fully-migrated database with foreign keys enabled."""
    conn = get_connection(migrated_db)
    conn.execute("PRAGMA foreign_keys = ON")
    yield conn
    conn.close()


# ---- test_migration_009_applies_cleanly ----


def test_migration_009_applies_cleanly(tmp_db):
    """Apply migrations 001-006 (and 007-008 if present), then 009.
    Assert background_tasks table exists with all expected columns."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    conn = get_connection(tmp_db)

    # Verify table exists
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert "background_tasks" in tables

    # Verify columns via PRAGMA table_info
    columns = {
        row[1]: {"type": row[2], "notnull": row[3], "pk": row[5]}
        for row in conn.execute("PRAGMA table_info(background_tasks)").fetchall()
    }

    expected_columns = {
        "task_id", "task_type", "status", "started_at",
        "completed_at", "result_json", "params_json",
    }
    assert expected_columns == set(columns.keys())

    # task_id is PK
    assert columns["task_id"]["pk"] == 1
    # task_type and status are NOT NULL
    assert columns["task_type"]["notnull"] == 1
    assert columns["status"]["notnull"] == 1
    # Nullable columns
    assert columns["started_at"]["notnull"] == 0
    assert columns["completed_at"]["notnull"] == 0
    assert columns["result_json"]["notnull"] == 0
    assert columns["params_json"]["notnull"] == 0

    conn.close()


# ---- test_migration_010_applies_cleanly ----


def test_migration_010_applies_cleanly(tmp_db):
    """Apply all migrations through 010. Assert regression_runs and
    regression_fixture_results tables exist with correct columns."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    conn = get_connection(tmp_db)

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert "regression_runs" in tables
    assert "regression_fixture_results" in tables

    # Verify regression_runs columns
    rr_columns = {
        row[1]: {"type": row[2], "notnull": row[3], "pk": row[5]}
        for row in conn.execute("PRAGMA table_info(regression_runs)").fetchall()
    }
    expected_rr = {
        "regression_run_id", "started_at", "ended_at", "prompt_versions",
        "fixture_names", "overall_status", "report_json", "mode",
    }
    assert expected_rr == set(rr_columns.keys())
    assert rr_columns["regression_run_id"]["pk"] == 1
    assert rr_columns["started_at"]["notnull"] == 1
    assert rr_columns["overall_status"]["notnull"] == 1
    assert rr_columns["mode"]["notnull"] == 1

    # Verify regression_fixture_results columns
    rfr_columns = {
        row[1]: {"type": row[2], "notnull": row[3], "pk": row[5]}
        for row in conn.execute(
            "PRAGMA table_info(regression_fixture_results)"
        ).fetchall()
    }
    expected_rfr = {
        "regression_run_id", "fixture_name", "analysis_status",
        "selection_status", "lint_status", "overall_status",
        "analysis_diffs", "selection_diffs", "lint_scores",
        "lint_threshold_results",
    }
    assert expected_rfr == set(rfr_columns.keys())
    # Composite PK: both columns should have pk > 0
    assert rfr_columns["regression_run_id"]["pk"] > 0
    assert rfr_columns["fixture_name"]["pk"] > 0

    conn.close()


# ---- test_background_tasks_check_constraints ----


def test_background_tasks_check_constraints(migrated_conn):
    """Valid inserts succeed; invalid task_type and status are rejected."""
    conn = migrated_conn

    # Valid insert succeeds
    task_id = _uuid()
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status) VALUES (?, ?, ?)",
        (task_id, "build_embeddings", "pending"),
    )
    conn.commit()
    row = conn.execute(
        "SELECT task_type, status FROM background_tasks WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    assert row == ("build_embeddings", "pending")

    # Invalid task_type
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO background_tasks (task_id, task_type, status) VALUES (?, ?, ?)",
            (_uuid(), "invalid_type", "pending"),
        )

    # Invalid status
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO background_tasks (task_id, task_type, status) VALUES (?, ?, ?)",
            (_uuid(), "run_regressions", "invalid_status"),
        )


# ---- test_regression_runs_check_constraints ----


def test_regression_runs_check_constraints(migrated_conn):
    """Valid inserts succeed; invalid overall_status and mode are rejected."""
    conn = migrated_conn

    # Valid insert succeeds
    run_id = _uuid()
    conn.execute(
        """INSERT INTO regression_runs
           (regression_run_id, started_at, overall_status, mode)
           VALUES (?, ?, ?, ?)""",
        (run_id, "2026-01-01T00:00:00Z", "pass", "mock"),
    )
    conn.commit()
    row = conn.execute(
        "SELECT overall_status, mode FROM regression_runs WHERE regression_run_id = ?",
        (run_id,),
    ).fetchone()
    assert row == ("pass", "mock")

    # Invalid overall_status
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO regression_runs
               (regression_run_id, started_at, overall_status, mode)
               VALUES (?, ?, ?, ?)""",
            (_uuid(), "2026-01-01T00:00:00Z", "invalid_status", "mock"),
        )

    # Invalid mode
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO regression_runs
               (regression_run_id, started_at, overall_status, mode)
               VALUES (?, ?, ?, ?)""",
            (_uuid(), "2026-01-01T00:00:00Z", "pass", "invalid_mode"),
        )


# ---- test_regression_fixture_results_fk_constraint ----


def test_regression_fixture_results_fk_constraint(migrated_conn):
    """Insert into regression_fixture_results with non-existent regression_run_id
    raises IntegrityError when foreign_keys is ON."""
    conn = migrated_conn

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO regression_fixture_results
               (regression_run_id, fixture_name, analysis_status,
                selection_status, lint_status, overall_status)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (_uuid(), "nonexistent_fixture", "pass", "pass", "pass", "pass"),
        )


# ---- test_regression_fixture_results_composite_pk ----


def test_regression_fixture_results_composite_pk(migrated_conn):
    """Duplicate (regression_run_id, fixture_name) pair raises IntegrityError."""
    conn = migrated_conn

    # Create parent regression_runs row
    run_id = _uuid()
    conn.execute(
        """INSERT INTO regression_runs
           (regression_run_id, started_at, overall_status, mode)
           VALUES (?, ?, ?, ?)""",
        (run_id, "2026-01-01T00:00:00Z", "pass", "mock"),
    )
    conn.commit()

    # First insert succeeds
    conn.execute(
        """INSERT INTO regression_fixture_results
           (regression_run_id, fixture_name, analysis_status,
            selection_status, lint_status, overall_status)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (run_id, "senior_data_engineer", "pass", "pass", "pass", "pass"),
    )
    conn.commit()

    # Duplicate insert raises
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO regression_fixture_results
               (regression_run_id, fixture_name, analysis_status,
                selection_status, lint_status, overall_status)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (run_id, "senior_data_engineer", "warn", "warn", "warn", "warn"),
        )


# ---- test_full_migration_sequence ----


def test_full_migration_sequence(tmp_db):
    """Apply all migrations 001 through 010 sequentially. Assert no errors
    and all expected tables exist."""
    applied = run_migrations(tmp_db, MIGRATIONS_DIR)
    conn = get_connection(tmp_db)

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    }

    # Phase 1 tables
    assert "artifacts" in tables
    assert "segments" in tables
    assert "atoms" in tables
    assert "atom_sources" in tables
    assert "applications" in tables
    assert "roles" in tables
    assert "failed_atomization" in tables

    # Phase 2 tables
    assert "application_analysis" in tables
    assert "runs" in tables
    assert "run_selections" in tables
    assert "run_outputs" in tables

    # Phase 3 tables (this story)
    assert "background_tasks" in tables
    assert "regression_runs" in tables
    assert "regression_fixture_results" in tables

    # Migrations tracker
    assert "_migrations" in tables

    # All migration files were applied
    rows = conn.execute(
        "SELECT filename FROM _migrations ORDER BY filename"
    ).fetchall()
    filenames = [r[0] for r in rows]
    assert "009_background_tasks.sql" in filenames
    assert "010_regression_tables.sql" in filenames

    conn.close()
