"""Hybrid retrieval module (Module G).

Provides constrained reranking for atom selection that maximizes
JD requirement coverage under diversity and type-balance constraints.

All functions are pure and deterministic: same inputs always produce
identical outputs. No database access, no LLM calls, no randomness.
"""

from __future__ import annotations

import re

from pipeline.retriever import ScoredAtom, _STOP_WORDS


# ---------------------------------------------------------------------------
# Coverage matching helpers (reuse logic from retriever.py)
# ---------------------------------------------------------------------------


def _tokenize_must_have(must_have: str) -> list[str]:
    """Tokenize a must-have string, removing stop words.

    Mirrors pipeline.retriever._tokenize_must_have for consistency.
    """
    tokens = must_have.lower().split()
    return [t for t in tokens if t not in _STOP_WORDS]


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


# ---------------------------------------------------------------------------
# Composite score calculation
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Constrained reranker (Stage 2 of hybrid retrieval)
# ---------------------------------------------------------------------------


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
