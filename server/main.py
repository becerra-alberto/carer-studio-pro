"""FastAPI server — local API for the job application asset pipeline.

Endpoints:
    POST /capture  — Accept a JD payload from the Chrome extension.
    GET  /status   — Health check with DB connectivity and migration info.
"""

from __future__ import annotations

import datetime
import logging
import os
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

import json

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from pipeline.analyzer import analyze_jd
from pipeline.llm import LLMInvocationError, LLMParseError
from server.config import ServerConfig
from server.models import (
    AnalyzeRequest,
    ApplicationAnalysisResponse,
    CaptureRequest,
    CaptureResponse,
    StatusResponse,
)

# ---------------------------------------------------------------------------
# Module-level state
# ---------------------------------------------------------------------------
_config = ServerConfig()
_startup_time: float = 0.0
_migrations_applied: int = 0


def _setup_logging(config: ServerConfig) -> None:
    """Configure rotating file logger."""
    log_path = Path(config.log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    handler = RotatingFileHandler(
        str(log_path),
        maxBytes=5 * 1024 * 1024,  # 5 MB
        backupCount=3,
        encoding="utf-8",
    )
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.DEBUG if config.debug else logging.INFO)


def _run_startup_migrations(config: ServerConfig) -> int:
    """Run pending migrations and return total count of applied migrations."""
    from pipeline.db.migrator import run_migrations, get_connection, _ensure_migrations_table, _get_applied_migrations

    db_path = str(config.db_path_resolved)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)

    run_migrations(db_path)

    # Count total applied migrations
    conn = get_connection(db_path)
    try:
        _ensure_migrations_table(conn)
        applied = _get_applied_migrations(conn)
        return len(applied)
    finally:
        conn.close()


def _get_db_connection() -> sqlite3.Connection:
    """Get a SQLite connection using the current config."""
    db_path = str(_config.db_path_resolved)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    global _startup_time, _migrations_applied, _config
    _config = ServerConfig()
    _setup_logging(_config)
    logger = logging.getLogger("server")
    logger.info("Server starting on port %d", _config.port)

    _migrations_applied = _run_startup_migrations(_config)
    logger.info("Migrations applied (total): %d", _migrations_applied)

    _startup_time = time.monotonic()
    logger.info("Server ready")
    yield
    logger.info("Server shutting down")


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(title="Carer Studio Pro — Local API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^chrome-extension://.*$",
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.post("/capture", response_model=CaptureResponse, status_code=201)
async def capture(payload: CaptureRequest) -> CaptureResponse:
    """Accept a JD payload and store it in the applications table."""
    logger = logging.getLogger("server.capture")
    application_id = str(uuid.uuid4())
    captured_at = payload.captured_at or datetime.datetime.now(datetime.timezone.utc).isoformat()
    source = "linkedin" if "linkedin.com" in payload.source_url else "manual"

    conn = _get_db_connection()
    try:
        conn.execute(
            """
            INSERT INTO applications
                (application_id, source, source_url, captured_at, company, job_title, location, description,
                 linkedin_job_id, work_arrangement, employment_type, seniority_level, status, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'captured', ?)
            """,
            (
                application_id,
                source,
                payload.source_url,
                captured_at,
                payload.company,
                payload.job_title,
                payload.location,
                payload.description,
                payload.linkedin_job_id,
                payload.work_arrangement,
                payload.employment_type,
                payload.seniority_level,
                payload.notes,
            ),
        )
        conn.commit()
        logger.info("Captured application %s for %s at %s", application_id, payload.job_title, payload.company)
    except Exception:
        conn.rollback()
        logger.exception("Failed to insert application")
        raise
    finally:
        conn.close()

    return CaptureResponse(application_id=application_id, status="captured")


@app.get("/status", response_model=StatusResponse)
async def status() -> StatusResponse:
    """Health check: DB connectivity, migration count, uptime."""
    db_connected = False
    try:
        conn = _get_db_connection()
        try:
            conn.execute("SELECT 1")
            db_connected = True
        finally:
            conn.close()
    except Exception:
        pass

    uptime = time.monotonic() - _startup_time if _startup_time else 0.0

    return StatusResponse(
        status="ok",
        db_connected=db_connected,
        migrations_applied=_migrations_applied,
        uptime_seconds=round(uptime, 2),
    )


@app.post("/analyze", response_model=ApplicationAnalysisResponse)
async def analyze(payload: AnalyzeRequest) -> ApplicationAnalysisResponse:
    """Trigger JD analysis for an application. Auto-confirms the result."""
    logger = logging.getLogger("server.analyze")
    application_id = payload.application_id

    conn = _get_db_connection()
    try:
        # 404 if application not found
        row = conn.execute(
            "SELECT 1 FROM applications WHERE application_id = ?",
            (application_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Application not found")

        # 409 if analysis already exists
        existing = conn.execute(
            "SELECT 1 FROM application_analysis WHERE application_id = ?",
            (application_id,),
        ).fetchone()
        if existing is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Analysis already exists. Use GET /analysis/{application_id} to retrieve it.",
            )

        # Run analysis (writes draft record to DB)
        try:
            result = analyze_jd(conn, application_id)
        except Exception as exc:
            logger.exception("Analysis failed for application_id=%s", application_id)
            raise HTTPException(status_code=500, detail=f"Analysis failed: {exc}")

        # Auto-confirm: update status in DB
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute(
            "UPDATE application_analysis SET status = 'confirmed', updated_at = ? WHERE application_id = ?",
            (now, application_id),
        )
        conn.commit()

        result["status"] = "confirmed"
        result["updated_at"] = now

        logger.info("Analysis confirmed for application_id=%s", application_id)
        return ApplicationAnalysisResponse(**result)
    finally:
        conn.close()


@app.get("/analysis/{application_id}", response_model=ApplicationAnalysisResponse)
async def get_analysis(application_id: str) -> ApplicationAnalysisResponse:
    """Retrieve an existing analysis record for an application."""
    conn = _get_db_connection()
    try:
        row = conn.execute(
            """SELECT application_id, role_archetype, seniority_level, status,
                      rubric, must_haves, nice_to_haves, keywords,
                      company_context, role_summary, analysis_version,
                      created_at, updated_at
               FROM application_analysis WHERE application_id = ?""",
            (application_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=404,
                detail=f"Analysis not found for application {application_id}",
            )
        return ApplicationAnalysisResponse(
            application_id=row[0],
            role_archetype=row[1],
            seniority_level=row[2],
            status=row[3],
            rubric=json.loads(row[4]),
            must_haves=json.loads(row[5]),
            nice_to_haves=json.loads(row[6]),
            keywords=json.loads(row[7]),
            company_context=row[8],
            role_summary=row[9],
            analysis_version=row[10],
            created_at=row[11],
            updated_at=row[12],
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# __main__ support
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    uvicorn.run(
        "server.main:app",
        host="127.0.0.1",
        port=_config.port,
        log_level="debug" if _config.debug else "info",
    )
