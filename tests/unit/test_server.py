"""Tests for server — models, config, and API endpoints.

Covers:
  - CaptureRequest / CaptureResponse / StatusResponse Pydantic validation
  - ServerConfig defaults and env overrides
  - CORS headers for Chrome extension origins
  - POST /capture round-trip (valid + invalid)
  - GET /status health check
  - Startup migration application
  - Duplicate source_url allowed
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import uuid

import pytest
from pydantic import ValidationError


# ── Fixtures ────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Remove all CARER_* env vars so each test starts from defaults."""
    for key in list(os.environ):
        if key.startswith("CARER_"):
            monkeypatch.delenv(key)


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    """Provide a temp DB path and configure the server to use it."""
    db_file = str(tmp_path / "test.db")
    monkeypatch.setenv("CARER_DB_PATH", db_file)
    monkeypatch.setenv("CARER_LOG_PATH", str(tmp_path / "server.log"))
    return db_file


@pytest.fixture()
def client(tmp_db):
    """TestClient that triggers lifespan (runs migrations on startup)."""
    from fastapi.testclient import TestClient

    # Re-import to pick up patched env vars
    import importlib
    import server.config
    import server.main
    importlib.reload(server.config)
    importlib.reload(server.main)
    from server.main import app

    with TestClient(app) as c:
        yield c


def _valid_payload() -> dict:
    return {
        "company_name": "Acme Corp",
        "role_title": "Senior Engineer",
        "jd_text": "Build amazing things with Python and FastAPI.",
        "source_url": "https://example.com/jobs/123",
    }


# ── Unit: Pydantic Models ──────────────────────────────────────────────────

class TestCaptureRequestValidation:
    def test_valid(self):
        from server.models import CaptureRequest
        req = CaptureRequest(**_valid_payload())
        assert req.company_name == "Acme Corp"
        assert req.source == "manual"  # default

    def test_missing_jd_text(self):
        from server.models import CaptureRequest
        data = _valid_payload()
        del data["jd_text"]
        with pytest.raises(ValidationError):
            CaptureRequest(**data)

    def test_missing_multiple_fields(self):
        from server.models import CaptureRequest
        with pytest.raises(ValidationError):
            CaptureRequest()


class TestCaptureResponseModel:
    def test_fields(self):
        from server.models import CaptureResponse
        resp = CaptureResponse(application_id="abc-123", status="captured")
        assert resp.application_id == "abc-123"
        assert resp.status == "captured"


class TestStatusResponseModel:
    def test_fields(self):
        from server.models import StatusResponse
        resp = StatusResponse(
            status="ok",
            db_connected=True,
            migrations_applied=1,
            uptime_seconds=42.5,
        )
        assert resp.status == "ok"
        assert resp.db_connected is True
        assert resp.migrations_applied == 1
        assert resp.uptime_seconds == 42.5


# ── Unit: ServerConfig ──────────────────────────────────────────────────────

class TestServerConfig:
    def test_defaults(self):
        from server.config import ServerConfig
        cfg = ServerConfig()
        assert cfg.port == 8099
        assert "pipeline.db" in cfg.db_path
        assert cfg.log_path == "logs/server.log"
        assert cfg.debug is False

    def test_env_override_port(self, monkeypatch):
        monkeypatch.setenv("CARER_SERVER_PORT", "9000")
        from server.config import ServerConfig
        cfg = ServerConfig()
        assert cfg.port == 9000

    def test_env_override_db_path(self, monkeypatch):
        monkeypatch.setenv("CARER_DB_PATH", "/tmp/custom.db")
        from server.config import ServerConfig
        cfg = ServerConfig()
        assert cfg.db_path == "/tmp/custom.db"


# ── Integration: CORS ───────────────────────────────────────────────────────

class TestCORS:
    def test_allows_extension_origin(self, client):
        resp = client.options(
            "/capture",
            headers={
                "Origin": "chrome-extension://abc123",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert resp.headers.get("access-control-allow-origin") == "chrome-extension://abc123"

    def test_rejects_non_extension_origin(self, client):
        resp = client.options(
            "/capture",
            headers={
                "Origin": "https://evil.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        # Non-matching origin should not get CORS header
        assert resp.headers.get("access-control-allow-origin") is None


# ── Integration: POST /capture ──────────────────────────────────────────────

class TestPostCapture:
    def test_round_trip(self, client, tmp_db):
        resp = client.post("/capture", json=_valid_payload())
        assert resp.status_code == 201
        body = resp.json()
        assert body["status"] == "captured"
        # Verify it's a valid UUID
        uuid.UUID(body["application_id"])

        # Confirm row in DB
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT company, role_title, jd_text, status FROM applications WHERE application_id = ?",
            (body["application_id"],),
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "Acme Corp"
        assert row[1] == "Senior Engineer"
        assert row[3] == "captured"

    def test_invalid_payload_empty_body(self, client):
        resp = client.post("/capture", json={})
        assert resp.status_code == 422

    def test_invalid_payload_missing_field(self, client):
        data = _valid_payload()
        del data["company_name"]
        resp = client.post("/capture", json=data)
        assert resp.status_code == 422

    def test_duplicate_source_url_allowed(self, client):
        resp1 = client.post("/capture", json=_valid_payload())
        resp2 = client.post("/capture", json=_valid_payload())
        assert resp1.status_code == 201
        assert resp2.status_code == 201
        assert resp1.json()["application_id"] != resp2.json()["application_id"]


# ── Integration: GET /status ────────────────────────────────────────────────

class TestGetStatus:
    def test_healthy(self, client):
        resp = client.get("/status")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["db_connected"] is True
        assert body["uptime_seconds"] >= 0

    def test_migrations_applied(self, client):
        resp = client.get("/status")
        body = resp.json()
        assert body["migrations_applied"] >= 1


# ── Integration: Startup runs migrations ────────────────────────────────────

class TestStartup:
    def test_startup_runs_migrations(self, tmp_db, client):
        """After startup with a fresh DB, the applications table should exist."""
        conn = sqlite3.connect(tmp_db)
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='applications'"
        ).fetchall()
        conn.close()
        assert len(tables) == 1
