"""Tests for migration 013 (cache, application_feedback, background_tasks expansion).

Story 13.3 — Verifies table creation, CHECK constraints, index existence,
data preservation during background_tasks swap, and cache key uniqueness.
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


# ---- Cache table tests ----


def test_migration_013_creates_cache_table(migrated_db):
    """Assert cache table exists with correct columns after migration 013."""
    conn = get_connection(migrated_db)

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='cache'"
        ).fetchall()
    }
    assert "cache" in tables

    columns = {
        row[1]: {"type": row[2], "notnull": row[3], "pk": row[5]}
        for row in conn.execute("PRAGMA table_info(cache)").fetchall()
    }
    assert set(columns.keys()) == {"cache_key", "output_json", "prompt_file", "created_at"}
    assert columns["cache_key"]["pk"] == 1
    assert columns["output_json"]["notnull"] == 1
    assert columns["prompt_file"]["notnull"] == 1
    assert columns["created_at"]["notnull"] == 1

    conn.close()


def test_migration_013_cache_insert_and_retrieve(migrated_conn):
    """Insert a cache row and retrieve it by cache_key."""
    conn = migrated_conn

    conn.execute(
        "INSERT INTO cache (cache_key, output_json, prompt_file, created_at) VALUES (?, ?, ?, ?)",
        ("abc123", '{"result": true}', "analyzer_v2.md", "2026-02-23T10:00:00Z"),
    )
    conn.commit()

    row = conn.execute(
        "SELECT output_json FROM cache WHERE cache_key = ?", ("abc123",)
    ).fetchone()
    assert row is not None
    assert row[0] == '{"result": true}'


def test_migration_013_cache_key_uniqueness(migrated_conn):
    """Duplicate cache_key raises IntegrityError."""
    conn = migrated_conn

    conn.execute(
        "INSERT INTO cache (cache_key, output_json, prompt_file, created_at) VALUES (?, ?, ?, ?)",
        ("abc123", '{"result": true}', "analyzer_v2.md", "2026-02-23T10:00:00Z"),
    )
    conn.commit()

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO cache (cache_key, output_json, prompt_file, created_at) VALUES (?, ?, ?, ?)",
            ("abc123", '{"result": false}', "analyzer_v2.md", "2026-02-23T11:00:00Z"),
        )


# ---- Application feedback table tests ----


def test_migration_013_creates_feedback_table(migrated_db):
    """Assert application_feedback table exists with correct columns and index."""
    conn = get_connection(migrated_db)

    columns = {
        row[1]: {"type": row[2], "notnull": row[3], "pk": row[5]}
        for row in conn.execute("PRAGMA table_info(application_feedback)").fetchall()
    }
    assert set(columns.keys()) == {
        "feedback_id", "application_id", "feedback_text", "feedback_source", "recorded_at"
    }
    assert columns["feedback_id"]["pk"] == 1
    assert columns["application_id"]["notnull"] == 1
    assert columns["feedback_text"]["notnull"] == 1
    assert columns["feedback_source"]["notnull"] == 1
    assert columns["recorded_at"]["notnull"] == 1

    # Check index exists
    indexes = {
        row[1]
        for row in conn.execute("PRAGMA index_list(application_feedback)").fetchall()
    }
    assert "idx_feedback_app_id" in indexes

    conn.close()


def test_migration_013_feedback_source_check(migrated_conn):
    """Valid feedback_source succeeds; invalid one raises IntegrityError."""
    conn = migrated_conn

    # Insert a parent application first
    conn.execute(
        """INSERT INTO applications
           (application_id, source, source_url, captured_at)
           VALUES (?, ?, ?, ?)""",
        ("app-1", "manual", "https://example.com/job/1", "2026-02-23T10:00:00Z"),
    )
    conn.commit()

    # Valid source: recruiter
    conn.execute(
        """INSERT INTO application_feedback
           (feedback_id, application_id, feedback_text, feedback_source, recorded_at)
           VALUES (?, ?, ?, ?, ?)""",
        (_uuid(), "app-1", "Great interview", "recruiter", "2026-02-23T10:00:00Z"),
    )
    conn.commit()

    # Invalid source
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO application_feedback
               (feedback_id, application_id, feedback_text, feedback_source, recorded_at)
               VALUES (?, ?, ?, ?, ?)""",
            (_uuid(), "app-1", "Bad source", "invalid_source", "2026-02-23T10:00:00Z"),
        )


# ---- Background tasks expansion tests ----


def test_migration_013_expands_background_tasks(migrated_conn):
    """analyze_jd and existing task types all succeed; invalid type fails."""
    conn = migrated_conn

    # New type: analyze_jd
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status) VALUES (?, ?, ?)",
        (_uuid(), "analyze_jd", "pending"),
    )
    conn.commit()

    # Existing type: build_embeddings
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status) VALUES (?, ?, ?)",
        (_uuid(), "build_embeddings", "pending"),
    )
    conn.commit()

    # Existing type: run_regressions
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status) VALUES (?, ?, ?)",
        (_uuid(), "run_regressions", "pending"),
    )
    conn.commit()

    # Invalid type
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO background_tasks (task_id, task_type, status) VALUES (?, ?, ?)",
            (_uuid(), "invalid_type", "pending"),
        )


def test_migration_013_preserves_existing_background_tasks(tmp_db):
    """Pre-existing background_tasks rows survive the CREATE-INSERT-DROP-RENAME."""
    # Apply migrations up to but not including 013
    # We apply all and the runner handles ordering; we need to insert data
    # between migration 009 (creates background_tasks) and 013 (recreates it).
    # Strategy: apply all migrations, then verify the table works.
    # But to truly test preservation, we need to apply up to 012, insert, then apply 013.

    # Apply all migrations (runner applies in filename order)
    # First, get list of migration files before 013
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    pre_013 = [f for f in migration_files if f.name < "013"]
    post_013 = [f for f in migration_files if f.name >= "013"]

    # Apply pre-013 migrations
    run_migrations(tmp_db, MIGRATIONS_DIR)
    # Since run_migrations applies ALL, we need a different approach:
    # We'll use a temp dir with only pre-013 migrations first.

    import shutil
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir_path = Path(tmpdir)

        # Copy only pre-013 migrations
        for f in pre_013:
            shutil.copy2(f, tmpdir_path / f.name)

        # Fresh DB with pre-013 migrations
        fresh_db = str(Path(tmp_db).parent / "preserve_test.db")
        run_migrations(fresh_db, tmpdir_path)

        conn = get_connection(fresh_db)
        conn.execute("PRAGMA foreign_keys = ON")

        # Insert 2 rows into background_tasks
        task1_id = _uuid()
        task2_id = _uuid()
        conn.execute(
            "INSERT INTO background_tasks (task_id, task_type, status, result_json) VALUES (?, ?, ?, ?)",
            (task1_id, "build_embeddings", "completed", '{"count": 42}'),
        )
        conn.execute(
            "INSERT INTO background_tasks (task_id, task_type, status, params_json) VALUES (?, ?, ?, ?)",
            (task2_id, "run_regressions", "running", '{"mode": "full"}'),
        )
        conn.commit()
        conn.close()

        # Now copy 013 migration and apply
        for f in post_013:
            shutil.copy2(f, tmpdir_path / f.name)

        run_migrations(fresh_db, tmpdir_path)

        conn = get_connection(fresh_db)
        conn.execute("PRAGMA foreign_keys = ON")

        # Verify both rows survived
        rows = conn.execute(
            "SELECT task_id, task_type, status, result_json, params_json FROM background_tasks ORDER BY task_type"
        ).fetchall()

        row_dict = {r[0]: r for r in rows}
        assert task1_id in row_dict
        assert task2_id in row_dict

        r1 = row_dict[task1_id]
        assert r1[1] == "build_embeddings"
        assert r1[2] == "completed"
        assert r1[3] == '{"count": 42}'

        r2 = row_dict[task2_id]
        assert r2[1] == "run_regressions"
        assert r2[2] == "running"
        assert r2[4] == '{"mode": "full"}'

        conn.close()
