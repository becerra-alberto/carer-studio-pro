"""Tests for pipeline/embeddings.py (Story 8.3).

Covers EmbeddingModel wrapper and build_embeddings() pipeline:
- AC2: Build generates embeddings for fixture atoms
- AC3: Incremental skip on unchanged atoms
- AC4: Stale detection on changed text_canonical
- AC5: Rebuild-all regenerates all embeddings
- AC6: BLOB round-trip via numpy
- AC7: Model version recorded
"""

import sqlite3
import time
import uuid
from pathlib import Path

import numpy as np
import pytest

from pipeline.db.migrator import get_connection, run_migrations
from pipeline.embeddings import EMBEDDING_DIM, MODEL_VERSION, build_embeddings

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"

NUM_FIXTURE_ATOMS = 5

FIXTURE_TEXTS = [
    "Led migration of 200-node Kubernetes cluster from on-prem to AWS EKS, reducing deployment time by 40%",
    "Designed real-time fraud detection pipeline processing 50K transactions per second using Apache Flink",
    "Mentored team of 8 junior engineers through structured code review program, improving PR merge rate by 25%",
    "Built CI/CD pipeline with GitHub Actions reducing release cycle from 2 weeks to daily deployments",
    "Architected event-driven microservices platform handling 10M daily events with 99.99% uptime SLA",
]


def _uuid() -> str:
    return str(uuid.uuid4())


@pytest.fixture()
def migrated_conn(tmp_path) -> sqlite3.Connection:
    """Fully-migrated database with FK enforcement."""
    db_path = str(tmp_path / "test.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    conn = get_connection(db_path)
    yield conn
    conn.close()


def _insert_accepted_atoms(
    conn: sqlite3.Connection, texts: list[str] | None = None
) -> list[str]:
    """Insert accepted atoms with given texts. Returns list of atom_ids."""
    texts = texts or FIXTURE_TEXTS
    atom_ids = []
    now = "2026-01-01T00:00:00Z"
    for text in texts:
        aid = _uuid()
        conn.execute(
            """INSERT INTO atoms
               (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
               VALUES (?, 'achievement', ?, 'accepted', ?, ?)""",
            (aid, text, now, now),
        )
        atom_ids.append(aid)
    conn.commit()
    return atom_ids


# ---- test_build_creates_embeddings (AC2) ----


def test_build_creates_embeddings(migrated_conn):
    """Insert 5 accepted atoms, run build_embeddings, assert 5 rows with correct schema."""
    atom_ids = _insert_accepted_atoms(migrated_conn)

    result = build_embeddings(migrated_conn)

    assert result["total_atoms"] == NUM_FIXTURE_ATOMS
    assert result["new"] == NUM_FIXTURE_ATOMS
    assert result["refreshed"] == 0
    assert result["skipped"] == 0

    rows = migrated_conn.execute(
        "SELECT embedding_id, atom_id, embedding, text_canonical_hash, model_version, generated_at "
        "FROM atom_embeddings ORDER BY atom_id"
    ).fetchall()

    assert len(rows) == NUM_FIXTURE_ATOMS

    stored_atom_ids = {row[1] for row in rows}
    assert stored_atom_ids == set(atom_ids)

    for row in rows:
        embedding_id, atom_id, embedding_blob, text_hash, model_ver, generated_at = row

        # embedding_id is a valid UUID string
        uuid.UUID(embedding_id)

        # BLOB is exactly 1536 bytes (384 * 4)
        assert len(embedding_blob) == EMBEDDING_DIM * 4, (
            f"Expected {EMBEDDING_DIM * 4} bytes, got {len(embedding_blob)}"
        )

        # text_canonical_hash is non-empty
        assert len(text_hash) == 64  # SHA-256 hex digest

        # model_version matches
        assert model_ver == MODEL_VERSION

        # generated_at is non-empty
        assert len(generated_at) > 0


# ---- test_incremental_skip (AC3) ----


def test_incremental_skip(migrated_conn):
    """Run build_embeddings twice; second run skips all, timestamps unchanged."""
    _insert_accepted_atoms(migrated_conn)

    build_embeddings(migrated_conn)

    # Record timestamps from first run
    first_timestamps = {
        row[0]: row[1]
        for row in migrated_conn.execute(
            "SELECT atom_id, generated_at FROM atom_embeddings"
        ).fetchall()
    }

    # Small delay to ensure any regeneration would have a different timestamp
    time.sleep(0.01)

    result = build_embeddings(migrated_conn)

    assert result["skipped"] == NUM_FIXTURE_ATOMS
    assert result["new"] == 0
    assert result["refreshed"] == 0

    # Verify timestamps unchanged
    second_timestamps = {
        row[0]: row[1]
        for row in migrated_conn.execute(
            "SELECT atom_id, generated_at FROM atom_embeddings"
        ).fetchall()
    }

    assert first_timestamps == second_timestamps


# ---- test_stale_detection (AC4) ----


def test_stale_detection(migrated_conn):
    """After initial build, UPDATE one atom's text_canonical; 1 refreshed, 4 skipped."""
    atom_ids = _insert_accepted_atoms(migrated_conn)

    build_embeddings(migrated_conn)

    # Update one atom's text_canonical
    target_atom = atom_ids[0]
    migrated_conn.execute(
        "UPDATE atoms SET text_canonical = ? WHERE atom_id = ?",
        ("Completely new and different career achievement text", target_atom),
    )
    migrated_conn.commit()

    result = build_embeddings(migrated_conn)

    assert result["refreshed"] == 1
    assert result["skipped"] == NUM_FIXTURE_ATOMS - 1
    assert result["new"] == 0

    # Verify the refreshed row has the correct new hash
    import hashlib

    new_hash = hashlib.sha256(
        "Completely new and different career achievement text".encode()
    ).hexdigest()
    stored_hash = migrated_conn.execute(
        "SELECT text_canonical_hash FROM atom_embeddings WHERE atom_id = ?",
        (target_atom,),
    ).fetchone()[0]

    assert stored_hash == new_hash


# ---- test_rebuild_all (AC5) ----


def test_rebuild_all(migrated_conn):
    """rebuild_all=True regenerates all 5 embeddings with new timestamps."""
    _insert_accepted_atoms(migrated_conn)

    build_embeddings(migrated_conn)

    first_timestamps = {
        row[0]: row[1]
        for row in migrated_conn.execute(
            "SELECT atom_id, generated_at FROM atom_embeddings"
        ).fetchall()
    }

    time.sleep(0.01)

    result = build_embeddings(migrated_conn, rebuild_all=True)

    assert result["refreshed"] == NUM_FIXTURE_ATOMS
    assert result["skipped"] == 0
    assert result["new"] == 0

    second_timestamps = {
        row[0]: row[1]
        for row in migrated_conn.execute(
            "SELECT atom_id, generated_at FROM atom_embeddings"
        ).fetchall()
    }

    # All timestamps should be different (newer)
    for atom_id in first_timestamps:
        assert second_timestamps[atom_id] != first_timestamps[atom_id], (
            f"Timestamp for {atom_id} should have changed on rebuild_all"
        )


# ---- test_blob_roundtrip (AC6) ----


def test_blob_roundtrip(migrated_conn):
    """SELECT a BLOB, deserialize with np.frombuffer; shape (384,), all finite."""
    _insert_accepted_atoms(migrated_conn)

    build_embeddings(migrated_conn)

    rows = migrated_conn.execute(
        "SELECT embedding FROM atom_embeddings"
    ).fetchall()

    assert len(rows) == NUM_FIXTURE_ATOMS

    for (blob,) in rows:
        arr = np.frombuffer(blob, dtype=np.float32)
        assert arr.shape == (EMBEDDING_DIM,), f"Expected shape ({EMBEDDING_DIM},), got {arr.shape}"
        assert np.all(np.isfinite(arr)), "All embedding values must be finite"


# ---- test_model_version_recorded (AC7) ----


def test_model_version_recorded(migrated_conn):
    """After build, all rows have model_version = 'all-MiniLM-L6-v2'."""
    _insert_accepted_atoms(migrated_conn)

    build_embeddings(migrated_conn)

    versions = migrated_conn.execute(
        "SELECT DISTINCT model_version FROM atom_embeddings"
    ).fetchall()

    assert len(versions) == 1
    assert versions[0][0] == MODEL_VERSION
