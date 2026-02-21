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

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from server.config import ServerConfig
from server.models import CaptureRequest, CaptureResponse, StatusResponse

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
