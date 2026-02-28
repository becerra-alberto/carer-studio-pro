"""Unit tests for ProviderRegistry routing, caching, fallback, and singleton behavior.

All tests use fresh ProviderRegistry instances and mock health_check to avoid
real subprocess calls. The claude CLI is never invoked.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from pipeline.config import Settings
from pipeline.intelligence.claude_subprocess import ClaudeSubprocessProvider
from pipeline.intelligence.protocol import IntelligenceProvider
from pipeline.intelligence.registry import ProviderRegistry, get_registry
from tests.unit.conftest import MockProvider


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fresh_registry() -> ProviderRegistry:
    """Return a new, uncached ProviderRegistry instance for test isolation."""
    return ProviderRegistry()


# ---------------------------------------------------------------------------
# test_default_provider_all_stages
# ---------------------------------------------------------------------------


def test_default_provider_all_stages(monkeypatch: pytest.MonkeyPatch) -> None:
    """No env vars → all stages get claude_subprocess/haiku provider."""
    all_env_keys = [
        "CAREER_SCORING_PROVIDER", "CAREER_SCORING_MODEL",
        "CAREER_ENRICHMENT_PROVIDER", "CAREER_ENRICHMENT_MODEL",
        "CAREER_ADVERSARIAL_REVIEW_PROVIDER", "CAREER_ADVERSARIAL_REVIEW_MODEL",
        "CAREER_COMPOSITION_PROVIDER", "CAREER_COMPOSITION_MODEL",
        "CAREER_QUALITY_GATE_PROVIDER", "CAREER_QUALITY_GATE_MODEL",
    ]
    for key in all_env_keys:
        monkeypatch.delenv(key, raising=False)

    registry = _fresh_registry()
    stages = ["scoring", "enrichment", "adversarial_review", "composition", "quality_gate"]

    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=True):
        for stage in stages:
            provider = registry.get_provider(stage)
            assert isinstance(provider, ClaudeSubprocessProvider), f"Stage {stage} wrong type"
            assert provider.model == "haiku", f"Stage {stage} wrong model"


# ---------------------------------------------------------------------------
# test_custom_model_per_stage
# ---------------------------------------------------------------------------


def test_custom_model_per_stage(monkeypatch: pytest.MonkeyPatch) -> None:
    """CAREER_SCORING_MODEL=sonnet → scoring uses sonnet, others still haiku."""
    monkeypatch.setenv("CAREER_SCORING_MODEL", "sonnet")
    monkeypatch.delenv("CAREER_ENRICHMENT_MODEL", raising=False)

    registry = _fresh_registry()
    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=True):
        scoring = registry.get_provider("scoring")
        enrichment = registry.get_provider("enrichment")

    assert isinstance(scoring, ClaudeSubprocessProvider)
    assert scoring.model == "sonnet"
    assert isinstance(enrichment, ClaudeSubprocessProvider)
    assert enrichment.model == "haiku"


# ---------------------------------------------------------------------------
# test_custom_provider_and_model
# ---------------------------------------------------------------------------


def test_custom_provider_and_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """CAREER_ENRICHMENT_PROVIDER + CAREER_ENRICHMENT_MODEL both respected."""
    monkeypatch.setenv("CAREER_ENRICHMENT_PROVIDER", "claude_subprocess")
    monkeypatch.setenv("CAREER_ENRICHMENT_MODEL", "opus")

    registry = _fresh_registry()
    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=True):
        provider = registry.get_provider("enrichment")

    assert isinstance(provider, ClaudeSubprocessProvider)
    assert provider.model == "opus"


# ---------------------------------------------------------------------------
# test_instance_caching_same_config
# ---------------------------------------------------------------------------


def test_instance_caching_same_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two stages with identical provider/model config share the same instance."""
    for key in [
        "CAREER_SCORING_PROVIDER", "CAREER_SCORING_MODEL",
        "CAREER_ENRICHMENT_PROVIDER", "CAREER_ENRICHMENT_MODEL",
    ]:
        monkeypatch.delenv(key, raising=False)

    registry = _fresh_registry()
    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=True):
        p1 = registry.get_provider("scoring")
        p2 = registry.get_provider("enrichment")

    assert p1 is p2, "Same config should return identical cached instance"


# ---------------------------------------------------------------------------
# test_instance_caching_different_config
# ---------------------------------------------------------------------------


def test_instance_caching_different_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two stages with different models get different provider instances."""
    monkeypatch.setenv("CAREER_SCORING_MODEL", "haiku")
    monkeypatch.setenv("CAREER_ENRICHMENT_MODEL", "sonnet")

    registry = _fresh_registry()
    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=True):
        p1 = registry.get_provider("scoring")
        p2 = registry.get_provider("enrichment")

    assert p1 is not p2
    assert p1.model == "haiku"
    assert p2.model == "sonnet"


# ---------------------------------------------------------------------------
# test_unknown_provider_type
# ---------------------------------------------------------------------------


def test_unknown_provider_type(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unknown provider type raises ValueError listing available providers."""
    monkeypatch.setenv("CAREER_SCORING_PROVIDER", "openai_api")
    monkeypatch.setenv("CAREER_SCORING_MODEL", "gpt-4")

    registry = _fresh_registry()
    with pytest.raises(ValueError, match="openai_api"):
        registry.get_provider("scoring")


# ---------------------------------------------------------------------------
# test_invalid_stage_name
# ---------------------------------------------------------------------------


def test_invalid_stage_name() -> None:
    """get_provider() with an invalid stage name raises ValueError."""
    registry = _fresh_registry()
    with pytest.raises(ValueError, match="nonexistent"):
        registry.get_provider("nonexistent")


def test_invalid_stage_name_lists_valid() -> None:
    """ValueError from invalid stage name includes valid stage names."""
    registry = _fresh_registry()
    with pytest.raises(ValueError) as exc_info:
        registry.get_provider("bad_stage")
    msg = str(exc_info.value)
    assert "scoring" in msg


# ---------------------------------------------------------------------------
# test_health_check_fallback
# ---------------------------------------------------------------------------


def test_health_check_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Primary provider health fails → falls back to default provider."""
    monkeypatch.setenv("CAREER_SCORING_PROVIDER", "claude_subprocess")
    monkeypatch.setenv("CAREER_SCORING_MODEL", "sonnet")

    registry = _fresh_registry()

    def _model_based_health(self: ClaudeSubprocessProvider) -> bool:
        # sonnet fails, haiku (default) succeeds
        return self.model != "sonnet"

    with patch.object(ClaudeSubprocessProvider, "health_check", _model_based_health):
        provider = registry.get_provider("scoring")

    assert isinstance(provider, ClaudeSubprocessProvider)
    assert provider.model == "haiku"


def test_health_check_fallback_logs_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A health check fallback emits a warning log."""
    import logging

    monkeypatch.setenv("CAREER_SCORING_MODEL", "sonnet")
    registry = _fresh_registry()

    def _fail_sonnet(self: ClaudeSubprocessProvider) -> bool:
        return self.model != "sonnet"

    with caplog.at_level(logging.WARNING, logger="pipeline.intelligence.registry"):
        with patch.object(ClaudeSubprocessProvider, "health_check", _fail_sonnet):
            registry.get_provider("scoring")

    assert any("fallback" in r.message.lower() or "health check" in r.message.lower()
               for r in caplog.records)


# ---------------------------------------------------------------------------
# test_health_check_total_failure
# ---------------------------------------------------------------------------


def test_health_check_total_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both configured and default providers fail → RuntimeError raised."""
    monkeypatch.setenv("CAREER_SCORING_PROVIDER", "claude_subprocess")
    monkeypatch.setenv("CAREER_SCORING_MODEL", "sonnet")

    registry = _fresh_registry()
    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=False):
        with pytest.raises(RuntimeError, match="also failed health check"):
            registry.get_provider("scoring")


# ---------------------------------------------------------------------------
# test_list_providers_format
# ---------------------------------------------------------------------------


def test_list_providers_format(monkeypatch: pytest.MonkeyPatch) -> None:
    """list_providers() returns dict mapping all stages to 'provider/model' strings."""
    all_env_keys = [
        "CAREER_SCORING_PROVIDER", "CAREER_SCORING_MODEL",
        "CAREER_ENRICHMENT_PROVIDER", "CAREER_ENRICHMENT_MODEL",
        "CAREER_ADVERSARIAL_REVIEW_PROVIDER", "CAREER_ADVERSARIAL_REVIEW_MODEL",
        "CAREER_COMPOSITION_PROVIDER", "CAREER_COMPOSITION_MODEL",
        "CAREER_QUALITY_GATE_PROVIDER", "CAREER_QUALITY_GATE_MODEL",
    ]
    for key in all_env_keys:
        monkeypatch.delenv(key, raising=False)

    registry = _fresh_registry()
    result = registry.list_providers()

    expected_stages = {"scoring", "enrichment", "adversarial_review", "composition", "quality_gate"}
    assert set(result.keys()) == expected_stages
    for stage, value in result.items():
        assert "/" in value, f"Stage {stage} value missing '/': {value}"
        assert value == "claude_subprocess/haiku", f"Unexpected: {stage}={value}"


# ---------------------------------------------------------------------------
# test_get_registry_singleton
# ---------------------------------------------------------------------------


def test_get_registry_singleton() -> None:
    """get_registry() returns the same instance on every call."""
    import pipeline.intelligence.registry as reg_module

    original = reg_module._registry
    reg_module._registry = None
    try:
        r1 = get_registry()
        r2 = get_registry()
        assert r1 is r2
    finally:
        reg_module._registry = original


# ---------------------------------------------------------------------------
# test_registry_reads_from_settings
# ---------------------------------------------------------------------------


def test_registry_reads_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Registry env-var routing is consistent with what Settings reads.

    Settings and ProviderRegistry both read from env vars. Verify that the
    provider/model the registry routes to matches what Settings exposes.
    """
    monkeypatch.setenv("CAREER_SCORING_PROVIDER", "claude_subprocess")
    monkeypatch.setenv("CAREER_SCORING_MODEL", "sonnet")

    settings = Settings()
    assert settings.scoring_provider == "claude_subprocess"
    assert settings.scoring_model == "sonnet"

    registry = _fresh_registry()
    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=True):
        provider = registry.get_provider("scoring")

    assert isinstance(provider, ClaudeSubprocessProvider)
    assert provider.model == settings.scoring_model
