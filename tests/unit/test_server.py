"""Tests for server — models, config, and API endpoints.

Covers:
  - CaptureRequest / CaptureResponse / StatusResponse Pydantic validation
  - ServerConfig defaults and env overrides
  - CORS headers for Chrome extension origins
  - POST /capture round-trip (valid + invalid)
  - POST /capture with enhanced job metadata fields
  - GET /status health check
  - Startup migration application
  - Duplicate source_url allowed
"""

from __future__ import annotations

import os
import sqlite3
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
        "company": "Acme Corp",
        "job_title": "Senior Engineer",
        "description": "Build amazing things with Python and FastAPI.",
        "source_url": "https://example.com/jobs/123",
    }


def _full_payload() -> dict:
    """Payload with all enhanced metadata fields populated."""
    return {
        "company": "Together AI",
        "job_title": "Software Engineer (ML Platform)",
        "description": "Build ML platform infrastructure for inference at scale.",
        "source_url": "https://www.linkedin.com/jobs/search/?currentJobId=4326286114",
        "location": "Amsterdam, North Holland, Netherlands",
        "linkedin_job_id": "4326286114",
        "work_arrangement": "On-site",
        "employment_type": "Full-time",
        "seniority_level": "Mid-Senior level",
        "captured_at": "2026-02-21T12:00:00Z",
    }


# ── Unit: Pydantic Models ──────────────────────────────────────────────────

class TestCaptureRequestValidation:
    def test_valid(self):
        from server.models import CaptureRequest
        req = CaptureRequest(**_valid_payload())
        assert req.company == "Acme Corp"

    def test_missing_description(self):
        # description is optional — omitting it should default to None
        from server.models import CaptureRequest
        data = _valid_payload()
        del data["description"]
        req = CaptureRequest(**data)
        assert req.description is None

    def test_missing_multiple_fields(self):
        from server.models import CaptureRequest
        with pytest.raises(ValidationError):
            CaptureRequest()

    def test_optional_metadata_fields_default_none(self):
        from server.models import CaptureRequest
        req = CaptureRequest(**_valid_payload())
        assert req.linkedin_job_id is None
        assert req.work_arrangement is None
        assert req.employment_type is None
        assert req.seniority_level is None

    def test_all_metadata_fields_accepted(self):
        from server.models import CaptureRequest
        req = CaptureRequest(**_full_payload())
        assert req.linkedin_job_id == "4326286114"
        assert req.work_arrangement == "On-site"
        assert req.employment_type == "Full-time"
        assert req.seniority_level == "Mid-Senior level"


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

        # Confirm row in DB with new column names
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT company, job_title, description, status FROM applications WHERE application_id = ?",
            (body["application_id"],),
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "Acme Corp"
        assert row[1] == "Senior Engineer"
        assert row[2] == "Build amazing things with Python and FastAPI."
        assert row[3] == "captured"

    def test_round_trip_with_metadata(self, client, tmp_db):
        """POST /capture with all enhanced metadata fields stores them in DB."""
        payload = _full_payload()
        resp = client.post("/capture", json=payload)
        assert resp.status_code == 201
        body = resp.json()

        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            """SELECT company, job_title, description, location,
                      linkedin_job_id, work_arrangement, employment_type, seniority_level, status
               FROM applications WHERE application_id = ?""",
            (body["application_id"],),
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "Together AI"
        assert row[1] == "Software Engineer (ML Platform)"
        assert row[2] == "Build ML platform infrastructure for inference at scale."
        assert row[3] == "Amsterdam, North Holland, Netherlands"
        assert row[4] == "4326286114"
        assert row[5] == "On-site"
        assert row[6] == "Full-time"
        assert row[7] == "Mid-Senior level"
        assert row[8] == "captured"

    def test_round_trip_without_metadata(self, client, tmp_db):
        """POST /capture without metadata fields stores NULLs for optional columns."""
        resp = client.post("/capture", json=_valid_payload())
        assert resp.status_code == 201
        body = resp.json()

        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT linkedin_job_id, work_arrangement, employment_type, seniority_level FROM applications WHERE application_id = ?",
            (body["application_id"],),
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] is None  # linkedin_job_id
        assert row[1] is None  # work_arrangement
        assert row[2] is None  # employment_type
        assert row[3] is None  # seniority_level

    def test_source_auto_detection_linkedin(self, client, tmp_db):
        """Source is auto-detected as 'linkedin' from source_url."""
        payload = _full_payload()
        resp = client.post("/capture", json=payload)
        body = resp.json()

        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT source FROM applications WHERE application_id = ?",
            (body["application_id"],),
        ).fetchone()
        conn.close()
        assert row[0] == "linkedin"

    def test_source_auto_detection_manual(self, client, tmp_db):
        """Source is auto-detected as 'manual' for non-LinkedIn URLs."""
        resp = client.post("/capture", json=_valid_payload())
        body = resp.json()

        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT source FROM applications WHERE application_id = ?",
            (body["application_id"],),
        ).fetchone()
        conn.close()
        assert row[0] == "manual"

    def test_invalid_payload_empty_body(self, client):
        resp = client.post("/capture", json={})
        assert resp.status_code == 422

    def test_invalid_payload_missing_field(self, client):
        data = _valid_payload()
        del data["company"]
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

    def test_new_columns_exist(self, tmp_db, client):
        """Migration 003 should add the enhanced metadata columns."""
        conn = sqlite3.connect(tmp_db)
        cols = conn.execute("PRAGMA table_info(applications)").fetchall()
        conn.close()
        col_names = [c[1] for c in cols]
        assert "job_title" in col_names
        assert "description" in col_names
        assert "linkedin_job_id" in col_names
        assert "work_arrangement" in col_names
        assert "employment_type" in col_names
        assert "seniority_level" in col_names
        # Old column names should NOT exist
        assert "role_title" not in col_names
        assert "jd_text" not in col_names
