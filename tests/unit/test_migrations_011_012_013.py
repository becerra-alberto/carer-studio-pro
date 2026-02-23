"""Tests for migration 012 (atom retirement columns + run_selections index).

Story 13.2 — Verifies retirement columns added, CHECK constraint enforced,
run_selections atom_id index created, and existing atoms unchanged.
"""

import sqlite3
import uuid
from pathlib import Path

import pytest

from pipeline.db.migrator import get_connection, run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"

NOW = "2026-02-23T10:00:00+00:00"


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


# ---- test_migration_012_adds_retirement_columns (AC1) ----


def test_migration_012_adds_retirement_columns(migrated_conn):
    """Apply migrations through 012. Assert retirement_status and
    retirement_reason columns exist on atoms table. New atoms default
    to NULL for both columns."""
    conn = migrated_conn

    columns = {
        row[1]: {"type": row[2], "notnull": row[3], "dflt_value": row[4], "pk": row[5]}
        for row in conn.execute("PRAGMA table_info(atoms)").fetchall()
    }

    assert "retirement_status" in columns
    assert "retirement_reason" in columns
    assert columns["retirement_status"]["type"] == "TEXT"
    assert columns["retirement_reason"]["type"] == "TEXT"
    # Both are nullable (notnull == 0)
    assert columns["retirement_status"]["notnull"] == 0
    assert columns["retirement_reason"]["notnull"] == 0

    # Insert an atom and verify defaults are NULL
    atom_id = _uuid()
    conn.execute(
        """INSERT INTO atoms
           (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
           VALUES (?, 'achievement', 'Test claim', 'accepted', ?, ?)""",
        (atom_id, NOW, NOW),
    )
    conn.commit()

    row = conn.execute(
        "SELECT retirement_status, retirement_reason FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] is None
    assert row[1] is None


# ---- test_migration_012_retirement_check_constraint (AC2) ----


def test_migration_012_retirement_check_constraint(migrated_conn):
    """Valid retirement_status values succeed; invalid values raise IntegrityError."""
    conn = migrated_conn

    # Insert atom
    atom_id = _uuid()
    conn.execute(
        """INSERT INTO atoms
           (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
           VALUES (?, 'achievement', 'Test claim', 'accepted', ?, ?)""",
        (atom_id, NOW, NOW),
    )
    conn.commit()

    # Setting to 'retired' succeeds
    conn.execute(
        "UPDATE atoms SET retirement_status = 'retired' WHERE atom_id = ?",
        (atom_id,),
    )
    conn.commit()
    row = conn.execute(
        "SELECT retirement_status FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "retired"

    # Setting to NULL succeeds (re-activate)
    conn.execute(
        "UPDATE atoms SET retirement_status = NULL WHERE atom_id = ?",
        (atom_id,),
    )
    conn.commit()
    row = conn.execute(
        "SELECT retirement_status FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] is None

    # Setting to 'invalid' fails
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "UPDATE atoms SET retirement_status = 'invalid' WHERE atom_id = ?",
            (atom_id,),
        )


# ---- test_migration_012_creates_run_selections_atom_index (AC3) ----


def test_migration_012_creates_run_selections_atom_index(migrated_conn):
    """Assert idx_run_selections_atom_id index exists after migration 012."""
    conn = migrated_conn

    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_run_selections_atom_id'"
    ).fetchone()
    assert row is not None
    assert row[0] == "idx_run_selections_atom_id"


# ---- test_migration_012_existing_atoms_unchanged ----


def test_migration_012_existing_atoms_unchanged(tmp_path):
    """Insert atoms before migration 012, apply 012, verify all have NULL retirement columns."""
    db_path = str(tmp_path / "pre_012.db")

    # Apply migrations up to 010 (all that exist before 012)
    # We use a temp dir with only pre-012 migrations
    pre_012_dir = tmp_path / "pre_012_migrations"
    pre_012_dir.mkdir()

    for f in sorted(MIGRATIONS_DIR.iterdir()):
        if f.suffix == ".sql" and f.name < "012_":
            import shutil
            shutil.copy2(f, pre_012_dir / f.name)

    run_migrations(db_path, pre_012_dir)

    # Insert 3 atoms
    conn = get_connection(db_path)
    atom_ids = []
    for i in range(3):
        aid = _uuid()
        conn.execute(
            """INSERT INTO atoms
               (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
               VALUES (?, 'achievement', ?, 'accepted', ?, ?)""",
            (aid, f"Existing claim {i}", NOW, NOW),
        )
        atom_ids.append(aid)
    conn.commit()
    conn.close()

    # Now apply all migrations (including 012)
    run_migrations(db_path, MIGRATIONS_DIR)

    conn = get_connection(db_path)
    for aid in atom_ids:
        row = conn.execute(
            "SELECT retirement_status, retirement_reason FROM atoms WHERE atom_id = ?",
            (aid,),
        ).fetchone()
        assert row[0] is None, f"atom {aid} retirement_status should be NULL"
        assert row[1] is None, f"atom {aid} retirement_reason should be NULL"
    conn.close()
