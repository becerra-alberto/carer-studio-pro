"""Tests for pipeline/embeddings.py and CLI entry point.

Story 8.4 — build_embeddings CLI, embed_query, compute_and_store_jd_embedding.
Also covers Story 8.3 EmbeddingModel and build_embeddings core logic.
"""

from __future__ import annotations

import hashlib
import sqlite3
import uuid
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from pipeline.db.migrator import get_connection, run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


def _uuid() -> str:
    return str(uuid.uuid4())


def _insert_atom(conn: sqlite3.Connection, text: str = "Sample career claim") -> str:
    """Insert a minimal accepted atom. Returns atom_id."""
    atom_id = _uuid()
    now = "2026-01-01T00:00:00Z"
    conn.execute(
        """INSERT INTO atoms
           (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
           VALUES (?, 'achievement', ?, 'accepted', ?, ?)""",
        (atom_id, text, now, now),
    )
    conn.commit()
    return atom_id


def _insert_application(conn: sqlite3.Connection, app_id: str | None = None) -> str:
    """Insert a minimal application row. Returns application_id."""
    app_id = app_id or _uuid()
    conn.execute(
        """INSERT INTO applications
           (application_id, source, source_url, captured_at, company, job_title, location, description, status)
           VALUES (?, 'manual', 'https://example.com', '2026-01-01T00:00:00Z',
                   'Acme Corp', 'Data Engineer', 'Remote', 'Build data pipelines', 'captured')""",
        (app_id,),
    )
    conn.commit()
    return app_id


def _insert_analysis(
    conn: sqlite3.Connection,
    app_id: str,
    must_haves: str = '["Python", "ETL"]',
    keywords: str = '["data", "pipeline"]',
    jd_embedding: bytes | None = None,
) -> None:
    """Insert a minimal application_analysis row."""
    now = "2026-01-01T00:00:00Z"
    conn.execute(
        """INSERT INTO application_analysis
           (application_id, role_archetype, seniority_level, status, rubric,
            must_haves, nice_to_haves, keywords, company_context, role_summary,
            analysis_version, created_at, updated_at, jd_embedding)
           VALUES (?, 'data', 'mid', 'confirmed', '{}',
                   ?, '[]', ?, '', '',
                   'abc123', ?, ?, ?)""",
        (app_id, must_haves, keywords, now, now, jd_embedding),
    )
    conn.commit()


@pytest.fixture
def tmp_db(tmp_path) -> str:
    return str(tmp_path / "test.db")


@pytest.fixture
def migrated_db(tmp_db) -> str:
    run_migrations(tmp_db, MIGRATIONS_DIR)
    return tmp_db


@pytest.fixture
def migrated_conn(migrated_db) -> sqlite3.Connection:
    conn = get_connection(migrated_db)
    yield conn
    conn.close()


# ---- test_cli_help (AC2) ----


def test_cli_help(capsys):
    """build_embeddings_cli --help shows usage with expected options."""
    from pipeline.cli import build_embeddings_cli

    with pytest.raises(SystemExit) as exc_info:
        build_embeddings_cli(["--help"])
    assert exc_info.value.code == 0

    captured = capsys.readouterr()
    assert "--rebuild-all" in captured.out
    assert "--db" in captured.out
    assert "--debug" in captured.out


# ---- test_cli_builds_embeddings (AC3) ----


def test_cli_builds_embeddings(migrated_db, capsys):
    """CLI invocation generates embeddings for accepted atoms."""
    from pipeline.cli import build_embeddings_cli

    conn = get_connection(migrated_db)
    try:
        for i in range(3):
            _insert_atom(conn, text=f"Achievement number {i} in data engineering")
    finally:
        conn.close()

    build_embeddings_cli(["--db", migrated_db])

    conn = get_connection(migrated_db)
    try:
        count = conn.execute("SELECT COUNT(*) FROM atom_embeddings").fetchone()[0]
        assert count == 3
    finally:
        conn.close()

    captured = capsys.readouterr()
    assert "new: 3" in captured.out


# ---- test_cli_rebuild_all_flag (AC4) ----


def test_cli_rebuild_all_flag(migrated_db, capsys):
    """CLI --rebuild-all regenerates all embeddings."""
    from pipeline.cli import build_embeddings_cli

    conn = get_connection(migrated_db)
    try:
        for i in range(3):
            _insert_atom(conn, text=f"Achievement number {i} for rebuild test")
    finally:
        conn.close()

    build_embeddings_cli(["--db", migrated_db])
    capsys.readouterr()  # discard first output

    build_embeddings_cli(["--db", migrated_db, "--rebuild-all"])

    captured = capsys.readouterr()
    assert "refreshed: 3" in captured.out


# ---- test_embed_query_shape (AC5) ----


def test_embed_query_shape():
    """embed_query returns a 384-dim float32 array."""
    from pipeline.embeddings import embed_query

    result = embed_query("data engineering ETL pipelines Python SQL")
    assert isinstance(result, np.ndarray)
    assert result.shape == (384,)
    assert result.dtype == np.float32


# ---- test_jd_embedding_storage (AC6) ----


def test_jd_embedding_storage(migrated_conn):
    """compute_and_store_jd_embedding stores embedding when jd_embedding is NULL."""
    from pipeline.embeddings import compute_and_store_jd_embedding

    app_id = _insert_application(migrated_conn)
    _insert_analysis(migrated_conn, app_id)

    result = compute_and_store_jd_embedding(migrated_conn, app_id)

    assert isinstance(result, np.ndarray)
    assert result.shape == (384,)
    assert result.dtype == np.float32

    blob = migrated_conn.execute(
        "SELECT jd_embedding FROM application_analysis WHERE application_id = ?",
        (app_id,),
    ).fetchone()[0]
    assert blob is not None
    assert len(blob) == 384 * 4  # float32 = 4 bytes each


# ---- test_jd_embedding_cache_hit (AC7) ----


def test_jd_embedding_cache_hit(migrated_conn):
    """compute_and_store_jd_embedding returns cached embedding without recomputation."""
    from pipeline.embeddings import compute_and_store_jd_embedding

    known_embedding = np.random.default_rng(42).random(384).astype(np.float32)
    known_blob = known_embedding.tobytes()

    app_id = _insert_application(migrated_conn)
    _insert_analysis(migrated_conn, app_id, jd_embedding=known_blob)

    with patch("pipeline.embeddings.embed_query") as mock_eq:
        result = compute_and_store_jd_embedding(migrated_conn, app_id)
        mock_eq.assert_not_called()

    assert result.shape == (384,)
    np.testing.assert_array_equal(result, known_embedding)


# ---- test_pyproject_script_entry ----


def test_pyproject_script_entry():
    """pyproject.toml has build-embeddings pointing to pipeline.cli:build_embeddings_cli."""
    import tomllib

    pyproject_path = Path(__file__).resolve().parent.parent.parent / "pyproject.toml"
    with open(pyproject_path, "rb") as f:
        data = tomllib.load(f)

    scripts = data.get("project", {}).get("scripts", {})
    assert "build-embeddings" in scripts, f"build-embeddings not in [project.scripts]: {scripts}"
    assert scripts["build-embeddings"] == "pipeline.cli:build_embeddings_cli"


# ---- Story 8.3 core tests ----


def test_build_creates_embeddings(migrated_conn):
    """build_embeddings generates embeddings for accepted atoms."""
    from pipeline.embeddings import build_embeddings

    atom_ids = [_insert_atom(migrated_conn, text=f"Claim {i}") for i in range(5)]
    summary = build_embeddings(migrated_conn)

    assert summary["total_atoms"] == 5
    assert summary["new"] == 5
    assert summary["refreshed"] == 0
    assert summary["skipped"] == 0

    count = migrated_conn.execute("SELECT COUNT(*) FROM atom_embeddings").fetchone()[0]
    assert count == 5

    for aid in atom_ids:
        row = migrated_conn.execute(
            "SELECT embedding, text_canonical_hash, model_version FROM atom_embeddings WHERE atom_id = ?",
            (aid,),
        ).fetchone()
        assert row is not None
        blob, text_hash, model_version = row
        assert len(blob) == 384 * 4
        assert model_version == "all-MiniLM-L6-v2"


def test_incremental_skip(migrated_conn):
    """Second build_embeddings call skips unchanged atoms."""
    from pipeline.embeddings import build_embeddings

    for i in range(5):
        _insert_atom(migrated_conn, text=f"Unchanged claim {i}")

    build_embeddings(migrated_conn)

    ts_before = {
        row[0]: row[1]
        for row in migrated_conn.execute(
            "SELECT atom_id, generated_at FROM atom_embeddings"
        ).fetchall()
    }

    summary = build_embeddings(migrated_conn)
    assert summary["skipped"] == 5
    assert summary["new"] == 0
    assert summary["refreshed"] == 0

    ts_after = {
        row[0]: row[1]
        for row in migrated_conn.execute(
            "SELECT atom_id, generated_at FROM atom_embeddings"
        ).fetchall()
    }
    assert ts_before == ts_after


def test_stale_detection(migrated_conn):
    """Changing text_canonical triggers re-embedding for that atom only."""
    from pipeline.embeddings import build_embeddings

    atom_ids = [_insert_atom(migrated_conn, text=f"Original claim {i}") for i in range(5)]
    build_embeddings(migrated_conn)

    migrated_conn.execute(
        "UPDATE atoms SET text_canonical = ? WHERE atom_id = ?",
        ("Modified claim text", atom_ids[0]),
    )
    migrated_conn.commit()

    summary = build_embeddings(migrated_conn)
    assert summary["refreshed"] == 1
    assert summary["skipped"] == 4

    row = migrated_conn.execute(
        "SELECT text_canonical_hash FROM atom_embeddings WHERE atom_id = ?",
        (atom_ids[0],),
    ).fetchone()
    expected_hash = hashlib.sha256("Modified claim text".encode()).hexdigest()
    assert row[0] == expected_hash


def test_rebuild_all(migrated_conn):
    """rebuild_all=True regenerates all embeddings."""
    from pipeline.embeddings import build_embeddings

    for i in range(5):
        _insert_atom(migrated_conn, text=f"Rebuild claim {i}")

    build_embeddings(migrated_conn)

    ts_before = {
        row[0]: row[1]
        for row in migrated_conn.execute(
            "SELECT atom_id, generated_at FROM atom_embeddings"
        ).fetchall()
    }

    summary = build_embeddings(migrated_conn, rebuild_all=True)
    assert summary["refreshed"] == 5
    assert summary["skipped"] == 0

    ts_after = {
        row[0]: row[1]
        for row in migrated_conn.execute(
            "SELECT atom_id, generated_at FROM atom_embeddings"
        ).fetchall()
    }
    for aid in ts_before:
        assert ts_after[aid] >= ts_before[aid]


def test_blob_roundtrip(migrated_conn):
    """Stored BLOB deserializes to shape (384,) with finite values."""
    from pipeline.embeddings import build_embeddings

    _insert_atom(migrated_conn, text="Roundtrip test claim")
    build_embeddings(migrated_conn)

    blob = migrated_conn.execute(
        "SELECT embedding FROM atom_embeddings"
    ).fetchone()[0]

    arr = np.frombuffer(blob, dtype=np.float32)
    assert arr.shape == (384,)
    assert np.all(np.isfinite(arr))


def test_build_embeddings_excludes_retired(migrated_conn):
    """AC6: build_embeddings skips retired atoms entirely."""
    from pipeline.embeddings import build_embeddings

    # Insert 5 accepted atoms
    atom_ids = [_insert_atom(migrated_conn, text=f"Retirement test claim {i}") for i in range(5)]

    # Retire one atom
    retired_id = atom_ids[2]
    migrated_conn.execute(
        "UPDATE atoms SET retirement_status = 'retired' WHERE atom_id = ?",
        (retired_id,),
    )
    migrated_conn.commit()

    summary = build_embeddings(migrated_conn)

    assert summary["total_atoms"] == 4
    assert summary["new"] == 4

    # No embedding row for the retired atom
    row = migrated_conn.execute(
        "SELECT COUNT(*) FROM atom_embeddings WHERE atom_id = ?",
        (retired_id,),
    ).fetchone()
    assert row[0] == 0

    # All other atoms have embeddings
    for aid in atom_ids:
        if aid == retired_id:
            continue
        row = migrated_conn.execute(
            "SELECT COUNT(*) FROM atom_embeddings WHERE atom_id = ?",
            (aid,),
        ).fetchone()
        assert row[0] == 1


def test_model_version_recorded(migrated_conn):
    """All atom_embeddings rows have model_version = 'all-MiniLM-L6-v2'."""
    from pipeline.embeddings import build_embeddings

    for i in range(3):
        _insert_atom(migrated_conn, text=f"Version check claim {i}")

    build_embeddings(migrated_conn)

    versions = migrated_conn.execute(
        "SELECT DISTINCT model_version FROM atom_embeddings"
    ).fetchall()
    assert len(versions) == 1
    assert versions[0][0] == "all-MiniLM-L6-v2"
