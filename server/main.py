"""FastAPI server — local API for the job application asset pipeline.

Endpoints are defined in server/routers/ modules and included here.
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from server import deps
from server.config import ServerConfig
from server.routers import applications, atoms, intelligence, runs, system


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


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    deps._config = ServerConfig()
    _setup_logging(deps._config)
    logger = logging.getLogger("server")
    logger.info("Server starting on port %d", deps._config.port)

    deps._migrations_applied = _run_startup_migrations(deps._config)
    logger.info("Migrations applied (total): %d", deps._migrations_applied)

    deps._startup_time = time.monotonic()
    logger.info("Server ready")
    yield
    logger.info("Server shutting down")


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(title="Career Studio Pro — Local API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^chrome-extension://.*$",
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include all domain routers
app.include_router(applications.router)
app.include_router(atoms.router)
app.include_router(intelligence.router)
app.include_router(runs.router)
app.include_router(system.router)


# ---------------------------------------------------------------------------
# __main__ support
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    uvicorn.run(
        "server.main:app",
        host="127.0.0.1",
        port=deps._config.port,
        log_level="debug" if deps._config.debug else "info",
    )
