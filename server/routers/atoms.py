"""Atom endpoints — health, create, retire, enrichment, scores, batch operations."""

from __future__ import annotations

import json
import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException

from pipeline.atom_ops import add_atom, atom_health_report, retire_atom
from server.deps import _get_db_connection
from server.models import (
    AtomHealthResponse,
    AtomScoreResponse,
    BatchTriggerResponse,
    CoverageGap,
    CreateAtomRequest,
    CreateAtomResponse,
    EnrichBatchRequest,
    EnrichmentDetail,
    EnrichmentResponse,
    EnrichmentStatusResponse,
    RetireAtomRequest,
    RetireAtomResponse,
    ScoreBatchRequest,
)
from server.tasks import create_task, update_task_status

router = APIRouter(tags=["atoms"])


# ---------------------------------------------------------------------------
# Background task runners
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


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@router.get("/atoms/health", response_model=AtomHealthResponse)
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


@router.post("/atoms", response_model=CreateAtomResponse, status_code=201)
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


@router.patch("/atoms/{atom_id}/retire", response_model=RetireAtomResponse)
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


@router.get("/atoms/enrichment/status", response_model=EnrichmentStatusResponse)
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


@router.get("/atoms/{atom_id}/enrichment", response_model=EnrichmentResponse)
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


@router.get("/atoms/{atom_id}/scores", response_model=AtomScoreResponse)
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


@router.post("/atoms/enrich", response_model=BatchTriggerResponse, status_code=202)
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


@router.post("/atoms/score", response_model=BatchTriggerResponse, status_code=202)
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
