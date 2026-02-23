"""Tests for migration 008_jd_embedding.sql.

Story 8.2 — Verifies that the jd_embedding BLOB column is correctly added
to application_analysis, existing rows retain NULL, and BLOB round-trips
are byte-exact.
"""

import sqlite3
import uuid
from pathlib import Path

import pytest

from pipeline.db.migrator import get_connection, run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


def _uuid() -> str:
    return str(uuid.uuid4())


def _insert_application(conn: sqlite3.Connection, app_id: str) -> None:
    """Insert a minimal applications row (required by FK)."""
    now = "2026-01-01T00:00:00Z"
    conn.execute(
        """INSERT INTO applications
           (application_id, source, source_url, captured_at, company,
            job_title, description, status)
           VALUES (?, 'manual', 'https://example.com/job', ?,
                   'Acme Corp', 'Engineer', 'Job description text', 'captured')""",
        (app_id, now),
    )
    conn.commit()


def _insert_analysis(conn: sqlite3.Connection, app_id: str) -> None:
    """Insert a minimal application_analysis row."""
    now = "2026-01-01T00:00:00Z"
    conn.execute(
        """INSERT INTO application_analysis
           (application_id, role_archetype, seniority_level, status,
            rubric, must_haves, keywords, analysis_version, created_at, updated_at)
           VALUES (?, 'engineering', 'senior', 'draft',
                   '{}', '[]', '[]', 'test-version', ?, ?)""",
        (app_id, now, now),
    )
    conn.commit()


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
    """Connection to a fully-migrated database."""
    conn = get_connection(migrated_db)
    yield conn
    conn.close()


def test_migration_008_applies_cleanly(tmp_db):
    """Apply all migrations (001-008) on a fresh temp DB; verify no errors."""
    applied = run_migrations(tmp_db, MIGRATIONS_DIR)
    assert "008_jd_embedding.sql" in applied


def test_migration_008_column_exists(migrated_conn):
    """After applying 008, PRAGMA table_info shows jd_embedding as BLOB, nullable."""
    rows = migrated_conn.execute("PRAGMA table_info(application_analysis)").fetchall()
    col_map = {row[1]: row for row in rows}

    assert "jd_embedding" in col_map, "jd_embedding column not found"
    col = col_map["jd_embedding"]
    assert col[2] == "BLOB", f"Expected type BLOB, got {col[2]}"
    assert col[3] == 0, f"Expected notnull=0 (nullable), got {col[3]}"


def test_migration_008_existing_rows_null(tmp_db):
    """Insert an application_analysis row before 008, apply 008, verify jd_embedding IS NULL."""
    # Apply migrations up to 006 (all that exist before 008)
    run_migrations(tmp_db, MIGRATIONS_DIR)

    # We need to re-run with a DB that has a row inserted before 008.
    # Strategy: create a fresh DB, apply pre-008 migrations, insert row, then apply 008.
    fresh_db = str(Path(tmp_db).parent / "pre008.db")

    # Collect migration files in order, separate pre-008 and 008
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    pre_008 = [f for f in migration_files if f.name < "008_jd_embedding.sql"]
    migration_008 = [f for f in migration_files if f.name == "008_jd_embedding.sql"]
    assert len(migration_008) == 1, "008_jd_embedding.sql must exist"

    # Apply pre-008 migrations
    conn = get_connection(fresh_db)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS _migrations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL UNIQUE,
            applied_at TEXT NOT NULL
        )"""
    )
    conn.commit()
    for mf in pre_008:
        sql = mf.read_text(encoding="utf-8")
        conn.executescript(sql)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "INSERT INTO _migrations (filename, applied_at) VALUES (?, '2026-01-01')",
            (mf.name,),
        )
        conn.commit()

    # Insert a row before applying 008
    app_id = _uuid()
    _insert_application(conn, app_id)
    _insert_analysis(conn, app_id)
    conn.close()

    # Now apply 008 via the migrator
    applied = run_migrations(fresh_db, MIGRATIONS_DIR)
    assert "008_jd_embedding.sql" in applied

    # Verify existing row has NULL jd_embedding
    conn = get_connection(fresh_db)
    row = conn.execute(
        "SELECT jd_embedding FROM application_analysis WHERE application_id = ?",
        (app_id,),
    ).fetchone()
    conn.close()

    assert row is not None, "Row should still exist after migration"
    assert row[0] is None, f"Expected NULL jd_embedding, got {row[0]}"


def test_migration_008_blob_roundtrip(migrated_conn):
    """Insert a 1536-byte BLOB in jd_embedding, SELECT it back, assert byte equality."""
    app_id = _uuid()
    _insert_application(migrated_conn, app_id)
    _insert_analysis(migrated_conn, app_id)

    # 384 float32 values = 1536 bytes
    import struct

    embedding = struct.pack("<384f", *[float(i) / 384.0 for i in range(384)])
    assert len(embedding) == 1536

    migrated_conn.execute(
        "UPDATE application_analysis SET jd_embedding = ? WHERE application_id = ?",
        (embedding, app_id),
    )
    migrated_conn.commit()

    row = migrated_conn.execute(
        "SELECT jd_embedding FROM application_analysis WHERE application_id = ?",
        (app_id,),
    ).fetchone()

    assert row is not None
    assert row[0] == embedding, "BLOB round-trip failed: bytes differ"
