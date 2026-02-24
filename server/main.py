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
from typing import Literal, Optional

import json

import uvicorn
import hashlib

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from pipeline.analyzer import analyze_jd
from pipeline.atom_ops import add_atom, atom_health_report, retire_atom
from pipeline.dashboard import dashboard_summary
from pipeline.embeddings import build_embeddings
from pipeline.llm import LLMInvocationError, LLMParseError
from pipeline.regression import run_regressions
from pipeline.search import search_applications
from pipeline.status import update_application_status
from server.config import ServerConfig
from server.models import (
    AnalyzeRequest,
    ApplicationAnalysisResponse,
    ApplicationSearchResponse,
    ApplicationSearchResult,
    AtomHealthResponse,
    AtomScoreResponse,
    BatchTriggerResponse,
    BuildEmbeddingsResponse,
    CaptureRequest,
    CaptureResponse,
    CoverageGap,
    CreateAtomRequest,
    CreateAtomResponse,
    DashboardResponse,
    EmbeddingsStatusResponse,
    EnrichBatchRequest,
    EnrichmentDetail,
    EnrichmentResponse,
    EnrichmentStatusResponse,
    IntelligenceProviderInfo,
    IntelligenceStageStatus,
    RegressionDiffFixture,
    RegressionDiffResponse,
    RegressionFixtureResult,
    RegressionReportResponse,
    RegressionRunListResponse,
    RegressionRunRequest,
    RegressionRunResponse,
    RegressionRunSummary,
    RetireAtomRequest,
    RetireAtomResponse,
    RunAbortResponse,
    RunDetailResponse,
    RunListResponse,
    RunOutputs,
    RunSelectionItem,
    RunSummary,
    ScoreBatchRequest,
    StatusResponse,
    TaskResponse,
    UpdateStatusRequest,
    UpdateStatusResponse,
)
from server.tasks import create_task, get_task, update_task_status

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


@app.get("/runs", response_model=RunListResponse)
async def get_runs(
    status: Optional[Literal["in_progress", "success", "failed", "aborted"]] = Query(default=None),
    application_id: Optional[str] = Query(default=None),
    limit: int = Query(default=20, ge=1),
) -> RunListResponse:
    """List runs with optional filters for status and application_id."""
    limit = min(limit, 100)

    conditions = []
    params: list = []

    if status is not None:
        conditions.append("r.status = ?")
        params.append(status)

    if application_id is not None:
        conditions.append("r.application_id = ?")
        params.append(application_id)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    params.append(limit)

    conn = _get_db_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT r.run_id, r.application_id, a.company, a.job_title,
                   r.status, r.started_at, r.ended_at
            FROM runs r
            JOIN applications a ON r.application_id = a.application_id
            {where_clause}
            ORDER BY r.started_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

        runs = [
            RunSummary(
                run_id=row[0],
                application_id=row[1],
                company=row[2],
                role_title=row[3],
                status=row[4],
                started_at=row[5],
                ended_at=row[6],
            )
            for row in rows
        ]
        return RunListResponse(runs=runs, total=len(runs))
    finally:
        conn.close()


@app.get("/runs/{run_id}", response_model=RunDetailResponse)
async def get_run_detail(run_id: str) -> RunDetailResponse:
    """Retrieve full run details including selection and outputs."""
    conn = _get_db_connection()
    try:
        row = conn.execute(
            """
            SELECT r.run_id, r.application_id, a.company, a.job_title,
                   r.status, r.started_at, r.ended_at,
                   r.pipeline_version, r.template_versions, r.prompt_versions,
                   r.model_versions, r.failure_reason, r.hitl_overrides,
                   r.timing_breakdown,
                   o.resume_json, o.cover_letter_json, o.lint_report_json,
                   o.resume_pdf_path, o.cover_letter_pdf_path, o.delivery_directory
            FROM runs r
            JOIN applications a ON r.application_id = a.application_id
            LEFT JOIN run_outputs o ON r.run_id = o.run_id
            WHERE r.run_id = ?
            """,
            (run_id,),
        ).fetchone()

        if row is None:
            raise HTTPException(status_code=404, detail="Run not found")

        sel_rows = conn.execute(
            """
            SELECT atom_id, rank_score, rank_position, reason_codes, keywords_covered
            FROM run_selections
            WHERE run_id = ?
            ORDER BY rank_position
            """,
            (run_id,),
        ).fetchall()

        selection = [
            RunSelectionItem(
                atom_id=sel[0],
                rank_score=sel[1],
                rank_position=sel[2],
                reason_codes=json.loads(sel[3]) if sel[3] else [],
                keywords_covered=json.loads(sel[4]) if sel[4] else [],
            )
            for sel in sel_rows
        ]

        template_versions = json.loads(row[8]) if row[8] else {}
        prompt_versions = json.loads(row[9]) if row[9] else {}
        model_versions = json.loads(row[10]) if row[10] else {}
        hitl_overrides = json.loads(row[12]) if row[12] else {}
        timing_breakdown = json.loads(row[13]) if row[13] else {}

        has_outputs = any(row[i] is not None for i in range(14, 20))
        outputs = None
        if has_outputs:
            outputs = RunOutputs(
                resume_json=row[14],
                cover_letter_json=row[15],
                lint_report_json=row[16],
                resume_pdf_path=row[17],
                cover_letter_pdf_path=row[18],
                delivery_directory=row[19],
            )

        return RunDetailResponse(
            run_id=row[0],
            application_id=row[1],
            company=row[2],
            role_title=row[3],
            status=row[4],
            started_at=row[5],
            ended_at=row[6],
            pipeline_version=row[7],
            template_versions=template_versions,
            prompt_versions=prompt_versions,
            model_versions=model_versions,
            failure_reason=row[11],
            hitl_overrides=hitl_overrides,
            timing_breakdown=timing_breakdown,
            selection=selection,
            outputs=outputs,
        )
    finally:
        conn.close()


@app.post("/runs/{run_id}/abort", response_model=RunAbortResponse)
async def abort_run(run_id: str) -> RunAbortResponse:
    """Abort an in-progress run."""
    conn = _get_db_connection()
    try:
        row = conn.execute(
            "SELECT run_id, status FROM runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()

        if row is None:
            raise HTTPException(status_code=404, detail="Run not found")

        current_status = row[1]
        if current_status != "in_progress":
            raise HTTPException(
                status_code=409,
                detail=f"Run is not in progress (current status: {current_status})",
            )

        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute(
            "UPDATE runs SET status = 'aborted', ended_at = ? WHERE run_id = ?",
            (now, run_id),
        )
        conn.commit()

        return RunAbortResponse(run_id=run_id, status="aborted")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Background task runners
# ---------------------------------------------------------------------------
def _run_build_embeddings(task_id: str) -> None:
    """Execute build_embeddings in the background and update task status."""
    conn = _get_db_connection()
    try:
        update_task_status(conn, task_id, "running")
        result = build_embeddings(conn)
        update_task_status(conn, task_id, "completed", result)
    except Exception as exc:
        logger = logging.getLogger("server.embeddings")
        logger.exception("Background build_embeddings failed for task_id=%s", task_id)
        try:
            update_task_status(conn, task_id, "failed", {"error": str(exc)})
        except Exception:
            logger.exception("Failed to update task status to failed for task_id=%s", task_id)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Embedding endpoints
# ---------------------------------------------------------------------------
@app.post("/embeddings/build", response_model=BuildEmbeddingsResponse, status_code=202)
async def embeddings_build(background_tasks: BackgroundTasks) -> BuildEmbeddingsResponse:
    """Trigger an embedding build as a background task."""
    conn = _get_db_connection()
    try:
        task_id = create_task(conn, "build_embeddings", {})
    finally:
        conn.close()

    background_tasks.add_task(_run_build_embeddings, task_id)
    return BuildEmbeddingsResponse(task_id=task_id, status="pending")


@app.get("/embeddings/status", response_model=EmbeddingsStatusResponse)
async def embeddings_status() -> EmbeddingsStatusResponse:
    """Return embedding index status: current, stale, missing counts."""
    conn = _get_db_connection()
    try:
        # Get all accepted atoms with text_canonical
        atoms = conn.execute(
            "SELECT atom_id, text_canonical FROM atoms WHERE review_status = 'accepted'"
        ).fetchall()
        total_atoms = len(atoms)

        # Get existing embeddings keyed by atom_id
        existing = {}
        for row in conn.execute(
            "SELECT atom_id, text_canonical_hash FROM atom_embeddings"
        ).fetchall():
            existing[row[0]] = row[1]

        current = 0
        stale = 0
        missing = 0

        for atom_id, text_canonical in atoms:
            text_hash = hashlib.sha256(text_canonical.encode()).hexdigest()
            if atom_id not in existing:
                missing += 1
            elif existing[atom_id] == text_hash:
                current += 1
            else:
                stale += 1

        # Last successful build timestamp
        row = conn.execute(
            """SELECT completed_at FROM background_tasks
                WHERE task_type = 'build_embeddings' AND status = 'completed'
                ORDER BY completed_at DESC LIMIT 1"""
        ).fetchone()
        last_build_at = row[0] if row else None

        return EmbeddingsStatusResponse(
            total_atoms=total_atoms,
            current=current,
            stale=stale,
            missing=missing,
            last_build_at=last_build_at,
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Task polling endpoint
# ---------------------------------------------------------------------------
@app.get("/tasks/{task_id}", response_model=TaskResponse)
async def get_task_status(task_id: str) -> TaskResponse:
    """Poll a background task by ID."""
    conn = _get_db_connection()
    try:
        task = get_task(conn, task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        return TaskResponse(**task)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Regression background task runner
# ---------------------------------------------------------------------------
def _run_regression_task(task_id: str, fixture: Optional[str], live: bool) -> None:
    """Execute run_regressions in the background and update task status."""
    conn = _get_db_connection()
    try:
        update_task_status(conn, task_id, "running")
        fixture_names = [fixture] if fixture else None
        result = run_regressions(
            fixture_names=fixture_names,
            live=live,
            db_path=str(_config.db_path_resolved),
        )
        update_task_status(conn, task_id, "completed", result)
    except Exception as exc:
        logger = logging.getLogger("server.regressions")
        logger.exception("Background run_regressions failed for task_id=%s", task_id)
        try:
            update_task_status(conn, task_id, "failed", {"error": str(exc)})
        except Exception:
            logger.exception("Failed to update task status to failed for task_id=%s", task_id)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Regression endpoints
# ---------------------------------------------------------------------------
_STATUS_ORDER = {"pass": 0, "warn": 1, "fail": 2}


@app.post("/regressions/run", response_model=RegressionRunResponse, status_code=202)
async def regressions_run(
    payload: RegressionRunRequest,
    background_tasks: BackgroundTasks,
) -> RegressionRunResponse:
    """Trigger a regression run as a background task."""
    params = {}
    if payload.fixture is not None:
        params["fixture"] = payload.fixture
    params["live"] = payload.live

    conn = _get_db_connection()
    try:
        task_id = create_task(conn, "run_regressions", params)
    finally:
        conn.close()

    background_tasks.add_task(_run_regression_task, task_id, payload.fixture, payload.live)
    return RegressionRunResponse(task_id=task_id, status="pending")


@app.get("/regressions/runs", response_model=RegressionRunListResponse)
async def list_regression_runs() -> RegressionRunListResponse:
    """List regression runs ordered by started_at descending."""
    conn = _get_db_connection()
    try:
        rows = conn.execute(
            """SELECT regression_run_id, started_at, ended_at,
                      overall_status, mode, fixture_names
               FROM regression_runs
               ORDER BY started_at DESC"""
        ).fetchall()

        runs = [
            RegressionRunSummary(
                regression_run_id=row[0],
                started_at=row[1],
                ended_at=row[2],
                overall_status=row[3],
                mode=row[4],
                fixture_names=json.loads(row[5]) if row[5] else [],
            )
            for row in rows
        ]
        return RegressionRunListResponse(runs=runs)
    finally:
        conn.close()


@app.get("/regressions/runs/{regression_run_id}", response_model=RegressionReportResponse)
async def get_regression_report(regression_run_id: str) -> RegressionReportResponse:
    """Return the full regression report for a specific run."""
    conn = _get_db_connection()
    try:
        row = conn.execute(
            """SELECT regression_run_id, started_at, ended_at,
                      overall_status, mode, fixture_names,
                      prompt_versions, report_json
               FROM regression_runs
               WHERE regression_run_id = ?""",
            (regression_run_id,),
        ).fetchone()

        if row is None:
            raise HTTPException(status_code=404, detail="Regression run not found")

        fixture_rows = conn.execute(
            """SELECT fixture_name, analysis_status, selection_status,
                      lint_status, overall_status,
                      analysis_diffs, selection_diffs,
                      lint_scores, lint_threshold_results
               FROM regression_fixture_results
               WHERE regression_run_id = ?""",
            (regression_run_id,),
        ).fetchall()

        fixture_results = [
            RegressionFixtureResult(
                fixture_name=fr[0],
                analysis_status=fr[1],
                selection_status=fr[2],
                lint_status=fr[3],
                overall_status=fr[4],
                analysis_diffs=json.loads(fr[5]) if fr[5] else None,
                selection_diffs=json.loads(fr[6]) if fr[6] else None,
                lint_scores=json.loads(fr[7]) if fr[7] else None,
                lint_threshold_results=json.loads(fr[8]) if fr[8] else None,
            )
            for fr in fixture_rows
        ]

        return RegressionReportResponse(
            regression_run_id=row[0],
            started_at=row[1],
            ended_at=row[2],
            overall_status=row[3],
            mode=row[4],
            fixture_names=json.loads(row[5]) if row[5] else [],
            prompt_versions=json.loads(row[6]) if row[6] else {},
            report_json=row[7],
            fixture_results=fixture_results,
        )
    finally:
        conn.close()


@app.get("/regressions/diff", response_model=RegressionDiffResponse)
async def get_regression_diff(
    baseline: str = Query(...),
    current: str = Query(...),
) -> RegressionDiffResponse:
    """Return a structured diff between two regression runs."""
    conn = _get_db_connection()
    try:
        # Fetch both runs
        baseline_row = conn.execute(
            "SELECT regression_run_id, prompt_versions, overall_status FROM regression_runs WHERE regression_run_id = ?",
            (baseline,),
        ).fetchone()
        current_row = conn.execute(
            "SELECT regression_run_id, prompt_versions, overall_status FROM regression_runs WHERE regression_run_id = ?",
            (current,),
        ).fetchone()

        if baseline_row is None and current_row is None:
            raise HTTPException(status_code=404, detail=f"Regression runs not found: {baseline}, {current}")
        if baseline_row is None:
            raise HTTPException(status_code=404, detail=f"Baseline regression run not found: {baseline}")
        if current_row is None:
            raise HTTPException(status_code=404, detail=f"Current regression run not found: {current}")

        # Compare prompt versions
        baseline_prompts = json.loads(baseline_row[1]) if baseline_row[1] else {}
        current_prompts = json.loads(current_row[1]) if current_row[1] else {}
        changed_prompts: dict[str, dict[str, str]] = {}
        all_prompt_keys = set(baseline_prompts.keys()) | set(current_prompts.keys())
        for key in all_prompt_keys:
            b_val = baseline_prompts.get(key, "")
            c_val = current_prompts.get(key, "")
            if b_val != c_val:
                changed_prompts[key] = {"baseline": b_val, "current": c_val}

        # Fetch fixture results for both runs
        baseline_fixtures = {}
        for fr in conn.execute(
            """SELECT fixture_name, overall_status, selection_diffs, lint_scores
               FROM regression_fixture_results WHERE regression_run_id = ?""",
            (baseline,),
        ).fetchall():
            baseline_fixtures[fr[0]] = {
                "overall_status": fr[1],
                "selection_diffs": json.loads(fr[2]) if fr[2] else {},
                "lint_scores": json.loads(fr[3]) if fr[3] else {},
            }

        current_fixtures = {}
        for fr in conn.execute(
            """SELECT fixture_name, overall_status, selection_diffs, lint_scores
               FROM regression_fixture_results WHERE regression_run_id = ?""",
            (current,),
        ).fetchall():
            current_fixtures[fr[0]] = {
                "overall_status": fr[1],
                "selection_diffs": json.loads(fr[2]) if fr[2] else {},
                "lint_scores": json.loads(fr[3]) if fr[3] else {},
            }

        # Build per-fixture diffs
        all_fixture_names = sorted(set(baseline_fixtures.keys()) | set(current_fixtures.keys()))
        fixture_diffs: list[RegressionDiffFixture] = []
        improved_count = 0
        regressed_count = 0
        unchanged_count = 0

        for fname in all_fixture_names:
            b_data = baseline_fixtures.get(fname, {})
            c_data = current_fixtures.get(fname, {})
            b_status = b_data.get("overall_status", "pass")
            c_status = c_data.get("overall_status", "pass")

            b_order = _STATUS_ORDER.get(b_status, 0)
            c_order = _STATUS_ORDER.get(c_status, 0)

            if c_order < b_order:
                direction = "improved"
                improved_count += 1
            elif c_order > b_order:
                direction = "regressed"
                regressed_count += 1
            else:
                direction = "unchanged"
                unchanged_count += 1

            # Selection changes
            b_sel = b_data.get("selection_diffs", {})
            c_sel = c_data.get("selection_diffs", {})
            selection_changes = None
            if b_sel != c_sel:
                selection_changes = {"baseline": b_sel, "current": c_sel}

            # Metric changes
            b_scores = b_data.get("lint_scores", {})
            c_scores = c_data.get("lint_scores", {})
            metric_changes = None
            all_metrics = set(b_scores.keys()) | set(c_scores.keys())
            if all_metrics:
                mc: dict[str, Any] = {}
                for metric in all_metrics:
                    b_val = b_scores.get(metric)
                    c_val = c_scores.get(metric)
                    if b_val != c_val:
                        mc[metric] = {"baseline": b_val, "current": c_val}
                if mc:
                    metric_changes = mc

            fixture_diffs.append(
                RegressionDiffFixture(
                    fixture_name=fname,
                    baseline_status=b_status,
                    current_status=c_status,
                    direction=direction,
                    selection_changes=selection_changes,
                    metric_changes=metric_changes,
                )
            )

        # Net summary
        b_overall_order = _STATUS_ORDER.get(baseline_row[2], 0)
        c_overall_order = _STATUS_ORDER.get(current_row[2], 0)
        if c_overall_order < b_overall_order:
            net_direction = "improved"
        elif c_overall_order > b_overall_order:
            net_direction = "regressed"
        else:
            net_direction = "unchanged"

        summary = {
            "baseline_overall": baseline_row[2],
            "current_overall": current_row[2],
            "net_direction": net_direction,
            "improved": improved_count,
            "regressed": regressed_count,
            "unchanged": unchanged_count,
        }

        return RegressionDiffResponse(
            baseline_id=baseline,
            current_id=current,
            changed_prompts=changed_prompts,
            fixtures=fixture_diffs,
            summary=summary,
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Module J — Application Tracker endpoints
# ---------------------------------------------------------------------------

_ALL_STATUSES = ["captured", "drafted", "applied", "interviewing", "rejected", "offer"]


@app.get("/dashboard", response_model=DashboardResponse)
async def dashboard() -> DashboardResponse:
    """Return the application tracker status dashboard."""
    conn = _get_db_connection()
    try:
        summary = dashboard_summary(conn)
    finally:
        conn.close()

    # Normalise status_counts -> applications_by_status, ensuring all statuses present
    raw_counts: dict[str, int] = summary.get("status_counts", {})
    applications_by_status = {s: raw_counts.get(s, 0) for s in _ALL_STATUSES}

    return DashboardResponse(
        applications_by_status=applications_by_status,
        last_application_at=summary.get("last_application_at"),
        this_week_count=summary.get("this_week_count", 0),
        this_month_count=summary.get("this_month_count", 0),
        avg_lint_score=summary.get("avg_lint_score"),
        intermediate_state_applications=summary.get("intermediate_state_applications", []),
    )


@app.post("/applications/{application_id}/status", response_model=UpdateStatusResponse)
async def update_status(
    application_id: str,
    payload: UpdateStatusRequest,
) -> UpdateStatusResponse:
    """Update an application's status via the state machine."""
    conn = _get_db_connection()
    try:
        result = update_application_status(conn, application_id, payload.status, payload.note)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=422, detail=msg)
    finally:
        conn.close()

    return UpdateStatusResponse(**result)


@app.get("/applications/search", response_model=ApplicationSearchResponse)
async def search(
    company: Optional[str] = Query(default=None),
    role: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    since: Optional[str] = Query(default=None),
    until: Optional[str] = Query(default=None),
    atom_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1),
) -> ApplicationSearchResponse:
    """Search applications with optional filters."""
    limit = min(limit, 200)

    conn = _get_db_connection()
    try:
        rows = search_applications(
            conn,
            company=company,
            role=role,
            status=status,
            since=since,
            until=until,
            atom_id=atom_id,
            limit=limit,
        )
    finally:
        conn.close()

    results = [ApplicationSearchResult(**r) for r in rows]
    return ApplicationSearchResponse(results=results, total=len(results))


# ---------------------------------------------------------------------------
# Module K — Atom Health & Operations endpoints
# ---------------------------------------------------------------------------


@app.get("/atoms/health", response_model=AtomHealthResponse)
async def get_atom_health() -> AtomHealthResponse:
    """Return atom database health report."""
    conn = _get_db_connection()
    try:
        report = atom_health_report(conn)

        # Compute recency buckets for accepted atoms
        try:
            row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN created_at >= datetime('now', '-6 months') THEN 1 ELSE 0 END),
                    SUM(CASE WHEN created_at < datetime('now', '-6 months')
                              AND created_at >= datetime('now', '-18 months') THEN 1 ELSE 0 END),
                    SUM(CASE WHEN created_at < datetime('now', '-18 months')
                              AND created_at >= datetime('now', '-36 months') THEN 1 ELSE 0 END),
                    SUM(CASE WHEN created_at < datetime('now', '-36 months') THEN 1 ELSE 0 END)
                FROM atoms
                WHERE review_status = 'accepted'
                """
            ).fetchone()
            recency_buckets: dict[str, int] = {
                "<6mo": int(row[0] or 0),
                "6-18mo": int(row[1] or 0),
                "18-36mo": int(row[2] or 0),
                "3+yr": int(row[3] or 0),
            }
        except Exception:
            recency_buckets = {"<6mo": 0, "6-18mo": 0, "18-36mo": 0, "3+yr": 0}

        # Compute coverage gaps: roles with no accepted non-retired atoms
        try:
            gap_rows = conn.execute(
                """
                SELECT r.role_id, r.company, r.title
                FROM roles r
                WHERE NOT EXISTS (
                    SELECT 1 FROM atoms a
                    WHERE a.role_id = r.role_id
                      AND a.review_status = 'accepted'
                      AND (a.retirement_status IS NULL OR a.retirement_status != 'retired')
                )
                """
            ).fetchall()
            coverage_gaps = [
                CoverageGap(role_id=g[0], company=g[1], title=g[2])
                for g in gap_rows
            ]
        except Exception:
            coverage_gaps = []

        return AtomHealthResponse(
            last_ingestion_date=report.get("last_created_at"),
            last_updated_date=report.get("last_updated_at"),
            recency_buckets=recency_buckets,
            pending_count=report.get("pending_count", 0),
            unquantified_count=report.get("unquantified_count", 0),
            zero_selection_count=report.get("zero_selection_count", 0),
            retired_count=report.get("retired_count", 0),
            coverage_gaps=coverage_gaps,
        )
    finally:
        conn.close()


@app.post("/atoms", response_model=CreateAtomResponse, status_code=201)
async def create_atom(payload: CreateAtomRequest) -> CreateAtomResponse:
    """Create a manual atom with pending review status."""
    logger = logging.getLogger("server.atoms")
    tags_str: str | None = None
    if payload.tags:
        tags_str = ",".join(payload.tags)

    conn = _get_db_connection()
    try:
        try:
            atom_id = add_atom(
                conn,
                atom_type=payload.atom_type,
                text=payload.text_canonical,
                role_id=payload.role_id,
                tags=tags_str,
            )
        except ValueError as exc:
            msg = str(exc)
            if "Invalid atom_type" in msg:
                raise HTTPException(status_code=422, detail=msg)
            if "Role not found" in msg:
                raise HTTPException(status_code=404, detail=msg)
            raise HTTPException(status_code=422, detail=msg)

        row = conn.execute(
            "SELECT atom_id, atom_type, text_canonical, review_status, created_at FROM atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()

        logger.info("Created manual atom %s of type %s", atom_id, payload.atom_type)
        return CreateAtomResponse(
            atom_id=row[0],
            atom_type=row[1],
            text_canonical=row[2],
            review_status=row[3],
            created_at=row[4],
        )
    finally:
        conn.close()


@app.patch("/atoms/{atom_id}/retire", response_model=RetireAtomResponse)
async def retire_atom_endpoint(atom_id: str, payload: RetireAtomRequest) -> RetireAtomResponse:
    """Retire an atom, excluding it from future retrieval."""
    logger = logging.getLogger("server.atoms")
    conn = _get_db_connection()
    try:
        try:
            retire_atom(conn, atom_id, reason=payload.reason)
        except ValueError as exc:
            msg = str(exc)
            if "Atom not found" in msg:
                raise HTTPException(status_code=404, detail=msg)
            raise HTTPException(status_code=422, detail=msg)

        row = conn.execute(
            "SELECT atom_id, retirement_status, retirement_reason, text_canonical, updated_at FROM atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()

        logger.info("Retired atom %s", atom_id)
        return RetireAtomResponse(
            atom_id=row[0],
            retirement_status=row[1],
            retirement_reason=row[2],
            text_canonical_preview=row[3][:80],
            updated_at=row[4],
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Module S — Intelligence Provider endpoints
# ---------------------------------------------------------------------------

_INTELLIGENCE_PROVIDER_CATALOG: list[dict[str, str]] = [
    {
        "provider_type": "claude_subprocess",
        "description": "Runs 'claude -p' as a local subprocess. Requires the Claude CLI on PATH.",
    },
]


@app.get("/intelligence/status", response_model=list[IntelligenceStageStatus])
async def intelligence_status() -> list[IntelligenceStageStatus]:
    """Return live health check results for all intelligence stages."""
    import time

    from pipeline.intelligence.protocol import IntelligenceStage
    from pipeline.intelligence.registry import get_registry

    registry = get_registry()
    results: list[IntelligenceStageStatus] = []

    for stage in IntelligenceStage:
        provider_type, model = registry._stage_config(stage.value)
        provider = registry._get_or_create(provider_type, model)

        t0 = time.perf_counter()
        try:
            healthy = provider.health_check()
            latency_ms: float | None = (time.perf_counter() - t0) * 1000
        except Exception:
            healthy = False
            latency_ms = None

        results.append(
            IntelligenceStageStatus(
                stage=stage.value,
                provider_name=provider.provider_name,
                model_id=model,
                healthy=healthy,
                latency_ms=latency_ms,
            )
        )

    return results


@app.get("/intelligence/providers", response_model=list[IntelligenceProviderInfo])
async def intelligence_providers() -> list[IntelligenceProviderInfo]:
    """Return available intelligence provider types and their descriptions."""
    return [
        IntelligenceProviderInfo(
            provider_type=entry["provider_type"],
            description=entry["description"],
        )
        for entry in _INTELLIGENCE_PROVIDER_CATALOG
    ]


# ---------------------------------------------------------------------------
# Story 5.1 — Enrichment and Scoring endpoints
# ---------------------------------------------------------------------------


def _run_enrich_atoms(task_id: str, force: bool) -> None:
    """Execute enrich_atoms_batch in the background and update task status."""
    from pipeline.enricher import enrich_atoms_batch
    from pipeline.intelligence.protocol import IntelligenceStage
    from pipeline.intelligence.registry import get_registry

    conn = _get_db_connection()
    try:
        update_task_status(conn, task_id, "running")
        provider = get_registry().get_provider(IntelligenceStage.ENRICHMENT)
        results = enrich_atoms_batch(conn, provider=provider, force=force)
        update_task_status(
            conn,
            task_id,
            "completed",
            {"enriched_count": len(results)},
        )
    except Exception as exc:
        logger = logging.getLogger("server.enrich")
        logger.exception("Background enrich_atoms_batch failed for task_id=%s", task_id)
        try:
            update_task_status(conn, task_id, "failed", {"error": str(exc)})
        except Exception:
            logger.exception("Failed to update task status to failed for task_id=%s", task_id)
    finally:
        conn.close()


def _run_score_atoms(task_id: str) -> None:
    """Execute score_atoms_batch in the background and update task status."""
    from pipeline.atom_scorer import score_atoms_batch
    from pipeline.intelligence.protocol import IntelligenceStage
    from pipeline.intelligence.registry import get_registry

    conn = _get_db_connection()
    try:
        update_task_status(conn, task_id, "running")
        provider = get_registry().get_provider(IntelligenceStage.SCORING)
        results = score_atoms_batch(conn, provider=provider)
        update_task_status(
            conn,
            task_id,
            "completed",
            {"scored_count": len(results)},
        )
    except Exception as exc:
        logger = logging.getLogger("server.score")
        logger.exception("Background score_atoms_batch failed for task_id=%s", task_id)
        try:
            update_task_status(conn, task_id, "failed", {"error": str(exc)})
        except Exception:
            logger.exception("Failed to update task status to failed for task_id=%s", task_id)
    finally:
        conn.close()


@app.get("/atoms/enrichment/status", response_model=EnrichmentStatusResponse)
async def atoms_enrichment_status() -> EnrichmentStatusResponse:
    """Aggregate enrichment dashboard: enriched, pending, and flagged atom counts."""
    conn = _get_db_connection()
    try:
        # Enriched: atoms that have at least one enriched_atoms row
        enriched_count: int = conn.execute(
            """SELECT COUNT(DISTINCT atom_id) FROM enriched_atoms"""
        ).fetchone()[0]

        # Pending: accepted atoms with no enriched_atoms row
        pending_count: int = conn.execute(
            """SELECT COUNT(*)
               FROM atoms a
               WHERE a.review_status = 'accepted'
                 AND NOT EXISTS (
                     SELECT 1 FROM enriched_atoms ea WHERE ea.atom_id = a.atom_id
                 )"""
        ).fetchone()[0]

        # Flagged: enriched atoms whose review_verdict is 'flagged'
        flagged_count: int = conn.execute(
            """SELECT COUNT(DISTINCT atom_id) FROM enriched_atoms WHERE review_verdict = 'flagged'"""
        ).fetchone()[0]

        # Provider breakdown: count enriched atoms by provider_name
        provider_rows = conn.execute(
            """SELECT provider_name, COUNT(DISTINCT atom_id)
               FROM enriched_atoms
               GROUP BY provider_name"""
        ).fetchall()
        by_provider: dict[str, int] = {row[0]: row[1] for row in provider_rows}

        return EnrichmentStatusResponse(
            enriched_count=enriched_count,
            pending_count=pending_count,
            flagged_count=flagged_count,
            by_provider=by_provider,
        )
    finally:
        conn.close()


@app.get("/atoms/{atom_id}/enrichment", response_model=EnrichmentResponse)
async def atom_enrichment(atom_id: str) -> EnrichmentResponse:
    """Return enrichment detail for a single atom. Returns 200 with enrichment=null if no enrichment exists."""
    conn = _get_db_connection()
    try:
        atom_row = conn.execute(
            "SELECT atom_id, text_canonical, review_status FROM atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()

        if atom_row is None:
            raise HTTPException(
                status_code=404,
                detail=f"Atom not found: {atom_id}",
            )

        atom_id_db, text_canonical, review_status = atom_row

        # Fetch the most recent enrichment row if it exists
        enrichment_row = conn.execute(
            """SELECT enrichment_id, enriched_text, enrichment_version,
                      provider_name, model_id,
                      score_technical_depth, score_commercial_relevance,
                      score_seniority_signal, score_evidence_quality,
                      score_clarity, score_overall,
                      gap_labels, transformations_applied, support_flags,
                      metric_placeholders, review_verdict, review_reasons,
                      reviewer_provider, created_at, updated_at
               FROM enriched_atoms
               WHERE atom_id = ?
               ORDER BY created_at DESC
               LIMIT 1""",
            (atom_id,),
        ).fetchone()

        enrichment: Optional[EnrichmentDetail] = None
        if enrichment_row is not None:
            enrichment = EnrichmentDetail(
                enrichment_id=enrichment_row[0],
                enriched_text=enrichment_row[1],
                enrichment_version=enrichment_row[2],
                provider_name=enrichment_row[3],
                model_id=enrichment_row[4],
                score_technical_depth=enrichment_row[5],
                score_commercial_relevance=enrichment_row[6],
                score_seniority_signal=enrichment_row[7],
                score_evidence_quality=enrichment_row[8],
                score_clarity=enrichment_row[9],
                score_overall=enrichment_row[10],
                gap_labels=json.loads(enrichment_row[11] or "[]"),
                transformations_applied=json.loads(enrichment_row[12] or "[]"),
                support_flags=json.loads(enrichment_row[13] or "[]"),
                metric_placeholders=json.loads(enrichment_row[14] or "[]"),
                review_verdict=enrichment_row[15],
                review_reasons=json.loads(enrichment_row[16] or "[]"),
                reviewer_provider=enrichment_row[17],
                created_at=enrichment_row[18],
                updated_at=enrichment_row[19],
            )

        return EnrichmentResponse(
            atom_id=atom_id_db,
            text_canonical=text_canonical,
            review_status=review_status,
            enrichment=enrichment,
        )
    finally:
        conn.close()


@app.get("/atoms/{atom_id}/scores", response_model=AtomScoreResponse)
async def atom_scores(atom_id: str) -> AtomScoreResponse:
    """Return the multi-dimensional score vector for a single atom. Returns 404 if no scores row exists."""
    conn = _get_db_connection()
    try:
        score_row = conn.execute(
            """SELECT score_id, atom_id, scorer_version, provider_name, model_id,
                      technical_depth, commercial_relevance, seniority_signal,
                      evidence_quality, clarity, overall,
                      gap_labels, rationale, created_at
               FROM atom_scores
               WHERE atom_id = ?
               ORDER BY created_at DESC
               LIMIT 1""",
            (atom_id,),
        ).fetchone()

        if score_row is None:
            raise HTTPException(
                status_code=404,
                detail=f"No scores found for atom: {atom_id}",
            )

        return AtomScoreResponse(
            score_id=score_row[0],
            atom_id=score_row[1],
            scorer_version=score_row[2],
            provider_name=score_row[3],
            model_id=score_row[4],
            technical_depth=score_row[5],
            commercial_relevance=score_row[6],
            seniority_signal=score_row[7],
            evidence_quality=score_row[8],
            clarity=score_row[9],
            overall=score_row[10],
            gap_labels=json.loads(score_row[11] or "[]"),
            rationale=json.loads(score_row[12] or "{}"),
            created_at=score_row[13],
        )
    finally:
        conn.close()


@app.post("/atoms/enrich", response_model=BatchTriggerResponse, status_code=202)
async def atoms_enrich(
    payload: EnrichBatchRequest,
    background_tasks: BackgroundTasks,
) -> BatchTriggerResponse:
    """Trigger batch atom enrichment as a background task."""
    params = {"force": payload.force}
    conn = _get_db_connection()
    try:
        task_id = create_task(conn, "enrich_atoms", params)
    finally:
        conn.close()

    background_tasks.add_task(_run_enrich_atoms, task_id, payload.force)
    return BatchTriggerResponse(task_id=task_id)


@app.post("/atoms/score", response_model=BatchTriggerResponse, status_code=202)
async def atoms_score(
    payload: ScoreBatchRequest,
    background_tasks: BackgroundTasks,
) -> BatchTriggerResponse:
    """Trigger batch atom scoring as a background task."""
    conn = _get_db_connection()
    try:
        task_id = create_task(conn, "score_atoms", {})
    finally:
        conn.close()

    background_tasks.add_task(_run_score_atoms, task_id)
    return BatchTriggerResponse(task_id=task_id)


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
