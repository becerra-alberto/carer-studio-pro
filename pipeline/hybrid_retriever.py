"""Hybrid retrieval module — candidate expansion and constrained reranking.

Implements two-path candidate expansion (FR-5): semantic path via cosine
similarity on atom embeddings, and keyword path via the existing rank_atoms()
scorer. Returns the union of both paths, deduplicated by atom_id.

Also implements deterministic constrained reranking (FR-6): a greedy set-cover
algorithm that selects atoms from the expanded candidate pool to maximize
must-have coverage under diversity and type-balance constraints.

All reranker functions are pure and deterministic: same inputs always produce
identical outputs. Enforced by sorting on (composite_score desc, atom_id asc)
and using atom_id as the final tiebreaker.

This module is read-only — it queries atoms, atom_embeddings, and
application_analysis but writes nothing.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import sqlite3
import threading

import numpy as np

from pipeline.retriever import ScoredAtom, _tokenize_must_have, rank_atoms

# ---------------------------------------------------------------------------
# Enrichment ranking constants
# ---------------------------------------------------------------------------

ENRICHMENT_BONUS = 0.05


# ---------------------------------------------------------------------------
# Warm embedding index — session-persistent model + matrix caching (Story 14.4)
# ---------------------------------------------------------------------------


class _WarmIndex:
    """Module-level singleton caching the SentenceTransformer model and
    pre-built embedding matrix for fast repeated retrieval within a session.

    Caches:
      1. The ``SentenceTransformer("all-MiniLM-L6-v2")`` model instance.
      2. A numpy matrix of all accepted, non-retired atom embeddings ``[N, 384]``.
      3. A generation marker (``MAX(generated_at)``) and atom count used for
         staleness detection.

    Controlled by the ``CAREER_WARM_INDEX`` env var (default ``"1"``).
    Set to ``"0"`` to disable caching (cold load every call).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.model: object | None = None
        self.atom_ids: list[str] = []
        self.matrix: np.ndarray | None = None
        self.atom_meta: list[dict] = []
        self.generation_marker: str | None = None
        self.atom_count: int = 0
        self._initialized: bool = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @staticmethod
    def is_enabled() -> bool:
        return os.environ.get("CAREER_WARM_INDEX", "1") != "0"

    def ensure_warm(self, conn: sqlite3.Connection) -> None:
        """Load or validate the warm index.  No-op when disabled."""
        if not self.is_enabled():
            return
        with self._lock:
            if not self._initialized:
                self._load(conn)
                return
            if self._check_stale(conn):
                self._load(conn)

    def get_semantic_candidates(
        self, query_embedding: np.ndarray, top_k: int
    ) -> list[ScoredAtom]:
        """Return top-*k* atoms from the cached matrix by cosine similarity."""
        if self.matrix is None or len(self.atom_ids) == 0:
            return []

        query_norm = float(np.linalg.norm(query_embedding))
        if query_norm == 0.0:
            return []

        norms = np.linalg.norm(self.matrix, axis=1)
        dots = self.matrix @ query_embedding
        denominators = norms * query_norm
        similarities = np.where(denominators > 0, dots / denominators, 0.0)

        n = len(similarities)
        if n <= top_k:
            top_indices = np.argsort(-similarities)
        else:
            top_indices = np.argpartition(-similarities, top_k)[:top_k]
            top_indices = top_indices[np.argsort(-similarities[top_indices])]

        result: list[ScoredAtom] = []
        for idx in top_indices:
            meta = self.atom_meta[idx]
            domain_tags = json.loads(meta["domain_tags_raw"]) if meta["domain_tags_raw"] else []
            tool_tags = json.loads(meta["tool_tags_raw"]) if meta["tool_tags_raw"] else []
            result.append(
                ScoredAtom(
                    atom_id=self.atom_ids[idx],
                    atom_type=meta["atom_type"],
                    text_canonical=meta["text_canonical"],
                    role_id=meta["role_id"],
                    domain_tags=domain_tags,
                    tool_tags=tool_tags,
                    strength_score=meta["strength_score"],
                    semantic_similarity_score=float(similarities[idx]),
                )
            )
        return result

    def invalidate(self) -> None:
        """Clear all cached state (used by tests)."""
        with self._lock:
            self.model = None
            self.matrix = None
            self.atom_ids = []
            self.atom_meta = []
            self.generation_marker = None
            self.atom_count = 0
            self._initialized = False

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _check_stale(self, conn: sqlite3.Connection) -> bool:
        """Single-query staleness check: generation marker + atom count."""
        row = conn.execute(
            "SELECT "
            "(SELECT MAX(generated_at) FROM atom_embeddings), "
            "(SELECT COUNT(*) FROM atom_embeddings ae "
            " JOIN atoms a ON ae.atom_id = a.atom_id "
            " WHERE a.review_status = 'accepted' "
            " AND (a.retirement_status IS NULL))"
        ).fetchone()
        current_gen = row[0] if row else None
        current_count = row[1] if row else 0
        return current_gen != self.generation_marker or current_count != self.atom_count

    def _load(self, conn: sqlite3.Connection) -> None:
        """Full reload: model + embedding matrix + metadata."""
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer("all-MiniLM-L6-v2")

        rows = conn.execute(
            """
            SELECT ae.atom_id, ae.embedding,
                   a.atom_type, a.text_canonical, a.domain_tags, a.tool_tags,
                   a.role_id, a.strength_score
            FROM atom_embeddings ae
            JOIN atoms a ON ae.atom_id = a.atom_id
            WHERE a.review_status = 'accepted'
              AND (a.retirement_status IS NULL)
            """
        ).fetchall()

        atom_ids: list[str] = []
        embeddings: list[np.ndarray] = []
        atom_meta: list[dict] = []

        for row in rows:
            (
                atom_id, emb_blob, atom_type, text_canonical,
                domain_tags_raw, tool_tags_raw, role_id, strength_score,
            ) = row
            atom_ids.append(atom_id)
            embeddings.append(np.frombuffer(emb_blob, dtype=np.float32))
            atom_meta.append({
                "atom_type": atom_type,
                "text_canonical": text_canonical,
                "domain_tags_raw": domain_tags_raw,
                "tool_tags_raw": tool_tags_raw,
                "role_id": role_id,
                "strength_score": strength_score,
            })

        self.atom_ids = atom_ids
        self.matrix = np.vstack(embeddings) if embeddings else None
        self.atom_meta = atom_meta

        gen_row = conn.execute(
            "SELECT MAX(generated_at) FROM atom_embeddings"
        ).fetchone()
        self.generation_marker = gen_row[0] if gen_row else None
        self.atom_count = len(atom_ids)
        self._initialized = True


_warm_index = _WarmIndex()


# ---------------------------------------------------------------------------
# Stage 1: Candidate expansion (Story 9.1)
# ---------------------------------------------------------------------------


def cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
    """Compute cosine similarity between two numpy float32 vectors.

    Returns 0.0 if either vector has zero magnitude (avoids division by zero).
    """
    norm_a = np.linalg.norm(vec_a)
    norm_b = np.linalg.norm(vec_b)
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return float(np.dot(vec_a, vec_b) / (norm_a * norm_b))


def _build_query_embedding(analysis: dict) -> np.ndarray:
    """Build a query embedding from the analysis must_haves and keywords.

    Concatenates must_haves and keywords into a single text string, then
    generates an embedding using the same model as build_embeddings
    (all-MiniLM-L6-v2). Uses the warm index model if available.
    """
    must_haves = analysis.get("must_haves", [])
    keywords = analysis.get("keywords", [])
    query_text = " ".join(must_haves) + " " + " ".join(keywords)
    query_text = query_text.strip()

    # Warm path: reuse cached model
    if _warm_index.is_enabled() and _warm_index.model is not None:
        embedding = _warm_index.model.encode(query_text, convert_to_numpy=True)
        return embedding.astype(np.float32)

    # Cold path: load model from scratch
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer("all-MiniLM-L6-v2")
    embedding = model.encode(query_text, convert_to_numpy=True)
    return embedding.astype(np.float32)


def _semantic_candidates(
    conn: sqlite3.Connection,
    query_embedding: np.ndarray,
    top_k: int,
) -> list[ScoredAtom]:
    """Retrieve top-K atoms by cosine similarity to the query embedding.

    Uses the warm index matrix when available; falls back to a cold DB scan.
    Only considers atoms with review_status='accepted' that have embeddings
    in the atom_embeddings table.
    """
    # Warm path: use cached embedding matrix
    if _warm_index.is_enabled() and _warm_index._initialized:
        return _warm_index.get_semantic_candidates(query_embedding, top_k)

    # Cold path: read all embeddings from DB
    rows = conn.execute(
        """
        SELECT ae.atom_id, ae.embedding,
               a.atom_type, a.text_canonical, a.domain_tags, a.tool_tags,
               a.role_id, a.strength_score
        FROM atom_embeddings ae
        JOIN atoms a ON ae.atom_id = a.atom_id
        WHERE a.review_status = 'accepted'
          AND (a.retirement_status IS NULL)
        """
    ).fetchall()

    scored: list[tuple[float, ScoredAtom]] = []
    for row in rows:
        atom_id, embedding_blob, atom_type, text_canonical, domain_tags_raw, tool_tags_raw, role_id, strength_score = row
        atom_embedding = np.frombuffer(embedding_blob, dtype=np.float32)
        sim = cosine_similarity(query_embedding, atom_embedding)

        domain_tags = json.loads(domain_tags_raw) if domain_tags_raw else []
        tool_tags = json.loads(tool_tags_raw) if tool_tags_raw else []

        atom = ScoredAtom(
            atom_id=atom_id,
            atom_type=atom_type,
            text_canonical=text_canonical,
            role_id=role_id,
            domain_tags=domain_tags,
            tool_tags=tool_tags,
            strength_score=strength_score,
            semantic_similarity_score=sim,
        )
        scored.append((sim, atom))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [atom for _, atom in scored[:top_k]]


def _enrich_keyword_atoms(
    conn: sqlite3.Connection,
    keyword_atoms: list[ScoredAtom],
) -> list[ScoredAtom]:
    """Enrich keyword-path ScoredAtom instances with role_id and strength_score.

    rank_atoms() now queries these fields directly, so this function
    simply passes through the atoms. Kept as a hook for future enrichment.
    """
    return keyword_atoms


def _load_enriched_text(
    conn: sqlite3.Connection,
    atom_ids: list[str],
) -> dict[str, str]:
    """Query enriched_atoms for the most recent enriched_text per atom_id.

    Returns a dict mapping atom_id -> enriched_text for atoms that have
    an enrichment record. Returns an empty dict if the enriched_atoms
    table does not exist or atom_ids is empty.
    """
    if not atom_ids:
        return {}
    try:
        placeholders = ",".join("?" * len(atom_ids))
        rows = conn.execute(
            f"""
            SELECT atom_id, enriched_text
            FROM enriched_atoms
            WHERE atom_id IN ({placeholders})
            ORDER BY created_at DESC
            """,
            atom_ids,
        ).fetchall()
    except sqlite3.OperationalError:
        return {}

    # Keep only the most recent enrichment per atom_id (first due to DESC order)
    result: dict[str, str] = {}
    for atom_id, enriched_text in rows:
        if atom_id not in result:
            result[atom_id] = enriched_text
    return result


def expand_candidates(
    conn: sqlite3.Connection,
    analysis: dict,
    *,
    top_k: int = 40,
    prefer_enriched: bool = True,
) -> list[ScoredAtom]:
    """Stage 1 hybrid retrieval: two-path candidate expansion.

    Runs semantic and keyword paths in sequence, then unions results
    deduplicated by atom_id.

    Semantic path: generates a query embedding from must_haves + keywords,
    computes cosine similarity against all atom embeddings, returns top-K.

    Keyword path: delegates to rank_atoms(), includes all atoms with
    final_score > 0.

    Union: merges both sets by atom_id. Atoms in both sets preserve keyword
    scores and gain the semantic similarity score. Semantic-only atoms get
    keyword scores of zero. Keyword-only atoms get semantic_similarity_score
    of zero.

    When prefer_enriched=True (default), atoms with an enriched_text record
    in the enriched_atoms table have their text_canonical field replaced with
    the enriched text; the original text is stored in raw_text.

    Args:
        conn: Open SQLite connection with migrations applied.
        analysis: Confirmed analysis dict with must_haves, keywords, rubric.
        top_k: Maximum number of atoms from the semantic path.
        prefer_enriched: When True, substitute enriched_text for text_canonical
            on atoms that have enrichment records.

    Returns:
        Deduplicated list of ScoredAtom from both paths.
    """
    # Ensure warm index is loaded (no-op when CAREER_WARM_INDEX=0)
    _warm_index.ensure_warm(conn)

    # Semantic path
    query_embedding = _build_query_embedding(analysis)
    semantic_atoms = _semantic_candidates(conn, query_embedding, top_k)

    # Keyword path
    all_keyword_atoms = rank_atoms(conn, analysis)
    keyword_atoms = [a for a in all_keyword_atoms if a.final_score > 0]
    keyword_atoms = _enrich_keyword_atoms(conn, keyword_atoms)

    # Union: deduplicate by atom_id
    # Build lookup of semantic atoms by atom_id
    semantic_by_id: dict[str, ScoredAtom] = {a.atom_id: a for a in semantic_atoms}
    keyword_by_id: dict[str, ScoredAtom] = {a.atom_id: a for a in keyword_atoms}

    seen: set[str] = set()
    result: list[ScoredAtom] = []

    # Process atoms that appear in both paths — preserve keyword scores,
    # annotate with semantic similarity
    for atom_id in list(keyword_by_id.keys()):
        if atom_id in semantic_by_id:
            kw_atom = keyword_by_id[atom_id]
            sem_atom = semantic_by_id[atom_id]
            merged = ScoredAtom(
                atom_id=kw_atom.atom_id,
                atom_type=kw_atom.atom_type,
                text_canonical=kw_atom.text_canonical,
                role_id=kw_atom.role_id,
                domain_tags=kw_atom.domain_tags,
                tool_tags=kw_atom.tool_tags,
                final_score=kw_atom.final_score,
                keyword_coverage_score=kw_atom.keyword_coverage_score,
                domain_fit_score=kw_atom.domain_fit_score,
                impact_score=kw_atom.impact_score,
                leadership_score=kw_atom.leadership_score,
                recency_multiplier=kw_atom.recency_multiplier,
                diversity_penalty=kw_atom.diversity_penalty,
                keywords_covered=kw_atom.keywords_covered,
                strength_score=kw_atom.strength_score,
                semantic_similarity_score=sem_atom.semantic_similarity_score,
            )
            result.append(merged)
            seen.add(atom_id)

    # Add keyword-only atoms (semantic_similarity_score defaults to 0.0)
    for atom_id, kw_atom in keyword_by_id.items():
        if atom_id not in seen:
            result.append(kw_atom)
            seen.add(atom_id)

    # Add semantic-only atoms (keyword scores default to 0.0)
    for atom_id, sem_atom in semantic_by_id.items():
        if atom_id not in seen:
            result.append(sem_atom)
            seen.add(atom_id)

    # Apply enriched text substitution when prefer_enriched=True
    if prefer_enriched and result:
        all_ids = [a.atom_id for a in result]
        enriched_by_id = _load_enriched_text(conn, all_ids)
        if enriched_by_id:
            enriched_result: list[ScoredAtom] = []
            for atom in result:
                enriched_text = enriched_by_id.get(atom.atom_id)
                if enriched_text:
                    atom = dataclasses.replace(
                        atom,
                        text_canonical=enriched_text,
                        raw_text=atom.text_canonical,
                    )
                enriched_result.append(atom)
            return enriched_result

    return result


# ---------------------------------------------------------------------------
# Stage 2: Constrained reranking (Story 9.2)
# ---------------------------------------------------------------------------

# Coverage matching helpers


def _atom_searchable_text(atom: ScoredAtom) -> str:
    """Build the searchable text for an atom (canonical + tags)."""
    return (
        atom.text_canonical
        + " "
        + " ".join(atom.domain_tags)
        + " "
        + " ".join(atom.tool_tags)
    )


def _count_uncovered_must_haves(
    atom: ScoredAtom,
    uncovered_must_haves: set[str],
    must_have_tokens: dict[str, list[str]],
) -> int:
    """Count how many currently-uncovered must-haves this atom covers.

    A must-have is covered if ALL its non-stop-word tokens have a
    word-boundary match in the atom's searchable text.
    """
    if not uncovered_must_haves:
        return 0

    searchable = _atom_searchable_text(atom)
    count = 0

    for mh in uncovered_must_haves:
        tokens = must_have_tokens[mh]
        if not tokens:
            # All stop words — vacuously covered
            count += 1
            continue

        all_matched = True
        for token in tokens:
            pattern = r"\b" + re.escape(token) + r"\b"
            if not re.search(pattern, searchable, re.IGNORECASE):
                all_matched = False
                break

        if all_matched:
            count += 1

    return count


def _covered_must_haves(
    atom: ScoredAtom,
    uncovered_must_haves: set[str],
    must_have_tokens: dict[str, list[str]],
) -> set[str]:
    """Return the set of currently-uncovered must-haves this atom covers."""
    if not uncovered_must_haves:
        return set()

    searchable = _atom_searchable_text(atom)
    covered = set()

    for mh in uncovered_must_haves:
        tokens = must_have_tokens[mh]
        if not tokens:
            covered.add(mh)
            continue

        all_matched = True
        for token in tokens:
            pattern = r"\b" + re.escape(token) + r"\b"
            if not re.search(pattern, searchable, re.IGNORECASE):
                all_matched = False
                break

        if all_matched:
            covered.add(mh)

    return covered


# Composite score calculation


def _compute_composite_score(
    atom: ScoredAtom,
    rubric: dict[str, float],
    semantic_weight: float,
) -> float:
    """Compute the composite score for a candidate atom.

    Formula:
        (kw * w_kw + domain * w_domain + impact * w_impact
         + leadership * w_leadership + semantic * semantic_weight)
        * recency_multiplier

    All component scores are the raw (pre-weighted) values from the
    ScoredAtom fields. The rubric weights and semantic_weight are
    applied here.

    Returns the score rounded to 4 decimal places.
    """
    kw = atom.keyword_coverage_score
    domain = atom.domain_fit_score
    impact = atom.strength_score if atom.strength_score is not None else 0.5
    leadership = atom.leadership_score
    semantic = atom.semantic_similarity_score

    w_kw = rubric.get("keyword_coverage", 0.4)
    w_domain = rubric.get("domain_fit", 0.2)
    w_impact = rubric.get("impact", 0.3)
    w_leadership = rubric.get("leadership", 0.1)

    weighted_sum = (
        kw * w_kw
        + domain * w_domain
        + impact * w_impact
        + leadership * w_leadership
        + semantic * semantic_weight
    )

    recency = atom.recency_multiplier

    return round(weighted_sum * recency, 4)


# Constrained reranker


def constrained_rerank(
    candidates: list[ScoredAtom],
    analysis: dict,
    n_select: int,
    rubric_weights: dict[str, float] | None = None,
    *,
    max_per_role: int = 3,
    semantic_weight: float = 0.20,
) -> list[ScoredAtom]:
    """Deterministic constrained reranker for atom selection.

    Implements a greedy set-cover algorithm that selects atoms from the
    expanded candidate pool to maximize must-have coverage under diversity
    and type-balance constraints.

    The algorithm is fully deterministic: given the same inputs, it always
    produces the same output. Enforced by sorting on (composite_score desc,
    atom_id asc) and using atom_id as the final tiebreaker.

    Args:
        candidates: Expanded candidate pool from expand_candidates().
        analysis: Confirmed analysis dict with rubric, must_haves, etc.
        n_select: Number of atoms to select.
        rubric_weights: Override rubric weights (defaults to analysis rubric).
        max_per_role: Maximum atoms per role_id (diversity constraint).
        semantic_weight: Weight for semantic similarity (default 0.20).

    Returns:
        Selected atoms in greedy selection order.
    """
    if not candidates or n_select <= 0:
        return []

    rubric = rubric_weights if rubric_weights is not None else analysis.get("rubric", {})
    must_haves: list[str] = analysis.get("must_haves", [])

    # Pre-tokenize all must-haves for efficient coverage checking
    must_have_tokens: dict[str, list[str]] = {
        mh: _tokenize_must_have(mh) for mh in must_haves
    }

    # Compute composite scores for all candidates
    scored_candidates: list[tuple[float, ScoredAtom]] = []
    for atom in candidates:
        score = _compute_composite_score(atom, rubric, semantic_weight)
        # Apply enrichment bonus: atoms with raw_text set have enriched text substituted
        if atom.raw_text is not None:
            score = round(score + ENRICHMENT_BONUS, 4)
        scored_candidates.append((score, atom))

    # Sort by (composite_score descending, atom_id ascending) for determinism
    scored_candidates.sort(key=lambda x: (-x[0], x[1].atom_id))

    # Greedy set-cover selection
    selected: list[ScoredAtom] = []
    uncovered_must_haves: set[str] = set(must_haves)
    role_counts: dict[str | None, int] = {}
    remaining: list[tuple[float, ScoredAtom]] = list(scored_candidates)

    while len(selected) < n_select and remaining:
        best_idx = -1
        best_coverage = -1
        best_score = -1.0
        best_atom_id = ""

        for idx, (score, atom) in enumerate(remaining):
            # Check diversity constraint
            if role_counts.get(atom.role_id, 0) >= max_per_role:
                continue

            coverage_count = _count_uncovered_must_haves(
                atom, uncovered_must_haves, must_have_tokens
            )

            # Selection priority: most coverage > highest score > smallest atom_id
            if (
                coverage_count > best_coverage
                or (coverage_count == best_coverage and score > best_score)
                or (
                    coverage_count == best_coverage
                    and score == best_score
                    and (best_atom_id == "" or atom.atom_id < best_atom_id)
                )
            ):
                best_idx = idx
                best_coverage = coverage_count
                best_score = score
                best_atom_id = atom.atom_id

        if best_idx == -1:
            # No eligible candidates remain
            break

        # Select the best candidate
        _, best_atom = remaining.pop(best_idx)
        selected.append(best_atom)

        # Update uncovered must-haves
        newly_covered = _covered_must_haves(
            best_atom, uncovered_must_haves, must_have_tokens
        )
        uncovered_must_haves -= newly_covered

        # Update role counts
        role_counts[best_atom.role_id] = role_counts.get(best_atom.role_id, 0) + 1

    # Type balance (soft constraint): if no achievement atom selected,
    # expand by one to include the highest-scoring achievement atom
    has_achievement = any(a.atom_type == "achievement" for a in selected)

    if not has_achievement and remaining:
        for idx, (score, atom) in enumerate(remaining):
            if atom.atom_type == "achievement":
                # Check diversity constraint
                if role_counts.get(atom.role_id, 0) < max_per_role:
                    selected.append(atom)
                    break

    return selected
