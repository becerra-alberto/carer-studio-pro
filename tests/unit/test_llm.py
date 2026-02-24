"""Tests for the LLM subprocess wrapper (pipeline/llm.py)."""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from pipeline.llm import (
    LLMInvocationError,
    LLMParseError,
    compute_cache_key,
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
    def test_json_schema_not_passed_to_subprocess(self, mock_run):
        """json_schema param is accepted but NOT forwarded to CLI (broken in 2.1.50+)."""
        mock_run.return_value = _mock_subprocess_success()
        schema = {"type": "object", "properties": {"x": {"type": "string"}}}
        invoke("atomizer_v1.md", {
            "segment_text": "t",
            "segment_id": "s",
            "artifact_id": "a",
        }, json_schema=schema)
        cmd = mock_run.call_args[0][0]
        assert "--json-schema" not in cmd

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


# ---- Cache helpers ----


def _create_cache_db(tmp_path) -> sqlite3.Connection:
    """Create a temp SQLite DB with the cache table and return a connection."""
    from pipeline.db.migrator import get_connection, run_migrations

    db_path = str(tmp_path / "cache_test.db")
    run_migrations(db_path)
    return get_connection(db_path)


def _default_variables():
    return {"segment_text": "test text", "segment_id": "seg-001", "artifact_id": "art-001"}


# ---- Cache Tests ----


class TestCache:
    @patch("pipeline.llm.subprocess.run")
    def test_cache_miss_stores_result(self, mock_run, tmp_path):
        """First invocation stores result in cache table with correct key and output."""
        mock_run.return_value = _mock_subprocess_success()
        conn = _create_cache_db(tmp_path)

        with patch("pipeline.llm.logger") as mock_logger:
            result = invoke(
                "atomizer_v1.md",
                _default_variables(),
                conn=conn,
            )

        # Verify a cache row was written
        row = conn.execute("SELECT cache_key, output_json, prompt_file FROM cache").fetchone()
        assert row is not None
        assert len(row[0]) == 64  # SHA-256 hex
        assert json.loads(row[1]) == result
        assert row[2] == "atomizer_v1.md"

        # Verify CACHE_MISS was logged
        log_calls = [str(c) for c in mock_logger.info.call_args_list]
        assert any("CACHE_MISS" in c for c in log_calls)

        conn.close()

    @patch("pipeline.llm.subprocess.run")
    def test_cache_hit_returns_cached(self, mock_run, tmp_path):
        """Second invocation with same inputs returns cached result without invoking LLM."""
        mock_run.return_value = _mock_subprocess_success()
        conn = _create_cache_db(tmp_path)
        variables = _default_variables()

        # First call: populates cache
        result1 = invoke("atomizer_v1.md", variables, conn=conn)
        assert mock_run.call_count == 1

        # Second call: should hit cache
        with patch("pipeline.llm.logger") as mock_logger:
            result2 = invoke("atomizer_v1.md", variables, conn=conn)

        # LLM subprocess was NOT called again
        assert mock_run.call_count == 1
        # Results are identical
        assert result2 == result1

        # Verify CACHE_HIT was logged
        log_calls = [str(c) for c in mock_logger.info.call_args_list]
        assert any("CACHE_HIT" in c for c in log_calls)

        conn.close()

    @patch("pipeline.llm.subprocess.run")
    def test_cache_miss_on_prompt_change(self, mock_run, tmp_path):
        """Different prompt file produces a cache miss even with same input text."""
        mock_run.return_value = _mock_subprocess_success()
        conn = _create_cache_db(tmp_path)

        # First call with atomizer_v1
        invoke(
            "atomizer_v1.md",
            _default_variables(),
            conn=conn,
        )
        assert mock_run.call_count == 1

        # Second call with jd_analyzer_v1 (different prompt)
        invoke(
            "jd_analyzer_v1.md",
            {"jd_text": "test text", "company": "Acme", "job_title": "Engineer"},
            conn=conn,
        )
        # LLM was invoked again
        assert mock_run.call_count == 2

        # Two distinct cache entries
        count = conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0]
        assert count == 2

        conn.close()

    @patch("pipeline.llm.subprocess.run")
    def test_cache_miss_on_input_change(self, mock_run, tmp_path):
        """Different input text produces a cache miss for same prompt."""
        mock_run.return_value = _mock_subprocess_success()
        conn = _create_cache_db(tmp_path)

        # First call with text A
        invoke(
            "atomizer_v1.md",
            {"segment_text": "text A", "segment_id": "s", "artifact_id": "a"},
            conn=conn,
        )
        assert mock_run.call_count == 1

        # Second call with text B
        invoke(
            "atomizer_v1.md",
            {"segment_text": "text B", "segment_id": "s", "artifact_id": "a"},
            conn=conn,
        )
        # LLM was invoked again
        assert mock_run.call_count == 2

        conn.close()

    @patch("pipeline.llm.subprocess.run")
    def test_no_cache_flag_bypasses(self, mock_run, tmp_path):
        """no_cache=True invokes LLM and does not write to cache."""
        mock_run.return_value = _mock_subprocess_success()
        conn = _create_cache_db(tmp_path)
        variables = _default_variables()

        # Seed cache with a first call
        invoke("atomizer_v1.md", variables, conn=conn)
        assert mock_run.call_count == 1

        # no_cache=True: should invoke LLM despite cache hit available
        result = invoke("atomizer_v1.md", variables, conn=conn, no_cache=True)
        assert mock_run.call_count == 2

        # Cache still has only 1 entry (no_cache=True does not write)
        count = conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0]
        assert count == 1

        conn.close()

    def test_clear_cache_deletes_all(self, tmp_path):
        """Deleting all rows from cache table empties it."""
        conn = _create_cache_db(tmp_path)

        # Seed 3 cache rows
        for i in range(3):
            conn.execute(
                "INSERT INTO cache (cache_key, output_json, prompt_file, created_at) "
                "VALUES (?, ?, ?, ?)",
                (f"key-{i}", json.dumps({"i": i}), "test.md", "2026-01-01T00:00:00"),
            )
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0] == 3

        # Clear cache (same as --clear-cache does)
        conn.execute("DELETE FROM cache")
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0] == 0

        conn.close()

    @patch("pipeline.llm.subprocess.run")
    def test_failed_invocation_not_cached(self, mock_run, tmp_path):
        """LLMInvocationError does not produce a cache entry."""
        mock_run.return_value = _mock_subprocess_failure()
        conn = _create_cache_db(tmp_path)

        with pytest.raises(LLMInvocationError):
            invoke("atomizer_v1.md", _default_variables(), conn=conn)

        count = conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0]
        assert count == 0

        conn.close()

    @patch("pipeline.llm.subprocess.run")
    def test_parse_error_not_cached(self, mock_run, tmp_path):
        """LLMParseError does not produce a cache entry."""
        mock = _mock_subprocess_success()
        mock.stdout = "not json"
        mock_run.return_value = mock
        conn = _create_cache_db(tmp_path)

        with pytest.raises(LLMParseError):
            invoke("atomizer_v1.md", _default_variables(), conn=conn)

        count = conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0]
        assert count == 0

        conn.close()

    @patch("pipeline.llm.subprocess.run")
    def test_no_conn_skips_cache(self, mock_run):
        """invoke() with conn=None behaves identically to pre-caching behavior."""
        mock_run.return_value = _mock_subprocess_success()

        # Call without conn — should work normally, no cache operations
        result = invoke("atomizer_v1.md", _default_variables())
        assert isinstance(result, dict)
        assert mock_run.call_count == 1

        # Call again — still invokes LLM (no cache)
        result2 = invoke("atomizer_v1.md", _default_variables())
        assert mock_run.call_count == 2

    def test_cache_key_determinism(self):
        """Same inputs produce identical cache keys across calls."""
        key1 = compute_cache_key("prompt text", "abc123hash", "claude")
        key2 = compute_cache_key("prompt text", "abc123hash", "claude")
        assert key1 == key2
        assert len(key1) == 64

    def test_cache_key_differs_on_input_change(self):
        """Different interpolated prompt text produces different cache keys."""
        key1 = compute_cache_key("prompt A", "abc123hash", "claude")
        key2 = compute_cache_key("prompt B", "abc123hash", "claude")
        assert key1 != key2

    def test_cache_key_differs_on_prompt_hash_change(self):
        """Different prompt hash produces different cache keys."""
        key1 = compute_cache_key("same prompt", "hash_v1", "claude")
        key2 = compute_cache_key("same prompt", "hash_v2", "claude")
        assert key1 != key2

    def test_cache_key_differs_on_model_change(self):
        """Different model identifier produces different cache keys."""
        key1 = compute_cache_key("same prompt", "same_hash", "claude")
        key2 = compute_cache_key("same prompt", "same_hash", "gpt4")
        assert key1 != key2
