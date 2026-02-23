"""Unit tests for pipeline/hybrid_retriever.py — Stage 1 candidate expansion (Story 9.1).

Tests cover: semantic candidates by cosine similarity, keyword candidates,
union deduplication, semantic-only and keyword-only inclusion, and top_k
configurability.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from unittest.mock import patch

import numpy as np
import pytest

from pipeline.hybrid_retriever import cosine_similarity, expand_candidates
from pipeline.retriever import ScoredAtom


# ---------------------------------------------------------------------------
# Helpers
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


def _make_analysis(
    must_haves: list[str] | None = None,
    keywords: list[str] | None = None,
) -> dict:
    """Build a minimal analysis dict for testing."""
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


def _random_unit_vector(dim: int = 384, seed: int | None = None) -> np.ndarray:
    """Generate a random unit vector of the given dimension."""
    rng = np.random.RandomState(seed)
    vec = rng.randn(dim).astype(np.float32)
    return vec / np.linalg.norm(vec)


def _mock_build_query_embedding(analysis: dict) -> np.ndarray:
    """Deterministic mock for _build_query_embedding — returns a fixed unit vector."""
    # Use seed 42 for a deterministic query vector
    return _random_unit_vector(384, seed=42)


# ---------------------------------------------------------------------------
# Tests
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

        analysis = _make_analysis()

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

        analysis = _make_analysis()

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

        analysis = _make_analysis()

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

        analysis = _make_analysis()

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

        analysis = _make_analysis()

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

        analysis = _make_analysis(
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

        analysis = _make_analysis()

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

        analysis = _make_analysis()

        with patch(
            "pipeline.hybrid_retriever._build_query_embedding",
            return_value=query_vec,
        ):
            result = expand_candidates(temp_db, analysis, top_k=5)

        result_by_id = {a.atom_id: a for a in result}
        assert aid in result_by_id
        assert result_by_id[aid].role_id == role_id
