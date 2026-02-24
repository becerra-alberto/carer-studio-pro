"""Atom retrieval and ranking module (Module D).

Provides deterministic, keyword-based atom scoring, ranking, and
coverage analysis against a confirmed JD analysis.

No LLM calls. No database writes. All functions are pure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# Stop words for coverage checklist token filtering
# ---------------------------------------------------------------------------

_STOP_WORDS: frozenset[str] = frozenset({
    "a", "an", "the", "in", "of", "and", "or", "with", "for",
    "to", "on", "at", "by", "is", "are", "be", "has", "have", "had",
})


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ScoredAtom:
    """An atom with its composite relevance score and component scores.

    Produced by rank_atoms(). Used as input to coverage_checklist().
    """

    atom_id: str
    atom_type: str
    text_canonical: str
    role_id: str | None = None
    domain_tags: list[str] = field(default_factory=list)
    tool_tags: list[str] = field(default_factory=list)
    final_score: float = 0.0
    keyword_coverage_score: float = 0.0
    domain_fit_score: float = 0.0
    impact_score: float = 0.0
    leadership_score: float = 0.0
    recency_multiplier: float = 0.5
    diversity_penalty: float = 1.0
    strength_score: float | None = None
    semantic_similarity_score: float = 0.0
    keywords_covered: list[str] = field(default_factory=list)
    strength_score: float | None = None
    semantic_similarity_score: float = 0.0
    raw_text: str | None = None


@dataclass(frozen=True)
class CoverageItem:
    """Coverage status of a single must-have requirement.

    Produced by coverage_checklist(). Surfaced at HITL Gate B.
    """

    must_have: str
    covered: bool
    covering_atom_ids: list[str]
    matched_tokens: list[str]
    unmatched_tokens: list[str]


# ---------------------------------------------------------------------------
# Coverage checklist
# ---------------------------------------------------------------------------


def _tokenize_must_have(must_have: str) -> list[str]:
    """Tokenize a must-have string, removing stop words.

    Splits on whitespace, lowercases each token, and drops any token
    that appears in _STOP_WORDS.
    """
    tokens = must_have.lower().split()
    return [t for t in tokens if t not in _STOP_WORDS]


def coverage_checklist(
    must_haves: list[str],
    selected_atoms: list[ScoredAtom],
) -> list[CoverageItem]:
    """Evaluate coverage of must-have requirements by the selected atom set.

    For each must-have string:
    - Tokenizes into individual words (lowercased) and removes stop words.
    - For each remaining token, checks for a word-boundary match in the
      concatenated searchable text of each selected atom:
      ``text_canonical + ' ' + ' '.join(domain_tags) + ' ' + ' '.join(tool_tags)``
    - A must-have is "covered" if ALL non-stop-word tokens match at least
      one atom in the selected set.

    This function is pure and deterministic: same inputs always produce
    identical outputs. No database access, no LLM calls.

    Args:
        must_haves: Required qualifications from application_analysis.
        selected_atoms: Atoms chosen by rank_atoms() for this run.

    Returns:
        One CoverageItem per must-have, in the same order as must_haves.
        Returns an empty list when must_haves is empty.
    """
    if not must_haves:
        return []

    results: list[CoverageItem] = []

    for must_have in must_haves:
        tokens = _tokenize_must_have(must_have)

        if not tokens:
            # All words were stop words — treat as vacuously covered
            results.append(
                CoverageItem(
                    must_have=must_have,
                    covered=True,
                    covering_atom_ids=[],
                    matched_tokens=[],
                    unmatched_tokens=[],
                )
            )
            continue

        # token → set of atom_ids that contain a word-boundary match
        token_matched_by: dict[str, set[str]] = {token: set() for token in tokens}

        for atom in selected_atoms:
            searchable = (
                atom.text_canonical
                + " "
                + " ".join(atom.domain_tags)
                + " "
                + " ".join(atom.tool_tags)
            )
            for token in tokens:
                pattern = r"\b" + re.escape(token) + r"\b"
                if re.search(pattern, searchable, re.IGNORECASE):
                    token_matched_by[token].add(atom.atom_id)

        matched_tokens = [t for t in tokens if token_matched_by[t]]
        unmatched_tokens = [t for t in tokens if not token_matched_by[t]]

        # covering_atom_ids: atoms that matched at least one token,
        # in the order they appear in selected_atoms (preserves rank order).
        all_covering: set[str] = set()
        for atom_ids in token_matched_by.values():
            all_covering.update(atom_ids)

        covering_atom_ids: list[str] = [
            atom.atom_id for atom in selected_atoms if atom.atom_id in all_covering
        ]

        covered = len(unmatched_tokens) == 0

        results.append(
            CoverageItem(
                must_have=must_have,
                covered=covered,
                covering_atom_ids=covering_atom_ids,
                matched_tokens=matched_tokens,
                unmatched_tokens=unmatched_tokens,
            )
        )

    return results


# ---------------------------------------------------------------------------
# Atom ranking (Module D)
# ---------------------------------------------------------------------------


def rank_atoms(
    conn: "sqlite3.Connection",
    analysis: dict,
) -> list[ScoredAtom]:
    """Retrieve and rank atoms against a confirmed JD analysis.

    Queries all accepted atoms from the database, scores each against the
    analysis rubric (keyword coverage, domain fit, impact, leadership),
    applies recency and diversity adjustments, and returns sorted by
    final_score descending.

    Args:
        conn: Open SQLite connection with migrations applied.
        analysis: Confirmed analysis dict with rubric, keywords, must_haves, etc.

    Returns:
        List of ScoredAtom sorted by final_score descending.
    """
    import sqlite3

    rubric = analysis.get("rubric", {})
    keywords = [kw.lower() for kw in analysis.get("keywords", [])]
    kw_weight = rubric.get("keyword_coverage", 0.4)
    domain_weight = rubric.get("domain_fit", 0.2)
    impact_weight = rubric.get("impact", 0.3)
    leadership_weight = rubric.get("leadership", 0.1)

    rows = conn.execute(
        """
        SELECT atom_id, atom_type, text_canonical, domain_tags, tool_tags,
               role_id, strength_score
        FROM atoms
        WHERE review_status = 'accepted'
          AND (retirement_status IS NULL)
        """
    ).fetchall()

    scored: list[ScoredAtom] = []
    for row in rows:
        atom_id, atom_type, text_canonical, domain_tags_raw, tool_tags_raw, role_id, strength_score = row
        import json as _json

        domain_tags = _json.loads(domain_tags_raw) if domain_tags_raw else []
        tool_tags = _json.loads(tool_tags_raw) if tool_tags_raw else []

        searchable = (text_canonical + " " + " ".join(domain_tags) + " " + " ".join(tool_tags)).lower()

        matched_kws = [kw for kw in keywords if kw in searchable]
        kw_score = len(matched_kws) / max(len(keywords), 1)

        domain_score = min(len(domain_tags) / 3.0, 1.0)
        impact_score = 0.5  # baseline without LLM
        leadership_score = 0.3 if atom_type == "leadership" else 0.0

        final = (
            kw_score * kw_weight
            + domain_score * domain_weight
            + impact_score * impact_weight
            + leadership_score * leadership_weight
        )

        scored.append(
            ScoredAtom(
                atom_id=atom_id,
                atom_type=atom_type,
                text_canonical=text_canonical,
                role_id=role_id,
                domain_tags=domain_tags,
                tool_tags=tool_tags,
                final_score=round(final, 4),
                keyword_coverage_score=round(kw_score * kw_weight, 4),
                domain_fit_score=round(domain_score * domain_weight, 4),
                impact_score=round(impact_score * impact_weight, 4),
                leadership_score=round(leadership_score * leadership_weight, 4),
                keywords_covered=matched_kws,
                strength_score=strength_score,
            )
        )

    scored.sort(key=lambda a: a.final_score, reverse=True)
    return scored
