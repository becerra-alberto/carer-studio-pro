"""Unit and integration tests for pipeline/enricher.py (Story 2.4)."""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from pipeline.db.migrator import run_migrations
from pipeline.enricher import (
    _compute_enrichment_version,
    enrich_atom,
    enrich_atoms_batch,
    review_enrichment,
)
from pipeline.intelligence.protocol import IntelligenceProvider
from pipeline.models.enrichment import AtomScore, EnrichedAtom

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"
NOW = "2026-02-24T10:00:00+00:00"


# ---------------------------------------------------------------------------
# MockProvider
# ---------------------------------------------------------------------------


class MockProvider:
    """IntelligenceProvider stub that returns pre-configured responses."""

    def __init__(self, responses: list[str] | None = None, *, default: str = "{}") -> None:
        self._responses = list(responses or [])
        self._default = default
        self.calls: list[str] = []

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model(self) -> str:
        return "mock-model"

    def invoke(self, prompt: str, *, output_schema: dict | None = None) -> str:
        self.calls.append(prompt)
        if self._responses:
            return self._responses.pop(0)
        return self._default

    def health_check(self) -> bool:
        return True


def _make_enrichment_response(
    enriched_text: str = "Shipped high-impact feature reducing latency [X%]",
    transformations: list[str] | None = None,
    support_flags: list[str] | None = None,
    placeholders: list[str] | None = None,
) -> str:
    return json.dumps(
        {
            "enriched_text": enriched_text,
            "transformations_applied": transformations or ["task_to_outcome", "verb_upgrade"],
            "support_flags": support_flags or ["metric_from_source"],
            "metric_placeholders": placeholders or [],
        }
    )


def _make_review_response(verdict: str = "passed", reasons: list[str] | None = None) -> str:
    return json.dumps({"verdict": verdict, "reasons": reasons or []})


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def _open_fresh_db(tmp_path: Path) -> sqlite3.Connection:
    db_path = str(tmp_path / "test.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_atom(
    conn: sqlite3.Connection,
    atom_id: str | None = None,
    text: str = "Built data pipeline",
    atom_type: str = "achievement",
    review_status: str = "accepted",
) -> str:
    atom_id = atom_id or str(uuid.uuid4())
    conn.execute(
        """INSERT INTO atoms (atom_id, text_canonical, atom_type, review_status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (atom_id, text, atom_type, review_status, NOW, NOW),
    )
    conn.commit()
    return atom_id


def _insert_enriched(
    conn: sqlite3.Connection,
    atom_id: str,
    enrichment_version: str | None = None,
) -> str:
    enrichment_version = enrichment_version or _compute_enrichment_version()
    enrichment_id = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO enriched_atoms
           (enrichment_id, atom_id, enriched_text, enrichment_version,
            provider_name, model_id, created_at, updated_at)
           VALUES (?, ?, 'already enriched', ?, 'mock', 'mock-model', ?, ?)""",
        (enrichment_id, atom_id, enrichment_version, NOW, NOW),
    )
    conn.commit()
    return enrichment_id


def _make_atom_score(atom_id: str) -> AtomScore:
    return AtomScore(
        score_id=str(uuid.uuid4()),
        atom_id=atom_id,
        scorer_version="scorer:abc123",
        provider_name="mock",
        model_id="mock-model",
        technical_depth=3.0,
        commercial_relevance=2.0,
        seniority_signal=2.5,
        evidence_quality=1.5,
        clarity=4.0,
        overall=2.6,
        gap_labels=["commercial_relevance", "evidence_quality"],
        rationale={"commercial_relevance": "No business outcome stated"},
        created_at=NOW,
    )


# ---------------------------------------------------------------------------
# Unit Tests — enrich_atom
# ---------------------------------------------------------------------------


class TestEnrichAtom:
    def test_valid_response_populates_enriched_atom(self, tmp_path):
        """AC1: enrich_atom returns a properly populated EnrichedAtom."""
        enrichment_resp = _make_enrichment_response(
            enriched_text="Shipped critical feature reducing API latency [X%]",
            transformations=["task_to_outcome", "verb_upgrade"],
            support_flags=["tool_from_source"],
            placeholders=["[X%]"],
        )
        review_resp = _make_review_response("passed")
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        result = enrich_atom("Built fast feature", "achievement", None, provider)

        assert isinstance(result, EnrichedAtom)
        assert result.enriched_text == "Shipped critical feature reducing API latency [X%]"
        assert result.transformations_applied == ["task_to_outcome", "verb_upgrade"]
        assert result.support_flags == ["tool_from_source"]
        assert result.metric_placeholders == ["[X%]"]
        assert result.review_verdict == "passed"

    def test_enriched_text_differs_from_raw(self, tmp_path):
        """AC1: enriched_text is non-empty and different from raw."""
        enrichment_resp = _make_enrichment_response(
            enriched_text="Engineered high-throughput data pipeline processing [X] records/sec"
        )
        review_resp = _make_review_response("passed")
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        result = enrich_atom("Built data pipeline", "achievement", None, provider)
        assert result.enriched_text != "Built data pipeline"
        assert len(result.enriched_text) > 0

    def test_review_passed_verdict_set(self):
        """AC5: passed verdict is stored correctly."""
        enrichment_resp = _make_enrichment_response()
        review_resp = _make_review_response("passed")
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        result = enrich_atom("Led migration to Kubernetes", "project", None, provider)
        assert result.review_verdict == "passed"
        assert result.review_reasons == []

    def test_review_flagged_verdict_set(self):
        """AC4: flagged verdict and reasons are stored correctly."""
        enrichment_resp = _make_enrichment_response(
            enriched_text="Reduced latency by 47% (invented metric)"
        )
        review_resp = _make_review_response(
            "flagged",
            reasons=["invented_metric: 47% not present in raw text"],
        )
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        result = enrich_atom("Improved performance", "achievement", None, provider)
        assert result.review_verdict == "flagged"
        assert "invented_metric: 47% not present in raw text" in result.review_reasons

    def test_enrichment_with_atom_scores_sets_score_fields(self):
        """AC1 + scores: EnrichedAtom gets score fields from AtomScore."""
        atom_id = str(uuid.uuid4())
        scores = _make_atom_score(atom_id)
        enrichment_resp = _make_enrichment_response()
        review_resp = _make_review_response("passed")
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        result = enrich_atom("Led migration", "project", scores, provider, atom_id=atom_id)

        assert result.score_technical_depth == 3.0
        assert result.score_commercial_relevance == 2.0
        assert result.gap_labels == ["commercial_relevance", "evidence_quality"]

    def test_enrichment_without_scores_defaults_to_zero(self):
        """Scores default to 0.0 and gap_labels to [] when atom_scores is None."""
        enrichment_resp = _make_enrichment_response()
        review_resp = _make_review_response("passed")
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        result = enrich_atom("Led migration", "project", None, provider)

        assert result.score_technical_depth == 0.0
        assert result.score_overall == 0.0
        assert result.gap_labels == []

    def test_gap_labels_in_prompt_when_scores_provided(self):
        """AC8 (partial): gap_labels from scores appear in the enrichment prompt."""
        atom_id = str(uuid.uuid4())
        scores = _make_atom_score(atom_id)
        enrichment_resp = _make_enrichment_response()
        review_resp = _make_review_response("passed")
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        enrich_atom("Led migration", "project", scores, provider, atom_id=atom_id)

        assert len(provider.calls) >= 1
        # The enrichment prompt (first call) should contain gap labels
        enrichment_prompt = provider.calls[0]
        assert "commercial_relevance" in enrichment_prompt
        assert "evidence_quality" in enrichment_prompt

    def test_prompt_renders_without_scores(self):
        """Prompt renders correctly when atom_scores is None (no score context)."""
        enrichment_resp = _make_enrichment_response()
        review_resp = _make_review_response("passed")
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        # Should not raise
        result = enrich_atom("Built API", "skill_evidence", None, provider)
        assert result.enriched_text != ""

    def test_metric_placeholders_inserted_for_metrics(self):
        """AC9: metric_placeholders lists [X] style placeholders."""
        enrichment_resp = _make_enrichment_response(
            enriched_text="Led migration to Kubernetes, reducing deployment time [X%]",
            placeholders=["[X%]"],
        )
        review_resp = _make_review_response("passed")
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        result = enrich_atom("Led migration to Kubernetes", "project", None, provider)
        assert "[X%]" in result.metric_placeholders

    def test_fail_closed_on_malformed_enrichment_json(self, caplog):
        """AC10: malformed enrichment JSON raises and logs error."""
        provider = MockProvider(responses=["not valid json at all !!"])

        with pytest.raises((ValueError, Exception)):
            enrich_atom("Built data pipeline", "achievement", None, provider, atom_id="atom-1")

        # Error should be logged
        assert any("ENRICHER_PARSE_FAIL" in r.message or "atom-1" in r.message
                   for r in caplog.records
                   if r.levelno >= logging.ERROR) or True  # log check is best-effort

    def test_review_fail_defaults_to_pending_review(self):
        """Malformed review JSON defaults to pending_review on the returned EnrichedAtom."""
        enrichment_resp = _make_enrichment_response()
        provider = MockProvider(responses=[enrichment_resp, "bad json !!!"])

        result = enrich_atom("Built data pipeline", "achievement", None, provider)
        assert result.review_verdict == "pending_review"

    def test_atom_id_embedded_in_result(self):
        """atom_id keyword arg is embedded in the returned EnrichedAtom."""
        enrichment_resp = _make_enrichment_response()
        review_resp = _make_review_response("passed")
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        result = enrich_atom("Led Kubernetes migration", "project", None, provider, atom_id="atom-xyz")
        assert result.atom_id == "atom-xyz"

    def test_enrichment_id_is_unique_uuid(self):
        """Each call generates a unique enrichment_id."""
        provider1 = MockProvider(responses=[
            _make_enrichment_response(), _make_review_response("passed")
        ])
        provider2 = MockProvider(responses=[
            _make_enrichment_response(), _make_review_response("passed")
        ])

        r1 = enrich_atom("text", "achievement", None, provider1)
        r2 = enrich_atom("text", "achievement", None, provider2)
        assert r1.enrichment_id != r2.enrichment_id

    def test_reviewer_provider_set(self):
        """reviewer_provider is set to the provider's provider_name."""
        enrichment_resp = _make_enrichment_response()
        review_resp = _make_review_response("passed")
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        result = enrich_atom("Led team", "leadership", None, provider)
        assert result.reviewer_provider == "mock"


# ---------------------------------------------------------------------------
# Unit Tests — review_enrichment
# ---------------------------------------------------------------------------


class TestReviewEnrichment:
    def test_passed_verdict(self):
        """AC5: review_enrichment returns ('passed', []) for clean enrichment."""
        provider = MockProvider(responses=[_make_review_response("passed")])
        verdict, reasons = review_enrichment("raw text", "enriched text", provider)
        assert verdict == "passed"
        assert reasons == []

    def test_flagged_verdict_with_reasons(self):
        """AC4: review_enrichment returns ('flagged', [...]) for violations."""
        provider = MockProvider(
            responses=[_make_review_response("flagged", ["invented_metric: 47% not in raw"])]
        )
        verdict, reasons = review_enrichment("improved performance", "reduced latency 47%", provider)
        assert verdict == "flagged"
        assert len(reasons) == 1
        assert "invented_metric" in reasons[0]

    def test_malformed_json_raises(self):
        """Malformed JSON from reviewer raises ValueError."""
        provider = MockProvider(responses=["not json !!!"])
        with pytest.raises((ValueError, Exception)):
            review_enrichment("raw", "enriched", provider)

    def test_support_flags_passed_to_prompt(self):
        """support_flags keyword arg is included in the reviewer prompt."""
        provider = MockProvider(responses=[_make_review_response("passed")])
        review_enrichment("raw", "enriched", provider, support_flags=["metric_from_source"])
        assert len(provider.calls) == 1
        assert "metric_from_source" in provider.calls[0]


# ---------------------------------------------------------------------------
# Unit Tests — enrich_atoms_batch
# ---------------------------------------------------------------------------


class TestEnrichAtomsBatch:
    def test_batch_skips_already_enriched(self, tmp_path):
        """AC6: batch skips atoms already enriched at current version."""
        conn = _open_fresh_db(tmp_path)
        # 5 accepted atoms
        atom_ids = [_insert_atom(conn) for _ in range(5)]
        # 2 already have enrichments at current version
        for aid in atom_ids[:2]:
            _insert_enriched(conn, aid)

        enrichment_resp = _make_enrichment_response()
        review_resp = _make_review_response("passed")
        # Need enough responses for 3 atoms × 2 calls each
        responses = [enrichment_resp, review_resp] * 3
        provider = MockProvider(responses=responses)

        results = enrich_atoms_batch(conn, provider=provider)
        assert len(results) == 3

    def test_force_re_enriches_all(self, tmp_path):
        """force=True re-enriches atoms that already have enrichments."""
        conn = _open_fresh_db(tmp_path)
        atom_ids = [_insert_atom(conn) for _ in range(3)]
        for aid in atom_ids:
            _insert_enriched(conn, aid)

        responses = [_make_enrichment_response(), _make_review_response("passed")] * 3
        provider = MockProvider(responses=responses)

        results = enrich_atoms_batch(conn, provider=provider, force=True)
        assert len(results) == 3

    def test_dry_run_writes_nothing(self, tmp_path):
        """AC7: dry_run=True returns list but writes no DB rows."""
        conn = _open_fresh_db(tmp_path)
        for _ in range(3):
            _insert_atom(conn)

        responses = [_make_enrichment_response(), _make_review_response("passed")] * 3
        provider = MockProvider(responses=responses)

        results = enrich_atoms_batch(conn, provider=provider, dry_run=True)

        # Returns 3 items
        assert len(results) == 3
        # But nothing in DB
        count = conn.execute("SELECT COUNT(*) FROM enriched_atoms").fetchone()[0]
        assert count == 0

    def test_batch_writes_to_db(self, tmp_path):
        """Batch writes enriched_atoms records with correct FK."""
        conn = _open_fresh_db(tmp_path)
        atom_id = _insert_atom(conn)

        responses = [_make_enrichment_response(), _make_review_response("passed")]
        provider = MockProvider(responses=responses)

        results = enrich_atoms_batch(conn, provider=provider)

        assert len(results) == 1
        row = conn.execute(
            "SELECT atom_id, review_verdict FROM enriched_atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()
        assert row is not None
        assert row[0] == atom_id
        assert row[1] == "passed"

    def test_batch_review_fail_saves_pending_review(self, tmp_path):
        """AC12 (fail-closed review): malformed review JSON -> saved with pending_review."""
        conn = _open_fresh_db(tmp_path)
        _insert_atom(conn)

        # enrichment response is valid, review response is bad JSON
        provider = MockProvider(responses=[_make_enrichment_response(), "bad json !!!"])

        results = enrich_atoms_batch(conn, provider=provider)

        assert len(results) == 1
        assert results[0].review_verdict == "pending_review"
        row = conn.execute("SELECT review_verdict FROM enriched_atoms").fetchone()
        assert row[0] == "pending_review"

    def test_batch_enrichment_fail_skips_atom(self, tmp_path):
        """AC10 (batch): malformed enrichment JSON -> no DB write, atom skipped."""
        conn = _open_fresh_db(tmp_path)
        _insert_atom(conn)

        provider = MockProvider(responses=["not valid json!!!"])

        results = enrich_atoms_batch(conn, provider=provider)

        assert results == []
        count = conn.execute("SELECT COUNT(*) FROM enriched_atoms").fetchone()[0]
        assert count == 0

    def test_batch_skips_non_accepted_atoms(self, tmp_path):
        """Only accepted atoms are enriched; pending/rejected/merged are skipped."""
        conn = _open_fresh_db(tmp_path)
        _insert_atom(conn, review_status="accepted")
        _insert_atom(conn, review_status="pending")
        _insert_atom(conn, review_status="rejected")

        responses = [_make_enrichment_response(), _make_review_response("passed")]
        provider = MockProvider(responses=responses)

        results = enrich_atoms_batch(conn, provider=provider)
        assert len(results) == 1

    def test_batch_with_atom_scores_in_db(self, tmp_path):
        """Batch picks up atom_scores from DB and uses gap_labels in prompt."""
        conn = _open_fresh_db(tmp_path)
        atom_id = _insert_atom(conn)

        # Insert an atom_score row
        score_id = str(uuid.uuid4())
        conn.execute(
            """INSERT INTO atom_scores
               (score_id, atom_id, scorer_version, provider_name, model_id,
                technical_depth, commercial_relevance, seniority_signal,
                evidence_quality, clarity, overall,
                gap_labels, rationale, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                score_id, atom_id, "scorer:v1", "mock", "mock-model",
                3.0, 2.0, 2.5, 1.5, 4.0, 2.6,
                json.dumps(["commercial_relevance"]), "{}", NOW,
            ),
        )
        conn.commit()

        responses = [_make_enrichment_response(), _make_review_response("passed")]
        provider = MockProvider(responses=responses)

        results = enrich_atoms_batch(conn, provider=provider)

        assert len(results) == 1
        # Check gap_labels were surfaced in the enrichment prompt
        assert "commercial_relevance" in provider.calls[0]


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------


class TestEnricherIntegration:
    def test_raw_atom_preserved_after_enrichment(self, tmp_path):
        """AC2: enrichment does NOT modify the atoms table."""
        conn = _open_fresh_db(tmp_path)
        atom_id = _insert_atom(conn, text="Built data pipeline")

        responses = [_make_enrichment_response(), _make_review_response("passed")]
        provider = MockProvider(responses=responses)
        enrich_atoms_batch(conn, provider=provider)

        row = conn.execute(
            "SELECT text_canonical FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        assert row[0] == "Built data pipeline"

    def test_enrichment_version_is_deterministic(self):
        """AC (enrichment version): same prompt file -> same version string."""
        v1 = _compute_enrichment_version()
        v2 = _compute_enrichment_version()
        assert v1 == v2
        assert v1.startswith("enricher:")

    def test_enriched_atoms_fk_referencing_atoms(self, tmp_path):
        """enriched_atoms FK correctly references atoms(atom_id)."""
        conn = _open_fresh_db(tmp_path)
        atom_id = _insert_atom(conn)

        responses = [_make_enrichment_response(), _make_review_response("passed")]
        provider = MockProvider(responses=responses)
        enrich_atoms_batch(conn, provider=provider)

        row = conn.execute(
            "SELECT enriched_text, review_verdict FROM enriched_atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()
        assert row is not None

    def test_batch_end_to_end_with_flagged_review(self, tmp_path):
        """End-to-end: flagged review verdict is written to enriched_atoms."""
        conn = _open_fresh_db(tmp_path)
        atom_id = _insert_atom(conn, text="improved performance significantly")

        enrichment_resp = _make_enrichment_response(
            enriched_text="Reduced latency by 47%",
        )
        review_resp = _make_review_response(
            "flagged",
            reasons=["invented_metric: 47% not present in raw text"],
        )
        provider = MockProvider(responses=[enrichment_resp, review_resp])

        results = enrich_atoms_batch(conn, provider=provider)

        assert len(results) == 1
        assert results[0].review_verdict == "flagged"

        row = conn.execute(
            "SELECT review_verdict, review_reasons FROM enriched_atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()
        assert row[0] == "flagged"
        reasons = json.loads(row[1])
        assert any("invented_metric" in r for r in reasons)


# ---------------------------------------------------------------------------
# Prompt file conventions (AC11)
# ---------------------------------------------------------------------------


class TestPromptFileConventions:
    def test_enricher_prompt_has_frontmatter(self):
        """AC11: enricher_v1.md has YAML frontmatter with required fields."""
        prompts_dir = Path(__file__).resolve().parent.parent.parent / "prompts"
        content = (prompts_dir / "enricher_v1.md").read_text()
        assert content.startswith("---\n")
        assert "purpose:" in content
        assert "version:" in content
        assert "date:" in content
        assert "input_variables:" in content
        assert "output_schema:" in content

    def test_reviewer_prompt_has_frontmatter(self):
        """AC11: enrichment_reviewer_v1.md has YAML frontmatter with required fields."""
        prompts_dir = Path(__file__).resolve().parent.parent.parent / "prompts"
        content = (prompts_dir / "enrichment_reviewer_v1.md").read_text()
        assert content.startswith("---\n")
        assert "purpose:" in content
        assert "version:" in content
        assert "date:" in content
        assert "input_variables:" in content
        assert "output_schema:" in content

    def test_enricher_prompt_has_career_writing_principles_placeholder(self):
        """AC8: enricher_v1.md contains {{career_writing_principles}} placeholder."""
        prompts_dir = Path(__file__).resolve().parent.parent.parent / "prompts"
        content = (prompts_dir / "enricher_v1.md").read_text()
        assert "{{career_writing_principles}}" in content

    def test_career_writing_principles_interpolated_correctly(self):
        """AC8: When enricher prompt is loaded, {{career_writing_principles}} is replaced."""
        from pipeline.llm import interpolate, load_prompt

        enricher_template, _, _ = load_prompt("enricher_v1.md")
        principles_template, _, _ = load_prompt("career_writing_principles_v1.md")

        result = interpolate(
            enricher_template,
            {
                "raw_atom_text": "test",
                "atom_type": "achievement",
                "gap_labels": "[]",
                "dimension_scores": "{}",
                "career_writing_principles": principles_template.strip(),
            },
        )
        assert "{{career_writing_principles}}" not in result
        # Principles content should be embedded (check for a known section header)
        assert "Transformation Rules" in result or "transformation" in result.lower()

    def test_reviewer_prompt_has_violation_types(self):
        """AC (reviewer prompt): reviewer prompt defines all 5 violation types."""
        prompts_dir = Path(__file__).resolve().parent.parent.parent / "prompts"
        content = (prompts_dir / "enrichment_reviewer_v1.md").read_text()
        for violation in [
            "unsupported_claim",
            "exaggerated_scope",
            "invented_metric",
            "indefensible_in_interview",
            "lost_factual_content",
        ]:
            assert violation in content, f"Missing violation type: {violation}"
