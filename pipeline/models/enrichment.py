"""Frozen dataclasses for enriched atoms and atom scores.

Enrichment produces a separate EnrichedAtom record per (atom_id, enrichment_version)
pair, preserving full history. AtomScore is computed against raw atom text to establish
a baseline before any transformation.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class EnrichedAtom:
    """A single enrichment result for one atom at one enrichment version."""

    enrichment_id: str
    atom_id: str
    enriched_text: str
    enrichment_version: str
    provider_name: str
    model_id: str
    score_technical_depth: float
    score_commercial_relevance: float
    score_seniority_signal: float
    score_evidence_quality: float
    score_clarity: float
    score_overall: float
    gap_labels: list[str]
    transformations_applied: list[str]
    support_flags: list[str]
    metric_placeholders: list[str]
    review_verdict: str = "pending_review"
    review_reasons: list[str] = field(default_factory=list)
    reviewer_provider: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class AtomScore:
    """Baseline quality scores for a raw atom at one scorer version."""

    score_id: str
    atom_id: str
    scorer_version: str
    provider_name: str
    model_id: str
    technical_depth: float
    commercial_relevance: float
    seniority_signal: float
    evidence_quality: float
    clarity: float
    overall: float
    gap_labels: list[str]
    rationale: dict
    created_at: str
