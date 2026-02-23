"""Tests for migration 011 (expand applications.status CHECK + application_status_history).

Story 13.1 — Verifies expanded CHECK constraint, data preservation during table
swap, application_status_history table creation, foreign keys, and index recreation.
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
    """Fully-migrated database (all migrations including 011 applied)."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    return tmp_db


@pytest.fixture
def migrated_conn(migrated_db) -> sqlite3.Connection:
    """Connection to a fully-migrated database with foreign keys enabled."""
    conn = get_connection(migrated_db)
    conn.execute("PRAGMA foreign_keys = ON")
    yield conn
    conn.close()


def _apply_migrations_up_to(db_path: str, stop_before: str) -> None:
    """Apply migrations in order, stopping before the named file."""
    conn = get_connection(db_path)
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS _migrations (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                filename  TEXT NOT NULL UNIQUE,
                applied_at TEXT NOT NULL
            )"""
        )
        conn.commit()

        files = sorted(
            f for f in MIGRATIONS_DIR.iterdir()
            if f.suffix == ".sql" and f.name < stop_before
        )
        for migration_file in files:
            sql = migration_file.read_text(encoding="utf-8")
            conn.executescript(sql)
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute(
                "INSERT INTO _migrations (filename, applied_at) VALUES (?, ?)",
                (migration_file.name, "2026-01-01T00:00:00Z"),
            )
            conn.commit()
    finally:
        conn.close()


def _apply_single_migration(db_path: str, filename: str) -> None:
    """Apply a single named migration file."""
    migration_file = MIGRATIONS_DIR / filename
    sql = migration_file.read_text(encoding="utf-8")
    conn = get_connection(db_path)
    try:
        conn.executescript(sql)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "INSERT INTO _migrations (filename, applied_at) VALUES (?, ?)",
            (migration_file.name, "2026-01-01T00:00:00Z"),
        )
        conn.commit()
    finally:
        conn.close()


def _insert_application(conn: sqlite3.Connection, status: str, **kwargs) -> str:
    """Insert an application row and return its ID."""
    app_id = kwargs.get("application_id", _uuid())
    conn.execute(
        """INSERT INTO applications
           (application_id, source, source_url, captured_at, company,
            job_title, location, description, status, notes,
            linkedin_job_id, work_arrangement, employment_type, seniority_level)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            app_id,
            kwargs.get("source", "linkedin"),
            kwargs.get("source_url", "https://linkedin.com/jobs/view/123"),
            kwargs.get("captured_at", "2026-01-15T10:00:00Z"),
            kwargs.get("company", "Acme Corp"),
            kwargs.get("job_title", "Senior Engineer"),
            kwargs.get("location", "Remote"),
            kwargs.get("description", "Job description text"),
            status,
            kwargs.get("notes", ""),
            kwargs.get("linkedin_job_id", None),
            kwargs.get("work_arrangement", None),
            kwargs.get("employment_type", None),
            kwargs.get("seniority_level", None),
        ),
    )
    conn.commit()
    return app_id


# ---- Migration 011 Tests ----


def test_migration_011_creates_expanded_applications_table(migrated_conn):
    """Apply migrations 001-011 on a fresh temp DB. Assert status column
    exists. Insert with status='interviewing' succeeds. Insert with
    status='invalid' raises IntegrityError."""
    conn = migrated_conn

    # Verify status column exists via PRAGMA table_info
    columns = {
        row[1] for row in conn.execute("PRAGMA table_info(applications)").fetchall()
    }
    assert "status" in columns

    # Insert with 'interviewing' succeeds
    app_id = _insert_application(conn, "interviewing")
    row = conn.execute(
        "SELECT status FROM applications WHERE application_id = ?", (app_id,)
    ).fetchone()
    assert row[0] == "interviewing"

    # Insert with invalid status fails
    with pytest.raises(sqlite3.IntegrityError):
        _insert_application(conn, "invalid")


def test_migration_011_preserves_existing_data(tmp_db):
    """Apply migrations 001-010. Insert 5 applications with different statuses.
    Apply migration 011. Assert all 5 rows preserved with identical values."""
    _apply_migrations_up_to(tmp_db, "011_expand_application_status.sql")

    conn = get_connection(tmp_db)
    statuses = ["captured", "drafted", "applied", "rejected", "offer"]
    app_ids = []
    for status in statuses:
        app_id = _insert_application(conn, status, company=f"Company-{status}")
        app_ids.append(app_id)
    conn.close()

    # Apply migration 011
    _apply_single_migration(tmp_db, "011_expand_application_status.sql")

    conn = get_connection(tmp_db)
    for app_id, status in zip(app_ids, statuses):
        row = conn.execute(
            "SELECT status, company FROM applications WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        assert row is not None, f"Application {app_id} missing after migration"
        assert row[0] == status
        assert row[1] == f"Company-{status}"

    # Total count unchanged
    count = conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
    assert count == 5
    conn.close()


def test_migration_011_creates_status_history_table(migrated_conn):
    """Assert application_status_history table exists with correct columns."""
    conn = migrated_conn

    # Table exists
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='application_status_history'"
        ).fetchall()
    }
    assert "application_status_history" in tables

    # Verify columns
    columns = {
        row[1]
        for row in conn.execute(
            "PRAGMA table_info(application_status_history)"
        ).fetchall()
    }
    expected = {
        "history_id",
        "application_id",
        "old_status",
        "new_status",
        "changed_at",
        "changed_by",
        "note",
    }
    assert expected == columns


def test_migration_011_recreates_indexes(migrated_conn):
    """Assert idx_applications_status, idx_status_history_app_id, and
    idx_status_history_changed_at all exist after migration 011."""
    conn = migrated_conn

    indexes = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
        ).fetchall()
    }
    assert "idx_applications_status" in indexes
    assert "idx_status_history_app_id" in indexes
    assert "idx_status_history_changed_at" in indexes


def test_migration_011_history_foreign_key(migrated_conn):
    """Insert a history row referencing a non-existent application_id.
    Assert IntegrityError when foreign keys are ON."""
    conn = migrated_conn

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO application_status_history
               (application_id, old_status, new_status, changed_at, changed_by)
               VALUES (?, ?, ?, ?, ?)""",
            (_uuid(), "captured", "applied", "2026-02-23T10:00:00Z", "user"),
        )


def test_migration_011_foreign_keys_restored(tmp_db):
    """Assert PRAGMA foreign_keys returns 1 after migration 011 completes."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    conn = get_connection(tmp_db)
    fk_status = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    assert fk_status == 1
    conn.close()


def test_migration_011_preserves_post_003_columns(tmp_db):
    """Insert applications with non-null linkedin_job_id, work_arrangement,
    employment_type, seniority_level. Apply migration 011. Assert all four
    columns retain their values and column names are job_title/description."""
    _apply_migrations_up_to(tmp_db, "011_expand_application_status.sql")

    conn = get_connection(tmp_db)
    app1_id = _insert_application(
        conn,
        "captured",
        linkedin_job_id="LI-12345",
        work_arrangement="Remote",
        employment_type="Full-time",
        seniority_level="Mid-Senior level",
    )
    app2_id = _insert_application(
        conn,
        "applied",
        linkedin_job_id="LI-67890",
        work_arrangement="Hybrid",
        employment_type="Contract",
        seniority_level="Director",
    )
    conn.close()

    # Apply migration 011
    _apply_single_migration(tmp_db, "011_expand_application_status.sql")

    conn = get_connection(tmp_db)

    # Verify column names are job_title and description (not role_title/jd_text)
    col_names = [
        row[1] for row in conn.execute("PRAGMA table_info(applications)").fetchall()
    ]
    assert "job_title" in col_names
    assert "description" in col_names
    assert "role_title" not in col_names
    assert "jd_text" not in col_names

    # Verify values preserved for app1
    row1 = conn.execute(
        """SELECT linkedin_job_id, work_arrangement, employment_type, seniority_level
           FROM applications WHERE application_id = ?""",
        (app1_id,),
    ).fetchone()
    assert row1 == ("LI-12345", "Remote", "Full-time", "Mid-Senior level")

    # Verify values preserved for app2
    row2 = conn.execute(
        """SELECT linkedin_job_id, work_arrangement, employment_type, seniority_level
           FROM applications WHERE application_id = ?""",
        (app2_id,),
    ).fetchone()
    assert row2 == ("LI-67890", "Hybrid", "Contract", "Director")

    conn.close()


def test_migration_011_recreates_linkedin_job_id_index(migrated_conn):
    """Assert idx_applications_linkedin_job_id index exists after migration 011."""
    conn = migrated_conn

    result = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' "
        "AND name='idx_applications_linkedin_job_id'"
    ).fetchone()
    assert result is not None


def test_migration_011_status_history_accepts_records(migrated_conn):
    """Insert a status history record for an existing application.
    Assert it is retrievable by application_id (AC5)."""
    conn = migrated_conn

    # Create an application first
    app_id = _insert_application(conn, "applied")

    # Insert history record
    conn.execute(
        """INSERT INTO application_status_history
           (application_id, old_status, new_status, changed_at, changed_by)
           VALUES (?, ?, ?, ?, ?)""",
        (app_id, "applied", "interviewing", "2026-02-23T10:00:00Z", "user"),
    )
    conn.commit()

    # Retrieve by application_id
    row = conn.execute(
        """SELECT old_status, new_status, changed_at, changed_by
           FROM application_status_history WHERE application_id = ?""",
        (app_id,),
    ).fetchone()
    assert row == ("applied", "interviewing", "2026-02-23T10:00:00Z", "user")
