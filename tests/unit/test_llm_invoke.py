"""Unit tests for LLM invocation contract: load_prompt, interpolate, invoke.

Covers FR-12 through FR-15:
  FR-12 — load_prompt reads versioned prompt files and raises on missing file.
  FR-13 — interpolate replaces {{var}} placeholders; unmatched placeholders preserved.
  FR-14 — invoke raises LLMParseError on bad JSON, LLMInvocationError on non-zero exit.
  FR-15 — invoke logs prompt file path, prompt hash, temp file path, duration, exit code.
"""

from __future__ import annotations

import hashlib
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

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
SHIM_PY = FIXTURES_DIR / "claude_shim.py"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def shim_cli(tmp_path):
    """Return path to a tiny shell wrapper that invokes claude_shim.py.

    Creates an executable script so it can be passed as the `claude_cli`
    parameter to `invoke` without needing the shim itself to be chmod +x.
    """
    wrapper = tmp_path / "claude-shim"
    wrapper.write_text(
        f'#!/bin/sh\nexec {sys.executable} "{SHIM_PY}" "$@"\n'
    )
    wrapper.chmod(0o755)
    return str(wrapper)


# ---------------------------------------------------------------------------
# load_prompt tests
# ---------------------------------------------------------------------------


class TestLoadPrompt:
    def test_load_prompt_returns_content_path_hash(self):
        """AC1: load_prompt returns (template, abs_path, sha256_hex) for real file."""
        template, path, file_hash = load_prompt("atomizer_v1.md")

        assert isinstance(template, str) and len(template) > 0
        assert "{{segment_text}}" in template
        assert os.path.isabs(path)
        assert path.endswith("prompts/atomizer_v1.md")
        assert len(file_hash) == 64
        # Hash covers the full file (including frontmatter) for version tracking,
        # while the template has frontmatter stripped for LLM invocation
        full_content = Path(path).read_text(encoding="utf-8")
        assert file_hash == hashlib.sha256(full_content.encode("utf-8")).hexdigest()
        # Template should NOT start with --- (frontmatter stripped)
        assert not template.startswith("---")

    def test_load_prompt_missing_file_raises(self):
        """AC2: load_prompt raises FileNotFoundError with filename in message."""
        with pytest.raises(FileNotFoundError, match="nonexistent_v99.md"):
            load_prompt("nonexistent_v99.md")


# ---------------------------------------------------------------------------
# interpolate tests
# ---------------------------------------------------------------------------


class TestInterpolate:
    def test_interpolate_replaces_single_variable(self):
        """Template with one placeholder is fully substituted."""
        result = interpolate("Hello {{name}}", {"name": "World"})
        assert result == "Hello World"

    def test_interpolate_replaces_multiple_variables(self):
        """AC3 (partial): All three placeholders are replaced when keys present."""
        template = "{{segment_text}} | {{segment_id}} | {{artifact_id}}"
        result = interpolate(
            template,
            {
                "segment_text": "hello",
                "segment_id": "seg-1",
                "artifact_id": "art-1",
            },
        )
        assert result == "hello | seg-1 | art-1"

    def test_interpolate_preserves_unmatched_placeholders(self):
        """AC3: Unmatched placeholder {{unknown_var}} remains literally in output."""
        template = "{{known}} and {{unknown_var}}"
        result = interpolate(template, {"known": "yes"})
        assert result == "yes and {{unknown_var}}"

    def test_interpolate_empty_variables_dict(self):
        """Template is returned unchanged when variables dict is empty."""
        template = "{{a}} {{b}}"
        result = interpolate(template, {})
        assert result == "{{a}} {{b}}"


# ---------------------------------------------------------------------------
# invoke tests — shim-based (real subprocess via wrapper)
# ---------------------------------------------------------------------------


class TestInvokeWithShim:
    def test_invoke_valid_response_returns_parsed_json(self, shim_cli):
        """AC4: invoke returns parsed dict with segment_id and candidates."""
        result = invoke(
            "atomizer_v1.md",
            {"segment_text": "test", "segment_id": "s1", "artifact_id": "a1"},
            claude_cli=shim_cli,
        )
        assert isinstance(result, dict)
        assert "segment_id" in result
        assert "candidates" in result
        assert isinstance(result["candidates"], list)
        assert len(result["candidates"]) > 0

    def test_invoke_valid_response_logs_audit_fields(self, shim_cli, caplog):
        """AC4: Log record contains prompt path, hash, temp path, duration, exit code."""
        import logging

        with caplog.at_level(logging.INFO, logger="pipeline.llm"):
            invoke(
                "atomizer_v1.md",
                {"segment_text": "test", "segment_id": "s1", "artifact_id": "a1"},
                claude_cli=shim_cli,
            )

        info_records = [r for r in caplog.records if r.levelname == "INFO"]
        assert len(info_records) >= 1

        # The log format is: "LLM invocation: prompt=%s hash=%s temp=%s duration=%.2fs exit=%d"
        record = info_records[0]
        msg = record.getMessage()
        assert "atomizer_v1.md" in msg
        # hash is a 64-char hex string
        import re
        assert re.search(r"[0-9a-f]{64}", msg), "SHA-256 hash not found in log"
        # temp path
        assert "llm_output_" in msg or "/tmp/" in msg or "temp=" in msg.lower() or ".json" in msg
        # duration present
        assert "duration=" in msg
        # exit code 0
        assert "exit=0" in msg

    def test_invoke_valid_response_creates_temp_file(self, shim_cli, caplog):
        """AC4: Temp file exists on disk and contains raw shim output after invoke."""
        import logging
        import re

        with caplog.at_level(logging.INFO, logger="pipeline.llm"):
            invoke(
                "atomizer_v1.md",
                {"segment_text": "test", "segment_id": "s1", "artifact_id": "a1"},
                claude_cli=shim_cli,
            )

        info_records = [r for r in caplog.records if r.levelname == "INFO"]
        assert len(info_records) >= 1
        msg = info_records[0].getMessage()

        # Extract temp file path from log message (format: temp=<path>)
        match = re.search(r"temp=(\S+)", msg)
        assert match, f"temp= not found in log message: {msg}"
        temp_path = match.group(1)

        assert os.path.isfile(temp_path), f"Temp file not found: {temp_path}"
        content = Path(temp_path).read_text()
        assert "segment_id" in content

    def test_invoke_invalid_json_raises_parse_error(self, shim_cli):
        """AC5: LLMParseError raised when shim returns malformed JSON."""
        with pytest.raises(LLMParseError, match="Failed to parse"):
            invoke(
                "atomizer_v1.md",
                {
                    "segment_text": "__TEST_INVALID__",
                    "segment_id": "s1",
                    "artifact_id": "a1",
                },
                claude_cli=shim_cli,
            )

    def test_invoke_invalid_json_still_logs(self, shim_cli, caplog):
        """AC5: Invocation log record emitted even when LLMParseError is raised."""
        import logging

        with caplog.at_level(logging.INFO, logger="pipeline.llm"):
            with pytest.raises(LLMParseError):
                invoke(
                    "atomizer_v1.md",
                    {
                        "segment_text": "__TEST_INVALID__",
                        "segment_id": "s1",
                        "artifact_id": "a1",
                    },
                    claude_cli=shim_cli,
                )

        info_records = [r for r in caplog.records if r.levelname == "INFO"]
        assert len(info_records) >= 1, "Expected INFO log record before LLMParseError"
        assert "atomizer_v1.md" in info_records[0].getMessage()


# ---------------------------------------------------------------------------
# invoke tests — subprocess.run mocked (error path coverage)
# ---------------------------------------------------------------------------


class TestInvokeMocked:
    @patch("pipeline.llm.subprocess.run")
    def test_invoke_nonzero_exit_raises_invocation_error(self, mock_run):
        """Non-zero subprocess exit raises LLMInvocationError with stderr."""
        mock = MagicMock()
        mock.returncode = 1
        mock.stdout = ""
        mock.stderr = "Error: model not available"
        mock_run.return_value = mock

        with pytest.raises(LLMInvocationError, match="exited with code 1"):
            invoke(
                "atomizer_v1.md",
                {"segment_text": "t", "segment_id": "s", "artifact_id": "a"},
            )

    @patch("pipeline.llm.subprocess.run")
    def test_invoke_timeout_raises_invocation_error(self, mock_run):
        """subprocess.TimeoutExpired is wrapped into LLMInvocationError."""
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="claude", timeout=300)

        with pytest.raises(LLMInvocationError, match="timed out"):
            invoke(
                "atomizer_v1.md",
                {"segment_text": "t", "segment_id": "s", "artifact_id": "a"},
            )

    @patch("pipeline.llm.subprocess.run")
    def test_invoke_uses_claude_cli_parameter(self, mock_run):
        """Custom claude_cli path is placed at index 0 of the subprocess command."""
        import json

        mock = MagicMock()
        mock.returncode = 0
        mock.stdout = json.dumps({"segment_id": "s1", "candidates": []})
        mock.stderr = ""
        mock_run.return_value = mock

        invoke(
            "atomizer_v1.md",
            {"segment_text": "t", "segment_id": "s", "artifact_id": "a"},
            claude_cli="/usr/local/bin/fake-claude",
        )

        call_args = mock_run.call_args[0][0]
        assert call_args[0] == "/usr/local/bin/fake-claude"
        assert call_args[1] == "-p"

    @patch("pipeline.llm.subprocess.run")
    def test_invoke_falls_back_to_env_var(self, mock_run, monkeypatch):
        """CLAUDE_CLI_PATH env var is used when claude_cli param is not given."""
        import json

        mock = MagicMock()
        mock.returncode = 0
        mock.stdout = json.dumps({"segment_id": "s1", "candidates": []})
        mock.stderr = ""
        mock_run.return_value = mock

        monkeypatch.setenv("CLAUDE_CLI_PATH", "/env/var/claude")

        invoke(
            "atomizer_v1.md",
            {"segment_text": "t", "segment_id": "s", "artifact_id": "a"},
        )

        call_args = mock_run.call_args[0][0]
        assert call_args[0] == "/env/var/claude"
