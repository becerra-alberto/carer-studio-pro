"""Run endpoints — list, detail, abort."""

from __future__ import annotations

import datetime
import json
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query

from server.deps import _get_db_connection
from server.models import (
    RunAbortResponse,
    RunDetailResponse,
    RunListResponse,
    RunOutputs,
    RunSelectionItem,
    RunSummary,
)

router = APIRouter(tags=["runs"])


@router.get("/runs", response_model=RunListResponse)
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


@router.get("/runs/{run_id}", response_model=RunDetailResponse)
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


@router.post("/runs/{run_id}/abort", response_model=RunAbortResponse)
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
