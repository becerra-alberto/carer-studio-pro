"""E2E tests for the intelligence framework API endpoints.

Tests GET /intelligence/status and GET /intelligence/providers against a real
running FastAPI server subprocess. These endpoints read provider configuration
and run health checks — no database seeding is required.

The server is started as a subprocess with an isolated temp SQLite DB. Both
endpoints are config-driven: /intelligence/providers reads a static catalog
and /intelligence/status probes provider health for each pipeline stage.

Health check mocking: GET /intelligence/status calls provider.health_check()
which normally runs `claude --version`. The endpoint catches all exceptions and
returns healthy=False on failure — it always returns HTTP 200 regardless. The
tests assert field presence and types (healthy is a bool), not that healthy is
True. CAREER_TEST_MODE=1 is passed to the server env for forward compatibility
with the MockProvider mechanism established in Story 5.2.

Story 5.3 — AC1 through AC5.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from pipeline.db.migrator import run_migrations

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Port distinct from Phase 2 (18100) and Phase 3 (18101) e2e tests.
TEST_PORT = 18102
BASE_URL = f"http://localhost:{TEST_PORT}"

# Project root — tests/e2e/test_intelligence_api.py → ../../..
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATIONS_DIR = PROJECT_ROOT / "db" / "migrations"

# Required fields on each stage entry from GET /intelligence/status.
# Field names match IntelligenceStageStatus in server/models.py.
_REQUIRED_STAGE_FIELDS: dict[str, type] = {
    "stage": str,
    "provider_name": str,
    "model_id": str,
    "healthy": bool,
}

# Required fields on each provider entry from GET /intelligence/providers.
# Field names match IntelligenceProviderInfo in server/models.py.
_REQUIRED_PROVIDER_FIELDS: dict[str, type] = {
    "provider_type": str,
    "description": str,
}


# ---------------------------------------------------------------------------
# Server lifecycle helpers
# ---------------------------------------------------------------------------


def _wait_for_health(url: str, timeout_sec: float = 15.0) -> None:
    """Poll *url* until it returns HTTP 200 or raises on timeout."""
    deadline = time.time() + timeout_sec
    delay = 0.1
    last_exc: Exception | None = None
    while time.time() < deadline:
        try:
            resp = httpx.get(url, timeout=2.0)
            if resp.status_code == 200:
                return
        except Exception as exc:
            last_exc = exc
        time.sleep(delay)
        delay = min(delay * 2, 2.0)
    raise RuntimeError(
        f"Server did not become healthy at {url} within {timeout_sec}s. "
        f"Last error: {last_exc}"
    )


# ---------------------------------------------------------------------------
# Session-scoped fixture: server subprocess + isolated DB
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def intelligence_server(tmp_path_factory):
    """Spawn the FastAPI server with an isolated temp DB for intelligence tests.

    No DB seeding is needed — both endpoints are config-driven, not data-driven.
    Sets CAREER_TEST_MODE=1 for forward compatibility with the MockProvider
    mechanism so that if the server supports it, health checks return True
    without invoking `claude --version`.

    Yields base_url (str).
    Tears down the server process after all tests complete.
    """
    tmp = tmp_path_factory.mktemp("e2e_intelligence")
    db_path = str(tmp / "test_intelligence.db")
    log_path = str(tmp / "server.log")

    # Apply all DB migrations to the temp DB before starting the server.
    run_migrations(db_path, MIGRATIONS_DIR)

    env = {
        **os.environ,
        "CAREER_DB_PATH": db_path,
        "CAREER_SERVER_PORT": str(TEST_PORT),
        "CAREER_LOG_PATH": log_path,
        # Forward-compatible: if Story 5.2 MockProvider mechanism exists, the
        # server will register a mock provider whose health_check() returns True
        # without calling claude --version. If not yet implemented, the server
        # ignores this var and health_check() may return False — tests still pass
        # because assertions only check field presence and type, not healthy=True.
        "CAREER_TEST_MODE": "1",
    }

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "server.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(TEST_PORT),
        ],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        _wait_for_health(f"http://localhost:{TEST_PORT}/status")
        yield BASE_URL
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


# ---------------------------------------------------------------------------
# AC1: GET /intelligence/status returns 200
# ---------------------------------------------------------------------------


def test_intelligence_status_returns_200(intelligence_server):
    """AC1: GET /intelligence/status → HTTP 200."""
    resp = httpx.get(f"{intelligence_server}/intelligence/status", timeout=10.0)
    assert resp.status_code == 200, (
        f"Expected 200, got {resp.status_code}: {resp.text}"
    )


# ---------------------------------------------------------------------------
# AC2: GET /intelligence/status response schema
# ---------------------------------------------------------------------------


def test_intelligence_status_schema(intelligence_server):
    """AC2: GET /intelligence/status → each stage entry has required fields with correct types."""
    resp = httpx.get(f"{intelligence_server}/intelligence/status", timeout=10.0)
    assert resp.status_code == 200

    body = resp.json()
    assert isinstance(body, list), f"Expected list response, got {type(body).__name__}"
    assert len(body) > 0, "Expected at least one stage in status response"

    for entry in body:
        for field, expected_type in _REQUIRED_STAGE_FIELDS.items():
            assert field in entry, (
                f"Stage entry missing required field {field!r}. Entry: {entry}"
            )
            value = entry[field]
            assert isinstance(value, expected_type), (
                f"Field {field!r} expected {expected_type.__name__}, "
                f"got {type(value).__name__}: {value!r}"
            )

        # latency_ms is optional — if present must be a number or null
        if "latency_ms" in entry and entry["latency_ms"] is not None:
            assert isinstance(entry["latency_ms"], (int, float)), (
                f"latency_ms must be numeric, got {type(entry['latency_ms']).__name__}"
            )

        # stage value must be a non-empty string
        assert entry["stage"], "stage field must be non-empty"

        # provider_name must be a non-empty string
        assert entry["provider_name"], "provider_name field must be non-empty"


# ---------------------------------------------------------------------------
# AC3: GET /intelligence/providers returns 200
# ---------------------------------------------------------------------------


def test_intelligence_providers_returns_200(intelligence_server):
    """AC3: GET /intelligence/providers → HTTP 200."""
    resp = httpx.get(f"{intelligence_server}/intelligence/providers", timeout=10.0)
    assert resp.status_code == 200, (
        f"Expected 200, got {resp.status_code}: {resp.text}"
    )


# ---------------------------------------------------------------------------
# AC4: GET /intelligence/providers list is non-empty
# ---------------------------------------------------------------------------


def test_intelligence_providers_non_empty(intelligence_server):
    """AC4: GET /intelligence/providers → at least one provider entry."""
    resp = httpx.get(f"{intelligence_server}/intelligence/providers", timeout=10.0)
    assert resp.status_code == 200

    body = resp.json()
    assert isinstance(body, list), f"Expected list response, got {type(body).__name__}"
    assert len(body) >= 1, (
        f"Expected at least 1 provider in the list, got {len(body)}"
    )


# ---------------------------------------------------------------------------
# AC5: Both endpoints return valid JSON with Content-Type: application/json
# ---------------------------------------------------------------------------


def test_intelligence_providers_schema(intelligence_server):
    """AC5 + providers schema: GET /intelligence/providers → valid JSON, each entry has required fields."""
    resp = httpx.get(f"{intelligence_server}/intelligence/providers", timeout=10.0)
    assert resp.status_code == 200

    # Validate Content-Type header
    content_type = resp.headers.get("content-type", "")
    assert "application/json" in content_type, (
        f"Expected application/json Content-Type, got: {content_type!r}"
    )

    body = resp.json()
    assert isinstance(body, list)

    for entry in body:
        for field, expected_type in _REQUIRED_PROVIDER_FIELDS.items():
            assert field in entry, (
                f"Provider entry missing required field {field!r}. Entry: {entry}"
            )
            value = entry[field]
            assert isinstance(value, expected_type), (
                f"Field {field!r} expected {expected_type.__name__}, "
                f"got {type(value).__name__}: {value!r}"
            )
            # Both fields must be non-empty strings
            assert value, f"Field {field!r} must be non-empty"


def test_intelligence_status_content_type(intelligence_server):
    """AC5: GET /intelligence/status returns Content-Type: application/json."""
    resp = httpx.get(f"{intelligence_server}/intelligence/status", timeout=10.0)
    assert resp.status_code == 200

    content_type = resp.headers.get("content-type", "")
    assert "application/json" in content_type, (
        f"Expected application/json Content-Type, got: {content_type!r}"
    )

    # Verify it parses as valid JSON without errors
    body = resp.json()
    assert body is not None
