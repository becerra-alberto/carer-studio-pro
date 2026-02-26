"""System endpoints — status, dashboard, tasks, embeddings, regressions."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query

from pipeline.dashboard import dashboard_summary
from pipeline.embeddings import build_embeddings
from pipeline.regression import run_regressions
from server.deps import _config, _get_db_connection, _migrations_applied, _startup_time
from server.models import (
    BuildEmbeddingsResponse,
    DashboardResponse,
    EmbeddingsStatusResponse,
    RegressionDiffFixture,
    RegressionDiffResponse,
    RegressionFixtureResult,
    RegressionReportResponse,
    RegressionRunListResponse,
    RegressionRunRequest,
    RegressionRunResponse,
    RegressionRunSummary,
    StatusResponse,
    TaskResponse,
)
from server.tasks import create_task, get_task, update_task_status

router = APIRouter(tags=["system"])

_ALL_STATUSES = ["captured", "drafted", "applied", "interviewing", "rejected", "offer"]


@router.get("/status", response_model=StatusResponse)
async def status() -> StatusResponse:
    """Health check: DB connectivity, migration count, uptime."""
    # Import fresh values from deps (module-level vars are mutated by lifespan)
    from server import deps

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

    uptime = time.monotonic() - deps._startup_time if deps._startup_time else 0.0

    return StatusResponse(
        status="ok",
        db_connected=db_connected,
        migrations_applied=deps._migrations_applied,
        uptime_seconds=round(uptime, 2),
    )


@router.get("/dashboard", response_model=DashboardResponse)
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


# ---------------------------------------------------------------------------
# Task polling
# ---------------------------------------------------------------------------
@router.get("/tasks/{task_id}", response_model=TaskResponse)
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
# Embedding endpoints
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


@router.post("/embeddings/build", response_model=BuildEmbeddingsResponse, status_code=202)
async def embeddings_build(background_tasks: BackgroundTasks) -> BuildEmbeddingsResponse:
    """Trigger an embedding build as a background task."""
    conn = _get_db_connection()
    try:
        task_id = create_task(conn, "build_embeddings", {})
    finally:
        conn.close()

    background_tasks.add_task(_run_build_embeddings, task_id)
    return BuildEmbeddingsResponse(task_id=task_id, status="pending")


@router.get("/embeddings/status", response_model=EmbeddingsStatusResponse)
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
# Regression endpoints
# ---------------------------------------------------------------------------
_STATUS_ORDER = {"pass": 0, "warn": 1, "fail": 2}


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


@router.post("/regressions/run", response_model=RegressionRunResponse, status_code=202)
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


@router.get("/regressions/runs", response_model=RegressionRunListResponse)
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


@router.get("/regressions/runs/{regression_run_id}", response_model=RegressionReportResponse)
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


@router.get("/regressions/diff", response_model=RegressionDiffResponse)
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
