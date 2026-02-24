"""Unit tests for IntelligenceProvider protocol, InvocationResult, and IntelligenceStage."""

from __future__ import annotations

import dataclasses

import pytest

from pipeline.intelligence import IntelligenceProvider, IntelligenceStage, InvocationResult
from pipeline.models.intelligence import ProviderStatusResponse, StageConfigResponse


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _FullProvider:
    """Minimal class that satisfies IntelligenceProvider structurally."""

    @property
    def provider_name(self) -> str:
        return "test_provider"

    def invoke(self, prompt: str, *, output_schema: dict | None = None) -> str:
        return '{"result": "ok"}'

    def health_check(self) -> bool:
        return True


class _MissingHealthCheck:
    """Incomplete class — missing health_check method."""

    @property
    def provider_name(self) -> str:
        return "incomplete"

    def invoke(self, prompt: str, *, output_schema: dict | None = None) -> str:
        return ""


# ---------------------------------------------------------------------------
# AC1 / AC6 — Protocol checks
# ---------------------------------------------------------------------------


def test_protocol_is_runtime_checkable():
    """IntelligenceProvider must carry @runtime_checkable."""
    # runtime_checkable protocols support isinstance() checks at runtime
    assert hasattr(IntelligenceProvider, "__protocol_attrs__") or isinstance(
        _FullProvider(), IntelligenceProvider
    )
    # Cleaner: verify the decorator was applied by checking the class flag
    from typing import get_protocol_members
    # Just confirm isinstance works without raising TypeError
    result = isinstance(_FullProvider(), IntelligenceProvider)
    assert isinstance(result, bool)


def test_plain_class_satisfies_protocol():
    """A plain class with matching signatures must satisfy IntelligenceProvider."""
    obj = _FullProvider()
    assert isinstance(obj, IntelligenceProvider)


def test_missing_method_fails_protocol():
    """A class missing health_check must not satisfy IntelligenceProvider."""
    obj = _MissingHealthCheck()
    assert not isinstance(obj, IntelligenceProvider)


# ---------------------------------------------------------------------------
# AC2 — InvocationResult dataclass
# ---------------------------------------------------------------------------


def test_invocation_result_fields():
    """InvocationResult must expose all five fields correctly."""
    result = InvocationResult(
        response_text="hello",
        latency_ms=42.5,
        token_count=100,
        provider_name="claude_cli",
        model_id="claude-opus-4-6",
    )
    assert result.response_text == "hello"
    assert result.latency_ms == 42.5
    assert result.token_count == 100
    assert result.provider_name == "claude_cli"
    assert result.model_id == "claude-opus-4-6"


def test_invocation_result_token_count_none():
    """token_count is optional and may be None."""
    result = InvocationResult(
        response_text="",
        latency_ms=0.0,
        token_count=None,
        provider_name="p",
        model_id="m",
    )
    assert result.token_count is None


def test_invocation_result_frozen():
    """InvocationResult must be immutable (frozen dataclass)."""
    result = InvocationResult(
        response_text="text",
        latency_ms=1.0,
        token_count=10,
        provider_name="p",
        model_id="m",
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.response_text = "mutated"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# AC3 — IntelligenceStage enum
# ---------------------------------------------------------------------------


def test_intelligence_stage_members():
    """All five IntelligenceStage members must exist with values matching their names."""
    expected = {
        "SCORING": "scoring",
        "ENRICHMENT": "enrichment",
        "ADVERSARIAL_REVIEW": "adversarial_review",
        "COMPOSITION": "composition",
        "QUALITY_GATE": "quality_gate",
    }
    for attr, value in expected.items():
        member = getattr(IntelligenceStage, attr)
        assert member.value == value, f"{attr}.value should be '{value}', got '{member.value}'"


def test_intelligence_stage_count():
    """IntelligenceStage must have exactly 5 members."""
    assert len(IntelligenceStage) == 5


# ---------------------------------------------------------------------------
# AC4 — Pydantic response models
# ---------------------------------------------------------------------------


def test_pydantic_models_serialize():
    """ProviderStatusResponse and StageConfigResponse must round-trip via model_dump."""
    status = ProviderStatusResponse(
        provider_name="claude_cli",
        model_id="claude-opus-4-6",
        healthy=True,
        latency_ms=23.4,
    )
    d = status.model_dump()
    assert d == {
        "provider_name": "claude_cli",
        "model_id": "claude-opus-4-6",
        "healthy": True,
        "latency_ms": 23.4,
    }

    config = StageConfigResponse(
        stage="scoring",
        provider_name="claude_cli",
        model_id="claude-opus-4-6",
    )
    d2 = config.model_dump()
    assert d2 == {
        "stage": "scoring",
        "provider_name": "claude_cli",
        "model_id": "claude-opus-4-6",
    }


def test_provider_status_latency_none():
    """latency_ms is optional and may be None."""
    status = ProviderStatusResponse(
        provider_name="p",
        model_id="m",
        healthy=False,
        latency_ms=None,
    )
    assert status.latency_ms is None
    assert status.model_dump()["latency_ms"] is None


# ---------------------------------------------------------------------------
# AC5 — Package re-exports
# ---------------------------------------------------------------------------


def test_package_re_exports():
    """All three public names must be importable from pipeline.intelligence directly."""
    import pipeline.intelligence as pkg

    assert hasattr(pkg, "IntelligenceProvider")
    assert hasattr(pkg, "InvocationResult")
    assert hasattr(pkg, "IntelligenceStage")
