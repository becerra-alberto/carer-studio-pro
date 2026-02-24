"""Unit tests for IntelligenceProvider protocol, InvocationResult, IntelligenceStage,
and ClaudeSubprocessProvider.

All subprocess calls are mocked — the claude CLI is never invoked.
"""

from __future__ import annotations

import dataclasses
import subprocess
from unittest.mock import MagicMock, patch

import pytest

from pipeline.intelligence import IntelligenceProvider, IntelligenceStage, InvocationResult
from pipeline.intelligence.claude_subprocess import ClaudeSubprocessProvider
from pipeline.llm import LLMInvocationError
from pipeline.models.intelligence import ProviderStatusResponse, StageConfigResponse
from tests.unit.conftest import MockProvider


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


# ---------------------------------------------------------------------------
# AC1/AC2 — MockProvider fixture tests
# ---------------------------------------------------------------------------


def test_mock_provider_satisfies_protocol():
    """MockProvider must satisfy IntelligenceProvider via isinstance check."""
    mock = MockProvider()
    assert isinstance(mock, IntelligenceProvider)


def test_mock_provider_configurable_response():
    """MockProvider returns configured response text."""
    mock = MockProvider(response="custom_response")
    assert mock.invoke("any prompt") == "custom_response"


def test_mock_provider_configurable_healthy():
    """MockProvider returns configured healthy flag."""
    assert MockProvider(healthy=True).health_check() is True
    assert MockProvider(healthy=False).health_check() is False


def test_mock_provider_fail_on_invoke():
    """MockProvider(fail_on_invoke=True) raises LLMInvocationError (AC6)."""
    mock = MockProvider(fail_on_invoke=True)
    with pytest.raises(LLMInvocationError):
        mock.invoke("prompt")


def test_mock_provider_provider_name():
    """MockProvider.provider_name returns 'mock'."""
    assert MockProvider().provider_name == "mock"


def test_wrong_signature_class():
    """runtime_checkable only checks method existence, not signatures.

    A class with invoke() taking wrong params still passes isinstance because
    @runtime_checkable only checks for the presence of protocol members, not
    their signatures. This is a documented Python limitation.
    """

    class _WrongSignature:
        @property
        def provider_name(self) -> str:
            return "wrong"

        def invoke(self, x: int, y: int) -> str:  # wrong signature
            return ""

        def health_check(self) -> bool:
            return True

    # runtime_checkable only checks method existence — wrong signatures still pass
    assert isinstance(_WrongSignature(), IntelligenceProvider)


# ---------------------------------------------------------------------------
# AC4 — ClaudeSubprocessProvider tests
# ---------------------------------------------------------------------------

def _mock_subprocess_result(returncode: int = 0, stdout: str = "response", stderr: str = "") -> MagicMock:
    """Return a mock CompletedProcess-like object."""
    result = MagicMock()
    result.returncode = returncode
    result.stdout = stdout
    result.stderr = stderr
    return result


def test_csp_protocol_conformance():
    """ClaudeSubprocessProvider must satisfy IntelligenceProvider."""
    provider = ClaudeSubprocessProvider()
    assert isinstance(provider, IntelligenceProvider)


def test_csp_invoke_calls_subprocess():
    """invoke() must call subprocess.run with 'claude -p <prompt>'."""
    provider = ClaudeSubprocessProvider()
    with patch("subprocess.run", return_value=_mock_subprocess_result()) as mock_run:
        provider.invoke("hello world")

    mock_run.assert_called_once()
    cmd = mock_run.call_args[0][0]
    assert cmd[0] == "claude"
    assert cmd[1] == "-p"
    assert cmd[2] == "hello world"


def test_csp_invoke_returns_raw_string():
    """invoke() must return the raw stdout string, not a dict."""
    provider = ClaudeSubprocessProvider()
    with patch("subprocess.run", return_value=_mock_subprocess_result(stdout='{"key": "val"}')):
        result = provider.invoke("prompt")
    assert isinstance(result, str)
    assert result == '{"key": "val"}'


def test_csp_model_haiku():
    """ClaudeSubprocessProvider(model='haiku') must pass --model haiku."""
    provider = ClaudeSubprocessProvider(model="haiku")
    with patch("subprocess.run", return_value=_mock_subprocess_result()) as mock_run:
        provider.invoke("p")
    cmd = mock_run.call_args[0][0]
    assert "--model" in cmd
    assert cmd[cmd.index("--model") + 1] == "haiku"


def test_csp_model_sonnet():
    """ClaudeSubprocessProvider(model='sonnet') must pass --model sonnet."""
    provider = ClaudeSubprocessProvider(model="sonnet")
    with patch("subprocess.run", return_value=_mock_subprocess_result()) as mock_run:
        provider.invoke("p")
    cmd = mock_run.call_args[0][0]
    assert "--model" in cmd
    assert cmd[cmd.index("--model") + 1] == "sonnet"


def test_csp_model_default_no_flag():
    """Default ClaudeSubprocessProvider (model='claude') must not pass --model."""
    provider = ClaudeSubprocessProvider()  # default model is "claude"
    with patch("subprocess.run", return_value=_mock_subprocess_result()) as mock_run:
        provider.invoke("p")
    cmd = mock_run.call_args[0][0]
    assert "--model" not in cmd


def test_csp_latency_recorded():
    """After invoke(), last_invocation_result() must have latency_ms >= 0."""
    provider = ClaudeSubprocessProvider()
    with patch("subprocess.run", return_value=_mock_subprocess_result()):
        provider.invoke("p")
    result = provider.last_invocation_result()
    assert result is not None
    assert result.latency_ms >= 0


def test_csp_health_check_success():
    """health_check() returns True when subprocess exits 0."""
    provider = ClaudeSubprocessProvider()
    with patch("subprocess.run", return_value=_mock_subprocess_result(returncode=0)):
        assert provider.health_check() is True


def test_csp_health_check_not_found():
    """health_check() returns False when FileNotFoundError is raised."""
    provider = ClaudeSubprocessProvider()
    with patch("subprocess.run", side_effect=FileNotFoundError("not found")):
        assert provider.health_check() is False


def test_csp_health_check_timeout():
    """health_check() returns False when TimeoutExpired is raised."""
    provider = ClaudeSubprocessProvider()
    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(["claude"], 5)):
        assert provider.health_check() is False


def test_csp_invoke_error_raises():
    """invoke() must raise LLMInvocationError when subprocess exits non-zero."""
    provider = ClaudeSubprocessProvider()
    with patch("subprocess.run", return_value=_mock_subprocess_result(returncode=1, stderr="error")):
        with pytest.raises(LLMInvocationError):
            provider.invoke("prompt")


def test_csp_provider_name():
    """ClaudeSubprocessProvider.provider_name must return 'claude_subprocess'."""
    provider = ClaudeSubprocessProvider()
    assert provider.provider_name == "claude_subprocess"
