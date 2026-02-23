"""Shared pytest fixtures for all unit tests.

Provides:
- temp_db: Fresh SQLite database with all migrations applied per test.
- mock_claude: Patches CLAUDE_CLI_PATH to point to the test shim.
- sample_artifacts_dir: Temp directory populated with fixture documents.
- module_i_seeded_db: Seeded DB for Module I tests (application, analysis, atoms, embeddings).
- mock_sentence_transformer: Patches SentenceTransformer to return deterministic embeddings.
"""

import json
import os
import shutil
import sqlite3
import uuid
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

from pipeline.db.migrator import run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "db" / "migrations"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

# Stable IDs for Module I test fixtures
MODULE_I_APP_ID = "mi-app-00000000-0000-0000-0000-000000000001"
MODULE_I_NOW = "2026-02-23T10:00:00+00:00"


@pytest.fixture()
def temp_db(tmp_path):
    """Create a fresh temporary SQLite database with all migrations applied.

    Yields a sqlite3.Connection with PRAGMA foreign_keys = ON.
    Tears down by closing the connection (tmp_path cleanup handles file deletion).
    """
    db_path = tmp_path / f"test_{os.getpid()}.db"
    db_path_str = str(db_path)

    # Apply all migrations
    run_migrations(db_path_str, MIGRATIONS_DIR)

    # Open connection with foreign keys enabled
    conn = sqlite3.connect(db_path_str)
    conn.execute("PRAGMA foreign_keys = ON")

    yield conn

    conn.close()


@pytest.fixture()
def mock_claude(monkeypatch):
    """Patch CLAUDE_CLI_PATH to point to the test shim.

    Ensures no real claude -p calls are made during tests.
    """
    shim_path = str(FIXTURES_DIR / "claude_shim.py")
    monkeypatch.setenv("CLAUDE_CLI_PATH", shim_path)
    yield shim_path


@pytest.fixture()
def sample_artifacts_dir(tmp_path):
    """Create a temporary directory populated with copies of fixture documents.

    Copies PDF, DOCX, and TXT fixture files into a temp directory to simulate
    the inbox folder without touching real user directories.
    """
    inbox = tmp_path / "inbox" / "artifacts"
    inbox.mkdir(parents=True)

    if FIXTURES_DIR.is_dir():
        for ext in ("*.pdf", "*.docx", "*.txt"):
            for src_file in FIXTURES_DIR.glob(ext):
                shutil.copy2(src_file, inbox / src_file.name)

    yield inbox


# ---------------------------------------------------------------------------
# Module I shared fixtures
# ---------------------------------------------------------------------------


def _seed_module_i_application(conn: sqlite3.Connection, app_id: str) -> None:
    """Insert a minimal application for Module I tests."""
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, description) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            app_id,
            "manual",
            "http://example.com/job",
            MODULE_I_NOW,
            "Acme Corp",
            "Senior Engineer",
            "We are looking for a senior engineer with Python and AWS experience.",
        ),
    )
    conn.commit()


def _seed_module_i_analysis(conn: sqlite3.Connection, app_id: str) -> None:
    """Insert a confirmed analysis for Module I tests."""
    rubric = json.dumps(
        {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1}
    )
    must_haves = json.dumps(["Python", "Cloud infrastructure"])
    keywords = json.dumps(["python", "aws", "kubernetes"])
    conn.execute(
        """
        INSERT INTO application_analysis
            (application_id, role_archetype, seniority_level, status,
             rubric, must_haves, nice_to_haves, keywords,
             company_context, role_summary, analysis_version,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            app_id, "engineering", "senior", "confirmed",
            rubric, must_haves, "[]", keywords,
            "Acme Corp is a leading tech company.",
            "Build scalable cloud systems.",
            "abc123:claude",
            MODULE_I_NOW, MODULE_I_NOW,
        ),
    )
    conn.commit()


def _seed_module_i_atoms(
    conn: sqlite3.Connection,
    count: int = 15,
    *,
    with_embeddings: bool = True,
) -> list[str]:
    """Insert accepted atoms (optionally with embeddings) for Module I tests.

    Returns a list of atom_ids.
    """
    atom_ids: list[str] = []
    for i in range(1, count + 1):
        atom_id = f"mi-atom-{i:03d}"
        atom_ids.append(atom_id)
        conn.execute(
            """
            INSERT INTO atoms
                (atom_id, atom_type, text_canonical, review_status,
                 domain_tags, tool_tags, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                atom_id,
                "achievement" if i % 3 != 0 else "project",
                f"Built scalable system {i} with Python and AWS.",
                "accepted",
                json.dumps(["cloud"]),
                json.dumps(["python", "aws"]),
                MODULE_I_NOW,
                MODULE_I_NOW,
            ),
        )

        if with_embeddings:
            # Deterministic embedding: seed based on index
            rng = np.random.RandomState(i)
            vec = rng.randn(384).astype(np.float32)
            vec /= np.linalg.norm(vec)
            embedding_blob = vec.tobytes()
            conn.execute(
                """
                INSERT INTO atom_embeddings
                    (embedding_id, atom_id, embedding, text_canonical_hash,
                     model_version, generated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    atom_id,
                    embedding_blob,
                    f"hash-{i:03d}",
                    "all-MiniLM-L6-v2",
                    MODULE_I_NOW,
                ),
            )

    conn.commit()
    return atom_ids


@pytest.fixture()
def module_i_seeded_db(temp_db):
    """Temp DB seeded with application, confirmed analysis, and accepted atoms with embeddings.

    Yields (conn, app_id, atom_ids).
    """
    app_id = MODULE_I_APP_ID
    _seed_module_i_application(temp_db, app_id)
    _seed_module_i_analysis(temp_db, app_id)
    atom_ids = _seed_module_i_atoms(temp_db, count=15, with_embeddings=True)
    yield temp_db, app_id, atom_ids


@pytest.fixture()
def mock_sentence_transformer():
    """Mock SentenceTransformer to return deterministic 384-dim embeddings.

    Patches sentence_transformers.SentenceTransformer at the module level
    used by hybrid_retriever._build_query_embedding.
    """
    mock_model = MagicMock()
    rng = np.random.RandomState(42)
    fake_embedding = rng.randn(384).astype(np.float32)
    fake_embedding /= np.linalg.norm(fake_embedding)
    mock_model.encode.return_value = fake_embedding

    mock_cls = MagicMock(return_value=mock_model)
    yield mock_cls, mock_model
