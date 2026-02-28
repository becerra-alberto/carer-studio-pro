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


def _env_float(key: str, default: float) -> float:
    val = os.environ.get(key, "").strip()
    if not val:
        return default
    return float(val)


@dataclass(frozen=True)
class Settings:
    """Centralised application settings backed by environment variables."""

    db_path: str = field(default_factory=lambda: _env("CAREER_DB_PATH", "data/pipeline.db"))
    inbox_path: str = field(default_factory=lambda: _env("CAREER_INBOX_PATH", "user_docs/"))
    server_port: int = field(default_factory=lambda: _env_int("CAREER_SERVER_PORT", 8099))
    log_level: str = field(default_factory=lambda: _env("CAREER_LOG_LEVEL", "INFO"))
    debug: bool = field(default_factory=lambda: _env_bool("CAREER_DEBUG", False))

    # Parallelism
    max_workers: int = field(default_factory=lambda: _env_int("CAREER_MAX_WORKERS", 4))

    # Warm embedding index (session-persistent model + matrix caching)
    warm_index: bool = field(default_factory=lambda: _env_bool("CAREER_WARM_INDEX", True))

    # Lint thresholds
    keyword_coverage_threshold: float = field(
        default_factory=lambda: _env_float("CAREER_KEYWORD_COVERAGE_THRESHOLD", 0.70)
    )
    quantification_rate_threshold: float = field(
        default_factory=lambda: _env_float("CAREER_QUANTIFICATION_RATE_THRESHOLD", 0.50)
    )
    max_resume_pages: int = field(
        default_factory=lambda: _env_int("CAREER_MAX_RESUME_PAGES", 2)
    )
    max_cover_letter_pages: int = field(
        default_factory=lambda: _env_int("CAREER_MAX_COVER_LETTER_PAGES", 1)
    )
    readability_max_grade: float = field(
        default_factory=lambda: _env_float("CAREER_READABILITY_MAX_GRADE", 14.0)
    )
    lint_max_bullet_words: int = field(
        default_factory=lambda: _env_int("CAREER_LINT_MAX_BULLET_WORDS", 25)
    )
    lint_words_per_page: int = field(
        default_factory=lambda: _env_int("CAREER_LINT_WORDS_PER_PAGE", 300)
    )

    # Delivery output base path
    delivery_base_path: str = field(
        default_factory=lambda: _env("CAREER_DELIVERY_BASE_PATH", "~/Documents/JobApps")
    )

    # Phase 4 — Speed & Intelligence
    cache_enabled: bool = field(default_factory=lambda: _env_bool("CAREER_CACHE_ENABLED", True))

    # Phase 4.5 — Intelligence Provider Framework
    scoring_provider: str = field(
        default_factory=lambda: _env("CAREER_SCORING_PROVIDER", "claude_subprocess")
    )
    scoring_model: str = field(
        default_factory=lambda: _env("CAREER_SCORING_MODEL", "haiku")
    )
    enrichment_provider: str = field(
        default_factory=lambda: _env("CAREER_ENRICHMENT_PROVIDER", "claude_subprocess")
    )
    enrichment_model: str = field(
        default_factory=lambda: _env("CAREER_ENRICHMENT_MODEL", "haiku")
    )
    adversarial_review_provider: str = field(
        default_factory=lambda: _env("CAREER_ADVERSARIAL_REVIEW_PROVIDER", "claude_subprocess")
    )
    adversarial_review_model: str = field(
        default_factory=lambda: _env("CAREER_ADVERSARIAL_REVIEW_MODEL", "haiku")
    )
    composition_provider: str = field(
        default_factory=lambda: _env("CAREER_COMPOSITION_PROVIDER", "claude_subprocess")
    )
    composition_model: str = field(
        default_factory=lambda: _env("CAREER_COMPOSITION_MODEL", "haiku")
    )
    quality_gate_provider: str = field(
        default_factory=lambda: _env("CAREER_QUALITY_GATE_PROVIDER", "claude_subprocess")
    )
    quality_gate_model: str = field(
        default_factory=lambda: _env("CAREER_QUALITY_GATE_MODEL", "haiku")
    )

    @property
    def db_path_resolved(self) -> Path:
        """Return db_path as an absolute Path with ~ expanded."""
        return Path(self.db_path).expanduser().resolve()

    @property
    def inbox_path_resolved(self) -> Path:
        """Return inbox_path as an absolute Path with ~ expanded."""
        return Path(self.inbox_path).expanduser().resolve()

    @property
    def delivery_base_path_resolved(self) -> Path:
        """Return delivery_base_path as an absolute Path with ~ expanded."""
        return Path(self.delivery_base_path).expanduser().resolve()
