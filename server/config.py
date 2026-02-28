"""Server configuration.

Centralizes port, DB path, log path, and debug flag.
All values are overridable via environment variables.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(key: str, default: str) -> str:
    return os.environ.get(key, default)


def _env_bool(key: str, default: bool = False) -> bool:
    val = os.environ.get(key, "").strip().lower()
    if not val:
        return default
    return val in ("1", "true", "yes")


def _env_int(key: str, default: int) -> int:
    val = os.environ.get(key, "").strip()
    if not val:
        return default
    return int(val)


@dataclass(frozen=True)
class ServerConfig:
    """Server-specific settings backed by environment variables."""

    port: int = field(default_factory=lambda: _env_int("CAREER_SERVER_PORT", 8099))
    db_path: str = field(default_factory=lambda: _env("CAREER_DB_PATH", str(Path(__file__).resolve().parent.parent / "data" / "pipeline.db")))
    log_path: str = field(default_factory=lambda: _env("CAREER_LOG_PATH", "logs/server.log"))
    debug: bool = field(default_factory=lambda: _env_bool("CAREER_DEBUG", False))

    @property
    def db_path_resolved(self) -> Path:
        """Return db_path as an absolute Path with ~ expanded."""
        return Path(self.db_path).expanduser().resolve()
