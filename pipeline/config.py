"""Shared configuration module. Reads environment variables with sensible defaults."""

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
class Settings:
    """Centralised application settings backed by environment variables."""

    db_path: str = field(default_factory=lambda: _env("CARER_DB_PATH", "~/Documents/JobApps/pipeline.db"))
    inbox_path: str = field(default_factory=lambda: _env("CARER_INBOX_PATH", "~/Documents/JobApps/inbox/artifacts/"))
    server_port: int = field(default_factory=lambda: _env_int("CARER_SERVER_PORT", 8099))
    log_level: str = field(default_factory=lambda: _env("CARER_LOG_LEVEL", "INFO"))
    debug: bool = field(default_factory=lambda: _env_bool("CARER_DEBUG", False))

    @property
    def db_path_resolved(self) -> Path:
        """Return db_path as an absolute Path with ~ expanded."""
        return Path(self.db_path).expanduser().resolve()

    @property
    def inbox_path_resolved(self) -> Path:
        """Return inbox_path as an absolute Path with ~ expanded."""
        return Path(self.inbox_path).expanduser().resolve()
