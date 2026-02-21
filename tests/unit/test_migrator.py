"""Tests for the SQLite migration runner and initial schema."""

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

from pipeline.db.migrator import run_migrations, get_connection

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"

EXPECTED_TABLES = {
    "artifacts",
    "segments",
    "roles",
    "atoms",
    "atom_sources",
    "applications",
    "failed_atomization",
}


@pytest.fixture
def tmp_db(tmp_path):
    """Yield a path to a fresh temporary SQLite database."""
    return str(tmp_path / "test.db")


@pytest.fixture
def migrated_db(tmp_db):
    """Apply all migrations and return the db path."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    return tmp_db


# --- AC2: test_fresh_migration_creates_all_tables ---

def test_fresh_migration_creates_all_tables(tmp_db):
    """Apply migrations to a fresh DB; assert all 7 tables + _migrations exist."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    conn = get_connection(tmp_db)
    cursor = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    tables = {row[0] for row in cursor.fetchall()}
    conn.close()

    assert EXPECTED_TABLES.issubset(tables), f"Missing tables: {EXPECTED_TABLES - tables}"
    assert "_migrations" in tables


# --- AC2: test_migrations_table_records_applied ---

def test_migrations_table_records_applied(tmp_db):
    """After running, _migrations contains rows for each migration with ISO timestamps."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    conn = get_connection(tmp_db)
    rows = conn.execute("SELECT filename, applied_at FROM _migrations ORDER BY id").fetchall()
    conn.close()

    assert len(rows) >= 1
    filename, applied_at = rows[0]
    assert filename == "001_initial_schema.sql"
    # Validate ISO timestamp format (starts with year)
    assert applied_at[:4].isdigit()
    assert "T" in applied_at


# --- AC3: test_idempotent_rerun ---

def test_idempotent_rerun(tmp_db):
    """Run migrator twice; assert no errors and _migrations row count unchanged."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    conn = get_connection(tmp_db)
    count_after_first = conn.execute("SELECT COUNT(*) FROM _migrations").fetchone()[0]
    conn.close()

    run_migrations(tmp_db, MIGRATIONS_DIR)
    conn = get_connection(tmp_db)
    count_after_second = conn.execute("SELECT COUNT(*) FROM _migrations").fetchone()[0]
    conn.close()

    assert count_after_first == count_after_second


# --- AC1: test_column_constraints ---

def test_column_constraints(migrated_db):
    """Insert a row with an invalid artifact_type; assert CHECK constraint raises."""
    conn = get_connection(migrated_db)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO artifacts (artifact_id, artifact_type, source_path, imported_at,
                                   text_raw, text_clean, file_hash)
            VALUES (?, 'invalid_type', '/tmp/test.pdf', '2024-01-01T00:00:00Z',
                    'raw text', 'clean text', 'abc123hash')
            """,
            (str(uuid.uuid4()),),
        )
    conn.close()


# --- AC5: test_foreign_key_enforcement ---

def test_foreign_key_enforcement(migrated_db):
    """Insert atom_sources row referencing non-existent atom_id; assert FK violation."""
    conn = get_connection(migrated_db)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO atom_sources (atom_id, segment_id, artifact_id,
                                      start_offset, end_offset, quote)
            VALUES (?, ?, ?, 0, 10, 'some quote')
            """,
            (str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())),
        )
    conn.close()


# --- test_uuid_primary_keys ---

def test_uuid_primary_keys(migrated_db):
    """Insert rows into each table with UUID PKs; assert they are retrievable."""
    conn = get_connection(migrated_db)

    # artifacts
    art_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO artifacts (artifact_id, artifact_type, source_path, imported_at,
                               text_raw, text_clean, file_hash)
        VALUES (?, 'resume', '/tmp/test.pdf', '2024-01-01T00:00:00Z',
                'raw', 'clean', ?)
        """,
        (art_id, str(uuid.uuid4())),
    )

    # segments
    seg_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO segments (segment_id, artifact_id, segment_text, segment_type,
                              start_offset, end_offset)
        VALUES (?, ?, 'test segment', 'bullet', 0, 12)
        """,
        (seg_id, art_id),
    )

    # roles
    role_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO roles (role_id, company, title) VALUES (?, 'Acme', 'Engineer')",
        (role_id,),
    )

    # atoms
    atom_id = str(uuid.uuid4())
    now = "2024-01-01T00:00:00Z"
    conn.execute(
        """
        INSERT INTO atoms (atom_id, role_id, atom_type, text_canonical,
                           created_at, updated_at)
        VALUES (?, ?, 'achievement', 'Did a thing', ?, ?)
        """,
        (atom_id, role_id, now, now),
    )

    # atom_sources
    conn.execute(
        """
        INSERT INTO atom_sources (atom_id, segment_id, artifact_id,
                                  start_offset, end_offset, quote)
        VALUES (?, ?, ?, 0, 12, 'test segment')
        """,
        (atom_id, seg_id, art_id),
    )

    # applications
    app_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO applications (application_id, source, source_url, captured_at,
                                  company, job_title, description)
        VALUES (?, 'linkedin', 'https://linkedin.com/jobs/1', '2024-01-01T00:00:00Z',
                'Acme', 'Engineer', 'Job description text')
        """,
        (app_id,),
    )

    # failed_atomization
    conn.execute(
        """
        INSERT INTO failed_atomization (segment_id, artifact_id, prompt_file,
                                        prompt_version, raw_output, schema_error, failed_at)
        VALUES (?, ?, 'atomizer_v1.md', '1', '{"bad": "json"}', 'missing field', '2024-01-01T00:00:00Z')
        """,
        (seg_id, art_id),
    )

    conn.commit()

    # Verify retrieval
    for table, pk_col, pk_val in [
        ("artifacts", "artifact_id", art_id),
        ("segments", "segment_id", seg_id),
        ("roles", "role_id", role_id),
        ("atoms", "atom_id", atom_id),
        ("applications", "application_id", app_id),
    ]:
        row = conn.execute(f"SELECT * FROM {table} WHERE {pk_col} = ?", (pk_val,)).fetchone()
        assert row is not None, f"Could not retrieve {table} row by PK"

    # atom_sources (composite PK)
    row = conn.execute(
        "SELECT * FROM atom_sources WHERE atom_id = ? AND segment_id = ?",
        (atom_id, seg_id),
    ).fetchone()
    assert row is not None

    # failed_atomization (autoincrement PK)
    row = conn.execute(
        "SELECT * FROM failed_atomization WHERE segment_id = ?", (seg_id,)
    ).fetchone()
    assert row is not None

    conn.close()


# --- AC5: test_indexes_exist ---

def test_indexes_exist(migrated_db):
    """Query sqlite_master for expected indexes."""
    conn = get_connection(migrated_db)
    cursor = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index'"
    )
    indexes = {row[0] for row in cursor.fetchall()}
    conn.close()

    expected = {
        "idx_artifacts_file_hash",
        "idx_atoms_atom_type",
        "idx_applications_status",
        "idx_atom_sources_atom_id",
    }
    assert expected.issubset(indexes), f"Missing indexes: {expected - indexes}"


# --- AC4: test_migration_ordering ---

def test_migration_ordering(tmp_db, tmp_path):
    """Place two migration files; apply first manually; run runner; assert only second applied."""
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()

    # Copy the real 001 migration
    shutil.copy(MIGRATIONS_DIR / "001_initial_schema.sql", mig_dir / "001_initial_schema.sql")

    # Create a dummy 002 migration
    (mig_dir / "002_add_test_column.sql").write_text(
        "ALTER TABLE roles ADD COLUMN test_col TEXT DEFAULT 'test';\n"
    )

    # Apply only 001 first
    run_migrations(tmp_db, mig_dir)

    conn = get_connection(tmp_db)
    rows = conn.execute("SELECT filename FROM _migrations ORDER BY filename").fetchall()
    conn.close()
    assert len(rows) == 2  # Both applied on first run

    # Now test ordering: reset and apply one at a time
    tmp_db2 = str(tmp_path / "test2.db")

    # Manually apply just 001
    conn2 = get_connection(tmp_db2)
    conn2.execute(
        """
        CREATE TABLE IF NOT EXISTS _migrations (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            filename  TEXT NOT NULL UNIQUE,
            applied_at TEXT NOT NULL
        )
        """
    )
    sql_001 = (mig_dir / "001_initial_schema.sql").read_text()
    conn2.executescript(sql_001)
    conn2.execute("PRAGMA foreign_keys = ON")
    conn2.execute(
        "INSERT INTO _migrations (filename, applied_at) VALUES (?, ?)",
        ("001_initial_schema.sql", "2024-01-01T00:00:00Z"),
    )
    conn2.commit()
    conn2.close()

    # Run the migration runner — should only apply 002
    applied = run_migrations(tmp_db2, mig_dir)
    assert applied == ["002_add_test_column.sql"]

    conn3 = get_connection(tmp_db2)
    rows = conn3.execute("SELECT filename FROM _migrations ORDER BY filename").fetchall()
    conn3.close()
    assert len(rows) == 2
    assert rows[0][0] == "001_initial_schema.sql"
    assert rows[1][0] == "002_add_test_column.sql"

    # Verify the column was actually added
    conn4 = get_connection(tmp_db2)
    cursor = conn4.execute("PRAGMA table_info(roles)")
    columns = {row[1] for row in cursor.fetchall()}
    conn4.close()
    assert "test_col" in columns


# --- Integration: test_cli_invocation ---

def test_cli_invocation(tmp_path):
    """Run python -m pipeline.db.migrator via subprocess and assert exit code 0."""
    db_path = str(tmp_path / "cli_test.db")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pipeline.db.migrator",
            "--db-path",
            db_path,
            "--migrations-dir",
            str(MIGRATIONS_DIR),
        ],
        capture_output=True,
        text=True,
        cwd=str(Path(__file__).resolve().parent.parent.parent),
    )
    assert result.returncode == 0, f"CLI failed: {result.stderr}"
    assert "Applied: 001_initial_schema.sql" in result.stdout

    # Verify schema was applied
    conn = get_connection(db_path)
    cursor = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    tables = {row[0] for row in cursor.fetchall()}
    conn.close()
    assert EXPECTED_TABLES.issubset(tables)


# --- Integration: test_migrator_with_real_file_db ---

def test_migrator_with_real_file_db(tmp_path):
    """Use a temp file-based SQLite DB to verify file operations."""
    db_path = str(tmp_path / "real_file_test.db")
    applied = run_migrations(db_path, MIGRATIONS_DIR)
    assert "001_initial_schema.sql" in applied

    # Verify file exists and is a valid SQLite database
    assert os.path.isfile(db_path)

    conn = get_connection(db_path)
    cursor = conn.execute("PRAGMA integrity_check")
    assert cursor.fetchone()[0] == "ok"

    # Verify tables exist
    cursor = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    tables = {row[0] for row in cursor.fetchall()}
    conn.close()
    assert EXPECTED_TABLES.issubset(tables)
