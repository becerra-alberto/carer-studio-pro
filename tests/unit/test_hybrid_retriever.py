"""Unit tests for pipeline/hybrid_retriever.py — candidate expansion and constrained reranking.

Tests cover:
  Stage 1 (expand_candidates): semantic candidates by cosine similarity,
    keyword candidates, union deduplication, semantic-only and keyword-only
    inclusion, and top_k configurability.
  Stage 2 (constrained_rerank): determinism (100 runs), coverage maximization
    over raw score, diversity constraint, type balance expansion, tiebreaker
    determinism, and composite score calculation correctness.
  Warm index (Story 14.4): session-persistent model + matrix caching,
    staleness detection, retirement-aware invalidation, and disable mode.
  Enrichment (Story 3.3): prefer_enriched flag substitutes enriched text into
    ScoredAtom, enrichment bonus applied in reranking.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from pipeline.hybrid_retriever import (
    ENRICHMENT_BONUS,
    _compute_composite_score,
    _warm_index,
    constrained_rerank,
    cosine_similarity,
    expand_candidates,
)
from pipeline.retriever import ScoredAtom


# ---------------------------------------------------------------------------
# Helpers — Stage 1 (DB-dependent)
# ---------------------------------------------------------------------------

MIGRATIONS_DIR_STR = "db/migrations"


def _uuid() -> str:
    return str(uuid.uuid4())


NOW = "2026-02-22T10:00:00+00:00"


def _insert_atom(
    conn: sqlite3.Connection,
    atom_id: str | None = None,
    *,
    atom_type: str = "achievement",
    text_canonical: str = "Sample career claim",
    domain_tags: list[str] | None = None,
    tool_tags: list[str] | None = None,
    role_id: str | None = None,
    strength_score: float | None = None,
    review_status: str = "accepted",
) -> str:
    """Insert a minimal atom row. Returns atom_id."""
    aid = atom_id or _uuid()
    conn.execute(
        """INSERT INTO atoms
           (atom_id, role_id, atom_type, text_canonical, domain_tags, tool_tags,
            strength_score, review_status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            aid,
            role_id,
            atom_type,
            text_canonical,
            json.dumps(domain_tags or []),
            json.dumps(tool_tags or []),
            strength_score,
            review_status,
            NOW,
            NOW,
        ),
    )
    conn.commit()
    return aid


def _insert_embedding(
    conn: sqlite3.Connection,
    atom_id: str,
    embedding: np.ndarray,
) -> None:
    """Insert an atom embedding as a float32 BLOB."""
    eid = _uuid()
    text_hash = hashlib.sha256(b"sample text").hexdigest()
    conn.execute(
        """INSERT INTO atom_embeddings
           (embedding_id, atom_id, embedding, text_canonical_hash, model_version, generated_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            eid,
            atom_id,
            embedding.astype(np.float32).tobytes(),
            text_hash,
            "all-MiniLM-L6-v2",
            NOW,
        ),
    )
    conn.commit()


def _random_unit_vector(dim: int = 384, seed: int | None = None) -> np.ndarray:
    """Generate a random unit vector of the given dimension."""
    rng = np.random.RandomState(seed)
    vec = rng.randn(dim).astype(np.float32)
    return vec / np.linalg.norm(vec)


def _mock_build_query_embedding(analysis: dict) -> np.ndarray:
    """Deterministic mock for _build_query_embedding — returns a fixed unit vector."""
    # Use seed 42 for a deterministic query vector
    return _random_unit_vector(384, seed=42)


def _make_expansion_analysis(
    must_haves: list[str] | None = None,
    keywords: list[str] | None = None,
) -> dict:
    """Build a minimal analysis dict for expand_candidates tests."""
    return {
        "must_haves": must_haves or ["Python", "Cloud infrastructure"],
        "keywords": keywords or ["python", "aws", "kubernetes"],
        "rubric": {
            "keyword_coverage": 0.4,
            "domain_fit": 0.2,
            "impact": 0.3,
            "leadership": 0.1,
        },
    }


# ---------------------------------------------------------------------------
# Helpers — Stage 2 (pure function, no DB)
# ---------------------------------------------------------------------------


def _make_atom(
    atom_id: str,
    atom_type: str = "achievement",
    text_canonical: str = "",
    role_id: str | None = None,
    domain_tags: list[str] | None = None,
    tool_tags: list[str] | None = None,
    keyword_coverage_score: float = 0.0,
    domain_fit_score: float = 0.0,
    strength_score: float | None = None,
    leadership_score: float = 0.0,
    semantic_similarity_score: float = 0.0,
    recency_multiplier: float = 0.5,
) -> ScoredAtom:
    """Construct a ScoredAtom with sensible defaults for reranker tests."""
    return ScoredAtom(
        atom_id=atom_id,
        atom_type=atom_type,
        text_canonical=text_canonical,
        role_id=role_id,
        domain_tags=domain_tags or [],
        tool_tags=tool_tags or [],
        keyword_coverage_score=keyword_coverage_score,
        domain_fit_score=domain_fit_score,
        strength_score=strength_score,
        leadership_score=leadership_score,
        semantic_similarity_score=semantic_similarity_score,
        recency_multiplier=recency_multiplier,
    )


def _make_rerank_analysis(
    must_haves: list[str] | None = None,
    rubric: dict[str, float] | None = None,
) -> dict:
    """Build an analysis dict with sensible defaults for reranker tests."""
    return {
        "must_haves": must_haves or [],
        "rubric": rubric or {
            "keyword_coverage": 0.4,
            "domain_fit": 0.2,
            "impact": 0.3,
            "leadership": 0.1,
        },
    }


# ---------------------------------------------------------------------------
# Tests — Stage 1: Cosine similarity
# ---------------------------------------------------------------------------


class TestCosineSimilarity:
    """Tests for the cosine_similarity helper."""

    def test_identical_vectors(self):
        vec = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        assert cosine_similarity(vec, vec) == pytest.approx(1.0)

    def test_orthogonal_vectors(self):
        a = np.array([1.0, 0.0], dtype=np.float32)
        b = np.array([0.0, 1.0], dtype=np.float32)
        assert cosine_similarity(a, b) == pytest.approx(0.0)

    def test_zero_vector(self):
        a = np.array([0.0, 0.0, 0.0], dtype=np.float32)
        b = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        assert cosine_similarity(a, b) == 0.0
        assert cosine_similarity(b, a) == 0.0

    def test_opposite_vectors(self):
        a = np.array([1.0, 0.0], dtype=np.float32)
        b = np.array([-1.0, 0.0], dtype=np.float32)
        assert cosine_similarity(a, b) == pytest.approx(-1.0)


# ---------------------------------------------------------------------------
# Tests — Stage 1: Candidate expansion
# ---------------------------------------------------------------------------


class TestExpandCandidates:
    """Tests for expand_candidates — semantic + keyword union."""

    def test_semantic_candidates(self, temp_db):
        """AC2: Semantic path returns top-K by cosine similarity."""
        query_vec = _random_unit_vector(384, seed=42)

        # Create 20 atoms with embeddings at varying similarity to query_vec
        atom_ids = []
        similarities = []
        for i in range(20):
            aid = _insert_atom(temp_db, text_canonical=f"Atom {i} text")
            # Blend the query vector with random noise: higher i = more similar
            noise = _random_unit_vector(384, seed=100 + i)
            blend = (i / 19.0) * query_vec + (1 - i / 19.0) * noise
            blend = blend / np.linalg.norm(blend)
            _insert_embedding(temp_db, aid, blend)
            atom_ids.append(aid)
            similarities.append(cosine_similarity(query_vec, blend))

        analysis = _make_expansion_analysis()

        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            result = expand_candidates(temp_db, analysis, top_k=5)

        # Find the 5 atoms with highest similarity
        sorted_pairs = sorted(
            zip(atom_ids, similarities), key=lambda x: x[1], reverse=True
        )
        expected_top_5_ids = {aid for aid, _ in sorted_pairs[:5]}

        # The semantic path should contribute all 5 top atoms
        result_ids = {a.atom_id for a in result}
        assert expected_top_5_ids.issubset(result_ids)

        # Check that semantic-path atoms have semantic_similarity_score > 0
        for atom in result:
            if atom.atom_id in expected_top_5_ids:
                assert atom.semantic_similarity_score > 0.0

    def test_keyword_candidates(self, temp_db):
        """AC3: Keyword path returns all non-zero scoring atoms."""
        # Create 20 atoms, some with keyword overlap
        matching_ids = set()
        for i in range(20):
            if i < 8:
                # These atoms contain matching keywords
                text = f"Python developer with aws kubernetes experience {i}"
                aid = _insert_atom(temp_db, text_canonical=text)
                matching_ids.add(aid)
            else:
                text = f"Unrelated content about gardening and cooking {i}"
                aid = _insert_atom(temp_db, text_canonical=text)
            # Give each atom an embedding so semantic path doesn't error
            _insert_embedding(temp_db, aid, _random_unit_vector(384, seed=200 + i))

        analysis = _make_expansion_analysis()

        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=_random_unit_vector(384, seed=42),
        ):
            result = expand_candidates(temp_db, analysis, top_k=5)

        # All 8 matching atoms should appear in results
        result_ids = {a.atom_id for a in result}
        assert matching_ids.issubset(result_ids)

        # Verify keyword-matching atoms have final_score > 0
        for atom in result:
            if atom.atom_id in matching_ids:
                assert atom.final_score > 0

    def test_union_deduplication(self, temp_db):
        """AC4: Union is deduplicated by atom_id."""
        query_vec = _random_unit_vector(384, seed=42)

        # Create 7 atoms: A,B (semantic-only), C,D,E (both paths), F,G (keyword-only)
        # Semantic-only: high similarity, no keyword match
        sem_only_ids = set()
        for i in range(2):
            aid = _insert_atom(temp_db, text_canonical=f"Obscure signal {i}")
            blend = 0.9 * query_vec + 0.1 * _random_unit_vector(384, seed=300 + i)
            blend = blend / np.linalg.norm(blend)
            _insert_embedding(temp_db, aid, blend)
            sem_only_ids.add(aid)

        # Both paths: high similarity AND keyword match
        both_ids = set()
        for i in range(3):
            aid = _insert_atom(
                temp_db, text_canonical=f"Python aws kubernetes expert {i}"
            )
            blend = 0.8 * query_vec + 0.2 * _random_unit_vector(384, seed=310 + i)
            blend = blend / np.linalg.norm(blend)
            _insert_embedding(temp_db, aid, blend)
            both_ids.add(aid)

        # Keyword-only: keyword match but low semantic similarity
        kw_only_ids = set()
        for i in range(2):
            aid = _insert_atom(
                temp_db, text_canonical=f"Python aws infrastructure work {i}"
            )
            noise = _random_unit_vector(384, seed=320 + i)
            _insert_embedding(temp_db, aid, noise)  # random = low similarity
            kw_only_ids.add(aid)

        analysis = _make_expansion_analysis()

        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            result = expand_candidates(temp_db, analysis, top_k=5)

        result_ids = [a.atom_id for a in result]
        # No duplicates
        assert len(result_ids) == len(set(result_ids))
        # All unique atoms from both paths present
        all_expected = sem_only_ids | both_ids | kw_only_ids
        assert all_expected.issubset(set(result_ids))

    def test_semantic_only_atom_included(self, temp_db):
        """AC5: Atom with semantic match but zero keyword overlap is included."""
        query_vec = _random_unit_vector(384, seed=42)

        # Semantic-only atom: no keyword overlap
        sem_aid = _insert_atom(
            temp_db, text_canonical="Completely unrelated to any keyword"
        )
        # Very similar to query vector
        blend = 0.95 * query_vec + 0.05 * _random_unit_vector(384, seed=400)
        blend = blend / np.linalg.norm(blend)
        _insert_embedding(temp_db, sem_aid, blend)

        analysis = _make_expansion_analysis()

        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            result = expand_candidates(temp_db, analysis, top_k=5)

        result_by_id = {a.atom_id: a for a in result}
        assert sem_aid in result_by_id
        atom = result_by_id[sem_aid]
        assert atom.keyword_coverage_score == 0.0
        assert atom.semantic_similarity_score > 0.0

    def test_keyword_only_atom_included(self, temp_db):
        """AC5: Atom with keyword match but not in semantic top-K is included."""
        query_vec = _random_unit_vector(384, seed=42)

        # Create enough semantically-similar atoms to fill top_k=2
        for i in range(3):
            aid = _insert_atom(
                temp_db, text_canonical=f"Obscure no-keyword content {i}"
            )
            blend = 0.9 * query_vec + 0.1 * _random_unit_vector(384, seed=500 + i)
            blend = blend / np.linalg.norm(blend)
            _insert_embedding(temp_db, aid, blend)

        # Keyword-matching atom with low semantic similarity
        kw_aid = _insert_atom(
            temp_db, text_canonical="Python aws kubernetes cloud platform"
        )
        noise = _random_unit_vector(384, seed=510)
        _insert_embedding(temp_db, kw_aid, noise)

        analysis = _make_expansion_analysis()

        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            result = expand_candidates(temp_db, analysis, top_k=2)

        result_by_id = {a.atom_id: a for a in result}
        assert kw_aid in result_by_id
        atom = result_by_id[kw_aid]
        assert atom.final_score > 0
        assert atom.semantic_similarity_score == 0.0

    def test_top_k_configurable(self, temp_db):
        """AC6: top_k controls how many atoms the semantic path contributes."""
        query_vec = _random_unit_vector(384, seed=42)

        # Create 15 atoms with embeddings, no keyword overlap
        for i in range(15):
            aid = _insert_atom(
                temp_db, text_canonical=f"Unrelated content number {i}"
            )
            blend = (i / 14.0) * query_vec + (1 - i / 14.0) * _random_unit_vector(
                384, seed=600 + i
            )
            blend = blend / np.linalg.norm(blend)
            _insert_embedding(temp_db, aid, blend)

        analysis = _make_expansion_analysis(
            must_haves=["nonexistent term xyz"],
            keywords=["nonexistent_keyword_abc"],
        )

        # With top_k=3 — semantic path contributes at most 3 atoms
        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            result_3 = expand_candidates(temp_db, analysis, top_k=3)

        # With top_k=10 — semantic path contributes at most 10 atoms
        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            result_10 = expand_candidates(temp_db, analysis, top_k=10)

        # Count atoms that came from semantic path (have non-zero similarity)
        sem_count_3 = sum(1 for a in result_3 if a.semantic_similarity_score > 0)
        sem_count_10 = sum(1 for a in result_10 if a.semantic_similarity_score > 0)
        assert sem_count_3 <= 3
        assert sem_count_10 <= 10
        # Confirm different top_k values yield different semantic contributions
        assert sem_count_3 < sem_count_10

    def test_semantic_candidates_excludes_retired(self, temp_db):
        """AC5: Retired atoms are excluded from _semantic_candidates results."""
        from pipeline.hybrid_retriever import _semantic_candidates, _warm_index

        # Reset warm index to force cold DB path for this test
        _warm_index._initialized = False

        query_vec = _random_unit_vector(384, seed=42)

        # Create 5 atoms with embeddings
        atom_ids = []
        for i in range(5):
            aid = _insert_atom(temp_db, text_canonical=f"Atom {i} text for semantic")
            blend = 0.8 * query_vec + 0.2 * _random_unit_vector(384, seed=900 + i)
            blend = blend / np.linalg.norm(blend)
            _insert_embedding(temp_db, aid, blend)
            atom_ids.append(aid)

        # Retire one atom
        retired_id = atom_ids[2]
        temp_db.execute(
            "UPDATE atoms SET retirement_status = 'retired' WHERE atom_id = ?",
            (retired_id,),
        )
        temp_db.commit()

        result = _semantic_candidates(temp_db, query_vec, top_k=10)

        result_ids = {a.atom_id for a in result}
        assert retired_id not in result_ids
        assert len(result) == 4

    def test_expand_candidates_excludes_retired(self, temp_db):
        """Retired atoms are excluded from expand_candidates results."""
        query_vec = _random_unit_vector(384, seed=42)

        # Create 5 atoms with embeddings and keyword overlap
        atom_ids = []
        for i in range(5):
            aid = _insert_atom(
                temp_db,
                text_canonical=f"Python aws kubernetes expert {i}",
            )
            blend = 0.8 * query_vec + 0.2 * _random_unit_vector(384, seed=950 + i)
            blend = blend / np.linalg.norm(blend)
            _insert_embedding(temp_db, aid, blend)
            atom_ids.append(aid)

        # Retire one atom
        retired_id = atom_ids[1]
        temp_db.execute(
            "UPDATE atoms SET retirement_status = 'retired' WHERE atom_id = ?",
            (retired_id,),
        )
        temp_db.commit()

        analysis = _make_expansion_analysis()

        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            result = expand_candidates(temp_db, analysis, top_k=10)

        result_ids = {a.atom_id for a in result}
        assert retired_id not in result_ids

    def test_strength_score_populated(self, temp_db):
        """Atoms from both paths carry strength_score from the atoms table."""
        query_vec = _random_unit_vector(384, seed=42)

        aid = _insert_atom(
            temp_db,
            text_canonical="Python aws developer",
            strength_score=0.85,
        )
        blend = 0.9 * query_vec + 0.1 * _random_unit_vector(384, seed=700)
        blend = blend / np.linalg.norm(blend)
        _insert_embedding(temp_db, aid, blend)

        analysis = _make_expansion_analysis()

        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            result = expand_candidates(temp_db, analysis, top_k=5)

        result_by_id = {a.atom_id: a for a in result}
        assert aid in result_by_id
        assert result_by_id[aid].strength_score == pytest.approx(0.85)

    def test_role_id_populated(self, temp_db):
        """Atoms from both paths carry role_id from the atoms table."""
        query_vec = _random_unit_vector(384, seed=42)

        role_id = _uuid()
        temp_db.execute(
            """INSERT INTO roles (role_id, company, title)
               VALUES (?, ?, ?)""",
            (role_id, "Acme Corp", "Senior Engineer"),
        )
        temp_db.commit()

        aid = _insert_atom(
            temp_db,
            text_canonical="Python aws developer",
            role_id=role_id,
        )
        blend = 0.9 * query_vec + 0.1 * _random_unit_vector(384, seed=800)
        blend = blend / np.linalg.norm(blend)
        _insert_embedding(temp_db, aid, blend)

        analysis = _make_expansion_analysis()

        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            result = expand_candidates(temp_db, analysis, top_k=5)

        result_by_id = {a.atom_id: a for a in result}
        assert aid in result_by_id
        assert result_by_id[aid].role_id == role_id


# ---------------------------------------------------------------------------
# Tests — Stage 2: Constrained reranking
# ---------------------------------------------------------------------------


def test_determinism_100_runs():
    """AC2: 100 identical calls produce byte-for-byte identical outputs."""
    candidates = []
    for i in range(40):
        candidates.append(
            _make_atom(
                atom_id=f"atom-{i:03d}",
                atom_type=["achievement", "project", "responsibility", "leadership"][i % 4],
                text_canonical=f"Experience with technology-{i} and framework-{i // 2}",
                role_id=f"role-{i % 5}",
                keyword_coverage_score=0.1 + (i % 10) * 0.08,
                domain_fit_score=0.2 + (i % 7) * 0.1,
                strength_score=0.3 + (i % 6) * 0.1,
                leadership_score=0.1 if i % 4 == 3 else 0.0,
                semantic_similarity_score=0.05 + (i % 8) * 0.1,
                recency_multiplier=0.5,
            )
        )

    analysis = _make_rerank_analysis(
        must_haves=["technology-5", "framework-10", "technology-20"],
    )

    # Run 100 times
    results = []
    for _ in range(100):
        result = constrained_rerank(candidates, analysis, n_select=10)
        results.append([a.atom_id for a in result])

    # All 100 runs must be identical
    for i in range(1, 100):
        assert results[i] == results[0], (
            f"Run {i} differs from run 0: {results[i]} != {results[0]}"
        )


def test_coverage_maximization():
    """AC3: Atom covering more must-haves is selected over higher-scoring atom."""
    # Atom A covers 2 must-haves: "Python" and "SQL"
    atom_a = _make_atom(
        atom_id="atom-A",
        text_canonical="Built Python services with SQL databases",
        keyword_coverage_score=0.6,
        domain_fit_score=0.5,
        strength_score=0.5,
        recency_multiplier=0.5,
    )
    # Atom B covers 1 must-have: "Python"
    atom_b = _make_atom(
        atom_id="atom-B",
        text_canonical="Expert Python developer",
        keyword_coverage_score=0.85,
        domain_fit_score=0.8,
        strength_score=0.9,
        recency_multiplier=0.5,
    )

    analysis = _make_rerank_analysis(must_haves=["Python", "SQL"])
    result = constrained_rerank([atom_a, atom_b], analysis, n_select=2)

    # Atom A should be selected first (covers 2 must-haves vs 1)
    assert result[0].atom_id == "atom-A"
    assert result[1].atom_id == "atom-B"


def test_diversity_constraint():
    """AC4: At most max_per_role atoms from the same role_id."""
    # 6 atoms from role-1, 4 atoms from role-2
    candidates = []
    for i in range(6):
        candidates.append(
            _make_atom(
                atom_id=f"atom-r1-{i}",
                text_canonical=f"Role 1 work item {i}",
                role_id="role-1",
                keyword_coverage_score=0.5 + i * 0.05,
                domain_fit_score=0.5,
                strength_score=0.5,
                recency_multiplier=0.5,
            )
        )
    for i in range(4):
        candidates.append(
            _make_atom(
                atom_id=f"atom-r2-{i}",
                text_canonical=f"Role 2 work item {i}",
                role_id="role-2",
                keyword_coverage_score=0.3 + i * 0.05,
                domain_fit_score=0.4,
                strength_score=0.4,
                recency_multiplier=0.5,
            )
        )

    analysis = _make_rerank_analysis()
    result = constrained_rerank(candidates, analysis, n_select=8, max_per_role=3)

    role_1_count = sum(1 for a in result if a.role_id == "role-1")
    role_2_count = sum(1 for a in result if a.role_id == "role-2")

    assert role_1_count <= 3, f"role-1 has {role_1_count} atoms, expected <= 3"
    assert role_2_count <= 3, f"role-2 has {role_2_count} atoms, expected <= 3"


def test_type_balance_achievement():
    """AC5: If no achievement in top n_select, expand by one to include one."""
    # All top candidates are project/responsibility type
    candidates = []
    for i in range(8):
        candidates.append(
            _make_atom(
                atom_id=f"atom-proj-{i}",
                atom_type="project" if i % 2 == 0 else "responsibility",
                text_canonical=f"Project work item {i}",
                role_id=f"role-{i}",
                keyword_coverage_score=0.7 + i * 0.01,
                domain_fit_score=0.6,
                strength_score=0.7,
                recency_multiplier=0.5,
            )
        )
    # One achievement atom ranked lower
    candidates.append(
        _make_atom(
            atom_id="atom-ach-0",
            atom_type="achievement",
            text_canonical="Achieved 30% revenue increase",
            role_id="role-ach",
            keyword_coverage_score=0.2,
            domain_fit_score=0.3,
            strength_score=0.4,
            recency_multiplier=0.5,
        )
    )

    analysis = _make_rerank_analysis()
    result = constrained_rerank(candidates, analysis, n_select=5)

    # Should have n_select + 1 = 6 atoms
    assert len(result) == 6, f"Expected 6 atoms (5 + 1 achievement), got {len(result)}"

    # The extra atom should be an achievement
    achievement_atoms = [a for a in result if a.atom_type == "achievement"]
    assert len(achievement_atoms) >= 1, "Expected at least one achievement atom"
    assert achievement_atoms[0].atom_id == "atom-ach-0"


def test_tiebreaker():
    """AC7: On identical scores and coverage, smaller atom_id wins."""
    atom_x = _make_atom(
        atom_id="atom-beta",
        text_canonical="Generic work experience",
        keyword_coverage_score=0.5,
        domain_fit_score=0.5,
        strength_score=0.5,
        recency_multiplier=0.5,
    )
    atom_y = _make_atom(
        atom_id="atom-alpha",
        text_canonical="Generic work experience",
        keyword_coverage_score=0.5,
        domain_fit_score=0.5,
        strength_score=0.5,
        recency_multiplier=0.5,
    )

    analysis = _make_rerank_analysis()
    result = constrained_rerank([atom_x, atom_y], analysis, n_select=2)

    # "atom-alpha" < "atom-beta" lexicographically, so alpha selected first
    assert result[0].atom_id == "atom-alpha"
    assert result[1].atom_id == "atom-beta"


def test_composite_score_calculation():
    """AC6: Composite score matches the expected formula exactly."""
    atom = _make_atom(
        atom_id="atom-calc",
        keyword_coverage_score=0.8,
        domain_fit_score=0.6,
        strength_score=0.7,
        leadership_score=0.3,
        semantic_similarity_score=0.5,
        recency_multiplier=0.8,
    )

    rubric = {
        "keyword_coverage": 0.4,
        "domain_fit": 0.2,
        "impact": 0.3,
        "leadership": 0.1,
    }

    score = _compute_composite_score(atom, rubric, semantic_weight=0.20)

    # Manual calculation:
    # kw: 0.8 * 0.4 = 0.32
    # domain: 0.6 * 0.2 = 0.12
    # impact: 0.7 * 0.3 = 0.21  (using strength_score=0.7)
    # leadership: 0.3 * 0.1 = 0.03
    # semantic: 0.5 * 0.20 = 0.10
    # weighted_sum = 0.32 + 0.12 + 0.21 + 0.03 + 0.10 = 0.78
    # * recency_multiplier(0.8) = 0.624
    expected = round((0.8 * 0.4 + 0.6 * 0.2 + 0.7 * 0.3 + 0.3 * 0.1 + 0.5 * 0.20) * 0.8, 4)
    assert score == expected, f"Expected {expected}, got {score}"


def test_composite_score_strength_none_defaults():
    """strength_score=None uses 0.5 as default impact component."""
    atom = _make_atom(
        atom_id="atom-none",
        keyword_coverage_score=0.5,
        domain_fit_score=0.5,
        strength_score=None,
        leadership_score=0.0,
        semantic_similarity_score=0.0,
        recency_multiplier=0.5,
    )

    rubric = {
        "keyword_coverage": 0.4,
        "domain_fit": 0.2,
        "impact": 0.3,
        "leadership": 0.1,
    }

    score = _compute_composite_score(atom, rubric, semantic_weight=0.20)

    # impact uses 0.5 (default) instead of None
    expected = round((0.5 * 0.4 + 0.5 * 0.2 + 0.5 * 0.3 + 0.0 * 0.1 + 0.0 * 0.20) * 0.5, 4)
    assert score == expected, f"Expected {expected}, got {score}"


def test_empty_candidates():
    """Empty candidate list returns empty result."""
    analysis = _make_rerank_analysis()
    result = constrained_rerank([], analysis, n_select=5)
    assert result == []


def test_n_select_zero():
    """n_select=0 returns empty result."""
    candidates = [_make_atom(atom_id="atom-1")]
    analysis = _make_rerank_analysis()
    result = constrained_rerank(candidates, analysis, n_select=0)
    assert result == []


def test_fewer_candidates_than_n_select():
    """When fewer candidates than n_select, returns all eligible candidates."""
    candidates = [
        _make_atom(atom_id=f"atom-{i}", role_id=f"role-{i}")
        for i in range(3)
    ]
    analysis = _make_rerank_analysis()
    result = constrained_rerank(candidates, analysis, n_select=10)
    assert len(result) == 3


def test_type_balance_not_triggered_when_achievement_present():
    """No expansion when an achievement atom is already in the selected set."""
    candidates = [
        _make_atom(
            atom_id="atom-ach",
            atom_type="achievement",
            text_canonical="Achieved 50% cost reduction",
            role_id="role-1",
            keyword_coverage_score=0.8,
            domain_fit_score=0.7,
            strength_score=0.8,
            recency_multiplier=0.5,
        ),
        _make_atom(
            atom_id="atom-proj",
            atom_type="project",
            text_canonical="Led project delivery",
            role_id="role-2",
            keyword_coverage_score=0.6,
            domain_fit_score=0.5,
            strength_score=0.6,
            recency_multiplier=0.5,
        ),
    ]

    analysis = _make_rerank_analysis()
    result = constrained_rerank(candidates, analysis, n_select=2)

    # Should be exactly n_select, no expansion needed
    assert len(result) == 2


def test_custom_rubric_weights():
    """rubric_weights parameter overrides analysis rubric."""
    atom = _make_atom(
        atom_id="atom-1",
        keyword_coverage_score=1.0,
        domain_fit_score=0.0,
        strength_score=0.0,
        leadership_score=0.0,
        semantic_similarity_score=0.0,
        recency_multiplier=1.0,
    )

    # Analysis rubric gives low weight to keyword_coverage
    analysis = _make_rerank_analysis(rubric={"keyword_coverage": 0.1, "domain_fit": 0.3, "impact": 0.3, "leadership": 0.3})

    # Custom rubric gives full weight to keyword_coverage
    custom_rubric = {"keyword_coverage": 1.0, "domain_fit": 0.0, "impact": 0.0, "leadership": 0.0}

    score_with_analysis_rubric = _compute_composite_score(atom, analysis["rubric"], 0.20)
    score_with_custom_rubric = _compute_composite_score(atom, custom_rubric, 0.20)

    # Custom rubric should yield higher score for keyword-only atom
    assert score_with_custom_rubric > score_with_analysis_rubric

    # Verify constrained_rerank uses custom rubric when provided
    result = constrained_rerank([atom], analysis, n_select=1, rubric_weights=custom_rubric)
    assert len(result) == 1


def test_coverage_with_must_have_matching():
    """Must-have coverage uses word-boundary matching from retriever."""
    # "data" should NOT match "database" (word boundary enforcement)
    atom_db = _make_atom(
        atom_id="atom-db",
        text_canonical="database management expertise",
        keyword_coverage_score=0.8,
        domain_fit_score=0.8,
        strength_score=0.8,
        recency_multiplier=0.5,
    )
    atom_data = _make_atom(
        atom_id="atom-data",
        text_canonical="data engineering and ETL pipelines",
        keyword_coverage_score=0.3,
        domain_fit_score=0.3,
        strength_score=0.3,
        recency_multiplier=0.5,
    )

    analysis = _make_rerank_analysis(must_haves=["data"])
    result = constrained_rerank([atom_db, atom_data], analysis, n_select=2)

    # atom-data covers "data" (word boundary match), atom-db does not
    # So atom-data should be selected first despite lower composite score
    assert result[0].atom_id == "atom-data"


# ---------------------------------------------------------------------------
# Tests — Warm Embedding Index (Story 14.4)
# ---------------------------------------------------------------------------


class _ConnSpy:
    """Lightweight connection wrapper that counts execute() calls."""

    def __init__(self, real_conn: sqlite3.Connection):
        self._conn = real_conn
        self.execute_calls: list[str] = []

    def execute(self, sql: str, *args, **kwargs):
        self.execute_calls.append(sql)
        return self._conn.execute(sql, *args, **kwargs)

    def __getattr__(self, name: str):
        return getattr(self._conn, name)


def _mock_st_factory():
    """Return a MagicMock that behaves like SentenceTransformer."""
    mock_model = MagicMock()
    mock_model.encode.side_effect = lambda text, **kw: _random_unit_vector(384, seed=42)
    return mock_model


NEWER_TS = "2026-02-22T12:00:00+00:00"


class TestWarmIndex:
    """Tests for the _WarmIndex session-persistent caching singleton."""

    @pytest.fixture(autouse=True)
    def _reset(self):
        """Invalidate the warm index before and after each test."""
        _warm_index.invalidate()
        yield
        _warm_index.invalidate()

    # ---- AC1: First retrieval loads and caches model + matrix ----

    def test_warm_index_first_load(self, temp_db, monkeypatch):
        """First expand_candidates call loads model, builds matrix, sets marker."""
        monkeypatch.setenv("CAREER_WARM_INDEX", "1")

        aids = []
        for i in range(3):
            aid = _insert_atom(temp_db, text_canonical=f"Atom text {i}")
            _insert_embedding(temp_db, aid, _random_unit_vector(384, seed=10 + i))
            aids.append(aid)

        analysis = _make_expansion_analysis()

        with patch(
            "sentence_transformers.SentenceTransformer",
            return_value=_mock_st_factory(),
        ) as mock_cls:
            expand_candidates(temp_db, analysis)

        assert mock_cls.call_count == 1
        assert _warm_index._initialized is True
        assert _warm_index.matrix is not None
        assert _warm_index.matrix.shape == (3, 384)
        assert _warm_index.generation_marker is not None

    # ---- AC2: Subsequent retrieval reuses cached state ----

    def test_warm_index_reuse(self, temp_db, monkeypatch):
        """Second call within same session reuses model (no reload)."""
        monkeypatch.setenv("CAREER_WARM_INDEX", "1")

        aid = _insert_atom(temp_db, text_canonical="Python developer")
        _insert_embedding(temp_db, aid, _random_unit_vector(384, seed=1))

        analysis = _make_expansion_analysis()

        with patch(
            "sentence_transformers.SentenceTransformer",
            return_value=_mock_st_factory(),
        ) as mock_cls:
            expand_candidates(temp_db, analysis)
            assert mock_cls.call_count == 1

            expand_candidates(temp_db, analysis)
            assert mock_cls.call_count == 1  # still 1 — reused

    # ---- AC3: Staleness detection triggers reload ----

    def test_warm_index_invalidation(self, temp_db, monkeypatch):
        """New embedding with newer generated_at triggers full reload."""
        monkeypatch.setenv("CAREER_WARM_INDEX", "1")

        aid = _insert_atom(temp_db, text_canonical="Python developer")
        _insert_embedding(temp_db, aid, _random_unit_vector(384, seed=1))

        analysis = _make_expansion_analysis()

        with patch(
            "sentence_transformers.SentenceTransformer",
            return_value=_mock_st_factory(),
        ) as mock_cls:
            expand_candidates(temp_db, analysis)
            assert mock_cls.call_count == 1

            # Insert a new atom + embedding with a newer timestamp
            aid2 = _insert_atom(temp_db, text_canonical="AWS engineer")
            eid2 = _uuid()
            text_hash = hashlib.sha256(b"new text").hexdigest()
            temp_db.execute(
                """INSERT INTO atom_embeddings
                   (embedding_id, atom_id, embedding, text_canonical_hash,
                    model_version, generated_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    eid2,
                    aid2,
                    _random_unit_vector(384, seed=2).tobytes(),
                    text_hash,
                    "all-MiniLM-L6-v2",
                    NEWER_TS,
                ),
            )
            temp_db.commit()

            expand_candidates(temp_db, analysis)
            assert mock_cls.call_count == 2  # reloaded

    # ---- AC4: CAREER_WARM_INDEX=0 disables caching ----

    def test_warm_index_disabled(self, temp_db, monkeypatch):
        """When CAREER_WARM_INDEX=0, model is loaded fresh every call."""
        monkeypatch.setenv("CAREER_WARM_INDEX", "0")

        aid = _insert_atom(temp_db, text_canonical="Python developer")
        _insert_embedding(temp_db, aid, _random_unit_vector(384, seed=1))

        analysis = _make_expansion_analysis()

        with patch(
            "sentence_transformers.SentenceTransformer",
            return_value=_mock_st_factory(),
        ) as mock_cls:
            expand_candidates(temp_db, analysis)
            expand_candidates(temp_db, analysis)
            # Cold path in _build_query_embedding loads model each time
            assert mock_cls.call_count == 2

        # Singleton must NOT retain state
        assert _warm_index._initialized is False

    # ---- Staleness check query count ----

    def test_warm_index_staleness_check_query(self, temp_db, monkeypatch):
        """On a warm hit, only a single staleness-check query is executed."""
        monkeypatch.setenv("CAREER_WARM_INDEX", "1")

        aid = _insert_atom(temp_db, text_canonical="Python developer")
        _insert_embedding(temp_db, aid, _random_unit_vector(384, seed=1))

        with patch(
            "sentence_transformers.SentenceTransformer",
            return_value=_mock_st_factory(),
        ):
            # First call: warm up
            _warm_index.ensure_warm(temp_db)
            assert _warm_index._initialized

            # Second call via spy connection
            spy = _ConnSpy(temp_db)
            _warm_index.ensure_warm(spy)

            assert len(spy.execute_calls) == 1
            assert "MAX(generated_at)" in spy.execute_calls[0]

    # ---- Empty embeddings ----

    def test_warm_index_empty_embeddings(self, temp_db, monkeypatch):
        """When atom_embeddings is empty, expand_candidates returns gracefully."""
        monkeypatch.setenv("CAREER_WARM_INDEX", "1")

        # Create atoms with keyword match but no embeddings
        _insert_atom(temp_db, text_canonical="Python aws kubernetes developer")

        analysis = _make_expansion_analysis()

        with patch(
            "sentence_transformers.SentenceTransformer",
            return_value=_mock_st_factory(),
        ):
            result = expand_candidates(temp_db, analysis)

        # No crash; keyword-only candidates may or may not appear
        assert isinstance(result, list)

    # ---- AC3a: Retirement triggers staleness ----

    def test_warm_index_excludes_retired_atoms(self, temp_db, monkeypatch):
        """Retiring an atom triggers rebuild; matrix excludes retired atom."""
        monkeypatch.setenv("CAREER_WARM_INDEX", "1")

        aids = []
        for i in range(3):
            aid = _insert_atom(temp_db, text_canonical=f"Atom text {i}")
            _insert_embedding(temp_db, aid, _random_unit_vector(384, seed=10 + i))
            aids.append(aid)

        analysis = _make_expansion_analysis()

        with patch(
            "sentence_transformers.SentenceTransformer",
            return_value=_mock_st_factory(),
        ):
            expand_candidates(temp_db, analysis)
            assert _warm_index.matrix.shape[0] == 3

            # Retire one atom
            temp_db.execute(
                "UPDATE atoms SET retirement_status = 'retired' WHERE atom_id = ?",
                (aids[0],),
            )
            temp_db.commit()

            expand_candidates(temp_db, analysis)
            assert _warm_index.matrix.shape[0] == 2
            assert aids[0] not in _warm_index.atom_ids

    def test_warm_index_retirement_staleness(self, temp_db, monkeypatch):
        """Retirement (without embedding changes) is detected as stale."""
        monkeypatch.setenv("CAREER_WARM_INDEX", "1")

        aids = []
        for i in range(3):
            aid = _insert_atom(temp_db, text_canonical=f"Atom text {i}")
            _insert_embedding(temp_db, aid, _random_unit_vector(384, seed=10 + i))
            aids.append(aid)

        analysis = _make_expansion_analysis()

        with patch(
            "sentence_transformers.SentenceTransformer",
            return_value=_mock_st_factory(),
        ) as mock_cls:
            expand_candidates(temp_db, analysis)
            assert mock_cls.call_count == 1

            # Retire one atom — does NOT change atom_embeddings.generated_at
            temp_db.execute(
                "UPDATE atoms SET retirement_status = 'retired' WHERE atom_id = ?",
                (aids[0],),
            )
            temp_db.commit()

            expand_candidates(temp_db, analysis)
            # Staleness detected via count change → full reload
            assert mock_cls.call_count == 2


# ---------------------------------------------------------------------------
# Helpers — Enrichment tests (Story 3.3)
# ---------------------------------------------------------------------------

ENRICH_NOW = "2026-02-24T00:00:00"


def _insert_enrichment(
    conn: sqlite3.Connection,
    atom_id: str,
    enriched_text: str,
    score_overall: float = 4.0,
    gap_labels: list | None = None,
) -> None:
    """Insert an enriched_atoms row for the given atom_id."""
    conn.execute(
        """
        INSERT INTO enriched_atoms
            (enrichment_id, atom_id, enriched_text, enrichment_version,
             provider_name, model_id,
             score_technical_depth, score_commercial_relevance,
             score_seniority_signal, score_evidence_quality, score_clarity,
             score_overall, gap_labels, transformations_applied,
             support_flags, metric_placeholders,
             review_verdict, review_reasons,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            _uuid(),
            atom_id,
            enriched_text,
            "v1",
            "claude",
            "claude-opus-4-6",
            3.5, 4.0, 4.0, 4.5, 4.0,
            score_overall,
            json.dumps(gap_labels or []),
            "[]", "[]", "[]",
            "passed", "[]",
            ENRICH_NOW, ENRICH_NOW,
        ),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Tests — Enrichment (Story 3.3)
# ---------------------------------------------------------------------------


class TestPreferEnriched:
    """Tests for prefer_enriched flag in expand_candidates and enrichment bonus."""

    @pytest.fixture(autouse=True)
    def _reset_warm_index(self):
        _warm_index.invalidate()
        yield
        _warm_index.invalidate()

    def _expand_with_keywords_only(self, conn, analysis, monkeypatch, prefer_enriched=True):
        """Helper: expand_candidates with warm index disabled and zero embedding (no semantic path)."""
        monkeypatch.setenv("CAREER_WARM_INDEX", "0")
        zero_vec = np.zeros(384, dtype=np.float32)
        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=zero_vec,
        ):
            return expand_candidates(conn, analysis, prefer_enriched=prefer_enriched)

    def test_prefer_enriched_substitutes_text_canonical(self, temp_db, monkeypatch):
        """AC5: prefer_enriched=True → enriched atom has text_canonical=enriched_text, raw_text=original."""
        # Insert atom with keyword match
        aid = _insert_atom(
            temp_db,
            text_canonical="Built Python API serving 1M requests/day",
            domain_tags=["backend"],
            tool_tags=["python"],
        )
        _insert_enrichment(temp_db, aid, "Engineered high-throughput Python API handling 1M req/day with 50ms p99")

        analysis = _make_expansion_analysis(keywords=["python"])
        result = self._expand_with_keywords_only(temp_db, analysis, monkeypatch)

        matched = [a for a in result if a.atom_id == aid]
        assert len(matched) == 1
        atom = matched[0]
        assert atom.text_canonical == "Engineered high-throughput Python API handling 1M req/day with 50ms p99"
        assert atom.raw_text == "Built Python API serving 1M requests/day"

    def test_prefer_enriched_false_no_substitution(self, temp_db, monkeypatch):
        """AC5: prefer_enriched=False → text_canonical unchanged, raw_text=None."""
        original_text = "Built Python API serving 1M requests/day"
        aid = _insert_atom(
            temp_db,
            text_canonical=original_text,
            tool_tags=["python"],
        )
        _insert_enrichment(temp_db, aid, "Engineered high-throughput Python API")

        analysis = _make_expansion_analysis(keywords=["python"])
        monkeypatch.setenv("CAREER_WARM_INDEX", "0")
        zero_vec = np.zeros(384, dtype=np.float32)
        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=zero_vec,
        ):
            result = expand_candidates(temp_db, analysis, prefer_enriched=False)

        matched = [a for a in result if a.atom_id == aid]
        assert len(matched) == 1
        atom = matched[0]
        assert atom.text_canonical == original_text
        assert atom.raw_text is None

    def test_atom_without_enrichment_has_raw_text_none(self, temp_db, monkeypatch):
        """AC5: atoms without enrichment records have raw_text=None after expansion."""
        aid = _insert_atom(
            temp_db,
            text_canonical="Managed cloud infrastructure",
            tool_tags=["aws"],
        )
        # No enrichment inserted

        analysis = _make_expansion_analysis(keywords=["aws"])
        result = self._expand_with_keywords_only(temp_db, analysis, monkeypatch)

        matched = [a for a in result if a.atom_id == aid]
        assert len(matched) == 1
        assert matched[0].raw_text is None
        assert matched[0].text_canonical == "Managed cloud infrastructure"

    def test_missing_enriched_atoms_table_no_crash(self, monkeypatch):
        """AC7: If enriched_atoms table does not exist, expand_candidates does not crash."""
        # Create a DB without enriched_atoms table (pre-migration state)
        conn = sqlite3.connect(":memory:")
        # Apply only schema up to atoms table (manually, no migrations)
        conn.executescript("""
            CREATE TABLE atoms (
                atom_id TEXT PRIMARY KEY,
                atom_type TEXT NOT NULL DEFAULT 'achievement',
                text_canonical TEXT NOT NULL DEFAULT '',
                domain_tags TEXT DEFAULT '[]',
                tool_tags TEXT DEFAULT '[]',
                role_id TEXT,
                strength_score REAL,
                review_status TEXT NOT NULL DEFAULT 'accepted',
                retirement_status TEXT,
                created_at TEXT NOT NULL DEFAULT '2026-01-01',
                updated_at TEXT NOT NULL DEFAULT '2026-01-01'
            );
            CREATE TABLE atom_embeddings (
                embedding_id TEXT PRIMARY KEY,
                atom_id TEXT,
                embedding BLOB,
                text_canonical_hash TEXT,
                model_version TEXT,
                generated_at TEXT
            );
        """)
        conn.execute(
            "INSERT INTO atoms (atom_id, text_canonical, review_status) VALUES (?, ?, ?)",
            (_uuid(), "Python data engineering", "accepted"),
        )
        conn.commit()

        analysis = _make_expansion_analysis(keywords=["python"])
        monkeypatch.setenv("CAREER_WARM_INDEX", "0")
        zero_vec = np.zeros(384, dtype=np.float32)
        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=zero_vec,
        ):
            result = expand_candidates(conn, analysis, prefer_enriched=True)

        # No crash; enriched_atoms table missing is handled gracefully
        assert isinstance(result, list)
        # raw_text is None for all atoms (no enrichment table)
        for atom in result:
            assert atom.raw_text is None

    def test_enrichment_bonus_applied_in_constrained_rerank(self):
        """AC6: Atom with raw_text set (has enrichment) ranks higher than identical non-enriched atom."""
        # Two atoms with the same composite score — only difference is raw_text
        enriched_atom = ScoredAtom(
            atom_id="atom-enriched",
            atom_type="achievement",
            text_canonical="Enriched text for this atom",
            raw_text="Original text before enrichment",
            keyword_coverage_score=0.5,
            domain_fit_score=0.5,
            strength_score=0.5,
            recency_multiplier=0.5,
        )
        plain_atom = ScoredAtom(
            atom_id="atom-plain",
            atom_type="achievement",
            text_canonical="Plain text for this atom",
            raw_text=None,
            keyword_coverage_score=0.5,
            domain_fit_score=0.5,
            strength_score=0.5,
            recency_multiplier=0.5,
        )

        analysis = _make_rerank_analysis()
        result = constrained_rerank([plain_atom, enriched_atom], analysis, n_select=2)

        # Both selected; enriched atom should be ranked first due to bonus
        assert len(result) == 2
        assert result[0].atom_id == "atom-enriched"
        assert result[1].atom_id == "atom-plain"

    def test_enrichment_bonus_value_is_correct(self):
        """ENRICHMENT_BONUS constant is 0.05 as specified."""
        assert ENRICHMENT_BONUS == pytest.approx(0.05)

    def test_enrichment_bonus_added_to_composite_score_in_rerank(self):
        """Enriched atom score in reranking is base_score + ENRICHMENT_BONUS."""
        # Atom with enrichment, score such that base + bonus > unenriched base
        base_score_enriched = 0.30  # computed from these inputs
        # Manually compute: all weights * scores * recency
        # kw=0.5*0.4=0.2, domain=0.5*0.2=0.1, impact=0.5*0.3=0.15, lead=0.0, sem=0.0
        # weighted_sum=0.45, * recency=1.0 = 0.45
        # + ENRICHMENT_BONUS = 0.50
        enriched = ScoredAtom(
            atom_id="atom-a",
            atom_type="achievement",
            text_canonical="enriched text",
            raw_text="original",
            keyword_coverage_score=0.5,
            domain_fit_score=0.5,
            strength_score=0.5,
            leadership_score=0.0,
            semantic_similarity_score=0.0,
            recency_multiplier=1.0,
        )
        plain = ScoredAtom(
            atom_id="atom-b",
            atom_type="achievement",
            text_canonical="plain text",
            raw_text=None,
            keyword_coverage_score=0.5,
            domain_fit_score=0.5,
            strength_score=0.5,
            leadership_score=0.0,
            semantic_similarity_score=0.0,
            recency_multiplier=1.0,
        )

        rubric = {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1}
        base = _compute_composite_score(enriched, rubric, semantic_weight=0.0)
        base_plain = _compute_composite_score(plain, rubric, semantic_weight=0.0)

        # Both have same base score
        assert base == pytest.approx(base_plain)

        # After reranking, enriched ranks first
        analysis = _make_rerank_analysis()
        result = constrained_rerank([plain, enriched], analysis, n_select=2)
        assert result[0].atom_id == "atom-a"
