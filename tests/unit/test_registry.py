"""Unit tests for pipeline.intelligence.registry (Story 1.3).

All tests run without real subprocess calls. Health check behaviour is
controlled by monkeypatching ClaudeSubprocessProvider.health_check.
"""

from __future__ import annotations

import importlib
from unittest.mock import MagicMock, patch

import pytest

from pipeline.config import Settings
from pipeline.intelligence.claude_subprocess import ClaudeSubprocessProvider
from pipeline.intelligence.protocol import IntelligenceProvider
from pipeline.intelligence.registry import ProviderRegistry, get_registry


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fresh_registry() -> ProviderRegistry:
    """Return a new, uncached ProviderRegistry instance."""
    return ProviderRegistry()


def _health_always_true(self: object) -> bool:
    return True


# ---------------------------------------------------------------------------
# AC1 / test_get_provider_default
# ---------------------------------------------------------------------------

def test_get_provider_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """No env vars → get_provider('scoring') returns ClaudeSubprocessProvider(haiku)."""
    monkeypatch.delenv("CAREER_SCORING_PROVIDER", raising=False)
    monkeypatch.delenv("CAREER_SCORING_MODEL", raising=False)

    registry = _fresh_registry()
    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=True):
        provider = registry.get_provider("scoring")

    assert isinstance(provider, ClaudeSubprocessProvider)
    assert provider.model == "haiku"


# ---------------------------------------------------------------------------
# AC2 / test_get_provider_custom_model
# ---------------------------------------------------------------------------

def test_get_provider_custom_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """CAREER_SCORING_MODEL=sonnet → provider uses sonnet."""
    monkeypatch.setenv("CAREER_SCORING_PROVIDER", "claude_subprocess")
    monkeypatch.setenv("CAREER_SCORING_MODEL", "sonnet")

    registry = _fresh_registry()
    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=True):
        provider = registry.get_provider("scoring")

    assert isinstance(provider, ClaudeSubprocessProvider)
    assert provider.model == "sonnet"


# ---------------------------------------------------------------------------
# AC3 / test_get_provider_default_enrichment
# ---------------------------------------------------------------------------

def test_get_provider_default_enrichment(monkeypatch: pytest.MonkeyPatch) -> None:
    """No env vars → get_provider('enrichment') returns ClaudeSubprocessProvider(haiku)."""
    monkeypatch.delenv("CAREER_ENRICHMENT_PROVIDER", raising=False)
    monkeypatch.delenv("CAREER_ENRICHMENT_MODEL", raising=False)

    registry = _fresh_registry()
    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=True):
        provider = registry.get_provider("enrichment")

    assert isinstance(provider, ClaudeSubprocessProvider)
    assert provider.model == "haiku"


# ---------------------------------------------------------------------------
# AC4 / test_get_provider_caching
# ---------------------------------------------------------------------------

def test_get_provider_caching(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same (type, model) config → same object instance across stages."""
    for key in [
        "CAREER_SCORING_PROVIDER", "CAREER_SCORING_MODEL",
        "CAREER_ENRICHMENT_PROVIDER", "CAREER_ENRICHMENT_MODEL",
    ]:
        monkeypatch.delenv(key, raising=False)

    registry = _fresh_registry()
    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=True):
        provider_a = registry.get_provider("scoring")
        provider_b = registry.get_provider("enrichment")

    assert provider_a is provider_b


def test_get_provider_different_models(monkeypatch: pytest.MonkeyPatch) -> None:
    """Different models → different provider instances."""
    monkeypatch.setenv("CAREER_SCORING_PROVIDER", "claude_subprocess")
    monkeypatch.setenv("CAREER_SCORING_MODEL", "haiku")
    monkeypatch.setenv("CAREER_ENRICHMENT_PROVIDER", "claude_subprocess")
    monkeypatch.setenv("CAREER_ENRICHMENT_MODEL", "sonnet")

    registry = _fresh_registry()
    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=True):
        provider_a = registry.get_provider("scoring")
        provider_b = registry.get_provider("enrichment")

    assert provider_a is not provider_b
    assert provider_a.model == "haiku"
    assert provider_b.model == "sonnet"


# ---------------------------------------------------------------------------
# AC5 / test_unknown_provider_raises
# ---------------------------------------------------------------------------

def test_unknown_provider_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unknown provider type raises ValueError with available types listed."""
    monkeypatch.setenv("CAREER_SCORING_PROVIDER", "openai_api")
    monkeypatch.setenv("CAREER_SCORING_MODEL", "gpt-4")

    registry = _fresh_registry()
    with pytest.raises(ValueError, match="openai_api"):
        registry.get_provider("scoring")


# ---------------------------------------------------------------------------
# AC6 / test_invalid_stage_raises
# ---------------------------------------------------------------------------

def test_invalid_stage_raises() -> None:
    """Unknown stage name raises ValueError listing valid stages."""
    registry = _fresh_registry()
    with pytest.raises(ValueError, match="fake_stage"):
        registry.get_provider("fake_stage")


# ---------------------------------------------------------------------------
# AC7 / test_health_check_fallback
# ---------------------------------------------------------------------------

def test_health_check_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Failing health check for configured provider falls back to default."""
    monkeypatch.setenv("CAREER_SCORING_PROVIDER", "claude_subprocess")
    monkeypatch.setenv("CAREER_SCORING_MODEL", "sonnet")

    registry = _fresh_registry()

    call_count = {"n": 0}

    def _health_side_effect(self: ClaudeSubprocessProvider) -> bool:
        call_count["n"] += 1
        # First call (sonnet provider) → False; second call (haiku default) → True
        return self.model != "sonnet"

    with patch.object(ClaudeSubprocessProvider, "health_check", _health_side_effect):
        provider = registry.get_provider("scoring")

    # Should have returned the fallback (haiku) provider
    assert isinstance(provider, ClaudeSubprocessProvider)
    assert provider.model == "haiku"


def test_health_check_total_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """If both configured and default providers fail health check, RuntimeError raised."""
    monkeypatch.setenv("CAREER_SCORING_PROVIDER", "claude_subprocess")
    monkeypatch.setenv("CAREER_SCORING_MODEL", "sonnet")

    registry = _fresh_registry()

    with patch.object(ClaudeSubprocessProvider, "health_check", return_value=False):
        with pytest.raises(RuntimeError, match="also failed health check"):
            registry.get_provider("scoring")


# ---------------------------------------------------------------------------
# AC8 / test_list_providers
# ---------------------------------------------------------------------------

def test_list_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    """list_providers() returns dict mapping all stages to provider/model strings."""
    for key in [
        "CAREER_SCORING_PROVIDER", "CAREER_SCORING_MODEL",
        "CAREER_ENRICHMENT_PROVIDER", "CAREER_ENRICHMENT_MODEL",
        "CAREER_ADVERSARIAL_REVIEW_PROVIDER", "CAREER_ADVERSARIAL_REVIEW_MODEL",
        "CAREER_COMPOSITION_PROVIDER", "CAREER_COMPOSITION_MODEL",
        "CAREER_QUALITY_GATE_PROVIDER", "CAREER_QUALITY_GATE_MODEL",
    ]:
        monkeypatch.delenv(key, raising=False)

    registry = _fresh_registry()
    result = registry.list_providers()

    assert isinstance(result, dict)
    expected_stages = {"scoring", "enrichment", "adversarial_review", "composition", "quality_gate"}
    assert set(result.keys()) == expected_stages
    for stage, value in result.items():
        assert value == "claude_subprocess/haiku", f"Unexpected value for {stage}: {value}"


# ---------------------------------------------------------------------------
# AC10 / test_get_registry_singleton
# ---------------------------------------------------------------------------

def test_get_registry_singleton() -> None:
    """get_registry() returns the same instance on repeated calls."""
    import pipeline.intelligence.registry as reg_module
    # Reset singleton to ensure clean state for this test
    original = reg_module._registry
    reg_module._registry = None
    try:
        r1 = get_registry()
        r2 = get_registry()
        assert r1 is r2
    finally:
        reg_module._registry = original


# ---------------------------------------------------------------------------
# AC9 / test_settings_intelligence_fields
# ---------------------------------------------------------------------------

def test_settings_intelligence_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings dataclass exposes 10 intelligence provider/model fields with defaults."""
    for key in [
        "CAREER_SCORING_PROVIDER", "CAREER_SCORING_MODEL",
        "CAREER_ENRICHMENT_PROVIDER", "CAREER_ENRICHMENT_MODEL",
        "CAREER_ADVERSARIAL_REVIEW_PROVIDER", "CAREER_ADVERSARIAL_REVIEW_MODEL",
        "CAREER_COMPOSITION_PROVIDER", "CAREER_COMPOSITION_MODEL",
        "CAREER_QUALITY_GATE_PROVIDER", "CAREER_QUALITY_GATE_MODEL",
    ]:
        monkeypatch.delenv(key, raising=False)

    s = Settings()

    assert s.scoring_provider == "claude_subprocess"
    assert s.scoring_model == "haiku"
    assert s.enrichment_provider == "claude_subprocess"
    assert s.enrichment_model == "haiku"
    assert s.adversarial_review_provider == "claude_subprocess"
    assert s.adversarial_review_model == "haiku"
    assert s.composition_provider == "claude_subprocess"
    assert s.composition_model == "haiku"
    assert s.quality_gate_provider == "claude_subprocess"
    assert s.quality_gate_model == "haiku"


def test_settings_intelligence_fields_custom(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings reads intelligence provider env vars correctly."""
    monkeypatch.setenv("CAREER_SCORING_PROVIDER", "claude_subprocess")
    monkeypatch.setenv("CAREER_SCORING_MODEL", "sonnet")
    monkeypatch.setenv("CAREER_QUALITY_GATE_MODEL", "opus")

    s = Settings()

    assert s.scoring_provider == "claude_subprocess"
    assert s.scoring_model == "sonnet"
    assert s.quality_gate_model == "opus"
