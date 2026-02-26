"""Shared server dependencies — config, DB connection, module-level state.

Extracted from main.py to avoid circular imports between main.py and router modules.
"""

from __future__ import annotations

import sqlite3

from server.config import ServerConfig

_config = ServerConfig()
_startup_time: float = 0.0
_migrations_applied: int = 0


def _get_db_connection() -> sqlite3.Connection:
    """Get a SQLite connection using the current config."""
    db_path = str(_config.db_path_resolved)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn
