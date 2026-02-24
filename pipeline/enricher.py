"""Enricher module — transforms raw atoms into career-coach-quality statements.

Applies career writing principles via LLM to produce compelling resume bullets,
then subjects each enrichment to an adversarial review that checks for fabrication,
exaggeration, and lost factual content.

Public API:
    enrich_atom()        — enrich a single atom (includes adversarial review)
    review_enrichment()  — standalone adversarial review
    enrich_atoms_batch() — batch enrich all accepted unenriched atoms
"""

from __future__ import annotations

import datetime
import json
import logging
import re
import sqlite3
import uuid
from typing import Any

from pipeline.intelligence.protocol import IntelligenceProvider
from pipeline.llm import LLMInvocationError, interpolate, load_prompt
from pipeline.models.enrichment import AtomScore, EnrichedAtom

logger = logging.getLogger(__name__)

ENRICHER_PROMPT = "enricher_v1.md"
REVIEWER_PROMPT = "enrichment_reviewer_v1.md"
PRINCIPLES_PROMPT = "career_writing_principles_v1.md"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _parse_json_response(raw: str) -> dict[str, Any]:
    """Extract and parse JSON from a provider response string.

    Handles plain JSON and JSON embedded in markdown code fences.

    Raises:
        ValueError: If no valid JSON can be extracted.
    """
    text = raw.strip()

    # 1. Try direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 2. Extract from ```json ... ``` fence
    fence_match = re.search(r"```json\s*\n(.*?)\n```", text, re.DOTALL)
    if fence_match:
        try:
            return json.loads(fence_match.group(1).strip())
        except json.JSONDecodeError:
            pass

    # 3. Strip any leading/trailing fence markers
    text = re.sub(r"^```(?:json)?\s*\n?", "", text)
    text = re.sub(r"\n?```\s*$", "", text)
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError as exc:
        raise ValueError(f"Cannot parse JSON from provider response: {exc}") from exc


def _compute_enrichment_version() -> str:
    """Return a deterministic enrichment version string from the prompt file hash."""
    _, _, file_hash = load_prompt(ENRICHER_PROMPT)
    return f"enricher:{file_hash[:16]}"


def _save_enriched_atom(conn: sqlite3.Connection, ea: EnrichedAtom) -> None:
    """Write (or replace) an EnrichedAtom record to the enriched_atoms table."""
    conn.execute(
        """INSERT OR REPLACE INTO enriched_atoms (
               enrichment_id, atom_id, enriched_text, enrichment_version,
               provider_name, model_id,
               score_technical_depth, score_commercial_relevance,
               score_seniority_signal, score_evidence_quality,
               score_clarity, score_overall,
               gap_labels, transformations_applied, support_flags,
               metric_placeholders, review_verdict, review_reasons,
               reviewer_provider, created_at, updated_at
           ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            ea.enrichment_id,
            ea.atom_id,
            ea.enriched_text,
            ea.enrichment_version,
            ea.provider_name,
            ea.model_id,
            ea.score_technical_depth,
            ea.score_commercial_relevance,
            ea.score_seniority_signal,
            ea.score_evidence_quality,
            ea.score_clarity,
            ea.score_overall,
            json.dumps(ea.gap_labels),
            json.dumps(ea.transformations_applied),
            json.dumps(ea.support_flags),
            json.dumps(ea.metric_placeholders),
            ea.review_verdict,
            json.dumps(ea.review_reasons),
            ea.reviewer_provider,
            ea.created_at,
            ea.updated_at,
        ),
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def enrich_atom(
    raw_atom_text: str,
    atom_type: str,
    atom_scores: AtomScore | None,
    provider: IntelligenceProvider,
    *,
    atom_id: str = "",
) -> EnrichedAtom:
    """Enrich a single atom using the intelligence provider.

    Applies career writing principles to transform the raw atom text into a
    compelling impact statement. Automatically runs adversarial review on the
    result. If the review call fails, review_verdict defaults to 'pending_review'.

    Args:
        raw_atom_text: The raw atom text to enrich.
        atom_type: Atom type string (e.g. 'achievement', 'responsibility').
        atom_scores: Optional baseline quality scores. When provided, gap_labels
            and dimension_scores are included in the enrichment prompt.
        provider: IntelligenceProvider for both enrichment and review invocations.
        atom_id: Optional atom identifier to embed in the returned EnrichedAtom.

    Returns:
        EnrichedAtom with review_verdict set.

    Raises:
        ValueError: If the provider returns malformed JSON for the enrichment step.
        LLMInvocationError: If the provider subprocess fails.
    """
    # --- Load prompts ---
    enricher_template, _, enricher_hash = load_prompt(ENRICHER_PROMPT)
    principles_template, _, _ = load_prompt(PRINCIPLES_PROMPT)

    enrichment_version = f"enricher:{enricher_hash[:16]}"

    # --- Build interpolation variables ---
    gap_labels_str = json.dumps(atom_scores.gap_labels if atom_scores else [])
    dimension_scores_str = (
        json.dumps(
            {
                "technical_depth": atom_scores.technical_depth,
                "commercial_relevance": atom_scores.commercial_relevance,
                "seniority_signal": atom_scores.seniority_signal,
                "evidence_quality": atom_scores.evidence_quality,
                "clarity": atom_scores.clarity,
                "overall": atom_scores.overall,
            }
        )
        if atom_scores
        else "{}"
    )

    variables = {
        "raw_atom_text": raw_atom_text,
        "atom_type": atom_type,
        "gap_labels": gap_labels_str,
        "dimension_scores": dimension_scores_str,
        "career_writing_principles": principles_template.strip(),
    }
    prompt = interpolate(enricher_template, variables)

    # --- Invoke provider (fail-closed) ---
    raw_response = provider.invoke(prompt)
    try:
        data = _parse_json_response(raw_response)
    except ValueError as exc:
        logger.error(
            "ENRICHER_PARSE_FAIL atom_id=%r raw_output=%.200s error=%s",
            atom_id,
            raw_response,
            exc,
        )
        raise

    enriched_text = data.get("enriched_text", "")
    if not enriched_text:
        raise ValueError(f"Enricher returned empty enriched_text for atom_id={atom_id!r}")

    transformations_applied: list[str] = data.get("transformations_applied", [])
    support_flags: list[str] = data.get("support_flags", [])
    metric_placeholders: list[str] = data.get("metric_placeholders", [])

    # --- Adversarial review (failure defaults to pending_review) ---
    try:
        verdict, reasons = review_enrichment(
            raw_atom_text,
            enriched_text,
            provider,
            support_flags=support_flags,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "REVIEW_FAIL atom_id=%r error=%s; defaulting review_verdict to pending_review",
            atom_id,
            exc,
        )
        verdict = "pending_review"
        reasons = []

    # --- Build score fields from atom_scores (or defaults) ---
    score_technical_depth = atom_scores.technical_depth if atom_scores else 0.0
    score_commercial_relevance = atom_scores.commercial_relevance if atom_scores else 0.0
    score_seniority_signal = atom_scores.seniority_signal if atom_scores else 0.0
    score_evidence_quality = atom_scores.evidence_quality if atom_scores else 0.0
    score_clarity = atom_scores.clarity if atom_scores else 0.0
    score_overall = atom_scores.overall if atom_scores else 0.0
    gap_labels: list[str] = list(atom_scores.gap_labels) if atom_scores else []

    now = datetime.datetime.now(datetime.timezone.utc).isoformat()

    return EnrichedAtom(
        enrichment_id=str(uuid.uuid4()),
        atom_id=atom_id,
        enriched_text=enriched_text,
        enrichment_version=enrichment_version,
        provider_name=provider.provider_name,
        model_id=getattr(provider, "model", "unknown"),
        score_technical_depth=score_technical_depth,
        score_commercial_relevance=score_commercial_relevance,
        score_seniority_signal=score_seniority_signal,
        score_evidence_quality=score_evidence_quality,
        score_clarity=score_clarity,
        score_overall=score_overall,
        gap_labels=gap_labels,
        transformations_applied=transformations_applied,
        support_flags=support_flags,
        metric_placeholders=metric_placeholders,
        review_verdict=verdict,
        review_reasons=reasons,
        reviewer_provider=provider.provider_name,
        created_at=now,
        updated_at=now,
    )


def review_enrichment(
    raw_text: str,
    enriched_text: str,
    provider: IntelligenceProvider,
    *,
    support_flags: list[str] | None = None,
) -> tuple[str, list[str]]:
    """Run adversarial review on an enriched atom.

    Checks for five violation types: unsupported_claim, exaggerated_scope,
    invented_metric, indefensible_in_interview, lost_factual_content.

    Args:
        raw_text: The original raw atom text (ground truth).
        enriched_text: The enriched version to evaluate.
        provider: IntelligenceProvider for review invocation.
        support_flags: Optional list of support flags from the enrichment step.
            Included in the reviewer prompt for context.

    Returns:
        Tuple of (verdict, reasons) where verdict is 'passed' or 'flagged'.
        On 'flagged', reasons contains strings like 'invented_metric: ...'.

    Raises:
        ValueError: If the provider returns malformed JSON.
        LLMInvocationError: If the provider subprocess fails.
    """
    reviewer_template, _, _ = load_prompt(REVIEWER_PROMPT)

    prompt = interpolate(
        reviewer_template,
        {
            "raw_atom_text": raw_text,
            "enriched_text": enriched_text,
            "support_flags": json.dumps(support_flags or []),
        },
    )

    raw_response = provider.invoke(prompt)
    try:
        data = _parse_json_response(raw_response)
    except ValueError as exc:
        logger.error(
            "REVIEWER_PARSE_FAIL raw_output=%.200s error=%s", raw_response, exc
        )
        raise

    verdict: str = data.get("verdict", "pending_review")
    reasons: list[str] = data.get("reasons", [])

    if verdict not in ("passed", "flagged"):
        logger.warning(
            "REVIEWER_UNKNOWN_VERDICT verdict=%r; treating as pending_review", verdict
        )
        verdict = "pending_review"

    return verdict, reasons


def enrich_atoms_batch(
    conn: sqlite3.Connection,
    *,
    provider: IntelligenceProvider,
    force: bool = False,
    dry_run: bool = False,
) -> list[EnrichedAtom]:
    """Batch enrich all accepted atoms lacking an enrichment for the current version.

    Args:
        conn: SQLite connection with all migrations applied.
        provider: IntelligenceProvider for enrichment and review.
        force: When True, re-enriches all accepted atoms regardless of existing
            enrichments. When False (default), skips atoms already enriched at
            the current enrichment_version.
        dry_run: When True, returns what would be enriched but writes nothing to DB.

    Returns:
        List of EnrichedAtom objects that were (or would be) written to the DB.
    """
    enrichment_version = _compute_enrichment_version()

    # --- Query atoms to enrich ---
    if force:
        rows = conn.execute(
            "SELECT atom_id, atom_type, text_canonical FROM atoms WHERE review_status = 'accepted'"
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT a.atom_id, a.atom_type, a.text_canonical
               FROM atoms a
               LEFT JOIN enriched_atoms ea
                   ON ea.atom_id = a.atom_id AND ea.enrichment_version = ?
               WHERE a.review_status = 'accepted'
                 AND ea.enrichment_id IS NULL""",
            (enrichment_version,),
        ).fetchall()

    results: list[EnrichedAtom] = []

    for atom_id, atom_type, text_canonical in rows:
        # --- Look up latest atom_score if available ---
        score_row = conn.execute(
            """SELECT score_id, atom_id, scorer_version, provider_name, model_id,
                      technical_depth, commercial_relevance, seniority_signal,
                      evidence_quality, clarity, overall, gap_labels, rationale, created_at
               FROM atom_scores
               WHERE atom_id = ?
               ORDER BY created_at DESC
               LIMIT 1""",
            (atom_id,),
        ).fetchone()

        atom_scores: AtomScore | None = None
        if score_row is not None:
            (
                score_id, _aid, scorer_version, pname, mid,
                tech, comm, sen, ev, clar, overall, gap_json, rat_json, cat,
            ) = score_row
            atom_scores = AtomScore(
                score_id=score_id,
                atom_id=_aid,
                scorer_version=scorer_version,
                provider_name=pname,
                model_id=mid,
                technical_depth=float(tech),
                commercial_relevance=float(comm),
                seniority_signal=float(sen),
                evidence_quality=float(ev),
                clarity=float(clar),
                overall=float(overall),
                gap_labels=json.loads(gap_json or "[]"),
                rationale=json.loads(rat_json or "{}"),
                created_at=cat,
            )

        # --- Enrich (fail-closed: skip atom on any error) ---
        try:
            enriched = enrich_atom(
                text_canonical,
                atom_type,
                atom_scores,
                provider,
                atom_id=atom_id,
            )
        except (ValueError, LLMInvocationError, Exception) as exc:  # noqa: BLE001
            logger.error(
                "BATCH_ENRICH_FAIL atom_id=%r error=%s; skipping",
                atom_id,
                exc,
            )
            continue

        results.append(enriched)

        # --- Persist unless dry run ---
        if not dry_run:
            try:
                _save_enriched_atom(conn, enriched)
                conn.commit()
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "BATCH_SAVE_FAIL atom_id=%r error=%s; rolling back",
                    atom_id,
                    exc,
                )
                conn.rollback()

    return results
