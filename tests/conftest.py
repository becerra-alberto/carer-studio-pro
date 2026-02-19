"""Shared pytest fixtures for all unit tests.

Provides:
- temp_db: Fresh SQLite database with all migrations applied per test.
- mock_claude: Patches CLAUDE_CLI_PATH to point to the test shim.
- sample_artifacts_dir: Temp directory populated with fixture documents.
"""

import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from pipeline.db.migrator import run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "db" / "migrations"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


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
