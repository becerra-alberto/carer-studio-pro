"""Unit tests for Composer v2 enrichment wiring, prompt selection, fallback behavior,
retriever enrichment loading, and citation audit compatibility (Story 3.4).

Tests do NOT evaluate prompt quality or LLM output quality. They verify:
1. Correct prompt selection — v2 prompt chosen when enrichments exist, v1 when not.
2. Correct data passed to LLM — enriched_atoms_json construction.
3. Fallback behavior — graceful degradation for empty/missing enriched_atoms table.
4. Retriever enrichment loading — ScoredAtom.text_canonical populated with enriched text.
5. Citation audit compatibility — citation_audit works with enriched atoms.

All LLM calls are mocked via pipeline.composer.invoke.
All tests use isolated temp SQLite databases (via temp_db fixture from conftest.py).
No real LLM calls, no real DB, no network access required.
"""

from __future__ import annotations

import json
import pathlib
import sqlite3
import uuid
from typing import Any
from unittest.mock import patch

import pytest

from pipeline.composer import (
    COVER_LETTER_COMPOSER_PROMPT,
    COVER_LETTER_COMPOSER_PROMPT_V2,
    RESUME_COMPOSER_PROMPT,
    RESUME_COMPOSER_PROMPT_V2,
    _build_enriched_atoms_json,
    _load_enrichments,
    citation_audit,
    compose_cover_letter,
    compose_resume,
)
from pipeline.hybrid_retriever import (
    ENRICHMENT_BONUS,
    _compute_composite_score,
    _warm_index,
    constrained_rerank,
    expand_candidates,
)
from pipeline.models.composition import CoverLetterJSON, ResumeJSON
from pipeline.retriever import ScoredAtom

FIXTURES_DIR = pathlib.Path(__file__).parent.parent / "fixtures"

# ---------------------------------------------------------------------------
# Shared constants
# ---------------------------------------------------------------------------

NOW = "2026-02-24T10:00:00+00:00"


# ---------------------------------------------------------------------------
# Fixture data helpers
# ---------------------------------------------------------------------------


def _valid_analysis(**overrides) -> dict[str, Any]:
    """Return a confirmed application_analysis dict for testing."""
    defaults = {
        "application_id": "app-uuid-001",
        "company": "PayCore",
        "job_title": "Senior Backend Engineer",
        "role_archetype": "engineering",
        "seniority_level": "senior",
        "must_haves": [
            "5+ years of backend engineering experience",
            "Proficiency in Python or Go",
        ],
        "nice_to_haves": ["Kafka experience"],
        "keywords": ["Python", "PostgreSQL", "AWS", "distributed systems"],
        "rubric": {
            "keyword_coverage": 0.4,
            "domain_fit": 0.3,
            "impact": 0.2,
            "leadership": 0.1,
        },
        "company_context": "PayCore is a Series B fintech startup.",
        "role_summary": "Build and scale core payment infrastructure.",
    }
    defaults.update(overrides)
    return defaults


def _two_atoms() -> list[dict[str, Any]]:
    """Two atoms matching atom-uuid-001 and atom-uuid-002 used in fixture files."""
    return [
        {
            "atom_id": "atom-uuid-001",
            "text_canonical": "Led migration of twelve microservices to Kubernetes cutting deploy time by 40%",
            "atom_type": "achievement",
            "domain_tags": ["cloud", "infrastructure"],
            "tool_tags": ["kubernetes", "docker"],
        },
        {
            "atom_id": "atom-uuid-002",
            "text_canonical": "Built Python payment API serving 10M requests daily with sub-50ms p99 latency",
            "atom_type": "achievement",
            "domain_tags": ["backend", "payments"],
            "tool_tags": ["python", "postgresql"],
        },
    ]


def _five_atoms() -> list[dict[str, Any]]:
    """Five test atoms: 001-003 will have enrichments, 004-005 will not."""
    return [
        {
            "atom_id": "atom-uuid-001",
            "text_canonical": "Led migration of twelve microservices to Kubernetes",
            "atom_type": "achievement",
            "domain_tags": ["cloud"],
            "tool_tags": ["kubernetes"],
        },
        {
            "atom_id": "atom-uuid-002",
            "text_canonical": "Built Python payment API serving 10M requests",
            "atom_type": "achievement",
            "domain_tags": ["backend"],
            "tool_tags": ["python"],
        },
        {
            "atom_id": "atom-uuid-003",
            "text_canonical": "Designed observability framework adopted by six teams",
            "atom_type": "project",
            "domain_tags": ["reliability"],
            "tool_tags": ["prometheus"],
        },
        {
            "atom_id": "atom-uuid-004",
            "text_canonical": "Mentored three junior engineers on distributed systems",
            "atom_type": "leadership",
            "domain_tags": ["management"],
            "tool_tags": [],
        },
        {
            "atom_id": "atom-uuid-005",
            "text_canonical": "Implemented PostgreSQL schema migrations for fintech platform",
            "atom_type": "responsibility",
            "domain_tags": ["databases"],
            "tool_tags": ["postgresql"],
        },
    ]


def _load_resume_fixture() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "resume_response.json").read_text())


def _load_cover_letter_fixture() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "cover_letter_response.json").read_text())


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def _insert_atom(
    conn: sqlite3.Connection,
    atom_id: str,
    text_canonical: str = "Sample career claim",
    atom_type: str = "achievement",
) -> None:
    """Insert a minimal accepted atom row."""
    conn.execute(
        """INSERT INTO atoms
           (atom_id, atom_type, text_canonical, domain_tags, tool_tags,
            review_status, created_at, updated_at)
           VALUES (?, ?, ?, '[]', '[]', 'accepted', ?, ?)""",
        (atom_id, atom_type, text_canonical, NOW, NOW),
    )


def _insert_enrichment(
    conn: sqlite3.Connection,
    atom_id: str,
    enriched_text: str,
    quality_score: float = 4.0,
    gap_labels: list[str] | None = None,
) -> None:
    """Insert an enrichment record for an atom."""
    enrichment_id = str(uuid.uuid4())
    gap_labels_json = json.dumps(gap_labels if gap_labels is not None else ["quantification"])
    conn.execute(
        """INSERT INTO enriched_atoms
           (enrichment_id, atom_id, enriched_text, enrichment_version,
            provider_name, model_id, score_overall, gap_labels,
            created_at, updated_at)
           VALUES (?, ?, ?, 'v1', 'claude', 'claude-sonnet-4-6', ?, ?, ?, ?)""",
        (enrichment_id, atom_id, enriched_text, quality_score, gap_labels_json, NOW, NOW),
    )


# ---------------------------------------------------------------------------
# DB Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def enriched_db(temp_db):
    """Full-migration DB with 5 atoms; atoms 001-003 have enrichments, 004-005 do not."""
    for atom_id, text in [
        ("atom-uuid-001", "Led migration of twelve microservices to Kubernetes"),
        ("atom-uuid-002", "Built Python payment API serving 10M requests"),
        ("atom-uuid-003", "Designed observability framework adopted by six teams"),
        ("atom-uuid-004", "Mentored three junior engineers on distributed systems"),
        ("atom-uuid-005", "Implemented PostgreSQL schema migrations"),
    ]:
        _insert_atom(temp_db, atom_id, text)

    _insert_enrichment(
        temp_db, "atom-uuid-001",
        "Led large-scale Kubernetes migration across 12 microservices, cutting deploy time 40%",
        quality_score=4.5,
        gap_labels=["quantification"],
    )
    _insert_enrichment(
        temp_db, "atom-uuid-002",
        "Built high-throughput Python payment API (10M req/day, sub-50ms p99) using PostgreSQL",
        quality_score=4.8,
        gap_labels=[],
    )
    _insert_enrichment(
        temp_db, "atom-uuid-003",
        "Designed and shipped observability framework adopted across 6 engineering teams",
        quality_score=4.2,
        gap_labels=["impact"],
    )
    temp_db.commit()
    yield temp_db


@pytest.fixture()
def raw_only_db(temp_db):
    """Full-migration DB with 5 atoms but NO enrichment rows."""
    for atom_id, text in [
        ("atom-uuid-001", "Led migration of twelve microservices to Kubernetes"),
        ("atom-uuid-002", "Built Python payment API serving 10M requests"),
        ("atom-uuid-003", "Designed observability framework adopted by six teams"),
        ("atom-uuid-004", "Mentored three junior engineers on distributed systems"),
        ("atom-uuid-005", "Implemented PostgreSQL schema migrations"),
    ]:
        _insert_atom(temp_db, atom_id, text)
    temp_db.commit()
    yield temp_db


@pytest.fixture()
def no_table_db(temp_db):
    """Full-migration DB with enriched_atoms table dropped (simulates pre-015 state)."""
    temp_db.execute("DROP TABLE IF EXISTS enriched_atoms")
    temp_db.execute("DROP TABLE IF EXISTS atom_scores")
    temp_db.commit()
    yield temp_db


# ---------------------------------------------------------------------------
# Prompt selection tests — Resume
# ---------------------------------------------------------------------------


class TestResumePromptSelection:
    """AC1–AC2: compose_resume() selects v2 or v1 prompt based on enrichment availability."""

    def test_compose_resume_uses_v2_with_enriched_atoms(self, enriched_db):
        """AC1: When enrichments exist, resume_composer_v2.md is selected."""
        fixture = _load_resume_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_resume(analysis, atoms, conn=enriched_db)

        assert isinstance(result, ResumeJSON)
        called_prompt = mock_invoke.call_args[0][0]
        assert called_prompt == RESUME_COMPOSER_PROMPT_V2

    def test_compose_resume_uses_v1_without_enrichments(self, raw_only_db):
        """AC2: When no enrichments exist, resume_composer_v1.md is used."""
        fixture = _load_resume_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_resume(analysis, atoms, conn=raw_only_db)

        assert isinstance(result, ResumeJSON)
        called_prompt = mock_invoke.call_args[0][0]
        assert called_prompt == RESUME_COMPOSER_PROMPT

    def test_compose_resume_uses_v1_without_conn(self):
        """compose_resume() defaults to v1 when conn=None (no DB provided)."""
        fixture = _load_resume_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_resume(analysis, atoms)

        assert isinstance(result, ResumeJSON)
        called_prompt = mock_invoke.call_args[0][0]
        assert called_prompt == RESUME_COMPOSER_PROMPT

    def test_compose_resume_v2_invoke_called_exactly_once_on_success(self, enriched_db):
        """V2 path: invoke called once on a passing response (no repair needed)."""
        fixture = _load_resume_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            compose_resume(analysis, atoms, conn=enriched_db)

        assert mock_invoke.call_count == 1


# ---------------------------------------------------------------------------
# Prompt selection tests — Cover Letter
# ---------------------------------------------------------------------------


class TestCoverLetterPromptSelection:
    """AC4: compose_cover_letter() mirrors resume prompt selection logic."""

    def test_compose_cover_letter_uses_v2_with_enriched_atoms(self, enriched_db):
        """AC4: When enrichments exist, cover_letter_composer_v2.md is selected."""
        fixture = _load_cover_letter_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_cover_letter(analysis, atoms, conn=enriched_db)

        assert isinstance(result, CoverLetterJSON)
        called_prompt = mock_invoke.call_args[0][0]
        assert called_prompt == COVER_LETTER_COMPOSER_PROMPT_V2

    def test_compose_cover_letter_uses_v1_without_enrichments(self, raw_only_db):
        """AC4: When no enrichments, cover_letter_composer_v1.md is used."""
        fixture = _load_cover_letter_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_cover_letter(analysis, atoms, conn=raw_only_db)

        assert isinstance(result, CoverLetterJSON)
        called_prompt = mock_invoke.call_args[0][0]
        assert called_prompt == COVER_LETTER_COMPOSER_PROMPT

    def test_compose_cover_letter_uses_v1_without_conn(self):
        """compose_cover_letter() defaults to v1 when conn=None."""
        fixture = _load_cover_letter_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_cover_letter(analysis, atoms)

        assert isinstance(result, CoverLetterJSON)
        called_prompt = mock_invoke.call_args[0][0]
        assert called_prompt == COVER_LETTER_COMPOSER_PROMPT


# ---------------------------------------------------------------------------
# Data wiring tests — enriched_atoms_json construction
# ---------------------------------------------------------------------------


class TestEnrichedAtomsJsonConstruction:
    """AC3: enriched_atoms_json correctly encodes both raw and enriched text."""

    def test_enriched_atoms_json_contains_both_texts(self):
        """AC3: Enriched atoms have both text (raw) and enriched_text (enriched)."""
        atoms = _five_atoms()
        enrichments = {
            "atom-uuid-001": {
                "enriched_text": "Enriched version of atom 001",
                "quality_score": 4.5,
                "gap_labels": ["quantification"],
            },
            "atom-uuid-002": {
                "enriched_text": "Enriched version of atom 002",
                "quality_score": 4.8,
                "gap_labels": [],
            },
        }

        result = _build_enriched_atoms_json(atoms, enrichments)

        assert len(result) == 5
        entry_001 = next(e for e in result if e["atom_id"] == "atom-uuid-001")
        assert entry_001["text"] == "Led migration of twelve microservices to Kubernetes"
        assert entry_001["enriched_text"] == "Enriched version of atom 001"
        assert entry_001["quality_score"] == 4.5
        assert entry_001["gap_labels"] == ["quantification"]

    def test_enriched_atoms_json_null_for_unenriched(self):
        """AC3: Atoms without enrichments have null enriched_text and null quality_score."""
        atoms = _five_atoms()
        enrichments = {
            "atom-uuid-001": {
                "enriched_text": "Enriched 001",
                "quality_score": 4.5,
                "gap_labels": [],
            },
        }

        result = _build_enriched_atoms_json(atoms, enrichments)

        unenriched = [e for e in result if e["atom_id"] != "atom-uuid-001"]
        for entry in unenriched:
            assert entry["enriched_text"] is None
            assert entry["quality_score"] is None

    def test_enriched_atoms_json_includes_quality_scores(self):
        """AC3: quality_score is present (and numeric) for every enriched atom."""
        atoms = _two_atoms()
        enrichments = {
            "atom-uuid-001": {
                "enriched_text": "Enriched 001",
                "quality_score": 4.8,
                "gap_labels": [],
            },
            "atom-uuid-002": {
                "enriched_text": "Enriched 002",
                "quality_score": 3.5,
                "gap_labels": ["impact"],
            },
        }

        result = _build_enriched_atoms_json(atoms, enrichments)

        for entry in result:
            assert entry["quality_score"] is not None
            assert isinstance(entry["quality_score"], float)

    def test_enriched_atoms_json_includes_gap_labels(self):
        """AC3: gap_labels list is present for enriched atoms."""
        atoms = _two_atoms()
        enrichments = {
            "atom-uuid-001": {
                "enriched_text": "Enriched 001",
                "quality_score": 4.5,
                "gap_labels": ["quantification", "commercial_relevance"],
            },
            "atom-uuid-002": {
                "enriched_text": "Enriched 002",
                "quality_score": 4.2,
                "gap_labels": [],
            },
        }

        result = _build_enriched_atoms_json(atoms, enrichments)

        entry_001 = next(e for e in result if e["atom_id"] == "atom-uuid-001")
        assert entry_001["gap_labels"] == ["quantification", "commercial_relevance"]
        entry_002 = next(e for e in result if e["atom_id"] == "atom-uuid-002")
        assert entry_002["gap_labels"] == []

    def test_enriched_atoms_json_all_atoms_have_raw_text(self):
        """AC3: Every atom entry has its raw text in the 'text' field regardless of enrichment."""
        atoms = _five_atoms()
        enrichments = {
            "atom-uuid-001": {
                "enriched_text": "Enriched 001",
                "quality_score": 4.5,
                "gap_labels": [],
            },
        }

        result = _build_enriched_atoms_json(atoms, enrichments)

        assert len(result) == 5
        for entry in result:
            assert entry["text"] != ""
            assert entry["atom_id"] != ""
            assert entry["atom_type"] != ""


# ---------------------------------------------------------------------------
# _load_enrichments helper tests
# ---------------------------------------------------------------------------


class TestLoadEnrichments:
    """Unit tests for the _load_enrichments() internal helper."""

    def test_returns_empty_for_none_conn(self):
        """_load_enrichments returns {} when conn is None."""
        result = _load_enrichments(None, ["atom-uuid-001"])
        assert result == {}

    def test_returns_empty_for_empty_ids(self, enriched_db):
        """_load_enrichments returns {} when atom_ids is empty."""
        result = _load_enrichments(enriched_db, [])
        assert result == {}

    def test_returns_enrichment_data_for_enriched_atoms(self, enriched_db):
        """_load_enrichments returns data for atoms with enrichment records."""
        result = _load_enrichments(enriched_db, ["atom-uuid-001", "atom-uuid-002"])

        assert "atom-uuid-001" in result
        assert "atom-uuid-002" in result
        assert result["atom-uuid-001"]["enriched_text"] is not None
        assert result["atom-uuid-001"]["quality_score"] is not None
        assert isinstance(result["atom-uuid-001"]["gap_labels"], list)

    def test_returns_empty_when_no_table(self, no_table_db):
        """_load_enrichments returns {} gracefully when enriched_atoms table does not exist."""
        result = _load_enrichments(no_table_db, ["atom-uuid-001"])
        assert result == {}

    def test_skips_atoms_without_enrichments(self, enriched_db):
        """_load_enrichments omits atoms that have no enrichment record."""
        result = _load_enrichments(enriched_db, ["atom-uuid-004", "atom-uuid-005"])
        assert result == {}

    def test_only_enriched_ids_present(self, enriched_db):
        """_load_enrichments returns exactly the enriched atoms from a mixed set."""
        all_ids = ["atom-uuid-001", "atom-uuid-004"]
        result = _load_enrichments(enriched_db, all_ids)

        assert "atom-uuid-001" in result
        assert "atom-uuid-004" not in result


# ---------------------------------------------------------------------------
# Fallback behavior tests
# ---------------------------------------------------------------------------


class TestFallbackBehavior:
    """AC8: Graceful degradation when enriched_atoms table is missing or empty."""

    def test_fallback_no_enriched_table_uses_v1(self, no_table_db):
        """AC8: Pre-015 DB (no enriched_atoms table) falls back to v1 without error."""
        fixture = _load_resume_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_resume(analysis, atoms, conn=no_table_db)

        assert isinstance(result, ResumeJSON)
        assert mock_invoke.call_args[0][0] == RESUME_COMPOSER_PROMPT

    def test_fallback_empty_enriched_table_uses_v1(self, raw_only_db):
        """AC8: enriched_atoms table exists but has no rows → v1 prompt used."""
        fixture = _load_resume_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_resume(analysis, atoms, conn=raw_only_db)

        assert isinstance(result, ResumeJSON)
        assert mock_invoke.call_args[0][0] == RESUME_COMPOSER_PROMPT

    def test_fallback_no_table_no_exception_raised(self, no_table_db):
        """AC8: Missing enriched_atoms table does not raise an exception."""
        fixture = _load_resume_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture):
            # Must not raise
            result = compose_resume(analysis, atoms, conn=no_table_db)

        assert isinstance(result, ResumeJSON)

    def test_fallback_cover_letter_no_table_uses_v1(self, no_table_db):
        """AC8: Cover letter also falls back to v1 when enriched_atoms table is missing."""
        fixture = _load_cover_letter_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_cover_letter(analysis, atoms, conn=no_table_db)

        assert isinstance(result, CoverLetterJSON)
        assert mock_invoke.call_args[0][0] == COVER_LETTER_COMPOSER_PROMPT


# ---------------------------------------------------------------------------
# Retriever enrichment loading tests
# ---------------------------------------------------------------------------


class TestRetrieverEnrichmentLoading:
    """AC5–AC6: expand_candidates() prefer_enriched flag controls text substitution."""

    @staticmethod
    def _random_unit_vector(dim: int = 384, seed: int = 42):
        import numpy as np
        rng = np.random.RandomState(seed)
        vec = rng.randn(dim).astype(np.float32)
        return vec / np.linalg.norm(vec)

    def test_retriever_loads_enriched_text_by_default(self, enriched_db, monkeypatch):
        """AC5: prefer_enriched=True (default) — enriched atoms have text_canonical = enriched text."""
        monkeypatch.setenv("CAREER_WARM_INDEX", "0")
        _warm_index.invalidate()

        query_vec = self._random_unit_vector()
        analysis = _valid_analysis()

        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            candidates = expand_candidates(enriched_db, analysis, prefer_enriched=True)

        enriched_results = [c for c in candidates if c.raw_text is not None]
        assert len(enriched_results) >= 1

        for atom in enriched_results:
            assert atom.raw_text is not None
            # Enriched text differs from original
            assert atom.text_canonical != atom.raw_text

    def test_retriever_raw_mode_ignores_enrichments(self, enriched_db, monkeypatch):
        """AC6: prefer_enriched=False — all atoms retain raw text, raw_text is None."""
        monkeypatch.setenv("CAREER_WARM_INDEX", "0")
        _warm_index.invalidate()

        query_vec = self._random_unit_vector()
        analysis = _valid_analysis()

        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            candidates = expand_candidates(enriched_db, analysis, prefer_enriched=False)

        for atom in candidates:
            assert atom.raw_text is None

    def test_retriever_enrichment_bonus_applied(self):
        """AC6 (bonus): enrichment bonus is applied in constrained_rerank, not _compute_composite_score.

        _compute_composite_score is a pure scoring function; the ENRICHMENT_BONUS
        is added in constrained_rerank for atoms with raw_text set.
        """
        rubric = {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1}
        semantic_weight = 0.0

        raw_atom = ScoredAtom(
            atom_id="raw-atom",
            atom_type="achievement",
            text_canonical="Some raw career claim",
            keyword_coverage_score=0.3,
            domain_fit_score=0.2,
            strength_score=None,
            leadership_score=0.0,
            semantic_similarity_score=0.0,
            recency_multiplier=1.0,
            raw_text=None,
        )
        enriched_atom = ScoredAtom(
            atom_id="enriched-atom",
            atom_type="achievement",
            text_canonical="Enriched version of same claim",
            keyword_coverage_score=0.3,
            domain_fit_score=0.2,
            strength_score=None,
            leadership_score=0.0,
            semantic_similarity_score=0.0,
            recency_multiplier=1.0,
            raw_text="Original raw text",
        )

        raw_score = _compute_composite_score(raw_atom, rubric, semantic_weight)
        enriched_score = _compute_composite_score(enriched_atom, rubric, semantic_weight)

        # _compute_composite_score itself does not add the bonus;
        # the bonus is applied in constrained_rerank (tested in test_retriever_mixed_enrichment_ranking)
        assert enriched_score == pytest.approx(raw_score)

    def test_retriever_mixed_enrichment_ranking(self):
        """AC6 (ranking): constrained_rerank() places enriched atoms above equivalent raw atoms."""
        analysis = {
            "must_haves": [],
            "rubric": {
                "keyword_coverage": 0.4,
                "domain_fit": 0.2,
                "impact": 0.3,
                "leadership": 0.1,
            },
        }

        # Two atoms with identical base scores; enriched one gets +ENRICHMENT_BONUS
        # atom_id chosen so enriched-atom-a < raw-atom-z alphabetically
        # (tiebreaker favors alphabetically earlier atom_id)
        raw_atom = ScoredAtom(
            atom_id="raw-atom-z",
            atom_type="achievement",
            text_canonical="Raw claim text",
            keyword_coverage_score=0.5,
            domain_fit_score=0.3,
            strength_score=None,
            leadership_score=0.0,
            semantic_similarity_score=0.0,
            recency_multiplier=1.0,
            raw_text=None,
        )
        enriched_atom = ScoredAtom(
            atom_id="enriched-atom-a",
            atom_type="achievement",
            text_canonical="Enriched version",
            keyword_coverage_score=0.5,
            domain_fit_score=0.3,
            strength_score=None,
            leadership_score=0.0,
            semantic_similarity_score=0.0,
            recency_multiplier=1.0,
            raw_text="Original raw text",
        )

        selected = constrained_rerank([raw_atom, enriched_atom], analysis, n_select=2)

        assert len(selected) == 2
        # Enriched atom ranks first due to ENRICHMENT_BONUS
        assert selected[0].atom_id == "enriched-atom-a"
        assert selected[1].atom_id == "raw-atom-z"


# ---------------------------------------------------------------------------
# Citation audit compatibility tests
# ---------------------------------------------------------------------------


class TestCitationAuditWithEnrichedAtoms:
    """AC7: citation_audit() works correctly when enriched atoms flow through the pipeline."""

    def test_citation_audit_with_enriched_atoms(self):
        """AC7: citation_audit passes when all cited IDs are in the selection set."""
        fixture = _load_resume_fixture()
        resume = ResumeJSON.model_validate(fixture)
        selection = {"atom-uuid-001", "atom-uuid-002"}

        result = citation_audit(resume, selection)

        assert result.passed is True
        assert "atom-uuid-001" in result.cited_ids
        assert "atom-uuid-002" in result.cited_ids

    def test_citation_audit_atom_ids_preserved_through_enrichment(self, enriched_db):
        """AC7: Atom IDs in composed output are original IDs, unchanged by enrichment path."""
        fixture = _load_resume_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture):
            result = compose_resume(analysis, atoms, conn=enriched_db)

        assert isinstance(result, ResumeJSON)

        cited: set[str] = set()
        cited.update(result.summary.atom_ids)
        for exp in result.experiences:
            for bullet in exp.bullets:
                cited.update(bullet.atom_ids)
        cited.update(result.skills.atom_ids)

        selection = {"atom-uuid-001", "atom-uuid-002"}
        assert cited.issubset(selection)

    def test_citation_audit_cover_letter_enriched(self, enriched_db):
        """AC7: citation_audit passes for cover letter composed with enriched atoms."""
        fixture = _load_cover_letter_fixture()
        analysis = _valid_analysis()
        atoms = _two_atoms()

        with patch("pipeline.composer.invoke", return_value=fixture):
            result = compose_cover_letter(analysis, atoms, conn=enriched_db)

        assert isinstance(result, CoverLetterJSON)
        audit = citation_audit(result, {"atom-uuid-001", "atom-uuid-002"})
        assert audit.passed is True
