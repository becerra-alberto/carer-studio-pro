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

import hashlib
import json
import os
import sqlite3
import time
import uuid
from typing import Any, Optional
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from pipeline.llm import LLMInvocationError


# ── Fixtures ────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Remove all CAREER_* env vars so each test starts from defaults."""
    for key in list(os.environ):
        if key.startswith("CAREER_"):
            monkeypatch.delenv(key)


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    """Provide a temp DB path and configure the server to use it."""
    db_file = str(tmp_path / "test.db")
    monkeypatch.setenv("CAREER_DB_PATH", db_file)
    monkeypatch.setenv("CAREER_LOG_PATH", str(tmp_path / "server.log"))
    return db_file


@pytest.fixture()
def client(tmp_db):
    """TestClient that triggers lifespan (runs migrations on startup)."""
    from fastapi.testclient import TestClient

    # Re-import to pick up patched env vars
    import importlib
    import server.config
    import server.deps
    import server.main
    importlib.reload(server.config)
    importlib.reload(server.deps)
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
        monkeypatch.setenv("CAREER_SERVER_PORT", "9000")
        from server.config import ServerConfig
        cfg = ServerConfig()
        assert cfg.port == 9000

    def test_env_override_db_path(self, monkeypatch):
        monkeypatch.setenv("CAREER_DB_PATH", "/tmp/custom.db")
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


# ── Helpers for /analyze and /analysis tests ────────────────────────────────

def _insert_application(db_path: str, application_id: str, description: str = "Build great things.") -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO applications
               (application_id, source, source_url, captured_at,
                company, job_title, description, status)
           VALUES (?, 'linkedin', 'https://example.com/jobs/1', '2026-02-22T10:00:00Z',
                   'Acme Corp', 'Senior Engineer', ?, 'captured')""",
        (application_id, description),
    )
    conn.commit()
    conn.close()


def _insert_analysis(db_path: str, application_id: str, status: str = "draft") -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO application_analysis
               (application_id, role_archetype, seniority_level, status,
                rubric, must_haves, nice_to_haves, keywords,
                company_context, role_summary, analysis_version,
                created_at, updated_at)
           VALUES (?, 'engineering', 'senior', ?,
                   '{"keyword_coverage":0.4,"domain_fit":0.3,"impact":0.2,"leadership":0.1}',
                   '["Python","distributed systems"]',
                   '["Go"]',
                   '["Python","microservices"]',
                   'Fintech startup', 'Build payment APIs',
                   '{}',
                   '2026-02-22T10:00:00Z', '2026-02-22T10:00:00Z')""",
        (application_id, status),
    )
    conn.commit()
    conn.close()


def _valid_analyze_result(application_id: str) -> dict[str, Any]:
    now = "2026-02-22T10:00:00Z"
    return {
        "application_id": application_id,
        "role_archetype": "engineering",
        "seniority_level": "senior",
        "status": "draft",
        "rubric": {"keyword_coverage": 0.4, "domain_fit": 0.3, "impact": 0.2, "leadership": 0.1},
        "must_haves": ["Python", "distributed systems"],
        "nice_to_haves": ["Go"],
        "keywords": ["Python", "microservices"],
        "company_context": "Fintech startup",
        "role_summary": "Build payment APIs",
        "analysis_version": "a" * 64,
        "created_at": now,
        "updated_at": now,
    }


def _make_fake_analyze_jd(db_path: str, application_id: str):
    """Return a side_effect function that writes a draft record to DB then returns the result dict."""
    def fake(conn, aid, **kwargs):
        _insert_analysis(db_path, aid, status="draft")
        return _valid_analyze_result(aid)
    return fake


# ── Unit: AnalyzeRequest model ───────────────────────────────────────────────

class TestAnalyzeRequestModelValidation:
    def test_valid_application_id(self):
        from server.models import AnalyzeRequest
        req = AnalyzeRequest(application_id="some-uuid-value")
        assert req.application_id == "some-uuid-value"

    def test_empty_application_id_rejected(self):
        from server.models import AnalyzeRequest
        with pytest.raises(ValidationError):
            AnalyzeRequest(application_id="")

    def test_missing_application_id_rejected(self):
        from server.models import AnalyzeRequest
        with pytest.raises(ValidationError):
            AnalyzeRequest()


# ── Unit: ApplicationAnalysisResponse model ──────────────────────────────────

class TestAnalysisResponseModelFields:
    def test_all_fields_serialized_correctly(self):
        from server.models import ApplicationAnalysisResponse
        app_id = str(uuid.uuid4())
        resp = ApplicationAnalysisResponse(
            application_id=app_id,
            role_archetype="engineering",
            seniority_level="senior",
            status="confirmed",
            rubric={"keyword_coverage": 0.4, "domain_fit": 0.3, "impact": 0.2, "leadership": 0.1},
            must_haves=["Python", "distributed systems"],
            nice_to_haves=["Go"],
            keywords=["Python", "microservices"],
            company_context="Fintech startup",
            role_summary="Build payment APIs",
            analysis_version="a" * 64,
            created_at="2026-02-22T10:00:00Z",
            updated_at="2026-02-22T10:00:00Z",
        )
        data = resp.model_dump()
        assert data["application_id"] == app_id
        assert data["status"] == "confirmed"
        assert data["rubric"]["keyword_coverage"] == 0.4
        assert data["must_haves"] == ["Python", "distributed systems"]
        assert data["role_archetype"] == "engineering"


# ── Integration: POST /analyze ───────────────────────────────────────────────

class TestPostAnalyze:
    def test_post_analyze_valid(self, client, tmp_db):
        """Valid application → 200, status='confirmed', record in DB."""
        app_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)

        with patch("server.routers.applications.analyze_jd", side_effect=_make_fake_analyze_jd(tmp_db, app_id)):
            resp = client.post("/analyze", json={"application_id": app_id})

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "confirmed"
        assert body["application_id"] == app_id
        assert body["role_archetype"] == "engineering"
        assert "must_haves" in body

        # Verify DB record is confirmed
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT status FROM application_analysis WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "confirmed"

    def test_post_analyze_404(self, client):
        """Non-existent application_id → 404."""
        resp = client.post("/analyze", json={"application_id": str(uuid.uuid4())})
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Application not found"

    def test_post_analyze_409_existing(self, client, tmp_db):
        """Existing analysis record → 409."""
        app_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        _insert_analysis(tmp_db, app_id, status="confirmed")

        resp = client.post("/analyze", json={"application_id": app_id})
        assert resp.status_code == 409
        assert "Analysis already exists" in resp.json()["detail"]

    def test_post_analyze_500_llm_failure(self, client, tmp_db):
        """LLMInvocationError from analyze_jd → 500, no DB record written."""
        app_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)

        with patch("server.routers.applications.analyze_jd", side_effect=LLMInvocationError("subprocess failed")):
            resp = client.post("/analyze", json={"application_id": app_id})

        assert resp.status_code == 500
        assert "Analysis failed" in resp.json()["detail"]

        # No analysis record in DB
        conn = sqlite3.connect(tmp_db)
        count = conn.execute("SELECT COUNT(*) FROM application_analysis").fetchone()[0]
        conn.close()
        assert count == 0


# ── Integration: GET /analysis/{application_id} ──────────────────────────────

class TestGetAnalysis:
    def test_get_analysis_existing(self, client, tmp_db):
        """Existing analysis record → 200 with correct fields."""
        app_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        _insert_analysis(tmp_db, app_id, status="confirmed")

        resp = client.get(f"/analysis/{app_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["application_id"] == app_id
        assert body["status"] == "confirmed"
        assert body["role_archetype"] == "engineering"
        assert body["seniority_level"] == "senior"
        assert isinstance(body["rubric"], dict)
        assert isinstance(body["must_haves"], list)
        assert isinstance(body["keywords"], list)

    def test_get_analysis_404(self, client):
        """Non-existent application_id → 404."""
        fake_id = str(uuid.uuid4())
        resp = client.get(f"/analysis/{fake_id}")
        assert resp.status_code == 404
        assert fake_id in resp.json()["detail"]


# ── Helpers for /runs tests ──────────────────────────────────────────────────

def _insert_run(
    db_path: str,
    run_id: str,
    application_id: str,
    status: str = "success",
    started_at: str = "2026-02-22T14:30:00Z",
    ended_at: Optional[str] = "2026-02-22T14:32:15Z",
    pipeline_version: str = "abc123",
    failure_reason: Optional[str] = None,
    timing_breakdown: str = "{}",
    template_versions: str = "{}",
    prompt_versions: str = "{}",
    model_versions: str = "{}",
    hitl_overrides: str = "{}",
) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO runs
               (run_id, application_id, status, started_at, ended_at,
                pipeline_version, template_versions, prompt_versions, model_versions,
                failure_reason, hitl_overrides, timing_breakdown)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            run_id, application_id, status, started_at, ended_at,
            pipeline_version, template_versions, prompt_versions, model_versions,
            failure_reason, hitl_overrides, timing_breakdown,
        ),
    )
    conn.commit()
    conn.close()


def _insert_run_outputs(
    db_path: str,
    run_id: str,
    resume_pdf_path: Optional[str] = None,
    cover_letter_pdf_path: Optional[str] = None,
    delivery_directory: Optional[str] = None,
) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO run_outputs
               (run_id, resume_pdf_path, cover_letter_pdf_path, delivery_directory)
           VALUES (?, ?, ?, ?)""",
        (run_id, resume_pdf_path, cover_letter_pdf_path, delivery_directory),
    )
    conn.commit()
    conn.close()


def _insert_run_selection(
    db_path: str,
    run_id: str,
    atom_id: str,
    rank_score: float = 0.94,
    rank_position: int = 1,
    reason_codes: str = "[]",
    keywords_covered: str = "[]",
) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO run_selections
               (run_id, atom_id, rank_score, rank_position, reason_codes, keywords_covered)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (run_id, atom_id, rank_score, rank_position, reason_codes, keywords_covered),
    )
    conn.commit()
    conn.close()


# ── Integration: GET /runs ───────────────────────────────────────────────────

class TestGetRuns:
    def test_get_runs_returns_list(self, client, tmp_db):
        """Insert 3 runs. Call GET /runs. Assert 200, 3 items, total=3."""
        app_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        for _ in range(3):
            _insert_run(tmp_db, str(uuid.uuid4()), app_id)

        resp = client.get("/runs")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 3
        assert len(body["runs"]) == 3

    def test_get_runs_filter_status(self, client, tmp_db):
        """Insert mixed status runs. Filter by failed. Assert only failed returned."""
        app_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        _insert_run(tmp_db, str(uuid.uuid4()), app_id, status="success",
                    started_at="2026-02-22T10:00:00Z")
        _insert_run(tmp_db, str(uuid.uuid4()), app_id, status="failed",
                    started_at="2026-02-22T11:00:00Z")
        _insert_run(tmp_db, str(uuid.uuid4()), app_id, status="failed",
                    started_at="2026-02-22T12:00:00Z")

        resp = client.get("/runs?status=failed")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 2
        assert all(r["status"] == "failed" for r in body["runs"])

    def test_get_runs_filter_application_id(self, client, tmp_db):
        """Insert runs for 2 applications. Filter by one. Assert only matching."""
        app_id1 = str(uuid.uuid4())
        app_id2 = str(uuid.uuid4())
        _insert_application(tmp_db, app_id1)
        _insert_application(tmp_db, app_id2, description="Different job.")
        _insert_run(tmp_db, str(uuid.uuid4()), app_id1)
        _insert_run(tmp_db, str(uuid.uuid4()), app_id2)

        resp = client.get(f"/runs?application_id={app_id1}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["runs"][0]["application_id"] == app_id1

    def test_get_runs_limit(self, client, tmp_db):
        """Insert 5 runs. Call with limit=2. Assert 2 returned."""
        app_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        for i in range(5):
            _insert_run(tmp_db, str(uuid.uuid4()), app_id,
                        started_at=f"2026-02-22T{10+i:02d}:00:00Z")

        resp = client.get("/runs?limit=2")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["runs"]) == 2

    def test_get_runs_max_limit_enforced(self, client, tmp_db):
        """Call with limit=200. Assert at most 100 runs returned (capped)."""
        app_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        for i in range(5):
            _insert_run(tmp_db, str(uuid.uuid4()), app_id,
                        started_at=f"2026-02-22T{10+i:02d}:00:00Z")

        resp = client.get("/runs?limit=200")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["runs"]) <= 100

    def test_get_runs_empty(self, client, tmp_db):
        """Empty runs table. Assert 200, runs=[], total=0."""
        resp = client.get("/runs")
        assert resp.status_code == 200
        body = resp.json()
        assert body["runs"] == []
        assert body["total"] == 0

    def test_get_runs_ordered_by_started_at_desc(self, client, tmp_db):
        """Insert runs with different timestamps. Assert first has latest started_at."""
        app_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        _insert_run(tmp_db, str(uuid.uuid4()), app_id, started_at="2026-02-22T10:00:00Z")
        _insert_run(tmp_db, str(uuid.uuid4()), app_id, started_at="2026-02-22T12:00:00Z")
        _insert_run(tmp_db, str(uuid.uuid4()), app_id, started_at="2026-02-22T11:00:00Z")

        resp = client.get("/runs")
        assert resp.status_code == 200
        body = resp.json()
        assert body["runs"][0]["started_at"] == "2026-02-22T12:00:00Z"


# ── Integration: GET /runs/{run_id} ─────────────────────────────────────────

class TestGetRunDetail:
    def test_get_run_detail_full(self, client, tmp_db):
        """Insert complete run with selection and outputs. Assert all fields present."""
        app_id = str(uuid.uuid4())
        run_id = str(uuid.uuid4())
        atom_id = str(uuid.uuid4())

        _insert_application(tmp_db, app_id)
        _insert_run(tmp_db, run_id, app_id, status="success")
        _insert_run_outputs(
            tmp_db, run_id,
            resume_pdf_path="/path/to/resume.pdf",
            cover_letter_pdf_path="/path/to/cover.pdf",
            delivery_directory="/path/to/dir",
        )
        _insert_run_selection(tmp_db, run_id, atom_id, rank_score=0.94, rank_position=1)

        resp = client.get(f"/runs/{run_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["run_id"] == run_id
        assert body["application_id"] == app_id
        assert body["company"] == "Acme Corp"
        assert body["status"] == "success"
        assert len(body["selection"]) == 1
        assert body["selection"][0]["atom_id"] == atom_id
        assert body["selection"][0]["rank_score"] == 0.94
        assert body["selection"][0]["rank_position"] == 1
        assert body["outputs"]["resume_pdf_path"] == "/path/to/resume.pdf"
        assert body["outputs"]["cover_letter_pdf_path"] == "/path/to/cover.pdf"

    def test_get_run_detail_404(self, client):
        """Non-existent run_id. Assert 404."""
        resp = client.get(f"/runs/{str(uuid.uuid4())}")
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Run not found"

    def test_get_run_detail_json_columns_parsed(self, client, tmp_db):
        """Insert run with JSON string in timing_breakdown. Assert parsed as dict."""
        app_id = str(uuid.uuid4())
        run_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        _insert_run(
            tmp_db, run_id, app_id,
            timing_breakdown='{"retrieval": 1.2, "composition": 2.5}',
        )

        resp = client.get(f"/runs/{run_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body["timing_breakdown"], dict)
        assert body["timing_breakdown"]["retrieval"] == 1.2

    def test_get_run_detail_failed_includes_reason(self, client, tmp_db):
        """Insert failed run with failure_reason. Assert in response."""
        app_id = str(uuid.uuid4())
        run_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        _insert_run(tmp_db, run_id, app_id, status="failed", failure_reason="LLM timeout")

        resp = client.get(f"/runs/{run_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["failure_reason"] == "LLM timeout"


# ── Integration: POST /runs/{run_id}/abort ───────────────────────────────────

class TestAbortRun:
    def test_abort_run_success(self, client, tmp_db):
        """In-progress run. Abort. Assert 200, status=aborted, DB updated."""
        app_id = str(uuid.uuid4())
        run_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        _insert_run(tmp_db, run_id, app_id, status="in_progress", ended_at=None)

        resp = client.post(f"/runs/{run_id}/abort")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "aborted"
        assert body["run_id"] == run_id

        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT status, ended_at FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        conn.close()
        assert row[0] == "aborted"
        assert row[1] is not None

    def test_abort_run_not_in_progress(self, client, tmp_db):
        """Success run. Abort. Assert 409 with current status in detail."""
        app_id = str(uuid.uuid4())
        run_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        _insert_run(tmp_db, run_id, app_id, status="success")

        resp = client.post(f"/runs/{run_id}/abort")
        assert resp.status_code == 409
        assert "success" in resp.json()["detail"]

    def test_abort_run_404(self, client):
        """Non-existent run_id. Assert 404."""
        resp = client.post(f"/runs/{str(uuid.uuid4())}/abort")
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Run not found"


# ── Pydantic response model validation ──────────────────────────────────────

class TestResponseModelsValidate:
    def test_response_models_validate(self, client, tmp_db):
        """For each endpoint, validate raw JSON response against Pydantic model."""
        from server.models import RunListResponse, RunDetailResponse, RunAbortResponse

        app_id = str(uuid.uuid4())
        run_id = str(uuid.uuid4())
        _insert_application(tmp_db, app_id)
        _insert_run(tmp_db, run_id, app_id, status="in_progress", ended_at=None)

        # GET /runs
        resp = client.get("/runs")
        assert resp.status_code == 200
        RunListResponse(**resp.json())

        # GET /runs/{run_id}
        resp = client.get(f"/runs/{run_id}")
        assert resp.status_code == 200
        RunDetailResponse(**resp.json())

        # POST /runs/{run_id}/abort
        resp = client.post(f"/runs/{run_id}/abort")
        assert resp.status_code == 200
        RunAbortResponse(**resp.json())


# ── Helpers for background tasks and embeddings tests ─────────────────────

def _insert_atom(
    db_path: str,
    atom_id: str,
    text_canonical: str = "Led migration of payment service to microservices architecture.",
    review_status: str = "accepted",
) -> None:
    """Insert an atom row into the atoms table."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(
        """INSERT INTO atoms
               (atom_id, atom_type, text_canonical, review_status,
                created_at, updated_at)
           VALUES (?, 'achievement', ?, ?,
                   '2026-02-22T10:00:00Z', '2026-02-22T10:00:00Z')""",
        (atom_id, text_canonical, review_status),
    )
    conn.commit()
    conn.close()


def _insert_embedding(
    db_path: str,
    atom_id: str,
    text_canonical_hash: str,
    generated_at: str = "2026-02-22T10:00:00Z",
) -> None:
    """Insert an atom_embeddings row."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(
        """INSERT INTO atom_embeddings
               (embedding_id, atom_id, embedding, text_canonical_hash, model_version, generated_at)
           VALUES (?, ?, ?, ?, 'all-MiniLM-L6-v2', ?)""",
        (str(uuid.uuid4()), atom_id, b'\x00' * 1536, text_canonical_hash, generated_at),
    )
    conn.commit()
    conn.close()


def _insert_background_task(
    db_path: str,
    task_id: str,
    task_type: str = "build_embeddings",
    status: str = "pending",
    started_at: str = "2026-02-22T10:00:00Z",
    completed_at: Optional[str] = None,
    result_json: Optional[str] = None,
    params_json: Optional[str] = None,
) -> None:
    """Insert a background_tasks row directly."""
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO background_tasks
               (task_id, task_type, status, started_at, completed_at, result_json, params_json)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (task_id, task_type, status, started_at, completed_at, result_json, params_json),
    )
    conn.commit()
    conn.close()


# ── Unit: server/tasks.py helpers ─────────────────────────────────────────

class TestCreateTask:
    def test_create_task(self, tmp_db, client):
        """Call create_task, assert row exists with status='pending' and valid UUID."""
        from server.tasks import create_task as ct
        conn = sqlite3.connect(tmp_db)
        conn.execute("PRAGMA foreign_keys = ON")
        task_id = ct(conn, "build_embeddings", {})
        conn.close()

        # Validate UUID format
        uuid.UUID(task_id)

        # Check DB row
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT task_id, task_type, status, started_at FROM background_tasks WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == task_id
        assert row[1] == "build_embeddings"
        assert row[2] == "pending"
        assert row[3] is not None  # started_at set


class TestUpdateTaskStatus:
    def test_update_to_completed(self, tmp_db, client):
        """Create a task, update to completed with result, assert DB reflects it."""
        from server.tasks import create_task as ct, update_task_status as uts
        conn = sqlite3.connect(tmp_db)
        conn.execute("PRAGMA foreign_keys = ON")
        task_id = ct(conn, "build_embeddings", {})
        uts(conn, task_id, "completed", {"result": "ok"})
        conn.close()

        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT status, result_json, completed_at FROM background_tasks WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        conn.close()
        assert row[0] == "completed"
        assert json.loads(row[1]) == {"result": "ok"}
        assert row[2] is not None  # completed_at set


class TestGetTask:
    def test_get_task_existing(self, tmp_db, client):
        """Create a task, get_task returns matching dict."""
        from server.tasks import create_task as ct, get_task as gt
        conn = sqlite3.connect(tmp_db)
        conn.execute("PRAGMA foreign_keys = ON")
        task_id = ct(conn, "build_embeddings", {"rebuild_all": False})
        result = gt(conn, task_id)
        conn.close()

        assert result is not None
        assert result["task_id"] == task_id
        assert result["task_type"] == "build_embeddings"
        assert result["status"] == "pending"
        assert result["params_json"] == {"rebuild_all": False}

    def test_get_task_missing(self, tmp_db, client):
        """get_task for nonexistent ID returns None."""
        from server.tasks import get_task as gt
        conn = sqlite3.connect(tmp_db)
        conn.execute("PRAGMA foreign_keys = ON")
        result = gt(conn, "nonexistent")
        conn.close()
        assert result is None


# ── Integration: POST /embeddings/build ───────────────────────────────────

class TestPostEmbeddingsBuild:
    def test_build_endpoint_returns_task_id(self, client, tmp_db):
        """POST /embeddings/build returns 202 with task_id and status='pending'."""
        with patch("server.routers.system.build_embeddings", return_value={"total_atoms": 0, "new": 0, "refreshed": 0, "skipped": 0}):
            resp = client.post("/embeddings/build")

        assert resp.status_code == 202
        body = resp.json()
        assert "task_id" in body
        uuid.UUID(body["task_id"])  # valid UUID
        assert body["status"] == "pending"

        # Verify DB row exists
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT task_type, status FROM background_tasks WHERE task_id = ?",
            (body["task_id"],),
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "build_embeddings"

    def test_build_endpoint_empty_body(self, client, tmp_db):
        """POST /embeddings/build with empty JSON body works."""
        with patch("server.routers.system.build_embeddings", return_value={"total_atoms": 0, "new": 0, "refreshed": 0, "skipped": 0}):
            resp = client.post("/embeddings/build", json={})

        assert resp.status_code == 202


# ── Integration: GET /embeddings/status ───────────────────────────────────

class TestGetEmbeddingsStatus:
    def test_status_endpoint_counts(self, client, tmp_db):
        """Seed DB with atoms and embeddings (current, stale, missing), assert correct counts."""
        # Create 10 accepted atoms
        texts = [f"Atom text {i} for testing status endpoint." for i in range(10)]
        atom_ids = [str(uuid.uuid4()) for _ in range(10)]

        for i, (aid, text) in enumerate(zip(atom_ids, texts)):
            _insert_atom(tmp_db, aid, text_canonical=text)

        # 7 with current embeddings (hash matches)
        for i in range(7):
            correct_hash = hashlib.sha256(texts[i].encode()).hexdigest()
            _insert_embedding(tmp_db, atom_ids[i], correct_hash)

        # 2 with stale embeddings (hash mismatch)
        for i in range(7, 9):
            _insert_embedding(tmp_db, atom_ids[i], "wrong_hash_value")

        # 1 with no embedding (missing) — atom_ids[9] has no embedding row

        resp = client.get("/embeddings/status")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_atoms"] == 10
        assert body["current"] == 7
        assert body["stale"] == 2
        assert body["missing"] == 1
        assert body["last_build_at"] is None  # no completed builds yet

    def test_status_endpoint_with_last_build(self, client, tmp_db):
        """last_build_at populated when a completed build_embeddings task exists."""
        _insert_background_task(
            tmp_db,
            task_id=str(uuid.uuid4()),
            task_type="build_embeddings",
            status="completed",
            completed_at="2026-02-22T15:00:00Z",
        )

        resp = client.get("/embeddings/status")
        assert resp.status_code == 200
        body = resp.json()
        assert body["last_build_at"] == "2026-02-22T15:00:00Z"

    def test_status_endpoint_empty_db(self, client, tmp_db):
        """No atoms → all zeros."""
        resp = client.get("/embeddings/status")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_atoms"] == 0
        assert body["current"] == 0
        assert body["stale"] == 0
        assert body["missing"] == 0


# ── Integration: GET /tasks/{task_id} ─────────────────────────────────────

class TestGetTaskEndpoint:
    def test_task_polling(self, client, tmp_db):
        """Seed a background_tasks row, GET /tasks/{task_id}, assert correct response."""
        task_id = str(uuid.uuid4())
        _insert_background_task(
            tmp_db, task_id,
            task_type="build_embeddings",
            status="running",
            started_at="2026-02-22T10:00:00Z",
            params_json='{"rebuild_all": false}',
        )

        resp = client.get(f"/tasks/{task_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["task_id"] == task_id
        assert body["task_type"] == "build_embeddings"
        assert body["status"] == "running"
        assert body["started_at"] == "2026-02-22T10:00:00Z"
        assert body["completed_at"] is None
        assert body["params_json"] == {"rebuild_all": False}

    def test_task_polling_404(self, client):
        """GET /tasks/nonexistent → 404."""
        resp = client.get("/tasks/nonexistent")
        assert resp.status_code == 404

    def test_task_with_result(self, client, tmp_db):
        """Completed task includes parsed result_json."""
        task_id = str(uuid.uuid4())
        result = {"total_atoms": 5, "new": 3, "refreshed": 1, "skipped": 1}
        _insert_background_task(
            tmp_db, task_id,
            status="completed",
            completed_at="2026-02-22T10:05:00Z",
            result_json=json.dumps(result),
        )

        resp = client.get(f"/tasks/{task_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "completed"
        assert body["result_json"] == result
        assert body["completed_at"] == "2026-02-22T10:05:00Z"


# ── Integration: Background task completion ───────────────────────────────

class TestBackgroundTaskCompletion:
    def test_background_task_completion(self, client, tmp_db):
        """Trigger POST /embeddings/build, wait for background task, assert DB row updated to completed."""
        build_result = {"total_atoms": 3, "new": 2, "refreshed": 1, "skipped": 0}

        with patch("server.routers.system.build_embeddings", return_value=build_result):
            resp = client.post("/embeddings/build")

        assert resp.status_code == 202
        task_id = resp.json()["task_id"]

        # TestClient runs background tasks synchronously, so it should already be complete
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT status, result_json, completed_at FROM background_tasks WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        conn.close()

        assert row[0] == "completed"
        assert row[2] is not None  # completed_at set
        result = json.loads(row[1])
        assert result["total_atoms"] == 3
        assert result["new"] == 2
        assert result["refreshed"] == 1
        assert result["skipped"] == 0

    def test_background_task_failure(self, client, tmp_db):
        """build_embeddings raises exception → task status='failed' with error in result_json."""
        with patch("server.routers.system.build_embeddings", side_effect=RuntimeError("Model load failed")):
            resp = client.post("/embeddings/build")

        assert resp.status_code == 202
        task_id = resp.json()["task_id"]

        # TestClient runs background tasks synchronously
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT status, result_json FROM background_tasks WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        conn.close()

        assert row[0] == "failed"
        result = json.loads(row[1])
        assert "Model load failed" in result["error"]


# ── AC1: Pre-flight — Background Tasks Table Exists ───────────────────────

class TestBackgroundTasksTableExists:
    def test_background_tasks_table_exists(self, client, tmp_db):
        """After startup, background_tasks table exists with expected columns."""
        conn = sqlite3.connect(tmp_db)
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='background_tasks'"
        ).fetchall()
        assert len(tables) == 1

        cols = conn.execute("PRAGMA table_info(background_tasks)").fetchall()
        conn.close()
        col_names = [c[1] for c in cols]
        assert "task_id" in col_names
        assert "task_type" in col_names
        assert "status" in col_names
        assert "started_at" in col_names
        assert "completed_at" in col_names
        assert "result_json" in col_names
        assert "params_json" in col_names


# ── AC8: All responses validated via Pydantic ─────────────────────────────

class TestNewEndpointResponseModelsValidate:
    def test_new_response_models_validate(self, client, tmp_db):
        """Validate new endpoint responses against their Pydantic models."""
        from server.models import BuildEmbeddingsResponse, EmbeddingsStatusResponse, TaskResponse

        # POST /embeddings/build
        with patch("server.routers.system.build_embeddings", return_value={"total_atoms": 0, "new": 0, "refreshed": 0, "skipped": 0}):
            resp = client.post("/embeddings/build")
        assert resp.status_code == 202
        BuildEmbeddingsResponse(**resp.json())

        task_id = resp.json()["task_id"]

        # GET /embeddings/status
        resp = client.get("/embeddings/status")
        assert resp.status_code == 200
        EmbeddingsStatusResponse(**resp.json())

        # GET /tasks/{task_id}
        resp = client.get(f"/tasks/{task_id}")
        assert resp.status_code == 200
        TaskResponse(**resp.json())


# ── Helpers for regression endpoint tests ──────────────────────────────────


def _insert_regression_run(
    db_path: str,
    regression_run_id: str,
    started_at: str = "2026-02-22T14:00:00Z",
    ended_at: Optional[str] = "2026-02-22T14:05:00Z",
    overall_status: str = "pass",
    mode: str = "mock",
    fixture_names: str = '["senior_data_engineer"]',
    prompt_versions: str = '{"jd_analyzer_v1.md":"abc123","resume_composer_v1.md":"def456"}',
    report_json: Optional[str] = "=== Regression Report ===",
) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO regression_runs
               (regression_run_id, started_at, ended_at, overall_status, mode,
                fixture_names, prompt_versions, report_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (regression_run_id, started_at, ended_at, overall_status, mode,
         fixture_names, prompt_versions, report_json),
    )
    conn.commit()
    conn.close()


def _insert_regression_fixture_result(
    db_path: str,
    regression_run_id: str,
    fixture_name: str = "senior_data_engineer",
    analysis_status: str = "pass",
    selection_status: str = "pass",
    lint_status: str = "pass",
    overall_status: str = "pass",
    analysis_diffs: str = "{}",
    selection_diffs: str = '{"expected":["a1"],"actual":["a1"]}',
    lint_scores: str = '{"keyword_coverage":0.85,"quantification_rate":0.6}',
    lint_threshold_results: str = '{"keyword_coverage":{"actual":0.85,"threshold":0.5,"pass":true}}',
) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO regression_fixture_results
               (regression_run_id, fixture_name, analysis_status,
                selection_status, lint_status, overall_status,
                analysis_diffs, selection_diffs,
                lint_scores, lint_threshold_results)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (regression_run_id, fixture_name, analysis_status,
         selection_status, lint_status, overall_status,
         analysis_diffs, selection_diffs,
         lint_scores, lint_threshold_results),
    )
    conn.commit()
    conn.close()


# ── AC1: Pre-flight — Regression Tables Exist ─────────────────────────────


class TestRegressionTablesExist:
    def test_regression_runs_table_exists(self, client, tmp_db):
        """After startup, regression_runs table exists with expected columns."""
        conn = sqlite3.connect(tmp_db)
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='regression_runs'"
        ).fetchall()
        assert len(tables) == 1

        cols = conn.execute("PRAGMA table_info(regression_runs)").fetchall()
        conn.close()
        col_names = [c[1] for c in cols]
        assert "regression_run_id" in col_names
        assert "started_at" in col_names
        assert "ended_at" in col_names
        assert "overall_status" in col_names
        assert "mode" in col_names
        assert "fixture_names" in col_names
        assert "prompt_versions" in col_names
        assert "report_json" in col_names

    def test_regression_fixture_results_table_exists(self, client, tmp_db):
        """After startup, regression_fixture_results table exists with expected columns."""
        conn = sqlite3.connect(tmp_db)
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='regression_fixture_results'"
        ).fetchall()
        assert len(tables) == 1

        cols = conn.execute("PRAGMA table_info(regression_fixture_results)").fetchall()
        conn.close()
        col_names = [c[1] for c in cols]
        assert "regression_run_id" in col_names
        assert "fixture_name" in col_names
        assert "analysis_status" in col_names
        assert "selection_status" in col_names
        assert "lint_status" in col_names
        assert "overall_status" in col_names


# ── AC2: POST /regressions/run Returns Task ID ────────────────────────────


class TestPostRegressionsRun:
    def test_regression_run_trigger(self, client, tmp_db):
        """POST /regressions/run with {} returns 202 with task_id and status=pending."""
        mock_result = {
            "regression_run_id": "reg-abc123",
            "started_at": "2026-02-22T14:00:00Z",
            "fixture_names": [],
            "overall_status": "pass",
            "fixture_results": [],
            "mode": "mock",
        }
        with patch("server.routers.system.run_regressions", return_value=mock_result):
            resp = client.post("/regressions/run", json={})

        assert resp.status_code == 202
        body = resp.json()
        assert "task_id" in body
        uuid.UUID(body["task_id"])
        assert body["status"] == "pending"

        # Verify background_tasks row
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT task_type, status FROM background_tasks WHERE task_id = ?",
            (body["task_id"],),
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "run_regressions"

    def test_regression_run_with_params(self, client, tmp_db):
        """POST /regressions/run with fixture and live params stores them correctly."""
        mock_result = {
            "regression_run_id": "reg-abc123",
            "started_at": "2026-02-22T14:00:00Z",
            "fixture_names": ["senior_data_engineer"],
            "overall_status": "pass",
            "fixture_results": [],
            "mode": "mock",
        }
        with patch("server.routers.system.run_regressions", return_value=mock_result):
            resp = client.post(
                "/regressions/run",
                json={"fixture": "senior_data_engineer", "live": False},
            )

        assert resp.status_code == 202
        body = resp.json()
        assert "task_id" in body

        # Verify params_json stored correctly
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT params_json FROM background_tasks WHERE task_id = ?",
            (body["task_id"],),
        ).fetchone()
        conn.close()
        assert row is not None
        params = json.loads(row[0])
        assert params["fixture"] == "senior_data_engineer"
        assert params["live"] is False


# ── AC4: GET /regressions/runs Lists Runs ──────────────────────────────────


class TestListRegressionRuns:
    def test_list_runs(self, client, tmp_db):
        """Seed 3 regression runs, GET /regressions/runs returns all ordered by started_at desc."""
        _insert_regression_run(tmp_db, "run-1", started_at="2026-02-22T10:00:00Z", overall_status="pass")
        _insert_regression_run(tmp_db, "run-2", started_at="2026-02-22T12:00:00Z", overall_status="warn")
        _insert_regression_run(tmp_db, "run-3", started_at="2026-02-22T11:00:00Z", overall_status="fail")

        resp = client.get("/regressions/runs")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["runs"]) == 3
        # Ordered by started_at descending
        assert body["runs"][0]["regression_run_id"] == "run-2"
        assert body["runs"][1]["regression_run_id"] == "run-3"
        assert body["runs"][2]["regression_run_id"] == "run-1"
        # Each run has expected fields
        for run in body["runs"]:
            assert "regression_run_id" in run
            assert "started_at" in run
            assert "overall_status" in run
            assert "mode" in run
            assert "fixture_names" in run

    def test_list_runs_empty(self, client, tmp_db):
        """No regression runs → empty list."""
        resp = client.get("/regressions/runs")
        assert resp.status_code == 200
        body = resp.json()
        assert body["runs"] == []


# ── AC5-6: GET /regressions/runs/{id} Full Report ─────────────────────────


class TestGetRegressionReport:
    def test_get_report(self, client, tmp_db):
        """Seed a run with fixture results, GET returns full report structure."""
        _insert_regression_run(tmp_db, "run-abc")
        _insert_regression_fixture_result(tmp_db, "run-abc", fixture_name="senior_data_engineer")
        _insert_regression_fixture_result(
            tmp_db, "run-abc",
            fixture_name="ml_engineer",
            analysis_status="pass",
            selection_status="warn",
            lint_status="pass",
            overall_status="warn",
        )

        resp = client.get("/regressions/runs/run-abc")
        assert resp.status_code == 200
        body = resp.json()
        assert body["regression_run_id"] == "run-abc"
        assert body["overall_status"] == "pass"
        assert body["mode"] == "mock"
        assert isinstance(body["fixture_names"], list)
        assert isinstance(body["prompt_versions"], dict)
        assert len(body["fixture_results"]) == 2

        # Verify fixture result fields
        fr = body["fixture_results"][0]
        assert "fixture_name" in fr
        assert "analysis_status" in fr
        assert "selection_status" in fr
        assert "lint_status" in fr
        assert "overall_status" in fr
        assert "lint_scores" in fr

    def test_get_report_404(self, client, tmp_db):
        """GET /regressions/runs/nonexistent → 404."""
        resp = client.get("/regressions/runs/nonexistent")
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Regression run not found"


# ── AC7-8: GET /regressions/diff ──────────────────────────────────────────


class TestGetRegressionDiff:
    def test_get_diff(self, client, tmp_db):
        """Seed two runs with different results, GET diff returns structured comparison."""
        # Baseline: pass
        _insert_regression_run(
            tmp_db, "run-a",
            started_at="2026-02-22T10:00:00Z",
            overall_status="pass",
            prompt_versions='{"jd_analyzer_v1.md":"aaa","resume_composer_v1.md":"bbb"}',
        )
        _insert_regression_fixture_result(
            tmp_db, "run-a",
            fixture_name="senior_data_engineer",
            overall_status="pass",
            lint_scores='{"keyword_coverage":0.85,"quantification_rate":0.6}',
            selection_diffs='{"expected":["a1","a2"],"actual":["a1","a2"]}',
        )

        # Current: fail (regressed)
        _insert_regression_run(
            tmp_db, "run-b",
            started_at="2026-02-22T12:00:00Z",
            overall_status="fail",
            prompt_versions='{"jd_analyzer_v1.md":"ccc","resume_composer_v1.md":"bbb"}',
        )
        _insert_regression_fixture_result(
            tmp_db, "run-b",
            fixture_name="senior_data_engineer",
            overall_status="fail",
            lint_scores='{"keyword_coverage":0.40,"quantification_rate":0.3}',
            selection_diffs='{"expected":["a1","a2"],"actual":["a1","a3"]}',
        )

        resp = client.get("/regressions/diff?baseline=run-a&current=run-b")
        assert resp.status_code == 200
        body = resp.json()
        assert body["baseline_id"] == "run-a"
        assert body["current_id"] == "run-b"

        # Changed prompts
        assert "jd_analyzer_v1.md" in body["changed_prompts"]
        assert body["changed_prompts"]["jd_analyzer_v1.md"]["baseline"] == "aaa"
        assert body["changed_prompts"]["jd_analyzer_v1.md"]["current"] == "ccc"
        # Unchanged prompt should not appear
        assert "resume_composer_v1.md" not in body["changed_prompts"]

        # Per-fixture diff
        assert len(body["fixtures"]) == 1
        fx = body["fixtures"][0]
        assert fx["fixture_name"] == "senior_data_engineer"
        assert fx["baseline_status"] == "pass"
        assert fx["current_status"] == "fail"
        assert fx["direction"] == "regressed"

        # Metric changes
        assert fx["metric_changes"] is not None
        assert "keyword_coverage" in fx["metric_changes"]

        # Summary
        assert body["summary"]["net_direction"] == "regressed"
        assert body["summary"]["regressed"] == 1
        assert body["summary"]["improved"] == 0

    def test_get_diff_404_missing(self, client, tmp_db):
        """GET /regressions/diff with missing current run → 404."""
        _insert_regression_run(tmp_db, "run-exists")

        resp = client.get("/regressions/diff?baseline=run-exists&current=run-missing")
        assert resp.status_code == 404
        assert "run-missing" in resp.json()["detail"]

    def test_get_diff_404_both_missing(self, client, tmp_db):
        """GET /regressions/diff with both missing → 404."""
        resp = client.get("/regressions/diff?baseline=nope1&current=nope2")
        assert resp.status_code == 404


# ── AC9: All Regression Responses Validated via Pydantic ───────────────────



class TestRegressionResponseModelsValidate:
    def test_regression_response_models_validate(self, client, tmp_db):
        """Validate all regression endpoint responses against their Pydantic models."""
        from server.models import (
            RegressionRunResponse,
            RegressionRunListResponse,
            RegressionReportResponse,
            RegressionDiffResponse,
        )

        # POST /regressions/run
        mock_result = {
            "regression_run_id": "reg-test",
            "started_at": "2026-02-22T14:00:00Z",
            "fixture_names": [],
            "overall_status": "pass",
            "fixture_results": [],
            "mode": "mock",
        }
        with patch("server.routers.system.run_regressions", return_value=mock_result):
            resp = client.post("/regressions/run", json={})
        assert resp.status_code == 202
        RegressionRunResponse(**resp.json())

        # GET /regressions/runs
        _insert_regression_run(tmp_db, "run-val")
        resp = client.get("/regressions/runs")
        assert resp.status_code == 200
        RegressionRunListResponse(**resp.json())

        # GET /regressions/runs/{id}
        _insert_regression_fixture_result(tmp_db, "run-val")
        resp = client.get("/regressions/runs/run-val")
        assert resp.status_code == 200
        RegressionReportResponse(**resp.json())

        # GET /regressions/diff
        _insert_regression_run(tmp_db, "run-val2", started_at="2026-02-22T15:00:00Z")
        _insert_regression_fixture_result(tmp_db, "run-val2")
        resp = client.get("/regressions/diff?baseline=run-val&current=run-val2")
        assert resp.status_code == 200
        RegressionDiffResponse(**resp.json())


# ── Helpers for Module J (Application Tracker) tests ─────────────────────


def _insert_app(
    db_path: str,
    application_id: str,
    company: str = "Acme Corp",
    job_title: str = "Senior Engineer",
    status: str = "captured",
    captured_at: str = "2026-02-22T10:00:00Z",
) -> None:
    """Insert an application row with configurable fields."""
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO applications
               (application_id, source, source_url, captured_at,
                company, job_title, description, status)
           VALUES (?, 'manual', 'https://example.com/jobs/1', ?,
                   ?, ?, 'Some job description.', ?)""",
        (application_id, captured_at, company, job_title, status),
    )
    conn.commit()
    conn.close()


# ── Helpers for Module K atom health & ops tests ──────────────────────────


def _insert_atom_full(
    db_path: str,
    atom_id: str,
    atom_type: str = "achievement",
    text_canonical: str = "Led migration of payment service to microservices.",
    review_status: str = "accepted",
    role_id: Optional[str] = None,
    retirement_status: Optional[str] = None,
    retirement_reason: Optional[str] = None,
    metrics: Optional[str] = None,
    created_at: str = "2025-01-01T10:00:00Z",
    updated_at: str = "2025-01-01T10:00:00Z",
) -> None:
    """Insert an atom row with full fields into the atoms table."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(
        """INSERT INTO atoms
               (atom_id, role_id, atom_type, text_canonical, text_variants,
                metrics, domain_tags, tool_tags, evidence_refs,
                review_status, retirement_status, retirement_reason,
                created_at, updated_at)
           VALUES (?, ?, ?, ?, '{}', ?, '[]', '[]', '[]', ?, ?, ?, ?, ?)""",
        (
            atom_id, role_id, atom_type, text_canonical,
            metrics, review_status, retirement_status, retirement_reason,
            created_at, updated_at,
        ),
    )
    conn.commit()
    conn.close()


def _insert_role(
    db_path: str,
    role_id: str,
    company: str = "Acme Corp",
    title: str = "Senior Engineer",
) -> None:
    """Insert a role row into the roles table."""
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO roles (role_id, company, title)
           VALUES (?, ?, ?)""",
        (role_id, company, title),
    )
    conn.commit()
    conn.close()


def _insert_run_with_lint(
    db_path: str,
    run_id: str,
    application_id: str,
    lint_score: float,
    started_at: str = "2026-02-22T12:00:00Z",
) -> None:
    """Insert a successful run with a lint score in run_outputs."""
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO runs
               (run_id, application_id, status, started_at, ended_at,
                pipeline_version, template_versions, prompt_versions, model_versions,
                failure_reason, hitl_overrides, timing_breakdown)
           VALUES (?, ?, 'success', ?, '2026-02-22T12:05:00Z',
                   'test', '{}', '{}', '{}', NULL, '{}', '{}')""",
        (run_id, application_id, started_at),
    )
    lint_report = json.dumps({"overall_score": lint_score})
    conn.execute(
        """INSERT INTO run_outputs (run_id, lint_report_json)
           VALUES (?, ?)""",
        (run_id, lint_report),
    )
    conn.commit()
    conn.close()


# ── Integration: GET /dashboard ────────────────────────────────────────────


class TestGetDashboard:
    def test_dashboard_endpoint_structure(self, client, tmp_db):
        """Seed applications in multiple statuses. Assert 200 and all required keys."""
        _insert_app(tmp_db, str(uuid.uuid4()), status="captured")
        _insert_app(tmp_db, str(uuid.uuid4()), status="captured")
        _insert_app(tmp_db, str(uuid.uuid4()), status="captured")
        _insert_app(tmp_db, str(uuid.uuid4()), status="drafted")
        _insert_app(tmp_db, str(uuid.uuid4()), status="drafted")
        _insert_app(tmp_db, str(uuid.uuid4()), status="applied")

        resp = client.get("/dashboard")
        assert resp.status_code == 200
        body = resp.json()
        assert "applications_by_status" in body
        assert "last_application_at" in body
        assert "this_week_count" in body
        assert "this_month_count" in body
        assert "avg_lint_score" in body
        assert "intermediate_state_applications" in body

        counts = body["applications_by_status"]
        assert counts["captured"] == 3
        assert counts["drafted"] == 2
        assert counts["applied"] == 1
        assert counts["interviewing"] == 0
        assert counts["rejected"] == 0
        assert counts["offer"] == 0

    def test_dashboard_endpoint_empty_db(self, client, tmp_db):
        """Empty DB → 200, all counts 0, last_application_at null."""
        resp = client.get("/dashboard")
        assert resp.status_code == 200
        body = resp.json()
        assert body["last_application_at"] is None
        counts = body["applications_by_status"]
        assert sum(counts.values()) == 0
        assert body["this_week_count"] == 0
        assert body["this_month_count"] == 0
        assert body["intermediate_state_applications"] == []

    def test_dashboard_endpoint_avg_lint_score(self, client, tmp_db):
        """Seed 10 runs with known lint scores. Assert avg_lint_score matches expected."""
        scores = [0.5, 0.6, 0.7, 0.8, 0.9, 0.55, 0.65, 0.75, 0.85, 0.95]
        for i, score in enumerate(scores):
            app_id = str(uuid.uuid4())
            run_id = str(uuid.uuid4())
            _insert_app(tmp_db, app_id, status="applied")
            _insert_run_with_lint(
                tmp_db, run_id, app_id, score,
                started_at=f"2026-02-{10+i:02d}T12:00:00Z",
            )

        resp = client.get("/dashboard")
        assert resp.status_code == 200
        body = resp.json()
        expected_avg = round(sum(scores) / len(scores), 2)
        assert body["avg_lint_score"] == expected_avg


# ── Integration: POST /applications/{id}/status ────────────────────────────


class TestUpdateStatus:
    def test_update_status_valid_transition(self, client, tmp_db):
        """captured → drafted: 200 with correct old/new status, DB updated."""
        app_id = str(uuid.uuid4())
        _insert_app(tmp_db, app_id, status="captured")

        resp = client.post(
            f"/applications/{app_id}/status",
            json={"status": "drafted"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["application_id"] == app_id
        assert body["old_status"] == "captured"
        assert body["new_status"] == "drafted"
        assert "changed_at" in body

        # Verify DB state
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT status FROM applications WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        conn.close()
        assert row[0] == "drafted"

    def test_update_status_with_note(self, client, tmp_db):
        """applied → interviewing with note: response and history record include note."""
        app_id = str(uuid.uuid4())
        _insert_app(tmp_db, app_id, status="applied")

        resp = client.post(
            f"/applications/{app_id}/status",
            json={"status": "interviewing", "note": "Phone screen scheduled"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["note"] == "Phone screen scheduled"

        # Verify history record
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT note FROM application_status_history WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "Phone screen scheduled"

    def test_update_status_invalid_transition(self, client, tmp_db):
        """offer → captured: 422 with 'Invalid transition' in detail."""
        app_id = str(uuid.uuid4())
        _insert_app(tmp_db, app_id, status="offer")

        resp = client.post(
            f"/applications/{app_id}/status",
            json={"status": "captured"},
        )
        assert resp.status_code == 422
        assert "Invalid transition" in resp.json()["detail"]

    def test_update_status_not_found(self, client, tmp_db):
        """Non-existent application_id → 404."""
        resp = client.post(
            f"/applications/nonexistent/status",
            json={"status": "drafted"},
        )
        assert resp.status_code == 404

    def test_update_status_history_record_created(self, client, tmp_db):
        """Valid transition creates a row in application_status_history."""
        app_id = str(uuid.uuid4())
        _insert_app(tmp_db, app_id, status="captured")

        client.post(f"/applications/{app_id}/status", json={"status": "drafted"})

        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            """SELECT old_status, new_status FROM application_status_history
               WHERE application_id = ?""",
            (app_id,),
        ).fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "captured"
        assert row[1] == "drafted"


# ── Integration: GET /applications/search ─────────────────────────────────


class TestSearchApplications:
    def test_search_by_company(self, client, tmp_db):
        """Seed apps for Acme and Beta. Search by company=acme. Only Acme returned."""
        _insert_app(tmp_db, str(uuid.uuid4()), company="Acme Corp")
        _insert_app(tmp_db, str(uuid.uuid4()), company="Acme Corp")
        _insert_app(tmp_db, str(uuid.uuid4()), company="Beta Inc")

        resp = client.get("/applications/search?company=acme")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 2
        assert all(r["company"] == "Acme Corp" for r in body["results"])

    def test_search_by_status(self, client, tmp_db):
        """Seed apps in different statuses. Filter by status=applied."""
        _insert_app(tmp_db, str(uuid.uuid4()), status="applied")
        _insert_app(tmp_db, str(uuid.uuid4()), status="applied")
        _insert_app(tmp_db, str(uuid.uuid4()), status="captured")

        resp = client.get("/applications/search?status=applied")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 2
        assert all(r["status"] == "applied" for r in body["results"])

    def test_search_combined_filters(self, client, tmp_db):
        """3 Acme apps: 1 applied, 1 drafted, 1 captured. Filter company=acme&status=applied."""
        _insert_app(tmp_db, str(uuid.uuid4()), company="Acme Corp", status="applied")
        _insert_app(tmp_db, str(uuid.uuid4()), company="Acme Corp", status="drafted")
        _insert_app(tmp_db, str(uuid.uuid4()), company="Acme Corp", status="captured")
        _insert_app(tmp_db, str(uuid.uuid4()), company="Beta Inc", status="applied")

        resp = client.get("/applications/search?company=acme&status=applied")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["results"][0]["company"] == "Acme Corp"
        assert body["results"][0]["status"] == "applied"

    def test_search_by_date_range(self, client, tmp_db):
        """Seed apps with known dates. Filter by since/until. Only in-range returned."""
        _insert_app(
            tmp_db, str(uuid.uuid4()),
            captured_at="2026-02-05T10:00:00Z",
        )
        _insert_app(
            tmp_db, str(uuid.uuid4()),
            captured_at="2026-02-10T10:00:00Z",
        )
        _insert_app(
            tmp_db, str(uuid.uuid4()),
            captured_at="2026-02-20T10:00:00Z",
        )

        resp = client.get("/applications/search?since=2026-02-01&until=2026-02-15")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 2

    def test_search_default_limit(self, client, tmp_db):
        """Seed 60 applications. No limit param. At most 50 returned."""
        for _ in range(60):
            _insert_app(tmp_db, str(uuid.uuid4()))

        resp = client.get("/applications/search")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["results"]) <= 50

    def test_search_no_results(self, client, tmp_db):
        """No apps match filter. Returns results=[] and total=0."""
        _insert_app(tmp_db, str(uuid.uuid4()), company="Acme Corp")

        resp = client.get("/applications/search?company=nonexistent")
        assert resp.status_code == 200
        body = resp.json()
        assert body["results"] == []
        assert body["total"] == 0

    def test_search_response_validates_pydantic(self, client, tmp_db):
        """GET /applications/search response validates against ApplicationSearchResponse."""
        from server.models import ApplicationSearchResponse

        _insert_app(tmp_db, str(uuid.uuid4()))
        resp = client.get("/applications/search")
        assert resp.status_code == 200
        ApplicationSearchResponse(**resp.json())


# ── AC11: All new endpoint responses validated via Pydantic ──────────────


class TestModuleJResponseModelsValidate:
    def test_all_module_j_responses_validate(self, client, tmp_db):
        """Validate all three new endpoint responses against their Pydantic models."""
        from server.models import (
            DashboardResponse,
            UpdateStatusResponse,
            ApplicationSearchResponse,
        )

        app_id = str(uuid.uuid4())
        _insert_app(tmp_db, app_id, status="captured")

        # GET /dashboard
        resp = client.get("/dashboard")
        assert resp.status_code == 200
        DashboardResponse(**resp.json())

        # POST /applications/{id}/status
        resp = client.post(
            f"/applications/{app_id}/status",
            json={"status": "drafted"},
        )
        assert resp.status_code == 200
        UpdateStatusResponse(**resp.json())

        # GET /applications/search
        resp = client.get("/applications/search")
        assert resp.status_code == 200
        ApplicationSearchResponse(**resp.json())


# ── Integration: GET /atoms/health ────────────────────────────────────────

class TestAtomHealthEndpoint:
    def test_atom_health_endpoint_structure(self, client, tmp_db):
        """Seed DB with atoms in various states. Assert 200 with all required keys."""
        atom1 = str(uuid.uuid4())
        atom2 = str(uuid.uuid4())
        atom3 = str(uuid.uuid4())
        role_id = str(uuid.uuid4())

        _insert_role(tmp_db, role_id)
        _insert_atom_full(tmp_db, atom1, review_status="accepted", role_id=role_id)
        _insert_atom_full(tmp_db, atom2, review_status="pending")
        _insert_atom_full(tmp_db, atom3, review_status="accepted", retirement_status="retired")

        resp = client.get("/atoms/health")
        assert resp.status_code == 200
        body = resp.json()

        assert "last_ingestion_date" in body
        assert "last_updated_date" in body
        assert "recency_buckets" in body
        assert "pending_count" in body
        assert "unquantified_count" in body
        assert "zero_selection_count" in body
        assert "retired_count" in body
        assert "coverage_gaps" in body

    def test_atom_health_endpoint_counts(self, client, tmp_db):
        """Specific counts returned correctly."""
        role_id = str(uuid.uuid4())
        _insert_role(tmp_db, role_id)

        # 10 accepted atoms (1 retired)
        accepted_ids = [str(uuid.uuid4()) for _ in range(10)]
        for aid in accepted_ids[:9]:
            _insert_atom_full(tmp_db, aid, review_status="accepted", role_id=role_id)
        _insert_atom_full(
            tmp_db, accepted_ids[9], review_status="accepted",
            retirement_status="retired", role_id=role_id,
        )
        # 3 pending atoms
        for _ in range(3):
            _insert_atom_full(tmp_db, str(uuid.uuid4()), review_status="pending")

        resp = client.get("/atoms/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["pending_count"] == 3
        assert body["retired_count"] == 1

    def test_atom_health_endpoint_empty_db(self, client, tmp_db):
        """Empty DB returns 200 with all counts at 0 and empty gaps."""
        resp = client.get("/atoms/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["pending_count"] == 0
        assert body["unquantified_count"] == 0
        assert body["zero_selection_count"] == 0
        assert body["retired_count"] == 0
        assert body["last_ingestion_date"] is None
        assert body["last_updated_date"] is None
        assert body["coverage_gaps"] == []

    def test_atom_health_endpoint_coverage_gaps(self, client, tmp_db):
        """Roles with no accepted non-retired atoms appear in coverage_gaps."""
        role_covered = str(uuid.uuid4())
        role_uncovered = str(uuid.uuid4())
        _insert_role(tmp_db, role_covered, company="Covered Co", title="Engineer")
        _insert_role(tmp_db, role_uncovered, company="Uncovered Co", title="Analyst")

        # Covered role has accepted atom
        _insert_atom_full(tmp_db, str(uuid.uuid4()), review_status="accepted", role_id=role_covered)
        # Uncovered role has only a retired atom
        _insert_atom_full(
            tmp_db, str(uuid.uuid4()), review_status="accepted",
            retirement_status="retired", role_id=role_uncovered,
        )

        resp = client.get("/atoms/health")
        assert resp.status_code == 200
        body = resp.json()

        gap_ids = [g["role_id"] for g in body["coverage_gaps"]]
        assert role_uncovered in gap_ids
        assert role_covered not in gap_ids


# ── Integration: POST /atoms ──────────────────────────────────────────────

class TestCreateAtomEndpoint:
    def test_create_atom_endpoint(self, client, tmp_db):
        """POST /atoms with valid payload returns 201 with atom_id and pending status."""
        resp = client.post("/atoms", json={
            "atom_type": "achievement",
            "text_canonical": "Increased revenue by 40%",
        })
        assert resp.status_code == 201
        body = resp.json()
        assert "atom_id" in body
        uuid.UUID(body["atom_id"])
        assert body["atom_type"] == "achievement"
        assert body["review_status"] == "pending"
        assert body["text_canonical"] == "Increased revenue by 40%"
        assert body["created_at"] is not None

    def test_create_atom_with_role_and_tags(self, client, tmp_db):
        """POST /atoms with role_id and tags returns 201 with correct atom."""
        role_id = str(uuid.uuid4())
        _insert_role(tmp_db, role_id)

        resp = client.post("/atoms", json={
            "atom_type": "skill_evidence",
            "text_canonical": "Built ML pipeline",
            "role_id": role_id,
            "tags": ["machine learning", "python"],
        })
        assert resp.status_code == 201
        body = resp.json()
        assert body["atom_type"] == "skill_evidence"

        # Verify tags stored in DB
        conn = sqlite3.connect(tmp_db)
        row = conn.execute(
            "SELECT domain_tags, role_id FROM atoms WHERE atom_id = ?",
            (body["atom_id"],),
        ).fetchone()
        conn.close()
        tags = json.loads(row[0])
        assert "machine learning" in tags
        assert "python" in tags
        assert row[1] == role_id

    def test_create_atom_invalid_type(self, client, tmp_db):
        """POST /atoms with invalid atom_type returns 422."""
        resp = client.post("/atoms", json={
            "atom_type": "bogus",
            "text_canonical": "some text",
        })
        assert resp.status_code == 422

    def test_create_atom_empty_text(self, client, tmp_db):
        """POST /atoms with empty text_canonical returns 422."""
        resp = client.post("/atoms", json={
            "atom_type": "achievement",
            "text_canonical": "",
        })
        assert resp.status_code == 422

    def test_create_atom_role_not_found(self, client, tmp_db):
        """POST /atoms with nonexistent role_id returns 404."""
        resp = client.post("/atoms", json={
            "atom_type": "achievement",
            "text_canonical": "some valid text",
            "role_id": "nonexistent-role-id",
        })
        assert resp.status_code == 404
        assert "Role not found" in resp.json()["detail"]


# ── Integration: PATCH /atoms/{atom_id}/retire ────────────────────────────

class TestRetireAtomEndpoint:
    def test_retire_atom_endpoint(self, client, tmp_db):
        """Retire an accepted atom with reason returns 200 with retirement fields."""
        atom_id = str(uuid.uuid4())
        _insert_atom_full(tmp_db, atom_id, review_status="accepted",
                          text_canonical="Built distributed caching layer")

        resp = client.patch(f"/atoms/{atom_id}/retire", json={"reason": "Outdated technology"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["atom_id"] == atom_id
        assert body["retirement_status"] == "retired"
        assert body["retirement_reason"] == "Outdated technology"
        assert "text_canonical_preview" in body
        assert "updated_at" in body

    def test_retire_atom_without_reason(self, client, tmp_db):
        """Retire with empty body returns 200 with retirement_reason=null."""
        atom_id = str(uuid.uuid4())
        _insert_atom_full(tmp_db, atom_id, review_status="accepted")

        resp = client.patch(f"/atoms/{atom_id}/retire", json={})
        assert resp.status_code == 200
        body = resp.json()
        assert body["retirement_status"] == "retired"
        assert body["retirement_reason"] is None

    def test_retire_atom_not_found(self, client, tmp_db):
        """PATCH /atoms/nonexistent/retire returns 404."""
        resp = client.patch(f"/atoms/nonexistent/retire", json={})
        assert resp.status_code == 404

    def test_retire_atom_reflects_in_health(self, client, tmp_db):
        """After retiring an atom, GET /atoms/health shows incremented retired_count."""
        atom_id = str(uuid.uuid4())
        _insert_atom_full(tmp_db, atom_id, review_status="accepted")

        resp = client.get("/atoms/health")
        initial_count = resp.json()["retired_count"]

        client.patch(f"/atoms/{atom_id}/retire", json={})

        resp = client.get("/atoms/health")
        assert resp.json()["retired_count"] == initial_count + 1


# ── AC12: All Module K Responses Validated via Pydantic ───────────────────

class TestModuleKResponseModelsValidate:
    def test_module_k_response_models_validate(self, client, tmp_db):
        """Validate all Module K endpoint responses against their Pydantic models."""
        from server.models import AtomHealthResponse, CreateAtomResponse, RetireAtomResponse

        # GET /atoms/health
        resp = client.get("/atoms/health")
        assert resp.status_code == 200
        AtomHealthResponse(**resp.json())

        # POST /atoms
        resp = client.post("/atoms", json={
            "atom_type": "responsibility",
            "text_canonical": "Managed end-to-end deployment pipeline",
        })
        assert resp.status_code == 201
        atom_id = resp.json()["atom_id"]
        CreateAtomResponse(**resp.json())

        # PATCH /atoms/{atom_id}/retire
        resp = client.patch(f"/atoms/{atom_id}/retire", json={})
        assert resp.status_code == 200
        RetireAtomResponse(**resp.json())
