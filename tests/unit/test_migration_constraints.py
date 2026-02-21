"""Integration tests verifying CHECK constraint compatibility between the schema
and the dedup module.

Story 1.2 — AC1–AC4: Ensures that atoms.review_status CHECK constraint allows
'duplicate' and 'near_duplicate' after migration 002 is applied, and that the
raw 001 schema alone rejects these values.
"""

import json
import sqlite3
import uuid
from pathlib import Path

import pytest

from pipeline.db.migrator import get_connection, run_migrations
from pipeline.dedup import DEFAULT_SIMHASH_THRESHOLD, hamming_distance, run_dedup, simhash

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"
MIGRATION_001 = MIGRATIONS_DIR / "001_initial_schema.sql"


# ---- Helpers ----


def _uuid() -> str:
    return str(uuid.uuid4())


def _insert_atom(conn: sqlite3.Connection, review_status: str, atom_id: str | None = None) -> str:
    """Insert a minimal atom row with the given review_status. Returns atom_id."""
    aid = atom_id or _uuid()
    now = "2026-01-01T00:00:00Z"
    conn.execute(
        """INSERT INTO atoms
           (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
           VALUES (?, 'achievement', ?, ?, ?, ?)""",
        (aid, f"Sample career claim {_uuid()}", review_status, now, now),
    )
    conn.commit()
    return aid


def _insert_atom_with_text(
    conn: sqlite3.Connection,
    text_canonical: str,
    review_status: str = "pending",
    created_at: str = "2026-01-01T00:00:00Z",
    atom_id: str | None = None,
) -> str:
    """Insert an atom row with a specific text_canonical. Returns atom_id."""
    aid = atom_id or _uuid()
    conn.execute(
        """INSERT INTO atoms
           (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
           VALUES (?, 'achievement', ?, ?, ?, ?)""",
        (aid, text_canonical, review_status, created_at, created_at),
    )
    conn.commit()
    return aid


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
    """Connection to a fully-migrated database."""
    conn = get_connection(migrated_db)
    yield conn
    conn.close()


@pytest.fixture
def schema_001_only_conn(tmp_path) -> sqlite3.Connection:
    """Connection to a database with only migration 001 applied (no subsequent migrations)."""
    db_path = str(tmp_path / "test_001_only.db")
    conn = sqlite3.connect(db_path)
    sql = MIGRATION_001.read_text(encoding="utf-8")
    conn.executescript(sql)
    conn.execute("PRAGMA foreign_keys = ON")
    yield conn
    conn.close()


# ---- AC1: Dedup statuses accepted after full migration ----


def test_migrated_db_accepts_duplicate_status(migrated_conn):
    """AC1: 'duplicate' is accepted by the atoms CHECK constraint after all migrations."""
    aid = _insert_atom(migrated_conn, review_status="duplicate")

    row = migrated_conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (aid,)
    ).fetchone()
    assert row is not None
    assert row[0] == "duplicate"


# ---- AC2: near_duplicate accepted after full migration ----


def test_migrated_db_accepts_near_duplicate_status(migrated_conn):
    """AC2: 'near_duplicate' is accepted by the atoms CHECK constraint after all migrations."""
    aid = _insert_atom(migrated_conn, review_status="near_duplicate")

    row = migrated_conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (aid,)
    ).fetchone()
    assert row is not None
    assert row[0] == "near_duplicate"


# ---- AC3: Original schema rejects dedup statuses ----


def test_001_only_rejects_duplicate_status(schema_001_only_conn):
    """AC3a: 001-only schema raises IntegrityError when inserting review_status='duplicate'."""
    with pytest.raises(sqlite3.IntegrityError):
        _insert_atom(schema_001_only_conn, review_status="duplicate")


def test_001_only_rejects_near_duplicate_status(schema_001_only_conn):
    """AC3b: 001-only schema raises IntegrityError when inserting review_status='near_duplicate'."""
    with pytest.raises(sqlite3.IntegrityError):
        _insert_atom(schema_001_only_conn, review_status="near_duplicate")


def test_001_only_accepts_original_statuses(schema_001_only_conn):
    """001-only schema accepts each of the four original review statuses without error."""
    original_statuses = ["pending", "accepted", "rejected", "merged"]
    for status in original_statuses:
        aid = _insert_atom(schema_001_only_conn, review_status=status)
        row = schema_001_only_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (aid,)
        ).fetchone()
        assert row is not None, f"Row not found for status '{status}'"
        assert row[0] == status, f"Expected '{status}', got '{row[0]}'"


# ---- AC4: Dedup module UPDATE statements succeed against migrated database ----


def test_dedup_exact_duplicate_no_integrity_error(migrated_conn):
    """AC4a: run_dedup() marks exact duplicates without raising IntegrityError."""
    text = "Led migration of 3 microservices to Kubernetes reducing deploy time"

    id1 = _insert_atom_with_text(migrated_conn, text, created_at="2026-01-01T00:00:00Z")
    id2 = _insert_atom_with_text(migrated_conn, text, created_at="2026-01-02T00:00:00Z")

    # Must not raise any exception
    stats = run_dedup(migrated_conn)

    assert stats["exact_duplicates"] == 1

    status1 = migrated_conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (id1,)
    ).fetchone()[0]
    status2 = migrated_conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (id2,)
    ).fetchone()[0]

    assert status1 == "pending"
    assert status2 == "duplicate"


def test_dedup_near_duplicate_no_integrity_error(migrated_conn):
    """AC4b: run_dedup() marks near-duplicates without raising IntegrityError.

    Text pair is chosen to guarantee SimHash Hamming distance > 0 (not identical).
    The actual threshold is set to the computed distance to ensure the pair is
    always flagged, verifying that 'near_duplicate' writes succeed without error.
    """
    text_a = "Led migration of 3 services to Kubernetes reducing deploy time by 40 percent in Q1"
    text_b = "Led migration of 4 services to Kubernetes reducing deploy time by 45 percent in Q1"

    # Pre-verify the texts are genuinely different (Hamming distance > 0)
    ha = simhash(text_a)
    hb = simhash(text_b)
    dist = hamming_distance(ha, hb)
    assert dist > 0, "Test texts must not be identical (SimHash distance must be > 0)"

    id_a = _insert_atom_with_text(migrated_conn, text_a, created_at="2026-01-01T00:00:00Z")
    id_b = _insert_atom_with_text(migrated_conn, text_b, created_at="2026-01-02T00:00:00Z")

    # Use actual distance as threshold (guarantees the pair is flagged regardless of dist)
    threshold = max(dist, DEFAULT_SIMHASH_THRESHOLD)

    # Must not raise any exception (specifically no IntegrityError on 'near_duplicate')
    stats = run_dedup(migrated_conn, simhash_threshold=threshold)

    assert stats["near_duplicates"] >= 1

    status_a = migrated_conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (id_a,)
    ).fetchone()[0]
    status_b = migrated_conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (id_b,)
    ).fetchone()[0]

    assert status_a == "near_duplicate"
    assert status_b == "near_duplicate"


# ---- Parameterized: all six valid statuses accepted against fully-migrated schema ----


@pytest.mark.parametrize(
    "review_status",
    ["pending", "accepted", "rejected", "merged", "duplicate", "near_duplicate"],
)
def test_all_valid_review_statuses_accepted(migrated_conn, review_status):
    """All six valid review_status values are accepted by the fully-migrated schema."""
    aid = _insert_atom(migrated_conn, review_status=review_status)

    row = migrated_conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (aid,)
    ).fetchone()
    assert row is not None, f"Row not found for status '{review_status}'"
    assert row[0] == review_status
