"""Tests for migration 007_atom_embeddings.sql.

Story 8.1 — Verifies the atom_embeddings table schema, FK constraint,
UNIQUE constraint on atom_id, and that pyproject.toml includes the
required dependencies.
"""

import hashlib
import sqlite3
import uuid
from pathlib import Path

import pytest

from pipeline.db.migrator import get_connection, run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


def _uuid() -> str:
    return str(uuid.uuid4())


def _insert_atom(conn: sqlite3.Connection, atom_id: str | None = None) -> str:
    """Insert a minimal accepted atom row. Returns atom_id."""
    aid = atom_id or _uuid()
    now = "2026-01-01T00:00:00Z"
    conn.execute(
        """INSERT INTO atoms
           (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
           VALUES (?, 'achievement', ?, 'accepted', ?, ?)""",
        (aid, f"Sample career claim {_uuid()}", now, now),
    )
    conn.commit()
    return aid


def _insert_embedding(
    conn: sqlite3.Connection,
    atom_id: str,
    embedding_id: str | None = None,
) -> str:
    """Insert a minimal atom_embeddings row. Returns embedding_id."""
    eid = embedding_id or _uuid()
    text_hash = hashlib.sha256(b"sample text").hexdigest()
    # 384 dims * 4 bytes = 1536 bytes of zeros as a placeholder BLOB
    embedding_blob = b"\x00" * 1536
    conn.execute(
        """INSERT INTO atom_embeddings
           (embedding_id, atom_id, embedding, text_canonical_hash, model_version, generated_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (eid, atom_id, embedding_blob, text_hash, "all-MiniLM-L6-v2", "2026-01-01T00:00:00Z"),
    )
    conn.commit()
    return eid


@pytest.fixture
def tmp_db(tmp_path) -> str:
    """Path to a temporary database file."""
    return str(tmp_path / "test.db")


@pytest.fixture
def migrated_db(tmp_db) -> str:
    """Fully-migrated database (all migrations 001-007 applied)."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    return tmp_db


@pytest.fixture
def migrated_conn(migrated_db) -> sqlite3.Connection:
    """Connection to a fully-migrated database with FK enforcement."""
    conn = get_connection(migrated_db)
    yield conn
    conn.close()


# ---- test_migration_007_applies_cleanly ----


def test_migration_007_applies_cleanly(tmp_db):
    """Apply migrations 001-007 on a fresh temp DB; verify atom_embeddings exists."""
    applied = run_migrations(tmp_db, MIGRATIONS_DIR)
    assert "007_atom_embeddings.sql" in applied

    conn = get_connection(tmp_db)
    try:
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        table_names = {row[0] for row in tables}
        assert "atom_embeddings" in table_names
    finally:
        conn.close()


# ---- test_migration_007_schema_columns ----


def test_migration_007_schema_columns(migrated_conn):
    """After applying 007, PRAGMA table_info returns correct columns."""
    rows = migrated_conn.execute("PRAGMA table_info(atom_embeddings)").fetchall()

    # PRAGMA table_info returns: (cid, name, type, notnull, dflt_value, pk)
    columns = {row[1]: {"type": row[2], "notnull": row[3], "pk": row[5]} for row in rows}

    assert len(columns) == 6, f"Expected 6 columns, got {len(columns)}: {list(columns.keys())}"

    # embedding_id TEXT PK
    assert columns["embedding_id"]["type"] == "TEXT"
    assert columns["embedding_id"]["pk"] == 1

    # atom_id TEXT NOT NULL
    assert columns["atom_id"]["type"] == "TEXT"
    assert columns["atom_id"]["notnull"] == 1

    # embedding BLOB NOT NULL
    assert columns["embedding"]["type"] == "BLOB"
    assert columns["embedding"]["notnull"] == 1

    # text_canonical_hash TEXT NOT NULL
    assert columns["text_canonical_hash"]["type"] == "TEXT"
    assert columns["text_canonical_hash"]["notnull"] == 1

    # model_version TEXT NOT NULL
    assert columns["model_version"]["type"] == "TEXT"
    assert columns["model_version"]["notnull"] == 1

    # generated_at TEXT NOT NULL
    assert columns["generated_at"]["type"] == "TEXT"
    assert columns["generated_at"]["notnull"] == 1


# ---- test_migration_007_fk_constraint ----


def test_migration_007_fk_constraint(migrated_conn):
    """With PRAGMA foreign_keys = ON, inserting a non-existent atom_id raises IntegrityError."""
    fake_atom_id = _uuid()
    with pytest.raises(sqlite3.IntegrityError):
        _insert_embedding(migrated_conn, atom_id=fake_atom_id)


# ---- test_migration_007_unique_atom_id ----


def test_migration_007_unique_atom_id(migrated_conn):
    """Inserting two embeddings for the same atom_id raises IntegrityError."""
    atom_id = _insert_atom(migrated_conn)
    _insert_embedding(migrated_conn, atom_id=atom_id)

    with pytest.raises(sqlite3.IntegrityError):
        _insert_embedding(migrated_conn, atom_id=atom_id, embedding_id=_uuid())


# ---- test_pyproject_dependencies ----


def test_pyproject_dependencies():
    """pyproject.toml includes sentence-transformers and numpy in [project.dependencies]."""
    pyproject_path = Path(__file__).resolve().parent.parent.parent / "pyproject.toml"
    content = pyproject_path.read_text(encoding="utf-8")

    # Simple check: both packages appear in the dependencies list
    assert "sentence-transformers" in content, "sentence-transformers not found in pyproject.toml"
    assert "numpy" in content, "numpy not found in pyproject.toml"

    # More precise: verify they're in the [project.dependencies] section
    import tomllib

    with open(pyproject_path, "rb") as f:
        data = tomllib.load(f)

    deps = data.get("project", {}).get("dependencies", [])
    dep_names = [d.split(">=")[0].split("==")[0].split("<")[0].strip() for d in deps]

    assert "sentence-transformers" in dep_names, (
        f"sentence-transformers not in [project.dependencies]: {deps}"
    )
    assert "numpy" in dep_names, (
        f"numpy not in [project.dependencies]: {deps}"
    )
