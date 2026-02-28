"""Tests for Story 1.4 — Intelligence CLI commands and API endpoints.

Covers:
  - intelligence-status CLI: table output, all stages present, FAIL rows marked
  - intelligence-test CLI: success (exit 0), failure (exit 1), invalid stage (exit 1)
  - GET /intelligence/status: response shape
  - GET /intelligence/providers: lists claude_subprocess
  - pyproject.toml: CLI command entries exist

Patch strategy: get_registry is imported lazily inside each CLI/handler function,
so we patch at the source module: pipeline.intelligence.registry.get_registry
"""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

# Patch target for all registry-using code (lazy import inside functions)
_REGISTRY_PATCH = "pipeline.intelligence.registry.get_registry"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_provider(
    *,
    healthy: bool = True,
    provider_name: str = "claude_subprocess",
    model: str = "haiku",
) -> MagicMock:
    """Build a mock IntelligenceProvider."""
    provider = MagicMock()
    provider.provider_name = provider_name
    provider.health_check.return_value = healthy
    provider.invoke.return_value = "OK"
    return provider


def _make_registry_for_stages(providers_by_stage: dict[str, MagicMock]) -> MagicMock:
    """Build a mock ProviderRegistry routing each stage to its dedicated mock.

    Uses per-stage unique provider_type strings so _get_or_create can return
    the correct provider for each stage.
    """
    registry = MagicMock()

    def _stage_config(stage_val: str) -> tuple[str, str]:
        return f"claude_subprocess__{stage_val}", "haiku"

    def _get_or_create(provider_type: str, model: str) -> MagicMock:
        # provider_type is "claude_subprocess__{stage}"
        stage_val = provider_type.replace("claude_subprocess__", "")
        return providers_by_stage.get(stage_val, list(providers_by_stage.values())[0])

    registry._stage_config.side_effect = _stage_config
    registry._get_or_create.side_effect = _get_or_create
    return registry


def _make_simple_registry(provider: MagicMock) -> MagicMock:
    """Build a mock registry that returns the same provider for every stage."""
    registry = MagicMock()
    registry._stage_config.return_value = (provider.provider_name, "haiku")
    registry._get_or_create.return_value = provider
    return registry


# ---------------------------------------------------------------------------
# CLI: intelligence-status
# ---------------------------------------------------------------------------

class TestIntelligenceStatusCli:
    """Tests for intelligence_status_cli()."""

    def _run_status(self, registry: MagicMock, capsys) -> str:
        """Run intelligence_status_cli with mocked registry, return stdout."""
        from pipeline.cli import intelligence_status_cli

        with patch(_REGISTRY_PATCH, return_value=registry):
            intelligence_status_cli([])

        captured = capsys.readouterr()
        return captured.out

    def test_output_has_correct_columns(self, capsys):
        """AC1: Output table has Stage, Provider, Model, Health, Latency(ms) columns."""
        from pipeline.intelligence.protocol import IntelligenceStage

        providers = {
            stage.value: _make_provider(
                healthy=True, provider_name=f"claude_subprocess__{stage.value}"
            )
            for stage in IntelligenceStage
        }
        registry = _make_registry_for_stages(providers)
        output = self._run_status(registry, capsys)

        assert "Stage" in output
        assert "Provider" in output
        assert "Model" in output
        assert "Health" in output
        assert "Latency(ms)" in output

    def test_all_stages_present(self, capsys):
        """AC1: Output has one row per IntelligenceStage member."""
        from pipeline.intelligence.protocol import IntelligenceStage

        providers = {
            stage.value: _make_provider(
                healthy=True, provider_name=f"claude_subprocess__{stage.value}"
            )
            for stage in IntelligenceStage
        }
        registry = _make_registry_for_stages(providers)
        output = self._run_status(registry, capsys)

        for stage in IntelligenceStage:
            assert stage.value in output, f"Stage {stage.value!r} not found in output"

    def test_healthy_stage_shows_pass(self, capsys):
        """Healthy provider shows PASS in Health column."""
        from pipeline.intelligence.protocol import IntelligenceStage

        providers = {
            stage.value: _make_provider(
                healthy=True, provider_name=f"claude_subprocess__{stage.value}"
            )
            for stage in IntelligenceStage
        }
        registry = _make_registry_for_stages(providers)
        output = self._run_status(registry, capsys)

        assert "PASS" in output

    def test_failing_stage_shows_fail_with_marker(self, capsys):
        """AC2: Failing stage shows FAIL and row is prefixed with '! '."""
        from pipeline.intelligence.protocol import IntelligenceStage

        stages = list(IntelligenceStage)
        providers = {}
        for i, stage in enumerate(stages):
            # First stage is unhealthy, rest are healthy
            providers[stage.value] = _make_provider(
                healthy=(i != 0),
                provider_name=f"claude_subprocess__{stage.value}",
            )

        registry = _make_registry_for_stages(providers)
        output = self._run_status(registry, capsys)

        lines = output.splitlines()
        data_lines = [
            l for l in lines
            if l.strip() and not l.startswith("-") and not l.startswith("Stage")
        ]
        fail_lines = [l for l in data_lines if "FAIL" in l]
        assert len(fail_lines) > 0, "Expected at least one FAIL row"
        for line in fail_lines:
            assert line.startswith("! "), f"FAIL row missing '! ' prefix: {line!r}"

    def test_pass_rows_have_two_space_prefix(self, capsys):
        """PASS rows have '  ' (two-space) prefix for visual alignment."""
        from pipeline.intelligence.protocol import IntelligenceStage

        providers = {
            stage.value: _make_provider(
                healthy=True, provider_name=f"claude_subprocess__{stage.value}"
            )
            for stage in IntelligenceStage
        }
        registry = _make_registry_for_stages(providers)
        output = self._run_status(registry, capsys)

        lines = output.splitlines()
        data_lines = [
            l for l in lines
            if l.strip() and not l.startswith("-") and not l.startswith("Stage")
        ]
        pass_lines = [l for l in data_lines if "PASS" in l]
        assert len(pass_lines) > 0
        for line in pass_lines:
            assert line.startswith("  "), f"PASS row should start with '  ': {line!r}"


# ---------------------------------------------------------------------------
# CLI: intelligence-test
# ---------------------------------------------------------------------------

class TestIntelligenceTestCli:
    """Tests for intelligence_test_cli()."""

    def test_success_exit_0_and_output(self, capsys):
        """AC3: Successful invoke exits 0 and prints response/latency/provider/model."""
        from pipeline.cli import intelligence_test_cli

        mock_provider = _make_provider(healthy=True)
        mock_provider.invoke.return_value = "OK"
        registry = _make_simple_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=registry):
            with pytest.raises(SystemExit) as exc_info:
                intelligence_test_cli(["--stage", "scoring"])

        assert exc_info.value.code == 0

        captured = capsys.readouterr()
        assert "OK" in captured.out
        # Latency line should contain "ms"
        assert "ms" in captured.out.lower() or "Latency" in captured.out
        assert "claude_subprocess" in captured.out
        assert "haiku" in captured.out

    def test_failure_exit_1_and_error_message(self, capsys):
        """AC4: Failed invoke exits 1 and prints error message to stderr."""
        from pipeline.cli import intelligence_test_cli
        from pipeline.llm import LLMInvocationError

        mock_provider = _make_provider()
        mock_provider.invoke.side_effect = LLMInvocationError("claude CLI not reachable")
        registry = _make_simple_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=registry):
            with pytest.raises(SystemExit) as exc_info:
                intelligence_test_cli(["--stage", "scoring"])

        assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert len(captured.err) > 0, "Expected error message on stderr"

    def test_invalid_stage_exit_1_lists_valid_stages(self, capsys):
        """AC5: Unknown stage name exits 1 and prints valid stage list to stderr."""
        from pipeline.cli import intelligence_test_cli
        from pipeline.intelligence.protocol import IntelligenceStage

        registry = MagicMock()

        with patch(_REGISTRY_PATCH, return_value=registry):
            with pytest.raises(SystemExit) as exc_info:
                intelligence_test_cli(["--stage", "fake"])

        assert exc_info.value.code == 1

        captured = capsys.readouterr()
        stderr_out = captured.err
        # Error message must mention the invalid stage and list valid ones
        assert "fake" in stderr_out or "valid" in stderr_out.lower()
        for stage in IntelligenceStage:
            assert stage.value in stderr_out, f"Valid stage {stage.value!r} not listed in error"

    def test_no_cache_invoke_called_directly(self):
        """AC9: invoke() is called directly on the provider (no cache table lookup)."""
        from pipeline.cli import intelligence_test_cli

        mock_provider = _make_provider()
        mock_provider.invoke.return_value = "OK"
        registry = _make_simple_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=registry):
            with pytest.raises(SystemExit):
                intelligence_test_cli(["--stage", "scoring"])

        mock_provider.invoke.assert_called_once()
        call_prompt = mock_provider.invoke.call_args[0][0]
        assert isinstance(call_prompt, str) and len(call_prompt) > 0

    def test_missing_stage_arg_exits_nonzero(self):
        """--stage is required; omitting it causes argparse to exit non-zero."""
        from pipeline.cli import intelligence_test_cli

        with pytest.raises(SystemExit) as exc_info:
            intelligence_test_cli([])

        assert exc_info.value.code != 0


# ---------------------------------------------------------------------------
# API: GET /intelligence/status
# ---------------------------------------------------------------------------

class TestIntelligenceStatusEndpoint:
    """Tests for GET /intelligence/status."""

    @pytest.fixture(autouse=True)
    def _clean_env(self, monkeypatch):
        for key in list(os.environ):
            if key.startswith("CAREER_"):
                monkeypatch.delenv(key)

    @pytest.fixture()
    def client(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CAREER_DB_PATH", str(tmp_path / "test.db"))
        monkeypatch.setenv("CAREER_LOG_PATH", str(tmp_path / "server.log"))

        import importlib
        import server.config
        import server.main
        importlib.reload(server.config)
        importlib.reload(server.main)
        from fastapi.testclient import TestClient
        from server.main import app

        with TestClient(app) as c:
            yield c

    def test_status_endpoint_200_and_shape(self, client):
        """AC6: GET /intelligence/status returns 200 with correct JSON structure."""
        from pipeline.intelligence.protocol import IntelligenceStage

        mock_provider = _make_provider(healthy=True)
        registry = _make_simple_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=registry):
            response = client.get("/intelligence/status")

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == len(list(IntelligenceStage))

        required_keys = {"stage", "provider_name", "model_id", "healthy", "latency_ms"}
        for item in data:
            assert required_keys.issubset(item.keys()), f"Missing keys in item: {item}"

    def test_status_endpoint_contains_all_stages(self, client):
        """AC6: Response contains one entry per IntelligenceStage."""
        from pipeline.intelligence.protocol import IntelligenceStage

        mock_provider = _make_provider(healthy=True)
        registry = _make_simple_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=registry):
            response = client.get("/intelligence/status")

        assert response.status_code == 200
        data = response.json()
        returned_stages = {item["stage"] for item in data}
        expected_stages = {stage.value for stage in IntelligenceStage}
        assert returned_stages == expected_stages

    def test_status_endpoint_healthy_field_is_bool(self, client):
        """healthy field is a boolean in the response."""
        mock_provider = _make_provider(healthy=True)
        registry = _make_simple_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=registry):
            response = client.get("/intelligence/status")

        data = response.json()
        for item in data:
            assert isinstance(item["healthy"], bool)


# ---------------------------------------------------------------------------
# API: GET /intelligence/providers
# ---------------------------------------------------------------------------

class TestIntelligenceProvidersEndpoint:
    """Tests for GET /intelligence/providers."""

    @pytest.fixture(autouse=True)
    def _clean_env(self, monkeypatch):
        for key in list(os.environ):
            if key.startswith("CAREER_"):
                monkeypatch.delenv(key)

    @pytest.fixture()
    def client(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CAREER_DB_PATH", str(tmp_path / "test.db"))
        monkeypatch.setenv("CAREER_LOG_PATH", str(tmp_path / "server.log"))

        import importlib
        import server.config
        import server.main
        importlib.reload(server.config)
        importlib.reload(server.main)
        from fastapi.testclient import TestClient
        from server.main import app

        with TestClient(app) as c:
            yield c

    def test_providers_endpoint_200_and_shape(self, client):
        """AC7: GET /intelligence/providers returns 200 with provider_type and description."""
        response = client.get("/intelligence/providers")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) >= 1
        for item in data:
            assert "provider_type" in item
            assert "description" in item

    def test_providers_endpoint_lists_claude_subprocess(self, client):
        """AC7: claude_subprocess appears in providers list."""
        response = client.get("/intelligence/providers")
        assert response.status_code == 200
        data = response.json()
        provider_types = [item["provider_type"] for item in data]
        assert "claude_subprocess" in provider_types

    def test_providers_endpoint_descriptions_nonempty(self, client):
        """All provider descriptions are non-empty strings."""
        response = client.get("/intelligence/providers")
        data = response.json()
        for item in data:
            assert isinstance(item["description"], str)
            assert len(item["description"]) > 0


# ---------------------------------------------------------------------------
# pyproject.toml script registration
# ---------------------------------------------------------------------------

def test_pyproject_scripts_intelligence_status():
    """AC8: intelligence-status is registered in pyproject.toml [project.scripts]."""
    import tomllib
    from pathlib import Path

    pyproject_path = Path(__file__).parent.parent.parent / "pyproject.toml"
    with open(pyproject_path, "rb") as f:
        data = tomllib.load(f)

    scripts = data["project"]["scripts"]
    assert "intelligence-status" in scripts, "intelligence-status not found in [project.scripts]"
    assert "intelligence_status_cli" in scripts["intelligence-status"]


def test_pyproject_scripts_intelligence_test():
    """AC8: intelligence-test is registered in pyproject.toml [project.scripts]."""
    import tomllib
    from pathlib import Path

    pyproject_path = Path(__file__).parent.parent.parent / "pyproject.toml"
    with open(pyproject_path, "rb") as f:
        data = tomllib.load(f)

    scripts = data["project"]["scripts"]
    assert "intelligence-test" in scripts, "intelligence-test not found in [project.scripts]"
    assert "intelligence_test_cli" in scripts["intelligence-test"]
