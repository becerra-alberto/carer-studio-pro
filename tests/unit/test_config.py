"""Tests for pipeline.config — Settings defaults, env overrides, path resolution."""

import os

import pytest


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Remove all CAREER_* env vars so each test starts from defaults."""
    for key in list(os.environ):
        if key.startswith("CAREER_"):
            monkeypatch.delenv(key)


def test_settings_defaults():
    from pipeline.config import Settings

    s = Settings()
    assert s.db_path == "data/pipeline.db"
    assert s.inbox_path == "user_docs/"
    assert s.server_port == 8099
    assert s.log_level == "INFO"
    assert s.debug is False


def test_settings_env_override(monkeypatch):
    monkeypatch.setenv("CAREER_DB_PATH", "/tmp/custom.db")
    from pipeline.config import Settings

    s = Settings()
    assert s.db_path == "/tmp/custom.db"


def test_settings_port_is_int():
    from pipeline.config import Settings

    s = Settings()
    assert isinstance(s.server_port, int)


def test_settings_debug_flag_parsing_true(monkeypatch):
    monkeypatch.setenv("CAREER_DEBUG", "true")
    from pipeline.config import Settings

    s = Settings()
    assert s.debug is True


def test_settings_debug_flag_parsing_zero(monkeypatch):
    monkeypatch.setenv("CAREER_DEBUG", "0")
    from pipeline.config import Settings

    s = Settings()
    assert s.debug is False


def test_resolved_path_is_absolute():
    from pipeline.config import Settings

    s = Settings()
    resolved = s.db_path_resolved
    assert resolved.is_absolute()
    assert "~" not in str(resolved)


# ---- warm_index tests (Story 13.3) ----


def test_warm_index_default():
    from pipeline.config import Settings

    s = Settings()
    assert s.warm_index is True


def test_warm_index_disabled(monkeypatch):
    monkeypatch.setenv("CAREER_WARM_INDEX", "0")
    from pipeline.config import Settings

    s = Settings()
    assert s.warm_index is False


def test_warm_index_enabled_explicit(monkeypatch):
    monkeypatch.setenv("CAREER_WARM_INDEX", "1")
    from pipeline.config import Settings

    s = Settings()
    assert s.warm_index is True


# ---- cache_enabled tests (Story 13.3) ----


def test_cache_enabled_default():
    from pipeline.config import Settings

    s = Settings()
    assert s.cache_enabled is True


def test_cache_enabled_disabled(monkeypatch):
    monkeypatch.setenv("CAREER_CACHE_ENABLED", "0")
    from pipeline.config import Settings

    s = Settings()
    assert s.cache_enabled is False


def test_cache_enabled_explicit(monkeypatch):
    monkeypatch.setenv("CAREER_CACHE_ENABLED", "1")
    from pipeline.config import Settings

    s = Settings()
    assert s.cache_enabled is True
