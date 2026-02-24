"""Tests for ClaudeSubprocessProvider (story 1.2)."""

import subprocess
from unittest.mock import MagicMock, patch

import pytest

from pipeline.intelligence.claude_subprocess import ClaudeSubprocessProvider
from pipeline.intelligence.protocol import IntelligenceProvider
from pipeline.llm import LLMInvocationError


# ---- Helpers ----


def _mock_success(stdout: str = "hello world") -> MagicMock:
    mock = MagicMock()
    mock.returncode = 0
    mock.stdout = stdout
    mock.stderr = ""
    return mock


def _mock_failure(stderr: str = "Error: model not available") -> MagicMock:
    mock = MagicMock()
    mock.returncode = 1
    mock.stdout = ""
    mock.stderr = stderr
    return mock


# ---- Protocol Conformance ----


class TestProtocolConformance:
    def test_protocol_conformance(self):
        """isinstance(ClaudeSubprocessProvider(), IntelligenceProvider) is True."""
        provider = ClaudeSubprocessProvider()
        assert isinstance(provider, IntelligenceProvider)


# ---- invoke() ----


class TestInvoke:
    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_invoke_calls_subprocess(self, mock_run):
        """invoke() calls subprocess with claude -p and the prompt."""
        mock_run.return_value = _mock_success()
        provider = ClaudeSubprocessProvider()
        provider.invoke("test prompt")
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        assert cmd[0] == "claude"
        assert "-p" in cmd
        assert "test prompt" in cmd

    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_invoke_returns_string(self, mock_run):
        """invoke() returns raw stdout as str, not a parsed dict."""
        stdout = '{"key": "value"}'
        mock_run.return_value = _mock_success(stdout)
        provider = ClaudeSubprocessProvider()
        result = provider.invoke("prompt")
        assert result == stdout
        assert isinstance(result, str)

    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_model_flag_haiku(self, mock_run):
        """ClaudeSubprocessProvider(model='haiku') includes --model haiku in subprocess args."""
        mock_run.return_value = _mock_success()
        provider = ClaudeSubprocessProvider(model="haiku")
        provider.invoke("prompt")
        cmd = mock_run.call_args[0][0]
        assert "--model" in cmd
        model_idx = cmd.index("--model")
        assert cmd[model_idx + 1] == "haiku"

    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_model_flag_default(self, mock_run):
        """ClaudeSubprocessProvider() with no model arg does not include --model flag."""
        mock_run.return_value = _mock_success()
        provider = ClaudeSubprocessProvider()
        provider.invoke("prompt")
        cmd = mock_run.call_args[0][0]
        assert "--model" not in cmd

    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_latency_recorded(self, mock_run):
        """invoke() records latency_ms as a non-negative float in last_invocation_result."""
        mock_run.return_value = _mock_success()
        provider = ClaudeSubprocessProvider()
        provider.invoke("prompt")
        last = provider.last_invocation_result()
        assert last is not None
        assert isinstance(last.latency_ms, float)
        assert last.latency_ms >= 0

    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_subprocess_error_raises(self, mock_run):
        """Non-zero subprocess exit raises LLMInvocationError."""
        mock_run.return_value = _mock_failure("some error")
        provider = ClaudeSubprocessProvider()
        with pytest.raises(LLMInvocationError):
            provider.invoke("prompt")

    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_last_result_none_before_invoke(self, mock_run):
        """last_invocation_result() is None before any invoke() call."""
        provider = ClaudeSubprocessProvider()
        assert provider.last_invocation_result() is None

    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_output_schema_adds_output_format_flag(self, mock_run):
        """output_schema hint adds --output-format json to the subprocess command."""
        mock_run.return_value = _mock_success()
        provider = ClaudeSubprocessProvider()
        provider.invoke("prompt", output_schema={"type": "object"})
        cmd = mock_run.call_args[0][0]
        assert "--output-format" in cmd
        fmt_idx = cmd.index("--output-format")
        assert cmd[fmt_idx + 1] == "json"

    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_no_output_schema_omits_output_format_flag(self, mock_run):
        """No output_schema: --output-format is absent from subprocess args."""
        mock_run.return_value = _mock_success()
        provider = ClaudeSubprocessProvider()
        provider.invoke("prompt")
        cmd = mock_run.call_args[0][0]
        assert "--output-format" not in cmd


# ---- health_check() ----


class TestHealthCheck:
    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_health_check_success(self, mock_run):
        """health_check() returns True when claude --version exits with code 0."""
        mock_run.return_value = _mock_success("claude 1.0.0")
        provider = ClaudeSubprocessProvider()
        assert provider.health_check() is True

    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_health_check_failure(self, mock_run):
        """health_check() returns False when subprocess raises FileNotFoundError."""
        mock_run.side_effect = FileNotFoundError()
        provider = ClaudeSubprocessProvider()
        assert provider.health_check() is False

    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_health_check_timeout(self, mock_run):
        """health_check() returns False when subprocess times out."""
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="claude", timeout=5)
        provider = ClaudeSubprocessProvider()
        assert provider.health_check() is False

    @patch("pipeline.intelligence.claude_subprocess.subprocess.run")
    def test_health_check_nonzero_exit_returns_false(self, mock_run):
        """health_check() returns False when claude --version exits non-zero."""
        mock_run.return_value = _mock_failure()
        provider = ClaudeSubprocessProvider()
        assert provider.health_check() is False


# ---- provider_name ----


class TestProviderName:
    def test_provider_name(self):
        """provider_name is always 'claude_subprocess', independent of model."""
        provider = ClaudeSubprocessProvider(model="sonnet")
        assert provider.provider_name == "claude_subprocess"

    def test_provider_name_default_model(self):
        """provider_name is 'claude_subprocess' with default model."""
        provider = ClaudeSubprocessProvider()
        assert provider.provider_name == "claude_subprocess"
