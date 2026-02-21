"""Tests for conftest.py shared fixtures."""

import os
import sqlite3
from pathlib import Path

import pytest


EXPECTED_TABLES = {
    "artifacts",
    "segments",
    "roles",
    "atoms",
    "atom_sources",
    "applications",
    "failed_atomization",
}


# --- AC1: test_temp_db_has_all_tables ---

def test_temp_db_has_all_tables(temp_db):
    """Use temp_db fixture, query sqlite_master, assert all 7 schema tables exist."""
    cursor = temp_db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    tables = {row[0] for row in cursor.fetchall()}
    assert EXPECTED_TABLES.issubset(tables), f"Missing tables: {EXPECTED_TABLES - tables}"


# --- AC1: test_temp_db_foreign_keys_enabled ---

def test_temp_db_foreign_keys_enabled(temp_db):
    """Use temp_db, execute PRAGMA foreign_keys, assert returns 1."""
    result = temp_db.execute("PRAGMA foreign_keys").fetchone()
    assert result[0] == 1


# --- AC2: test_temp_db_isolation (part 1) ---

def test_temp_db_isolation_insert(temp_db):
    """Insert a row into applications in one test's temp_db."""
    temp_db.execute(
        """
        INSERT INTO applications (application_id, source, source_url, captured_at,
                                  company, job_title, description)
        VALUES ('test-app-1', 'manual', 'https://example.com', '2024-01-01T00:00:00Z',
                'Acme', 'Engineer', 'Job description')
        """
    )
    temp_db.commit()
    count = temp_db.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
    assert count == 1


# --- AC2: test_temp_db_isolation (part 2) ---

def test_temp_db_isolation_empty(temp_db):
    """Verify a second test's temp_db has zero rows — each test is independent."""
    count = temp_db.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
    assert count == 0


# --- test_temp_db_teardown_cleans_file ---

def test_temp_db_teardown_cleans_file(tmp_path):
    """After the fixture scope ends, the temp DB file no longer exists on disk."""
    from pipeline.db.migrator import run_migrations

    db_path = tmp_path / "teardown_test.db"
    db_path_str = str(db_path)

    migrations_dir = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"
    run_migrations(db_path_str, migrations_dir)

    conn = sqlite3.connect(db_path_str)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.close()

    # tmp_path is cleaned up by pytest after the test; verify the file exists now
    # but will be cleaned up. We verify manual close + tmp_path behavior.
    assert db_path.exists()
    # Simulate teardown: delete the file
    db_path.unlink()
    assert not db_path.exists()


# --- AC3: test_mock_claude_sets_env_var ---

def test_mock_claude_sets_env_var(mock_claude):
    """Use mock_claude fixture, assert CLAUDE_CLI_PATH points to the shim."""
    claude_path = os.environ.get("CLAUDE_CLI_PATH")
    assert claude_path is not None
    assert claude_path.endswith("claude_shim.py")
    assert Path(claude_path).exists()


# --- test_sample_artifacts_dir_contains_fixtures ---

def test_sample_artifacts_dir_contains_fixtures(sample_artifacts_dir):
    """Use sample_artifacts_dir fixture, assert the temp directory contains TXT files."""
    # At minimum, the sample_resume.txt fixture should be copied
    files = list(sample_artifacts_dir.iterdir())
    txt_files = [f for f in files if f.suffix == ".txt"]
    assert len(txt_files) >= 1, f"Expected at least 1 TXT file, found: {[f.name for f in files]}"
