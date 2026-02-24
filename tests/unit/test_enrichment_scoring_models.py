"""Unit tests for Story 5.1 — Enrichment and Scoring API Pydantic models.

Covers:
    - EnrichmentResponse serialization (with and without enrichment data)
    - AtomScoreResponse model construction
    - EnrichmentStatusResponse provider grouping
    - EnrichBatchRequest defaults and validation
    - ScoreBatchRequest defaults and validation
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from server.models import (
    AtomScoreResponse,
    EnrichBatchRequest,
    EnrichmentDetail,
    EnrichmentResponse,
    EnrichmentStatusResponse,
    ScoreBatchRequest,
)


# ---------------------------------------------------------------------------
# EnrichmentResponse
# ---------------------------------------------------------------------------


def test_enrichment_response_model_serialization():
    """EnrichmentResponse round-trips correctly with enrichment data present."""
    detail = EnrichmentDetail(
        enrichment_id="enrich-1",
        enriched_text="Led cross-functional team delivering $2M revenue impact.",
        enrichment_version="enricher:abc123",
        provider_name="claude_subprocess",
        model_id="haiku",
        score_technical_depth=3.5,
        score_commercial_relevance=4.0,
        score_seniority_signal=3.0,
        score_evidence_quality=4.5,
        score_clarity=4.0,
        score_overall=3.8,
        gap_labels=["no_metrics"],
        transformations_applied=["added_impact_quantifier"],
        support_flags=[],
        metric_placeholders=["$X revenue"],
        review_verdict="passed",
        review_reasons=[],
        reviewer_provider="claude_subprocess",
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
    )

    response = EnrichmentResponse(
        atom_id="atom-42",
        text_canonical="Led team to deliver project.",
        review_status="accepted",
        enrichment=detail,
    )

    dumped = response.model_dump()
    assert dumped["atom_id"] == "atom-42"
    assert dumped["text_canonical"] == "Led team to deliver project."
    assert dumped["review_status"] == "accepted"
    assert dumped["enrichment"] is not None
    assert dumped["enrichment"]["enrichment_id"] == "enrich-1"
    assert dumped["enrichment"]["review_verdict"] == "passed"


def test_enrichment_response_null_enrichment_serializes_correctly():
    """EnrichmentResponse with enrichment=null serializes enrichment field as None."""
    response = EnrichmentResponse(
        atom_id="atom-42",
        text_canonical="Built backend microservices.",
        review_status="accepted",
        enrichment=None,
    )

    dumped = response.model_dump()
    assert dumped["atom_id"] == "atom-42"
    assert dumped["enrichment"] is None

    # JSON serialization — null in JSON output
    json_str = response.model_dump_json()
    assert '"enrichment":null' in json_str


# ---------------------------------------------------------------------------
# AtomScoreResponse
# ---------------------------------------------------------------------------


def test_atom_score_response_model():
    """AtomScoreResponse includes all score dimensions and metadata."""
    response = AtomScoreResponse(
        atom_id="atom-42",
        score_id="score-99",
        scorer_version="abc123456789abcd",
        provider_name="claude_subprocess",
        model_id="haiku",
        technical_depth=3.0,
        commercial_relevance=4.0,
        seniority_signal=2.5,
        evidence_quality=4.5,
        clarity=3.8,
        overall=3.56,
        gap_labels=["no_metrics", "passive_voice"],
        rationale={
            "technical_depth": "No code complexity mentioned.",
            "clarity": "Statement is readable.",
        },
        created_at="2026-01-01T00:00:00+00:00",
    )

    dumped = response.model_dump()
    assert dumped["atom_id"] == "atom-42"
    assert dumped["score_id"] == "score-99"
    assert dumped["technical_depth"] == 3.0
    assert dumped["commercial_relevance"] == 4.0
    assert dumped["seniority_signal"] == 2.5
    assert dumped["evidence_quality"] == 4.5
    assert dumped["clarity"] == 3.8
    assert dumped["overall"] == 3.56
    assert "no_metrics" in dumped["gap_labels"]
    assert "passive_voice" in dumped["gap_labels"]
    assert dumped["rationale"]["clarity"] == "Statement is readable."


# ---------------------------------------------------------------------------
# EnrichmentStatusResponse
# ---------------------------------------------------------------------------


def test_enrichment_status_response_grouping():
    """EnrichmentStatusResponse groups by_provider correctly."""
    response = EnrichmentStatusResponse(
        enriched_count=10,
        pending_count=5,
        flagged_count=2,
        by_provider={
            "claude_subprocess": 8,
            "openai": 2,
        },
    )

    dumped = response.model_dump()
    assert dumped["enriched_count"] == 10
    assert dumped["pending_count"] == 5
    assert dumped["flagged_count"] == 2
    assert dumped["by_provider"]["claude_subprocess"] == 8
    assert dumped["by_provider"]["openai"] == 2


def test_enrichment_status_response_empty_by_provider():
    """EnrichmentStatusResponse defaults by_provider to empty dict."""
    response = EnrichmentStatusResponse(
        enriched_count=0,
        pending_count=3,
        flagged_count=0,
    )
    assert response.by_provider == {}


# ---------------------------------------------------------------------------
# EnrichBatchRequest
# ---------------------------------------------------------------------------


def test_enrich_batch_request_defaults():
    """EnrichBatchRequest defaults: force=False, provider=None, model=None."""
    req = EnrichBatchRequest()
    assert req.force is False
    assert req.provider is None
    assert req.model is None


def test_enrich_batch_request_accepts_valid_values():
    """EnrichBatchRequest accepts valid force, provider, and model values."""
    req = EnrichBatchRequest(force=True, provider="claude_subprocess", model="haiku")
    assert req.force is True
    assert req.provider == "claude_subprocess"
    assert req.model == "haiku"


def test_enrich_batch_request_rejects_empty_provider():
    """EnrichBatchRequest rejects empty string provider (min_length=1)."""
    with pytest.raises(ValidationError) as exc_info:
        EnrichBatchRequest(provider="")
    errors = exc_info.value.errors()
    assert any(e["loc"] == ("provider",) for e in errors)


def test_enrich_batch_request_rejects_empty_model():
    """EnrichBatchRequest rejects empty string model (min_length=1)."""
    with pytest.raises(ValidationError) as exc_info:
        EnrichBatchRequest(model="")
    errors = exc_info.value.errors()
    assert any(e["loc"] == ("model",) for e in errors)


# ---------------------------------------------------------------------------
# ScoreBatchRequest
# ---------------------------------------------------------------------------


def test_score_batch_request_defaults():
    """ScoreBatchRequest defaults: provider=None, model=None."""
    req = ScoreBatchRequest()
    assert req.provider is None
    assert req.model is None


def test_score_batch_request_accepts_valid_values():
    """ScoreBatchRequest accepts valid provider and model values."""
    req = ScoreBatchRequest(provider="claude_subprocess", model="sonnet")
    assert req.provider == "claude_subprocess"
    assert req.model == "sonnet"


def test_score_batch_request_rejects_empty_provider():
    """ScoreBatchRequest rejects empty string provider (min_length=1)."""
    with pytest.raises(ValidationError) as exc_info:
        ScoreBatchRequest(provider="")
    errors = exc_info.value.errors()
    assert any(e["loc"] == ("provider",) for e in errors)


def test_score_batch_request_rejects_empty_model():
    """ScoreBatchRequest rejects empty string model (min_length=1)."""
    with pytest.raises(ValidationError) as exc_info:
        ScoreBatchRequest(model="")
    errors = exc_info.value.errors()
    assert any(e["loc"] == ("model",) for e in errors)
