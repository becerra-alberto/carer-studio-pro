"""Application endpoints — capture, analyze, status, search."""

from __future__ import annotations

import datetime
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from pipeline.analyzer import analyze_jd
from pipeline.search import search_applications
from pipeline.status import update_application_status
from server.deps import _get_db_connection
from server.models import (
    AnalyzeRequest,
    ApplicationAnalysisResponse,
    ApplicationSearchResponse,
    ApplicationSearchResult,
    CaptureRequest,
    CaptureResponse,
    UpdateStatusRequest,
    UpdateStatusResponse,
)

router = APIRouter(tags=["applications"])


@router.post("/capture", response_model=CaptureResponse, status_code=201)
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


@router.post("/analyze", response_model=ApplicationAnalysisResponse)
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


@router.get("/analysis/{application_id}", response_model=ApplicationAnalysisResponse)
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


@router.post("/applications/{application_id}/status", response_model=UpdateStatusResponse)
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


@router.get("/applications/search", response_model=ApplicationSearchResponse)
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
