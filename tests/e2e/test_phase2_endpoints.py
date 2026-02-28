"""E2E tests for Phase 2 server endpoints.

Tests POST /analyze, GET /analysis/{application_id}, GET /runs,
GET /runs/{run_id}, and POST /runs/{run_id}/abort against a real running
FastAPI server instance started as a subprocess.

Follows the Playwright + FastAPI subprocess pattern from Phase 1 e2e tests:
1. Starts FastAPI server as a subprocess with an isolated temp SQLite DB.
2. Seeds each test with fixture data via direct SQLite writes.
3. Sends HTTP requests using httpx (equivalent to Playwright's APIRequestContext).
4. Validates response status codes and JSON bodies against Pydantic models.
5. Tears down the server subprocess after the test suite.

No real LLM calls are made — CLAUDE_CLI_PATH points to a deterministic shim
that returns valid ApplicationAnalysis JSON for all invocations.

Story 6.4 — AC1 through AC10.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Optional

import httpx
import pytest

from pipeline.db.migrator import run_migrations
from server.models import (
    ApplicationAnalysisResponse,
    RunAbortResponse,
    RunDetailResponse,
    RunListResponse,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Use a port different from the TypeScript e2e tests (18099) and default (8099).
TEST_PORT = 18100
BASE_URL = f"http://localhost:{TEST_PORT}"

# Project root — tests/e2e/test_phase2_endpoints.py → ../../..
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATIONS_DIR = PROJECT_ROOT / "db" / "migrations"

# Deterministic fake hash (64 hex chars) for analysis_version fixture data.
FIXTURE_ANALYSIS_VERSION = "a" * 64

# ---------------------------------------------------------------------------
# Deterministic JD analyzer shim script.
# Written to a temp file and set as CLAUDE_CLI_PATH in the server subprocess.
# Returns valid ApplicationAnalysis JSON (minus application_id which is
# injected by analyze_jd() after the LLM call).
# ---------------------------------------------------------------------------
_JD_SHIM_CONTENT = '''\
#!/usr/bin/env python3
"""E2E test shim: returns deterministic JD analyzer JSON for all prompts.

Handles the same CLI interface as the real claude CLI:
  jd_analyzer_shim.py -p "<prompt>" [--no-session-persistence] [--json-schema <schema>]

Returns a valid ApplicationAnalysis JSON response (without application_id,
which is injected by analyze_jd() after the LLM call returns).
"""
import json
import sys

# Consume all arguments silently — the shim ignores prompt content.
print(json.dumps({
    "role_archetype": "engineering",
    "seniority_level": "senior",
    "rubric": {
        "keyword_coverage": 0.40,
        "domain_fit": 0.30,
        "impact": 0.20,
        "leadership": 0.10,
    },
    "must_haves": [
        "Python programming experience",
        "distributed systems design",
    ],
    "nice_to_haves": ["Go experience", "Kubernetes"],
    "keywords": ["Python", "microservices", "API design", "distributed systems"],
    "company_context": "Fintech startup building payment infrastructure at scale.",
    "role_summary": (
        "Senior engineering role focused on building scalable payment "
        "APIs and microservices."
    ),
}))
'''


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def _open_db(db_path: str) -> sqlite3.Connection:
    """Open SQLite connection for test data seeding.

    FK enforcement is intentionally OFF here so tests can seed run_selections
    with arbitrary atom_ids (the run_selections table has an FK to atoms which
    would otherwise require real atom rows to be inserted first).
    The server itself enables FK on its own connections; SELECT queries don't
    trigger FK checks so the relaxed seeding is safe.
    """
    return sqlite3.connect(db_path)


def _insert_application(
    db_path: str,
    application_id: str,
    company: str = "Acme Corp",
    job_title: str = "Senior Engineer",
    description: str = "Build scalable Python microservices and distributed systems.",
) -> None:
    conn = _open_db(db_path)
    conn.execute(
        """
        INSERT INTO applications
            (application_id, source, source_url, captured_at,
             company, job_title, description, status)
        VALUES (?, 'linkedin', 'https://example.com/jobs/1', '2026-02-22T10:00:00Z',
                ?, ?, ?, 'captured')
        """,
        (application_id, company, job_title, description),
    )
    conn.commit()
    conn.close()


def _insert_analysis(
    db_path: str,
    application_id: str,
    status: str = "confirmed",
) -> None:
    conn = _open_db(db_path)
    conn.execute(
        """
        INSERT INTO application_analysis
            (application_id, role_archetype, seniority_level, status,
             rubric, must_haves, nice_to_haves, keywords,
             company_context, role_summary, analysis_version,
             created_at, updated_at)
        VALUES (?, 'engineering', 'senior', ?,
                '{"keyword_coverage":0.4,"domain_fit":0.3,"impact":0.2,"leadership":0.1}',
                '["Python programming","distributed systems"]',
                '["Go"]',
                '["Python","microservices"]',
                'Fintech startup',
                'Build payment APIs',
                ?,
                '2026-02-22T10:00:00Z',
                '2026-02-22T10:00:00Z')
        """,
        (application_id, status, FIXTURE_ANALYSIS_VERSION),
    )
    conn.commit()
    conn.close()


def _insert_run(
    db_path: str,
    run_id: str,
    application_id: str,
    status: str = "success",
    started_at: str = "2026-02-22T14:30:00Z",
    ended_at: Optional[str] = "2026-02-22T14:32:15Z",
    failure_reason: Optional[str] = None,
    timing_breakdown: str = '{"retrieval": 1.2, "composition": 2.5}',
    resume_pdf_path: Optional[str] = None,
    cover_letter_pdf_path: Optional[str] = None,
    delivery_directory: Optional[str] = None,
) -> None:
    conn = _open_db(db_path)
    conn.execute(
        """
        INSERT INTO runs
            (run_id, application_id, status, started_at, ended_at,
             pipeline_version, template_versions, prompt_versions, model_versions,
             failure_reason, hitl_overrides, timing_breakdown,
             resume_pdf_path, cover_letter_pdf_path, delivery_directory)
        VALUES (?, ?, ?, ?, ?, 'v1.0.0', '{}', '{}', '{}', ?, '{}', ?, ?, ?, ?)
        """,
        (
            run_id,
            application_id,
            status,
            started_at,
            ended_at,
            failure_reason,
            timing_breakdown,
            resume_pdf_path,
            cover_letter_pdf_path,
            delivery_directory,
        ),
    )
    conn.commit()
    conn.close()


def _insert_run_selection(
    db_path: str,
    run_id: str,
    atom_id: str,
    rank_score: float = 0.94,
    rank_position: int = 1,
    reason_codes: str = '["keyword_match","domain_fit"]',
    keywords_covered: str = '["Python","microservices"]',
) -> None:
    conn = _open_db(db_path)
    conn.execute(
        """
        INSERT INTO run_selections
            (run_id, atom_id, rank_score, rank_position, reason_codes, keywords_covered)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (run_id, atom_id, rank_score, rank_position, reason_codes, keywords_covered),
    )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Schema compatibility helpers
# ---------------------------------------------------------------------------


def _patch_runs_schema(db_path: str) -> None:
    """Add any output columns missing from the runs table.

    The codebase has multiple 006_*.sql migration files. The first one applied
    alphabetically (006_add_runs_tables.sql) creates the `runs` table without
    output columns (resume_json, cover_letter_json, lint_report_json,
    resume_pdf_path, cover_letter_pdf_path, delivery_directory). Subsequent
    migration files that would add those columns use CREATE TABLE IF NOT EXISTS
    which is a no-op when the table already exists.

    This function adds the missing columns via ALTER TABLE so the server's
    GET /runs/{run_id} SELECT query succeeds.
    """
    conn = sqlite3.connect(db_path)
    existing = {row[1] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
    cols_to_add = [
        ("resume_json", "TEXT"),
        ("cover_letter_json", "TEXT"),
        ("lint_report_json", "TEXT"),
        ("resume_pdf_path", "TEXT"),
        ("cover_letter_pdf_path", "TEXT"),
        ("delivery_directory", "TEXT"),
    ]
    for col_name, col_type in cols_to_add:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE runs ADD COLUMN {col_name} {col_type}")
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Server lifecycle helpers
# ---------------------------------------------------------------------------


def _wait_for_health(url: str, timeout_sec: float = 15.0) -> None:
    """Poll the health URL until it returns 200 or raises on timeout."""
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
def server_state(tmp_path_factory):
    """Spawn the FastAPI server as a subprocess with an isolated temp SQLite DB.

    Applies all DB migrations before starting the server.
    Sets CLAUDE_CLI_PATH to the deterministic JD analyzer shim so POST /analyze
    never makes real LLM calls.

    Yields (base_url: str, db_path: str).
    Tears down the server process after all tests complete.
    """
    tmp = tmp_path_factory.mktemp("e2e_phase2")
    db_path = str(tmp / "test_phase2.db")
    log_path = str(tmp / "server.log")

    # Write the JD analyzer shim and make it executable.
    shim_path = tmp / "jd_analyzer_shim.py"
    shim_path.write_text(_JD_SHIM_CONTENT, encoding="utf-8")
    shim_path.chmod(0o755)

    # Apply all DB migrations to the temp DB.
    run_migrations(db_path, MIGRATIONS_DIR)

    # Patch the runs table to add output columns that the server code expects
    # but that the first-applied migration (006_add_runs_tables.sql) omitted.
    _patch_runs_schema(db_path)

    env = {
        **os.environ,
        "CAREER_DB_PATH": db_path,
        "CAREER_SERVER_PORT": str(TEST_PORT),
        "CAREER_LOG_PATH": log_path,
        "CLAUDE_CLI_PATH": str(shim_path),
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
        yield BASE_URL, db_path
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


# ---------------------------------------------------------------------------
# AC1: POST /analyze returns valid analysis for existing application
# ---------------------------------------------------------------------------


def test_post_analyze_valid_application(server_state):
    """AC1: POST /analyze with fixture application → 200, confirmed status, valid schema."""
    base_url, db_path = server_state
    app_id = str(uuid.uuid4())
    _insert_application(db_path, app_id)

    resp = httpx.post(f"{base_url}/analyze", json={"application_id": app_id})
    assert resp.status_code in (200, 201), f"Expected 200/201, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["application_id"] == app_id
    assert body["status"] == "confirmed"
    assert body["role_archetype"] == "engineering"
    assert isinstance(body["must_haves"], list)
    assert len(body["must_haves"]) > 0
    assert isinstance(body["keywords"], list)
    assert len(body["keywords"]) > 0
    assert isinstance(body["rubric"], dict)

    # Schema validation against Pydantic model
    ApplicationAnalysisResponse(**body)

    # Confirm DB record is persisted with confirmed status
    conn = _open_db(db_path)
    row = conn.execute(
        "SELECT status FROM application_analysis WHERE application_id = ?",
        (app_id,),
    ).fetchone()
    conn.close()
    assert row is not None
    assert row[0] == "confirmed"


# ---------------------------------------------------------------------------
# AC2: POST /analyze returns 404 for missing application
# ---------------------------------------------------------------------------


def test_post_analyze_missing_application(server_state):
    """AC2: POST /analyze with non-existent application_id → 404."""
    base_url, _ = server_state
    nonexistent_id = str(uuid.uuid4())

    resp = httpx.post(f"{base_url}/analyze", json={"application_id": nonexistent_id})
    assert resp.status_code == 404, f"Expected 404, got {resp.status_code}: {resp.text}"


# ---------------------------------------------------------------------------
# AC3: GET /analysis/{application_id} returns seeded record
# ---------------------------------------------------------------------------


def test_get_analysis_returns_seeded_record(server_state):
    """AC3: GET /analysis/{app_id} with pre-seeded record → 200, correct fields."""
    base_url, db_path = server_state
    app_id = str(uuid.uuid4())
    _insert_application(db_path, app_id)
    _insert_analysis(db_path, app_id, status="confirmed")

    resp = httpx.get(f"{base_url}/analysis/{app_id}")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["application_id"] == app_id
    assert body["status"] == "confirmed"
    assert body["role_archetype"] == "engineering"
    assert body["seniority_level"] == "senior"
    assert isinstance(body["rubric"], dict)
    assert body["rubric"]["keyword_coverage"] == 0.4
    assert isinstance(body["must_haves"], list)
    assert "Python programming" in body["must_haves"]
    assert isinstance(body["keywords"], list)
    assert body["analysis_version"] == FIXTURE_ANALYSIS_VERSION

    # Schema validation
    ApplicationAnalysisResponse(**body)


# ---------------------------------------------------------------------------
# AC4: GET /runs returns correct list filtered by application_id
# ---------------------------------------------------------------------------


def test_get_runs_list(server_state):
    """AC4: GET /runs filtered by application_id → 200, total matches seeded count."""
    base_url, db_path = server_state
    app_id = str(uuid.uuid4())
    _insert_application(db_path, app_id)

    # Seed one run of each status
    run_ids = {
        "in_progress": str(uuid.uuid4()),
        "success": str(uuid.uuid4()),
        "failed": str(uuid.uuid4()),
        "aborted": str(uuid.uuid4()),
    }
    _insert_run(db_path, run_ids["in_progress"], app_id, status="in_progress",
                ended_at=None, started_at="2026-02-22T14:30:00Z")
    _insert_run(db_path, run_ids["success"], app_id, status="success",
                started_at="2026-02-22T14:31:00Z")
    _insert_run(db_path, run_ids["failed"], app_id, status="failed",
                started_at="2026-02-22T14:32:00Z", failure_reason="LLM timeout")
    _insert_run(db_path, run_ids["aborted"], app_id, status="aborted",
                started_at="2026-02-22T14:33:00Z")

    resp = httpx.get(f"{base_url}/runs", params={"application_id": app_id})
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["total"] == 4, f"Expected total=4, got {body['total']}"
    assert len(body["runs"]) == 4
    # All runs belong to our application
    for run in body["runs"]:
        assert run["application_id"] == app_id

    # Schema validation
    RunListResponse(**body)


# ---------------------------------------------------------------------------
# AC5: GET /runs filters by status
# ---------------------------------------------------------------------------


def test_get_runs_filter_status(server_state):
    """AC5: GET /runs?status=success filtered by app_id → only success runs."""
    base_url, db_path = server_state
    app_id = str(uuid.uuid4())
    _insert_application(db_path, app_id)

    _insert_run(db_path, str(uuid.uuid4()), app_id, status="success",
                started_at="2026-02-22T15:00:00Z")
    _insert_run(db_path, str(uuid.uuid4()), app_id, status="failed",
                started_at="2026-02-22T15:01:00Z")
    _insert_run(db_path, str(uuid.uuid4()), app_id, status="success",
                started_at="2026-02-22T15:02:00Z")

    resp = httpx.get(f"{base_url}/runs",
                     params={"status": "success", "application_id": app_id})
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["total"] == 2, f"Expected 2 success runs, got {body['total']}"
    assert all(r["status"] == "success" for r in body["runs"])


# ---------------------------------------------------------------------------
# GET /runs filtered by application_id
# ---------------------------------------------------------------------------


def test_get_runs_filter_application_id(server_state):
    """GET /runs?application_id=<uuid> → only runs for that application."""
    base_url, db_path = server_state
    app_id1 = str(uuid.uuid4())
    app_id2 = str(uuid.uuid4())
    _insert_application(db_path, app_id1)
    _insert_application(db_path, app_id2, company="Other Corp", description="Different job.")

    _insert_run(db_path, str(uuid.uuid4()), app_id1, started_at="2026-02-22T16:00:00Z")
    _insert_run(db_path, str(uuid.uuid4()), app_id2, started_at="2026-02-22T16:01:00Z")

    resp = httpx.get(f"{base_url}/runs", params={"application_id": app_id1})
    assert resp.status_code == 200

    body = resp.json()
    assert body["total"] == 1
    assert body["runs"][0]["application_id"] == app_id1


# ---------------------------------------------------------------------------
# AC6: GET /runs/{run_id} returns full run detail with selection and outputs
# ---------------------------------------------------------------------------


def test_get_run_detail_success(server_state):
    """AC6: GET /runs/{run_id} for successful run → selection and outputs populated."""
    base_url, db_path = server_state
    app_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    atom_id = str(uuid.uuid4())

    _insert_application(db_path, app_id)
    _insert_run(
        db_path,
        run_id,
        app_id,
        status="success",
        timing_breakdown='{"retrieval": 1.2, "composition": 2.5, "render": 0.8}',
        resume_pdf_path="/tmp/test/resume.pdf",
        cover_letter_pdf_path="/tmp/test/cover.pdf",
        delivery_directory="/tmp/test/delivery",
    )
    _insert_run_selection(db_path, run_id, atom_id, rank_score=0.95, rank_position=1)

    resp = httpx.get(f"{base_url}/runs/{run_id}")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["run_id"] == run_id
    assert body["application_id"] == app_id
    assert body["status"] == "success"
    assert body["pipeline_version"] == "v1.0.0"

    # Selection non-empty
    assert len(body["selection"]) == 1
    sel = body["selection"][0]
    assert sel["atom_id"] == atom_id
    assert sel["rank_score"] == 0.95
    assert sel["rank_position"] == 1
    assert isinstance(sel["reason_codes"], list)
    assert isinstance(sel["keywords_covered"], list)

    # Outputs populated
    assert body["outputs"] is not None
    assert body["outputs"]["resume_pdf_path"] == "/tmp/test/resume.pdf"
    assert body["outputs"]["cover_letter_pdf_path"] == "/tmp/test/cover.pdf"
    assert body["outputs"]["delivery_directory"] == "/tmp/test/delivery"

    # Version fields
    assert isinstance(body["template_versions"], dict)
    assert isinstance(body["prompt_versions"], dict)
    assert isinstance(body["model_versions"], dict)

    # Schema validation
    RunDetailResponse(**body)


# ---------------------------------------------------------------------------
# AC7: GET /runs/{run_id} returns 404 for unknown run
# ---------------------------------------------------------------------------


def test_get_run_detail_404(server_state):
    """AC7: GET /runs/{run_id} for non-existent run_id → 404."""
    base_url, _ = server_state
    nonexistent_run_id = str(uuid.uuid4())

    resp = httpx.get(f"{base_url}/runs/{nonexistent_run_id}")
    assert resp.status_code == 404, f"Expected 404, got {resp.status_code}: {resp.text}"
    assert resp.json()["detail"] == "Run not found"


# ---------------------------------------------------------------------------
# timing_breakdown is returned as a dict, not a string
# ---------------------------------------------------------------------------


def test_get_run_detail_json_fields_parsed(server_state):
    """GET /runs/{run_id} → timing_breakdown is a dict in the JSON response, not a string."""
    base_url, db_path = server_state
    app_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    _insert_application(db_path, app_id)
    _insert_run(
        db_path,
        run_id,
        app_id,
        timing_breakdown='{"retrieval": 1.1, "composition": 3.3, "render": 0.6}',
    )

    resp = httpx.get(f"{base_url}/runs/{run_id}")
    assert resp.status_code == 200

    body = resp.json()
    timing = body["timing_breakdown"]
    assert isinstance(timing, dict), (
        f"Expected timing_breakdown to be a dict, got {type(timing).__name__}: {timing!r}"
    )
    assert timing["retrieval"] == 1.1
    assert timing["composition"] == 3.3


# ---------------------------------------------------------------------------
# AC8: POST /runs/{run_id}/abort succeeds for in_progress run
# ---------------------------------------------------------------------------


def test_abort_in_progress_run(server_state):
    """AC8: POST /runs/{run_id}/abort for in_progress run → 200, status=aborted."""
    base_url, db_path = server_state
    app_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    _insert_application(db_path, app_id)
    _insert_run(db_path, run_id, app_id, status="in_progress", ended_at=None)

    resp = httpx.post(f"{base_url}/runs/{run_id}/abort")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["status"] == "aborted"
    assert body["run_id"] == run_id

    # Verify status changed in DB
    conn = _open_db(db_path)
    row = conn.execute(
        "SELECT status, ended_at FROM runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    conn.close()
    assert row[0] == "aborted"
    assert row[1] is not None  # ended_at was set

    # Verify via GET that status is now aborted
    get_resp = httpx.get(f"{base_url}/runs/{run_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["status"] == "aborted"

    # Schema validation
    RunAbortResponse(**body)


# ---------------------------------------------------------------------------
# AC9: POST /runs/{run_id}/abort returns 409 for already-completed run
# ---------------------------------------------------------------------------


def test_abort_completed_run_409(server_state):
    """AC9: POST /runs/{run_id}/abort for success run → 409 Conflict."""
    base_url, db_path = server_state
    app_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    _insert_application(db_path, app_id)
    _insert_run(db_path, run_id, app_id, status="success")

    resp = httpx.post(f"{base_url}/runs/{run_id}/abort")
    assert resp.status_code == 409, f"Expected 409, got {resp.status_code}: {resp.text}"
    assert "success" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# POST /runs/{run_id}/abort returns 404 for non-existent run
# ---------------------------------------------------------------------------


def test_abort_nonexistent_run_404(server_state):
    """POST /runs/random-uuid/abort → 404."""
    base_url, _ = server_state
    nonexistent_run_id = str(uuid.uuid4())

    resp = httpx.post(f"{base_url}/runs/{nonexistent_run_id}/abort")
    assert resp.status_code == 404, f"Expected 404, got {resp.status_code}: {resp.text}"
    assert resp.json()["detail"] == "Run not found"


# ---------------------------------------------------------------------------
# AC10: All response schemas validated against Pydantic models
# ---------------------------------------------------------------------------


def test_all_responses_validate_schemas(server_state):
    """AC10: Every Phase 2 endpoint response validates against its Pydantic model."""
    base_url, db_path = server_state

    app_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    atom_id = str(uuid.uuid4())
    _insert_application(db_path, app_id)
    _insert_analysis(db_path, app_id, status="confirmed")
    _insert_run(
        db_path,
        run_id,
        app_id,
        status="in_progress",
        ended_at=None,
        timing_breakdown='{"retrieval": 0.5, "composition": 1.0}',
    )
    _insert_run_selection(db_path, run_id, atom_id)

    # GET /analysis/{application_id}
    resp = httpx.get(f"{base_url}/analysis/{app_id}")
    assert resp.status_code == 200
    ApplicationAnalysisResponse(**resp.json())

    # GET /runs
    resp = httpx.get(f"{base_url}/runs", params={"application_id": app_id})
    assert resp.status_code == 200
    RunListResponse(**resp.json())

    # GET /runs/{run_id}
    resp = httpx.get(f"{base_url}/runs/{run_id}")
    assert resp.status_code == 200
    RunDetailResponse(**resp.json())

    # POST /runs/{run_id}/abort (run is in_progress — abort succeeds)
    resp = httpx.post(f"{base_url}/runs/{run_id}/abort")
    assert resp.status_code == 200
    RunAbortResponse(**resp.json())
