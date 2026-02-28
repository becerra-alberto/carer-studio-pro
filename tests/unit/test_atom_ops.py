"""Unit tests for atom operations — Module K lifecycle tests (Stories 16.4 and 16.5).

Tests cover: retire_atom function, retriever exclusion, CLI, atom health report
with manual atoms, edit-then-health, retire-then-health, and full lifecycle.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from pipeline.atom_ops import add_atom, atom_health_report, edit_atom, retire_atom


NOW = "2026-02-22T10:00:00+00:00"


def _add_retirement_columns(conn: sqlite3.Connection) -> None:
    """Add retirement columns to atoms table for testing.

    These columns are added by migration 012 (Story 13.2) which may not
    yet exist in this branch. This helper ensures tests can exercise
    retirement functionality regardless.
    """
    try:
        conn.execute(
            "ALTER TABLE atoms ADD COLUMN retirement_status TEXT "
            "CHECK (retirement_status IS NULL OR retirement_status = 'retired')"
        )
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        conn.execute(
            "ALTER TABLE atoms ADD COLUMN retirement_reason TEXT"
        )
    except sqlite3.OperationalError:
        pass  # Column already exists
    conn.commit()


def _accept_atom(conn: sqlite3.Connection, atom_id: str) -> None:
    """Set atom review_status to accepted."""
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "UPDATE atoms SET review_status = 'accepted', updated_at = ? WHERE atom_id = ?",
        (now, atom_id),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# test_atom_health_with_manual_atoms
# ---------------------------------------------------------------------------


def test_atom_health_with_manual_atoms(temp_db):
    """Manual atoms counted correctly in health report pending_count and metrics."""
    a1 = add_atom(temp_db, "achievement", "Led team of 5 engineers")
    a2 = add_atom(temp_db, "project", "Built data pipeline")
    a3 = add_atom(temp_db, "skill_evidence", "Python expert")

    # Accept a1 and a2, leave a3 pending
    _accept_atom(temp_db, a1)
    _accept_atom(temp_db, a2)

    report = atom_health_report(temp_db)

    assert report["pending_count"] == 1  # a3 is still pending
    assert report["last_created_at"] is not None
    assert report["last_updated_at"] is not None
    # Both accepted atoms have no metrics → unquantified
    assert report["unquantified_count"] == 2
    # Both accepted atoms have never been selected
    assert report["zero_selection_count"] == 2


# ---------------------------------------------------------------------------
# test_edit_then_health
# ---------------------------------------------------------------------------


def test_edit_then_health(temp_db):
    """Edited atom remains accepted with updated text in health report."""
    atom_id = add_atom(temp_db, "achievement", "Original text")
    _accept_atom(temp_db, atom_id)

    # Edit the atom
    edit_atom(temp_db, atom_id, {"text_canonical": "Updated text"})

    # Verify still accepted with new text
    row = temp_db.execute(
        "SELECT review_status, text_canonical, updated_at FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "accepted"
    assert row[1] == "Updated text"
    assert row[2] is not None

    report = atom_health_report(temp_db)
    assert report["pending_count"] == 0
    # Still accepted → counted in unquantified (no metrics)
    assert report["unquantified_count"] == 1


# ---------------------------------------------------------------------------
# test_retire_then_health
# ---------------------------------------------------------------------------


def test_retire_then_health(temp_db):
    """Retired atom appears in retired_count, not in zero_selection_count."""
    _add_retirement_columns(temp_db)

    atom_id = add_atom(temp_db, "achievement", "Old achievement")
    _accept_atom(temp_db, atom_id)
    retire_atom(temp_db, atom_id, reason="No longer relevant")

    report = atom_health_report(temp_db)
    assert report["retired_count"] == 1
    # Retired atoms should NOT be in zero_selection_count
    assert report["zero_selection_count"] == 0


# ---------------------------------------------------------------------------
# test_full_lifecycle_add_edit_retire
# ---------------------------------------------------------------------------


def test_full_lifecycle_add_edit_retire(temp_db):
    """Complete atom lifecycle: add → accept → edit → retire."""
    _add_retirement_columns(temp_db)

    # Step 1: Add
    atom_id = add_atom(temp_db, "achievement", "Initial text")
    row = temp_db.execute(
        "SELECT review_status, atom_type, text_canonical FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "pending"
    assert row[1] == "achievement"
    assert row[2] == "Initial text"

    # Step 2: Accept (simulate review)
    _accept_atom(temp_db, atom_id)
    row = temp_db.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "accepted"

    # Step 3: Edit
    edit_atom(temp_db, atom_id, {"text_canonical": "Revised text"})
    row = temp_db.execute(
        "SELECT text_canonical FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "Revised text"

    # Step 4: Retire
    retire_atom(temp_db, atom_id, reason="Outdated")
    row = temp_db.execute(
        "SELECT retirement_status, retirement_reason, review_status FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "retired"
    assert row[1] == "Outdated"
    assert row[2] == "accepted"  # review_status unchanged


# ---------------------------------------------------------------------------
# Story 16.4 — retire_atom unit tests
# ---------------------------------------------------------------------------


def _seed_accepted_atom(conn: sqlite3.Connection, text: str = "Some achievement") -> str:
    """Seed an accepted atom and return its atom_id."""
    atom_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO atoms
            (atom_id, atom_type, text_canonical, review_status,
             domain_tags, tool_tags, created_at, updated_at)
        VALUES (?, 'achievement', ?, 'accepted', '[]', '[]', ?, ?)
        """,
        (atom_id, text, now, now),
    )
    conn.commit()
    return atom_id


def _seed_atom_with_embedding(conn: sqlite3.Connection, seed: int = 1) -> str:
    """Seed an accepted atom with a deterministic embedding."""
    atom_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO atoms
            (atom_id, atom_type, text_canonical, review_status,
             domain_tags, tool_tags, created_at, updated_at)
        VALUES (?, 'achievement', ?, 'accepted', '["python"]', '[]', ?, ?)
        """,
        (atom_id, f"Built scalable system {seed} with Python.", now, now),
    )
    rng = np.random.RandomState(seed)
    vec = rng.randn(384).astype(np.float32)
    vec /= np.linalg.norm(vec)
    conn.execute(
        """
        INSERT INTO atom_embeddings
            (embedding_id, atom_id, embedding, text_canonical_hash,
             model_version, generated_at)
        VALUES (?, ?, ?, ?, 'all-MiniLM-L6-v2', ?)
        """,
        (str(uuid.uuid4()), atom_id, vec.tobytes(), f"hash-{seed}", now),
    )
    conn.commit()
    return atom_id


def test_retire_atom_basic(temp_db):
    """retire_atom sets retirement_status='retired' and refreshes updated_at."""
    _add_retirement_columns(temp_db)
    atom_id = _seed_accepted_atom(temp_db)

    before = temp_db.execute(
        "SELECT updated_at FROM atoms WHERE atom_id = ?", (atom_id,)
    ).fetchone()[0]

    retire_atom(temp_db, atom_id)

    row = temp_db.execute(
        "SELECT retirement_status, updated_at FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "retired"
    assert row[1] >= before  # updated_at was refreshed


def test_retire_atom_with_reason(temp_db):
    """retire_atom records retirement_reason when provided."""
    _add_retirement_columns(temp_db)
    atom_id = _seed_accepted_atom(temp_db)

    retire_atom(temp_db, atom_id, reason="Role no longer pursued")

    row = temp_db.execute(
        "SELECT retirement_reason FROM atoms WHERE atom_id = ?", (atom_id,)
    ).fetchone()
    assert row[0] == "Role no longer pursued"


def test_retire_atom_not_found(temp_db):
    """retire_atom raises ValueError when atom_id does not exist."""
    _add_retirement_columns(temp_db)
    with pytest.raises(ValueError, match="Atom not found"):
        retire_atom(temp_db, "nonexistent-id")


def test_retire_atom_review_status_preserved(temp_db):
    """retire_atom does not change review_status."""
    _add_retirement_columns(temp_db)
    atom_id = _seed_accepted_atom(temp_db)

    retire_atom(temp_db, atom_id)

    row = temp_db.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (atom_id,)
    ).fetchone()
    assert row[0] == "accepted"


def test_retire_atom_without_reason(temp_db):
    """retire_atom without reason leaves retirement_reason NULL."""
    _add_retirement_columns(temp_db)
    atom_id = _seed_accepted_atom(temp_db)

    retire_atom(temp_db, atom_id)

    row = temp_db.execute(
        "SELECT retirement_reason FROM atoms WHERE atom_id = ?", (atom_id,)
    ).fetchone()
    assert row[0] is None


def test_retired_atom_excluded_from_rank_atoms(temp_db):
    """rank_atoms does not return retired atoms."""
    _add_retirement_columns(temp_db)
    from pipeline.retriever import rank_atoms

    a1 = _seed_accepted_atom(temp_db, "Python backend achievement")
    a2 = _seed_accepted_atom(temp_db, "AWS cloud project")
    a3 = _seed_accepted_atom(temp_db, "Leadership role achievement")

    retire_atom(temp_db, a1)

    analysis = {
        "keywords": ["python", "aws", "leadership"],
        "must_haves": [],
        "rubric": {},
    }
    results = rank_atoms(temp_db, analysis)
    result_ids = {r.atom_id for r in results}

    assert a1 not in result_ids
    assert a2 in result_ids
    assert a3 in result_ids


def test_retired_atom_excluded_from_semantic_candidates(temp_db):
    """expand_candidates does not return retired atoms."""
    _add_retirement_columns(temp_db)

    # Disable warm index to use cold DB path
    import os
    os.environ["CAREER_WARM_INDEX"] = "0"

    try:
        from pipeline.hybrid_retriever import expand_candidates

        a1 = _seed_atom_with_embedding(temp_db, seed=10)
        a2 = _seed_atom_with_embedding(temp_db, seed=20)
        a3 = _seed_atom_with_embedding(temp_db, seed=30)

        retire_atom(temp_db, a1)

        analysis = {
            "keywords": ["python"],
            "must_haves": ["Python"],
            "rubric": {},
        }
        results = expand_candidates(temp_db, analysis)
        result_ids = {r.atom_id for r in results}

        assert a1 not in result_ids
        assert a2 in result_ids
        assert a3 in result_ids
    finally:
        os.environ.pop("CAREER_WARM_INDEX", None)


def test_retired_atom_excluded_from_build_embeddings(temp_db):
    """build_embeddings skips retired atoms and reports correct total_atoms."""
    _add_retirement_columns(temp_db)
    from pipeline.embeddings import build_embeddings

    a1 = _seed_accepted_atom(temp_db, "Python achievement one")
    a2 = _seed_accepted_atom(temp_db, "Python achievement two")
    a3 = _seed_accepted_atom(temp_db, "Python achievement three")

    retire_atom(temp_db, a1)

    summary = build_embeddings(temp_db)
    assert summary["total_atoms"] == 2


def test_retire_atom_historical_data_preserved(temp_db):
    """Retiring an atom does not delete its run_selections rows."""
    _add_retirement_columns(temp_db)
    atom_id = _seed_accepted_atom(temp_db)

    # Insert a mock run_selection row (requires run_id in pipeline_runs)
    run_id = str(uuid.uuid4())
    app_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    temp_db.execute(
        """
        INSERT INTO applications
            (application_id, source, source_url, captured_at, company, job_title, description)
        VALUES (?, 'manual', 'http://example.com/job', ?, 'Acme Corp', 'Engineer', 'desc')
        """,
        (app_id, now),
    )
    temp_db.execute(
        """
        INSERT INTO runs
            (run_id, application_id, status, started_at)
        VALUES (?, ?, 'success', ?)
        """,
        (run_id, app_id, now),
    )
    temp_db.execute(
        """
        INSERT INTO run_selections (run_id, atom_id, rank_score, rank_position)
        VALUES (?, ?, 0.9, 1)
        """,
        (run_id, atom_id),
    )
    temp_db.commit()

    retire_atom(temp_db, atom_id)

    count = temp_db.execute(
        "SELECT COUNT(*) FROM run_selections WHERE atom_id = ?", (atom_id,)
    ).fetchone()[0]
    assert count == 1


_CLI_SNIPPET = (
    "import sys; from pipeline.cli import retire_atom_cli; retire_atom_cli(sys.argv[1:])"
)


def test_cli_retire_atom(temp_db):
    """retire-atom CLI prints confirmation and exits 0."""
    _add_retirement_columns(temp_db)
    atom_id = _seed_accepted_atom(temp_db, "Python backend achievement")

    db_path = temp_db.execute("PRAGMA database_list").fetchone()[2]

    result = subprocess.run(
        [sys.executable, "-c", _CLI_SNIPPET, "--atom-id", atom_id, "--db", db_path],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "retired" in result.stdout


def test_cli_retire_atom_with_reason(temp_db):
    """retire-atom CLI with --reason records reason in DB."""
    _add_retirement_columns(temp_db)
    atom_id = _seed_accepted_atom(temp_db, "Outdated skill evidence")

    db_path = temp_db.execute("PRAGMA database_list").fetchone()[2]

    result = subprocess.run(
        [
            sys.executable, "-c", _CLI_SNIPPET,
            "--atom-id", atom_id,
            "--reason", "Outdated technology",
            "--db", db_path,
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0

    row = temp_db.execute(
        "SELECT retirement_reason FROM atoms WHERE atom_id = ?", (atom_id,)
    ).fetchone()
    assert row[0] == "Outdated technology"
