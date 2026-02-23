"""Hybrid retrieval module — Stage 1 candidate expansion.

Implements two-path candidate expansion (FR-5): semantic path via cosine
similarity on atom embeddings, and keyword path via the existing rank_atoms()
scorer. Returns the union of both paths, deduplicated by atom_id.

This module is read-only — it queries atoms, atom_embeddings, and
application_analysis but writes nothing.
"""

from __future__ import annotations

import sqlite3

import numpy as np

from pipeline.retriever import ScoredAtom, rank_atoms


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
    (all-MiniLM-L6-v2). The embedding is transient and not persisted.
    """
    from sentence_transformers import SentenceTransformer

    must_haves = analysis.get("must_haves", [])
    keywords = analysis.get("keywords", [])
    query_text = " ".join(must_haves) + " " + " ".join(keywords)
    query_text = query_text.strip()

    model = SentenceTransformer("all-MiniLM-L6-v2")
    embedding = model.encode(query_text, convert_to_numpy=True)
    return embedding.astype(np.float32)


def _semantic_candidates(
    conn: sqlite3.Connection,
    query_embedding: np.ndarray,
    top_k: int,
) -> list[ScoredAtom]:
    """Retrieve top-K atoms by cosine similarity to the query embedding.

    Only considers atoms with review_status='accepted' that have embeddings
    in the atom_embeddings table.
    """
    rows = conn.execute(
        """
        SELECT ae.atom_id, ae.embedding,
               a.atom_type, a.text_canonical, a.domain_tags, a.tool_tags,
               a.role_id, a.strength_score
        FROM atom_embeddings ae
        JOIN atoms a ON ae.atom_id = a.atom_id
        WHERE a.review_status = 'accepted'
        """
    ).fetchall()

    import json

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


def expand_candidates(
    conn: sqlite3.Connection,
    analysis: dict,
    *,
    top_k: int = 40,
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

    Args:
        conn: Open SQLite connection with migrations applied.
        analysis: Confirmed analysis dict with must_haves, keywords, rubric.
        top_k: Maximum number of atoms from the semantic path.

    Returns:
        Deduplicated list of ScoredAtom from both paths.
    """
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

    return result
