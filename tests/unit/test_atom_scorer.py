"""Unit and integration tests for pipeline/atom_scorer.py (Story 2.2)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from pipeline.atom_scorer import (
    _VALID_GAP_LABELS,
    _compute_overall,
    score_atom,
    score_atoms_batch,
)
from pipeline.db.migrator import run_migrations
from pipeline.models.enrichment import AtomScore

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"
NOW = "2026-02-24T10:00:00+00:00"

# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

VALID_SCORE_JSON = {
    "technical_depth": 4.0,
    "commercial_relevance": 2.0,
    "seniority_signal": 3.0,
    "evidence_quality": 5.0,
    "clarity": 3.0,
    "gap_labels": ["no_metrics"],
    "rationale": {
        "technical_depth": "Names specific tools.",
        "commercial_relevance": "No clear business outcome.",
        "seniority_signal": "Shows some ownership.",
        "evidence_quality": "Strong concrete numbers.",
        "clarity": "Clear and concise.",
    },
}


def _mock_provider(response: str | dict) -> MagicMock:
    """Build a mock IntelligenceProvider that returns *response* from invoke()."""
    provider = MagicMock()
    provider.provider_name = "mock_provider"
    provider.model = "test-model"
    if isinstance(response, dict):
        provider.invoke.return_value = json.dumps(response)
    else:
        provider.invoke.return_value = response
    provider.health_check.return_value = True
    return provider


def _open_fresh_db(tmp_path: Path) -> sqlite3.Connection:
    db_path = str(tmp_path / "test.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_atom(
    conn: sqlite3.Connection,
    review_status: str = "accepted",
    text: str = "Led Kubernetes migration reducing deploy time by 40%",
    atom_type: str = "achievement",
) -> str:
    atom_id = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO atoms
           (atom_id, text_canonical, atom_type, review_status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (atom_id, text, atom_type, review_status, NOW, NOW),
    )
    conn.commit()
    return atom_id


# ---------------------------------------------------------------------------
# AC4 — Overall score calculation
# ---------------------------------------------------------------------------

class TestComputeOverall:
    def test_equal_weights_mean(self):
        """AC4: mean of 4+2+3+5+3 = 17/5 = 3.4 with equal weights."""
        scores = {
            "technical_depth": 4.0,
            "commercial_relevance": 2.0,
            "seniority_signal": 3.0,
            "evidence_quality": 5.0,
            "clarity": 3.0,
        }
        result = _compute_overall(scores)
        assert abs(result - 3.4) < 1e-9

    def test_all_fives(self):
        scores = {
            "technical_depth": 5.0,
            "commercial_relevance": 5.0,
            "seniority_signal": 5.0,
            "evidence_quality": 5.0,
            "clarity": 5.0,
        }
        assert _compute_overall(scores) == 5.0

    def test_all_ones(self):
        scores = {
            "technical_depth": 1.0,
            "commercial_relevance": 1.0,
            "seniority_signal": 1.0,
            "evidence_quality": 1.0,
            "clarity": 1.0,
        }
        assert _compute_overall(scores) == 1.0


# ---------------------------------------------------------------------------
# AC1 — Single atom scoring (success path)
# ---------------------------------------------------------------------------

class TestScoreAtom:
    def test_valid_response_returns_atom_score(self):
        """AC1: Valid provider response populates all AtomScore fields."""
        provider = _mock_provider(VALID_SCORE_JSON)
        result = score_atom("Some atom text", "achievement", provider)

        assert isinstance(result, AtomScore)
        assert 1.0 <= result.technical_depth <= 5.0
        assert 1.0 <= result.commercial_relevance <= 5.0
        assert 1.0 <= result.seniority_signal <= 5.0
        assert 1.0 <= result.evidence_quality <= 5.0
        assert 1.0 <= result.clarity <= 5.0
        assert isinstance(result.overall, float)
        assert isinstance(result.gap_labels, list)
        assert isinstance(result.rationale, dict)

    def test_overall_not_in_llm_output_computed_from_mean(self):
        """When overall is absent from LLM output, module computes it from weighted mean."""
        # VALID_SCORE_JSON has no 'overall' key — module must compute it
        provider = _mock_provider(VALID_SCORE_JSON)
        result = score_atom("text", "project", provider)
        expected_overall = (4.0 + 2.0 + 3.0 + 5.0 + 3.0) / 5.0
        assert abs(result.overall - expected_overall) < 1e-9

    def test_overall_in_llm_output_is_ignored(self):
        """LLM-provided 'overall' must be ignored; caller computes it."""
        response = {**VALID_SCORE_JSON, "overall": 99.9}
        provider = _mock_provider(response)
        result = score_atom("text", "achievement", provider)
        expected_overall = (4.0 + 2.0 + 3.0 + 5.0 + 3.0) / 5.0
        assert abs(result.overall - expected_overall) < 1e-9

    def test_scorer_version_is_deterministic(self):
        """scorer_version must be derived from prompt file hash (deterministic)."""
        provider = _mock_provider(VALID_SCORE_JSON)
        r1 = score_atom("text", "achievement", provider)
        r2 = score_atom("text", "achievement", provider)
        assert r1.scorer_version == r2.scorer_version
        assert len(r1.scorer_version) == 16  # 16-char hex prefix

    def test_gap_labels_from_valid_vocabulary(self):
        """gap_labels must only contain labels from the defined vocabulary."""
        response = {**VALID_SCORE_JSON, "gap_labels": ["no_metrics", "vague_scope"]}
        provider = _mock_provider(response)
        result = score_atom("text", "achievement", provider)
        for label in result.gap_labels:
            assert label in _VALID_GAP_LABELS

    def test_empty_gap_labels_is_valid(self):
        """Empty gap_labels list must be accepted."""
        response = {**VALID_SCORE_JSON, "gap_labels": []}
        provider = _mock_provider(response)
        result = score_atom("text", "skill_evidence", provider)
        assert result.gap_labels == []

    def test_markdown_fenced_json_is_parsed(self):
        """score_atom must handle response wrapped in ```json fences."""
        fenced = "```json\n" + json.dumps(VALID_SCORE_JSON) + "\n```"
        provider = _mock_provider(fenced)
        result = score_atom("text", "achievement", provider)
        assert isinstance(result, AtomScore)

    def test_provider_name_and_model_captured(self):
        """provider_name and model_id must reflect the mock provider."""
        provider = _mock_provider(VALID_SCORE_JSON)
        provider.provider_name = "test_provider"
        provider.model = "test-model-v2"
        result = score_atom("text", "achievement", provider)
        assert result.provider_name == "test_provider"
        assert result.model_id == "test-model-v2"


# ---------------------------------------------------------------------------
# AC6 — Fail-closed on invalid LLM output
# ---------------------------------------------------------------------------

class TestScoreAtomFailClosed:
    def test_invalid_json_raises(self):
        """AC6: Invalid JSON from provider raises json.JSONDecodeError."""
        provider = _mock_provider("not valid json {{{{")
        with pytest.raises((json.JSONDecodeError, ValueError)):
            score_atom("text", "achievement", provider)

    def test_missing_dimension_raises_value_error(self):
        """Missing required dimension raises ValueError."""
        incomplete = {k: v for k, v in VALID_SCORE_JSON.items() if k != "clarity"}
        provider = _mock_provider(incomplete)
        with pytest.raises(ValueError, match="clarity"):
            score_atom("text", "achievement", provider)

    def test_out_of_range_score_raises_value_error(self):
        """Score outside [1, 5] must raise ValueError."""
        out_of_range = {**VALID_SCORE_JSON, "technical_depth": 6.0}
        provider = _mock_provider(out_of_range)
        with pytest.raises(ValueError, match="out of range"):
            score_atom("text", "achievement", provider)

    def test_score_below_1_raises_value_error(self):
        """Score below 1 must raise ValueError."""
        out_of_range = {**VALID_SCORE_JSON, "clarity": 0.5}
        provider = _mock_provider(out_of_range)
        with pytest.raises(ValueError, match="out of range"):
            score_atom("text", "achievement", provider)

    def test_unknown_gap_label_raises_value_error(self):
        """Freeform gap labels not in defined vocabulary must raise ValueError."""
        bad_labels = {**VALID_SCORE_JSON, "gap_labels": ["invented_label"]}
        provider = _mock_provider(bad_labels)
        with pytest.raises(ValueError, match="Unknown gap label"):
            score_atom("text", "achievement", provider)


# ---------------------------------------------------------------------------
# AC2 — Batch scoring skips already-scored atoms
# ---------------------------------------------------------------------------

class TestScoreAtomsBatch:
    def test_skips_already_scored(self, tmp_path):
        """AC2: Only unscored accepted atoms are processed."""
        conn = _open_fresh_db(tmp_path)

        # Insert 5 accepted atoms
        atom_ids = [_insert_atom(conn) for _ in range(5)]

        provider = _mock_provider(VALID_SCORE_JSON)

        # First batch: score all 5
        results = score_atoms_batch(conn, provider=provider)
        assert len(results) == 5
        assert provider.invoke.call_count == 5

        # Second batch (no force): should skip all 5 (already scored)
        provider.invoke.reset_mock()
        results2 = score_atoms_batch(conn, provider=provider)
        assert len(results2) == 0
        assert provider.invoke.call_count == 0

        conn.close()

    def test_only_processes_unscored_subset(self, tmp_path):
        """AC2: Given 5 atoms with 2 already scored, processes only 3."""
        conn = _open_fresh_db(tmp_path)
        atom_ids = [_insert_atom(conn) for _ in range(5)]

        provider = _mock_provider(VALID_SCORE_JSON)
        # Score only the first 2 manually by running batch then checking count
        # Use score_atoms_batch but limit by pre-inserting 2 scores
        from pipeline.atom_scorer import _load_prompt_and_version
        _, scorer_version = _load_prompt_and_version()

        for atom_id in atom_ids[:2]:
            score_id = str(uuid.uuid4())
            conn.execute(
                """INSERT INTO atom_scores
                   (score_id, atom_id, scorer_version, provider_name, model_id,
                    technical_depth, commercial_relevance, seniority_signal,
                    evidence_quality, clarity, overall, gap_labels, rationale, created_at)
                   VALUES (?, ?, ?, 'manual', 'none', 4.0, 3.0, 3.0, 4.0, 4.0, 3.6,
                           '[]', '{}', ?)""",
                (score_id, atom_id, scorer_version, NOW),
            )
        conn.commit()

        provider.invoke.reset_mock()
        results = score_atoms_batch(conn, provider=provider)
        assert len(results) == 3
        assert provider.invoke.call_count == 3
        conn.close()

    def test_skips_non_accepted_atoms(self, tmp_path):
        """Pending and rejected atoms must not be scored."""
        conn = _open_fresh_db(tmp_path)
        _insert_atom(conn, review_status="pending")
        _insert_atom(conn, review_status="rejected")
        accepted_id = _insert_atom(conn, review_status="accepted")

        provider = _mock_provider(VALID_SCORE_JSON)
        results = score_atoms_batch(conn, provider=provider)
        assert len(results) == 1
        assert results[0].atom_id == accepted_id
        conn.close()

    def test_invalid_provider_response_skips_atom_no_db_write(self, tmp_path):
        """AC6: Invalid LLM output skips the atom with no DB write."""
        conn = _open_fresh_db(tmp_path)
        atom_id = _insert_atom(conn)

        bad_provider = _mock_provider("not json")
        results = score_atoms_batch(conn, provider=bad_provider)
        assert len(results) == 0

        count = conn.execute("SELECT COUNT(*) FROM atom_scores WHERE atom_id=?", (atom_id,)).fetchone()[0]
        assert count == 0
        conn.close()

    # -----------------------------------------------------------------------
    # AC3 — Force re-score
    # -----------------------------------------------------------------------

    def test_force_rescores_all(self, tmp_path):
        """AC3: force=True re-scores all accepted atoms regardless of existing scores."""
        conn = _open_fresh_db(tmp_path)
        [_insert_atom(conn) for _ in range(5)]

        provider = _mock_provider(VALID_SCORE_JSON)
        # Initial scoring
        score_atoms_batch(conn, provider=provider)
        assert provider.invoke.call_count == 5

        # Force re-score
        provider.invoke.reset_mock()
        results = score_atoms_batch(conn, provider=provider, force=True)
        assert len(results) == 5
        assert provider.invoke.call_count == 5
        conn.close()

    def test_force_upsert_no_duplicate_rows(self, tmp_path):
        """Force re-score must upsert, not create duplicate rows."""
        conn = _open_fresh_db(tmp_path)
        atom_id = _insert_atom(conn)

        provider = _mock_provider(VALID_SCORE_JSON)
        score_atoms_batch(conn, provider=provider)
        score_atoms_batch(conn, provider=provider, force=True)

        count = conn.execute(
            "SELECT COUNT(*) FROM atom_scores WHERE atom_id=?", (atom_id,)
        ).fetchone()[0]
        # Unique constraint on (atom_id, scorer_version) — exactly 1 row
        assert count == 1
        conn.close()

    # -----------------------------------------------------------------------
    # AC5 — Gap labels
    # -----------------------------------------------------------------------

    def test_vague_atom_gets_expected_gap_labels(self, tmp_path):
        """AC5: Vague atom with mocked LLM returns expected gap labels."""
        vague_response = {
            "technical_depth": 1.0,
            "commercial_relevance": 1.0,
            "seniority_signal": 1.0,
            "evidence_quality": 1.0,
            "clarity": 2.0,
            "gap_labels": ["vague_scope", "no_metrics", "missing_outcome"],
            "rationale": {
                "technical_depth": "No tools named.",
                "commercial_relevance": "No business context.",
                "seniority_signal": "No ownership signal.",
                "evidence_quality": "No numbers.",
                "clarity": "Somewhat clear.",
            },
        }
        conn = _open_fresh_db(tmp_path)
        _insert_atom(conn, text="Worked on backend systems")

        provider = _mock_provider(vague_response)
        results = score_atoms_batch(conn, provider=provider)
        assert len(results) == 1
        assert "vague_scope" in results[0].gap_labels
        assert "no_metrics" in results[0].gap_labels
        conn.close()

    # -----------------------------------------------------------------------
    # Score ordering
    # -----------------------------------------------------------------------

    def test_higher_quality_atom_gets_higher_overall(self, tmp_path):
        """Higher-quality fixture atom must score higher overall than lower-quality."""
        low_quality_response = {
            "technical_depth": 1.0,
            "commercial_relevance": 1.0,
            "seniority_signal": 1.0,
            "evidence_quality": 1.0,
            "clarity": 1.0,
            "gap_labels": ["no_metrics", "vague_scope"],
            "rationale": {k: "Low." for k in
                          ["technical_depth", "commercial_relevance",
                           "seniority_signal", "evidence_quality", "clarity"]},
        }
        high_quality_response = {
            "technical_depth": 5.0,
            "commercial_relevance": 5.0,
            "seniority_signal": 5.0,
            "evidence_quality": 5.0,
            "clarity": 5.0,
            "gap_labels": [],
            "rationale": {k: "Excellent." for k in
                          ["technical_depth", "commercial_relevance",
                           "seniority_signal", "evidence_quality", "clarity"]},
        }

        # Score low quality first
        provider_low = _mock_provider(low_quality_response)
        low_result = score_atom("Worked on things", "responsibility", provider_low)

        # Score high quality
        provider_high = _mock_provider(high_quality_response)
        high_result = score_atom(
            "Designed event-driven system handling 50K events/sec reducing latency by 80%.",
            "achievement",
            provider_high,
        )

        assert high_result.overall > low_result.overall

    # -----------------------------------------------------------------------
    # Integration — DB rows and FK constraints
    # -----------------------------------------------------------------------

    def test_batch_inserts_atom_scores_rows(self, tmp_path):
        """Integration: atom_scores rows exist after batch scoring."""
        conn = _open_fresh_db(tmp_path)
        atom_id = _insert_atom(conn)

        provider = _mock_provider(VALID_SCORE_JSON)
        results = score_atoms_batch(conn, provider=provider)
        assert len(results) == 1

        row = conn.execute(
            "SELECT atom_id, scorer_version, overall FROM atom_scores WHERE atom_id=?",
            (atom_id,),
        ).fetchone()
        assert row is not None
        assert row[0] == atom_id
        assert abs(row[2] - results[0].overall) < 1e-6
        conn.close()

    def test_scorer_version_derived_from_prompt_hash(self):
        """scorer_version must match the first 16 chars of the prompt file hash."""
        import hashlib
        from pipeline.atom_scorer import PROMPTS_DIR, SCORER_PROMPT

        prompt_path = PROMPTS_DIR / SCORER_PROMPT
        content = prompt_path.read_text(encoding="utf-8")
        expected_version = hashlib.sha256(content.encode()).hexdigest()[:16]

        provider = _mock_provider(VALID_SCORE_JSON)
        result = score_atom("text", "achievement", provider)
        assert result.scorer_version == expected_version
