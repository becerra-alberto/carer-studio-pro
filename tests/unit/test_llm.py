"""Tests for the LLM subprocess wrapper (pipeline/llm.py)."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from pipeline.llm import (
    LLMInvocationError,
    LLMParseError,
    interpolate,
    invoke,
    load_prompt,
)

PROMPTS_DIR = Path(__file__).resolve().parent.parent.parent / "prompts"
FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
SHIM_PATH = str(FIXTURES_DIR / "claude_shim.py")


# ---- Helpers ----

def _valid_llm_json() -> str:
    return json.dumps({
        "segment_id": "seg-001",
        "candidates": [
            {
                "text_canonical": "Led migration of services",
                "atom_type": "achievement",
                "confidence": 0.9,
                "domain_tags": ["cloud"],
                "tool_tags": ["k8s"],
                "strength_score": 0.8,
                "evidence_refs": [
                    {
                        "artifact_id": "art-001",
                        "segment_id": "seg-001",
                        "char_offset_start": 0,
                        "char_offset_end": 25,
                        "quote": "Led migration of services",
                    }
                ],
            }
        ],
    })


def _mock_subprocess_success(stdout: str = "") -> MagicMock:
    mock = MagicMock()
    mock.returncode = 0
    mock.stdout = stdout or _valid_llm_json()
    mock.stderr = ""
    return mock


def _mock_subprocess_failure() -> MagicMock:
    mock = MagicMock()
    mock.returncode = 1
    mock.stdout = ""
    mock.stderr = "Error: model not available"
    return mock


# ---- Tests ----

class TestLoadPrompt:
    def test_load_existing_prompt(self):
        template, path, file_hash = load_prompt("atomizer_v1.md")
        assert "{{segment_text}}" in template
        assert "atomizer_v1.md" in path
        assert len(file_hash) == 64  # SHA-256 hex

    def test_load_nonexistent_prompt_raises(self):
        with pytest.raises(FileNotFoundError):
            load_prompt("nonexistent_v99.md")


class TestInterpolation:
    def test_llm_prompt_interpolation(self):
        """Template with {segment_text} placeholder correctly substituted."""
        template = "Analyze: {{segment_text}} for {{segment_id}}"
        result = interpolate(template, {
            "segment_text": "Led a team of 5 engineers",
            "segment_id": "seg-001",
        })
        assert result == "Analyze: Led a team of 5 engineers for seg-001"

    def test_multiple_occurrences_replaced(self):
        template = "ID: {{id}} and again {{id}}"
        result = interpolate(template, {"id": "abc"})
        assert result == "ID: abc and again abc"

    def test_unused_variables_ignored(self):
        template = "Hello {{name}}"
        result = interpolate(template, {"name": "world", "extra": "ignored"})
        assert result == "Hello world"


class TestInvoke:
    @patch("pipeline.llm.subprocess.run")
    def test_llm_subprocess_invocation(self, mock_run):
        """Mock subprocess, verify claude -p called with interpolated prompt."""
        mock_run.return_value = _mock_subprocess_success()
        result = invoke("atomizer_v1.md", {
            "segment_text": "Led a team",
            "segment_id": "seg-001",
            "artifact_id": "art-001",
        })
        mock_run.assert_called_once()
        call_args = mock_run.call_args
        cmd = call_args[0][0]
        assert cmd[0] == "claude"
        assert cmd[1] == "-p"
        # The interpolated prompt (frontmatter stripped) is the 3rd element
        prompt_arg = cmd[2]
        assert "Led a team" in prompt_arg
        assert "seg-001" in prompt_arg
        # No wrapper prefix — --json-schema handles structured output
        assert not prompt_arg.startswith("You are being used")
        assert "--no-session-persistence" in cmd

    @patch("pipeline.llm.subprocess.run")
    def test_llm_output_written_to_temp_file(self, mock_run):
        """After invocation, temp file exists with raw output."""
        expected_json = _valid_llm_json()
        mock_run.return_value = _mock_subprocess_success(expected_json)
        with patch("pipeline.llm.logger") as mock_logger:
            invoke("atomizer_v1.md", {
                "segment_text": "test",
                "segment_id": "s",
                "artifact_id": "a",
            })
            # Extract temp path from log call
            log_calls = mock_logger.info.call_args_list
            assert len(log_calls) >= 1
            log_msg = log_calls[0][0][0]
            log_args = log_calls[0][0][1:]
            # Third positional arg is temp path
            temp_path = log_args[2]
            assert os.path.isfile(temp_path)
            with open(temp_path) as f:
                assert f.read() == expected_json
            os.unlink(temp_path)

    @patch("pipeline.llm.subprocess.run")
    def test_llm_valid_json_parsed(self, mock_run):
        """Valid JSON string returns parsed dict."""
        mock_run.return_value = _mock_subprocess_success()
        result = invoke("atomizer_v1.md", {
            "segment_text": "test",
            "segment_id": "s",
            "artifact_id": "a",
        })
        assert isinstance(result, dict)
        assert "segment_id" in result
        assert "candidates" in result

    @patch("pipeline.llm.subprocess.run")
    def test_llm_invalid_json_raises_parse_error(self, mock_run):
        """Non-JSON output raises LLMParseError."""
        mock = _mock_subprocess_success()
        mock.stdout = "This is not JSON at all"
        mock_run.return_value = mock
        with pytest.raises(LLMParseError, match="Failed to parse"):
            invoke("atomizer_v1.md", {
                "segment_text": "t",
                "segment_id": "s",
                "artifact_id": "a",
            })

    @patch("pipeline.llm.subprocess.run")
    def test_llm_subprocess_failure_raises_invocation_error(self, mock_run):
        """Non-zero exit code raises LLMInvocationError."""
        mock_run.return_value = _mock_subprocess_failure()
        with pytest.raises(LLMInvocationError, match="exited with code 1"):
            invoke("atomizer_v1.md", {
                "segment_text": "t",
                "segment_id": "s",
                "artifact_id": "a",
            })

    @patch("pipeline.llm.subprocess.run")
    def test_invocation_metadata_logged(self, mock_run):
        """Log output contains prompt path, hash, temp path, duration."""
        mock_run.return_value = _mock_subprocess_success()
        with patch("pipeline.llm.logger") as mock_logger:
            invoke("atomizer_v1.md", {
                "segment_text": "test",
                "segment_id": "s",
                "artifact_id": "a",
            })
            mock_logger.info.assert_called_once()
            log_format = mock_logger.info.call_args[0][0]
            log_args = mock_logger.info.call_args[0][1:]
            # prompt path
            assert "atomizer_v1.md" in log_args[0]
            # hash (64 hex chars)
            assert len(log_args[1]) == 64
            # temp path exists
            assert log_args[2].endswith(".json")
            # duration is a float
            assert isinstance(log_args[3], float)

    @patch("pipeline.llm.subprocess.run")
    def test_custom_claude_cli_path(self, mock_run):
        """Custom claude_cli path is used in subprocess call."""
        mock_run.return_value = _mock_subprocess_success()
        invoke("atomizer_v1.md", {
            "segment_text": "t",
            "segment_id": "s",
            "artifact_id": "a",
        }, claude_cli="/usr/local/bin/custom-claude")
        call_args = mock_run.call_args[0][0]
        assert call_args[0] == "/usr/local/bin/custom-claude"

    @patch("pipeline.llm.subprocess.run")
    def test_json_schema_passed_to_subprocess(self, mock_run):
        """When json_schema is provided, --json-schema flag is added to command."""
        mock_run.return_value = _mock_subprocess_success()
        schema = {"type": "object", "properties": {"x": {"type": "string"}}}
        invoke("atomizer_v1.md", {
            "segment_text": "t",
            "segment_id": "s",
            "artifact_id": "a",
        }, json_schema=schema)
        cmd = mock_run.call_args[0][0]
        assert "--json-schema" in cmd
        schema_idx = cmd.index("--json-schema")
        assert json.loads(cmd[schema_idx + 1]) == schema

    @patch("pipeline.llm.subprocess.run")
    def test_no_json_schema_when_not_provided(self, mock_run):
        """When json_schema is None, --json-schema flag is absent."""
        mock_run.return_value = _mock_subprocess_success()
        invoke("atomizer_v1.md", {
            "segment_text": "t",
            "segment_id": "s",
            "artifact_id": "a",
        })
        cmd = mock_run.call_args[0][0]
        assert "--json-schema" not in cmd

    @patch("pipeline.llm.subprocess.run")
    def test_timeout_raises_invocation_error(self, mock_run):
        """Subprocess timeout raises LLMInvocationError."""
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="claude", timeout=300)
        with pytest.raises(LLMInvocationError, match="timed out"):
            invoke("atomizer_v1.md", {
                "segment_text": "t",
                "segment_id": "s",
                "artifact_id": "a",
            })
