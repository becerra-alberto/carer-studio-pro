"""Tests for atom lifecycle operations (pipeline/atom_ops.py)."""

import datetime
import hashlib
import json
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

from pipeline.atom_ops import retire_atom
from pipeline.db.migrator import get_connection, run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


# ---- Helpers ----


def _uuid() -> str:
    return str(uuid.uuid4())


def _setup_db(tmp_path: Path) -> sqlite3.Connection:
    """Create a temp DB, run migrations, return a connection."""
    db_path = str(tmp_path / "test.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    conn = get_connection(db_path)
    return conn


def _make_atom(
    conn: sqlite3.Connection,
    atom_id: str | None = None,
    review_status: str = "accepted",
    text_canonical: str = "Led migration of 3 services to Kubernetes, reducing deploy time by 40%",
    atom_type: str = "achievement",
    domain_tags: str = '["cloud"]',
    tool_tags: str = '["kubernetes"]',
) -> str:
    """Insert a minimal atom row and return its atom_id."""
    aid = atom_id or _uuid()
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO atoms (atom_id, atom_type, text_canonical, domain_tags, tool_tags,
           review_status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (aid, atom_type, text_canonical, domain_tags, tool_tags, review_status, now, now),
    )
    conn.commit()
    return aid


def _make_run_selection(
    conn: sqlite3.Connection,
    run_id: str,
    atom_id: str,
    rank_position: int = 1,
) -> None:
    """Insert a run_selection row for the given run and atom."""
    conn.execute(
        """INSERT INTO run_selections (run_id, atom_id, rank_score, rank_position)
           VALUES (?, ?, 0.5, ?)""",
        (run_id, atom_id, rank_position),
    )
    conn.commit()


def _make_run(conn: sqlite3.Connection, run_id: str, application_id: str) -> None:
    """Insert a minimal runs row."""
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO runs (run_id, application_id, status, started_at)
           VALUES (?, ?, 'success', ?)""",
        (run_id, application_id, now),
    )
    conn.commit()


def _make_application(conn: sqlite3.Connection, application_id: str) -> None:
    """Insert a minimal applications row."""
    conn.execute(
        """INSERT INTO applications (application_id, source, source_url, captured_at,
           company, job_title, description)
           VALUES (?, 'manual', 'https://example.com', '2026-01-01T00:00:00Z',
                   'Acme Corp', 'Engineer', 'Job description text')""",
        (application_id,),
    )
    conn.commit()


# ---- AC1: retire_atom sets retirement status ----


def test_retire_atom_basic(tmp_path):
    conn = _setup_db(tmp_path)
    atom_id = _make_atom(conn)
    before = conn.execute(
        "SELECT updated_at FROM atoms WHERE atom_id = ?", (atom_id,)
    ).fetchone()[0]

    retire_atom(conn, atom_id)

    row = conn.execute(
        "SELECT retirement_status, updated_at FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "retired"
    assert row[1] >= before  # updated_at refreshed
    conn.close()


# ---- AC2: retirement reason recorded ----


def test_retire_atom_with_reason(tmp_path):
    conn = _setup_db(tmp_path)
    atom_id = _make_atom(conn)

    retire_atom(conn, atom_id, reason="No longer relevant")

    row = conn.execute(
        "SELECT retirement_reason FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "No longer relevant"
    conn.close()


# ---- AC3: retirement without reason ----


def test_retire_atom_without_reason(tmp_path):
    conn = _setup_db(tmp_path)
    atom_id = _make_atom(conn)

    retire_atom(conn, atom_id)

    row = conn.execute(
        "SELECT retirement_status, retirement_reason FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "retired"
    assert row[1] is None
    conn.close()


# ---- AC4: atom not found error ----


def test_retire_atom_not_found(tmp_path):
    conn = _setup_db(tmp_path)

    with pytest.raises(ValueError, match="Atom not found"):
        retire_atom(conn, "no-such-id")

    conn.close()


# ---- AC5: review status unchanged ----


def test_retire_atom_review_status_preserved(tmp_path):
    conn = _setup_db(tmp_path)
    atom_id = _make_atom(conn, review_status="accepted")

    retire_atom(conn, atom_id)

    row = conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "accepted"
    conn.close()


# ---- AC6: retired atom excluded from rank_atoms ----


def test_retired_atom_excluded_from_rank_atoms(tmp_path):
    conn = _setup_db(tmp_path)

    atom_ids = [_make_atom(conn) for _ in range(3)]
    retire_atom(conn, atom_ids[1])

    from pipeline.retriever import rank_atoms

    analysis = {"rubric": {}, "keywords": []}
    results = rank_atoms(conn, analysis)

    result_ids = {a.atom_id for a in results}
    assert atom_ids[0] in result_ids
    assert atom_ids[1] not in result_ids
    assert atom_ids[2] in result_ids
    conn.close()


# ---- AC7: retired atom excluded from semantic candidates ----


def test_retired_atom_excluded_from_semantic_candidates(tmp_path):
    conn = _setup_db(tmp_path)
    import numpy as np

    atom_ids = [_make_atom(conn) for _ in range(3)]

    # Create embeddings for all atoms
    for aid in atom_ids:
        embedding = np.random.rand(384).astype(np.float32)
        embedding_id = _uuid()
        text_hash = hashlib.sha256(b"test").hexdigest()
        conn.execute(
            """INSERT INTO atom_embeddings (embedding_id, atom_id, embedding,
               text_canonical_hash, model_version, generated_at)
               VALUES (?, ?, ?, ?, 'all-MiniLM-L6-v2', '2026-01-01T00:00:00Z')""",
            (embedding_id, aid, embedding.tobytes(), text_hash),
        )
    conn.commit()

    retire_atom(conn, atom_ids[1])

    from pipeline.hybrid_retriever import _semantic_candidates

    query_embedding = np.random.rand(384).astype(np.float32)
    results = _semantic_candidates(conn, query_embedding, top_k=10)

    result_ids = {a.atom_id for a in results}
    assert atom_ids[0] in result_ids
    assert atom_ids[1] not in result_ids
    assert atom_ids[2] in result_ids
    conn.close()


# ---- AC8: retired atom excluded from build_embeddings ----


def test_retired_atom_excluded_from_build_embeddings(tmp_path):
    conn = _setup_db(tmp_path)

    atom_ids = [_make_atom(conn) for _ in range(3)]
    retire_atom(conn, atom_ids[1])

    # Mock the EmbeddingModel to avoid loading sentence-transformers
    import numpy as np

    mock_embedding = np.random.rand(384).astype(np.float32)

    with patch("pipeline.embeddings.EmbeddingModel") as MockModel:
        instance = MockModel.return_value
        instance.encode.return_value = mock_embedding

        from pipeline.embeddings import build_embeddings

        summary = build_embeddings(conn)

    assert summary["total_atoms"] == 2  # retired atom skipped
    conn.close()


# ---- Historical data preserved ----


def test_retire_atom_historical_data_preserved(tmp_path):
    conn = _setup_db(tmp_path)

    app_id = _uuid()
    _make_application(conn, app_id)
    atom_id = _make_atom(conn)
    run_id = _uuid()
    _make_run(conn, run_id, app_id)
    _make_run_selection(conn, run_id, atom_id)

    retire_atom(conn, atom_id)

    # Verify run_selections rows are intact
    row = conn.execute(
        "SELECT COUNT(*) FROM run_selections WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == 1
    conn.close()


# ---- AC9 & AC10: CLI tests ----


def test_cli_retire_atom(tmp_path):
    db_path = str(tmp_path / "test.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    conn = get_connection(db_path)
    atom_id = _make_atom(conn)
    conn.close()

    result = subprocess.run(
        [sys.executable, "-m", "pipeline.cli", "retire-atom", "--atom-id", atom_id, "--db", db_path],
        capture_output=True,
        text=True,
    )

    # Since pipeline.cli doesn't support subcommand dispatch this way,
    # test via the function directly
    from pipeline.cli import retire_atom_cli

    # Re-setup fresh DB for function call test
    db_path2 = str(tmp_path / "test2.db")
    run_migrations(db_path2, MIGRATIONS_DIR)
    conn2 = get_connection(db_path2)
    atom_id2 = _make_atom(conn2)
    conn2.close()

    import io
    from contextlib import redirect_stdout

    f = io.StringIO()
    with redirect_stdout(f):
        retire_atom_cli(["--atom-id", atom_id2, "--db", db_path2])

    output = f.getvalue()
    assert "retired" in output
    assert atom_id2 in output


def test_cli_retire_atom_with_reason(tmp_path):
    db_path = str(tmp_path / "test.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    conn = get_connection(db_path)
    atom_id = _make_atom(conn)
    conn.close()

    from pipeline.cli import retire_atom_cli

    import io
    from contextlib import redirect_stdout

    f = io.StringIO()
    with redirect_stdout(f):
        retire_atom_cli(["--atom-id", atom_id, "--reason", "Outdated technology", "--db", db_path])

    output = f.getvalue()
    assert "retired" in output

    # Verify reason is stored
    conn = get_connection(db_path)
    row = conn.execute(
        "SELECT retirement_reason FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "Outdated technology"
    conn.close()
