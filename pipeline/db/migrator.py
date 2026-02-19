"""SQLite migration runner.

Reads SQL files from db/migrations/ in lexicographic order, tracks applied
migrations in a _migrations meta-table, and applies only pending ones inside
transactions.

Usage as CLI:
    python -m pipeline.db.migrator [--db-path PATH] [--migrations-dir DIR]
"""

import argparse
import datetime
import os
import sqlite3
import sys
from pathlib import Path

DEFAULT_DB_PATH = os.path.expanduser("~/Documents/JobApps/pipeline.db")
DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


def get_connection(db_path: str) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys enabled."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    """Create the _migrations tracking table if it doesn't exist."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS _migrations (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            filename  TEXT NOT NULL UNIQUE,
            applied_at TEXT NOT NULL
        )
        """
    )
    conn.commit()


def _get_applied_migrations(conn: sqlite3.Connection) -> set[str]:
    """Return the set of already-applied migration filenames."""
    cursor = conn.execute("SELECT filename FROM _migrations")
    return {row[0] for row in cursor.fetchall()}


def _get_pending_migrations(
    migrations_dir: Path, applied: set[str]
) -> list[Path]:
    """Return sorted list of migration files not yet applied."""
    if not migrations_dir.is_dir():
        return []
    files = sorted(
        f for f in migrations_dir.iterdir()
        if f.suffix == ".sql" and f.name not in applied
    )
    return files


def run_migrations(
    db_path: str = DEFAULT_DB_PATH,
    migrations_dir: str | Path | None = None,
) -> list[str]:
    """Apply all pending migrations and return list of applied filenames.

    Args:
        db_path: Path to the SQLite database file.
        migrations_dir: Directory containing .sql migration files.

    Returns:
        List of migration filenames that were applied in this run.
    """
    if migrations_dir is None:
        migrations_dir = DEFAULT_MIGRATIONS_DIR
    migrations_dir = Path(migrations_dir)

    conn = get_connection(db_path)
    try:
        _ensure_migrations_table(conn)
        applied = _get_applied_migrations(conn)
        pending = _get_pending_migrations(migrations_dir, applied)

        applied_now: list[str] = []
        for migration_file in pending:
            sql = migration_file.read_text(encoding="utf-8")
            try:
                conn.executescript(sql)
                # Re-enable foreign keys after executescript (it resets them)
                conn.execute("PRAGMA foreign_keys = ON")
                now = datetime.datetime.now(datetime.timezone.utc).isoformat()
                conn.execute(
                    "INSERT INTO _migrations (filename, applied_at) VALUES (?, ?)",
                    (migration_file.name, now),
                )
                conn.commit()
                applied_now.append(migration_file.name)
            except Exception:
                conn.rollback()
                raise

        return applied_now
    finally:
        conn.close()


def main() -> None:
    """CLI entry point for the migration runner."""
    parser = argparse.ArgumentParser(
        description="Apply pending SQLite migrations."
    )
    parser.add_argument(
        "--db-path",
        default=DEFAULT_DB_PATH,
        help=f"Path to SQLite database (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--migrations-dir",
        default=str(DEFAULT_MIGRATIONS_DIR),
        help=f"Directory containing .sql files (default: {DEFAULT_MIGRATIONS_DIR})",
    )
    args = parser.parse_args()

    os.makedirs(os.path.dirname(args.db_path), exist_ok=True)

    applied = run_migrations(args.db_path, args.migrations_dir)
    if applied:
        for name in applied:
            print(f"Applied: {name}")
    else:
        print("No pending migrations.")


if __name__ == "__main__":
    main()
