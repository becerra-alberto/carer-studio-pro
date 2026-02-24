"""Atom scoring module — evaluates raw atoms across five quality dimensions.

Scores are computed against `text_canonical` (raw atom text) before any
enrichment, establishing a pre-enrichment quality baseline.

Public API:
    score_atom(atom_text, atom_type, provider) -> AtomScore
    score_atoms_batch(conn, *, provider, force=False) -> list[AtomScore]
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from pipeline.intelligence.protocol import IntelligenceProvider
from pipeline.models.enrichment import AtomScore

logger = logging.getLogger(__name__)

SCORER_PROMPT = "atom_scorer_v1.md"
PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

# Dimensions used for scoring and weighted-mean calculation.
_DIMENSIONS = (
    "technical_depth",
    "commercial_relevance",
    "seniority_signal",
    "evidence_quality",
    "clarity",
)

# Valid gap label vocabulary — any label outside this set is rejected.
_VALID_GAP_LABELS: frozenset[str] = frozenset({
    "no_metrics",
    "passive_voice",
    "vague_scope",
    "missing_outcome",
    "no_team_context",
    "low_technical_depth",
    "no_business_impact",
    "weak_seniority",
    "jargon_heavy",
})

# Default equal weights — one entry per dimension in _DIMENSIONS order.
_DEFAULT_WEIGHTS = (0.2, 0.2, 0.2, 0.2, 0.2)


def _load_prompt_and_version() -> tuple[str, str]:
    """Load scorer prompt template and derive a stable scorer version.

    Returns:
        (template_text, scorer_version) where scorer_version is a short
        prefix of the SHA-256 hash of the full prompt file content.
    """
    prompt_path = PROMPTS_DIR / SCORER_PROMPT
    if not prompt_path.is_file():
        raise FileNotFoundError(f"Scorer prompt not found: {prompt_path}")
    content = prompt_path.read_text(encoding="utf-8")
    file_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    # Strip YAML frontmatter (between first pair of --- markers)
    import re
    match = re.match(r"\A---\n.*?\n---\n", content, re.DOTALL)
    template = content[match.end():] if match else content
    scorer_version = file_hash[:16]
    return template, scorer_version


def _compute_overall(scores: dict[str, float], weights: tuple[float, ...] = _DEFAULT_WEIGHTS) -> float:
    """Compute weighted mean of the five dimension scores.

    Args:
        scores: Dict mapping dimension name -> score value.
        weights: Per-dimension weights in _DIMENSIONS order.

    Returns:
        Weighted mean rounded to 6 decimal places.
    """
    total = sum(scores[dim] * w for dim, w in zip(_DIMENSIONS, weights))
    weight_sum = sum(weights)
    return round(total / weight_sum, 6)


def _validate_llm_output(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalise LLM output dict.

    Checks:
    - All 5 dimension keys present and values in [1.0, 5.0].
    - gap_labels is a list of strings from the defined vocabulary.
    - rationale is a dict with per-dimension string values.
    - overall is computed here; any LLM-provided overall is ignored.

    Returns:
        Validated dict with an 'overall' key added.

    Raises:
        ValueError: If any validation check fails.
    """
    for dim in _DIMENSIONS:
        if dim not in raw:
            raise ValueError(f"Missing required dimension: {dim!r}")
        val = raw[dim]
        if not isinstance(val, (int, float)):
            raise ValueError(f"Dimension {dim!r} must be numeric, got {type(val).__name__}")
        if not (1.0 <= float(val) <= 5.0):
            raise ValueError(f"Dimension {dim!r} value {val} out of range [1.0, 5.0]")

    gap_labels = raw.get("gap_labels", [])
    if not isinstance(gap_labels, list):
        raise ValueError(f"gap_labels must be a list, got {type(gap_labels).__name__}")
    for label in gap_labels:
        if not isinstance(label, str):
            raise ValueError(f"gap_labels entry must be str, got {type(label).__name__}")
        if label not in _VALID_GAP_LABELS:
            raise ValueError(
                f"Unknown gap label: {label!r}. Valid labels: {sorted(_VALID_GAP_LABELS)}"
            )

    rationale = raw.get("rationale", {})
    if not isinstance(rationale, dict):
        raise ValueError(f"rationale must be a dict, got {type(rationale).__name__}")

    scores = {dim: float(raw[dim]) for dim in _DIMENSIONS}
    overall = _compute_overall(scores)

    return {
        **{dim: scores[dim] for dim in _DIMENSIONS},
        "overall": overall,
        "gap_labels": list(gap_labels),
        "rationale": rationale,
    }


def score_atom(
    atom_text: str,
    atom_type: str,
    provider: IntelligenceProvider,
) -> AtomScore:
    """Score a single atom across five quality dimensions.

    Args:
        atom_text: Raw atom text (text_canonical from atoms table).
        atom_type: Atom type string (e.g., 'achievement', 'project').
        provider: IntelligenceProvider to invoke for scoring.

    Returns:
        AtomScore with all dimension scores, overall, gap_labels, rationale.

    Raises:
        ValueError: If LLM output fails validation.
        Exception: If provider.invoke() fails (caller is responsible for
            catching and applying fail-closed policy in batch context).
    """
    template, scorer_version = _load_prompt_and_version()

    prompt = template.replace("{{atom_text}}", atom_text).replace("{{atom_type}}", atom_type)
    raw_response = provider.invoke(prompt)

    # Strip markdown code fences if present
    import re
    raw_response = raw_response.strip()
    fence_match = re.search(r"```json\s*\n(.*?)\n```", raw_response, re.DOTALL)
    if fence_match:
        raw_response = fence_match.group(1).strip()
    else:
        raw_response = re.sub(r"^```(?:json)?\s*\n", "", raw_response)
        raw_response = re.sub(r"\n```\s*$", "", raw_response)
        raw_response = raw_response.strip()

    parsed: dict[str, Any] = json.loads(raw_response)
    validated = _validate_llm_output(parsed)

    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return AtomScore(
        score_id=str(uuid.uuid4()),
        atom_id="",  # filled by batch scorer when atom_id is known
        scorer_version=scorer_version,
        provider_name=provider.provider_name,
        model_id=getattr(provider, "model", ""),
        technical_depth=validated["technical_depth"],
        commercial_relevance=validated["commercial_relevance"],
        seniority_signal=validated["seniority_signal"],
        evidence_quality=validated["evidence_quality"],
        clarity=validated["clarity"],
        overall=validated["overall"],
        gap_labels=validated["gap_labels"],
        rationale=validated["rationale"],
        created_at=now,
    )


def score_atoms_batch(
    conn: sqlite3.Connection,
    *,
    provider: IntelligenceProvider,
    force: bool = False,
) -> list[AtomScore]:
    """Score all accepted atoms that lack a score for the current scorer version.

    Args:
        conn: SQLite connection with migrations applied.
        provider: IntelligenceProvider to use for scoring.
        force: If True, re-score all accepted atoms regardless of existing scores.

    Returns:
        List of AtomScore records inserted or upserted into atom_scores.
    """
    _, scorer_version = _load_prompt_and_version()

    # Fetch accepted atoms. Optionally filter to those not yet scored.
    if force:
        rows = conn.execute(
            "SELECT atom_id, text_canonical, atom_type FROM atoms WHERE review_status = 'accepted'"
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT a.atom_id, a.text_canonical, a.atom_type
            FROM atoms a
            LEFT JOIN atom_scores s
                ON s.atom_id = a.atom_id AND s.scorer_version = ?
            WHERE a.review_status = 'accepted'
              AND s.score_id IS NULL
            """,
            (scorer_version,),
        ).fetchall()

    results: list[AtomScore] = []

    for atom_id, text_canonical, atom_type in rows:
        try:
            score = score_atom(text_canonical, atom_type, provider)
        except (json.JSONDecodeError, ValueError, KeyError, TypeError) as exc:
            logger.warning(
                "Skipping atom %s — score validation failed: %s",
                atom_id,
                exc,
            )
            continue
        except Exception as exc:
            logger.error(
                "Skipping atom %s — provider error: %s",
                atom_id,
                exc,
            )
            continue

        # Reconstruct with the correct atom_id (score_atom returns "" for atom_id)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        score_id = str(uuid.uuid4())
        final_score = AtomScore(
            score_id=score_id,
            atom_id=atom_id,
            scorer_version=score.scorer_version,
            provider_name=score.provider_name,
            model_id=score.model_id,
            technical_depth=score.technical_depth,
            commercial_relevance=score.commercial_relevance,
            seniority_signal=score.seniority_signal,
            evidence_quality=score.evidence_quality,
            clarity=score.clarity,
            overall=score.overall,
            gap_labels=score.gap_labels,
            rationale=score.rationale,
            created_at=now,
        )

        # Upsert: replace on unique (atom_id, scorer_version) constraint
        conn.execute(
            """
            INSERT INTO atom_scores
                (score_id, atom_id, scorer_version,
                 provider_name, model_id,
                 technical_depth, commercial_relevance,
                 seniority_signal, evidence_quality,
                 clarity, overall,
                 gap_labels, rationale, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(atom_id, scorer_version) DO UPDATE SET
                score_id           = excluded.score_id,
                provider_name      = excluded.provider_name,
                model_id           = excluded.model_id,
                technical_depth    = excluded.technical_depth,
                commercial_relevance = excluded.commercial_relevance,
                seniority_signal   = excluded.seniority_signal,
                evidence_quality   = excluded.evidence_quality,
                clarity            = excluded.clarity,
                overall            = excluded.overall,
                gap_labels         = excluded.gap_labels,
                rationale          = excluded.rationale,
                created_at         = excluded.created_at
            """,
            (
                final_score.score_id,
                final_score.atom_id,
                final_score.scorer_version,
                final_score.provider_name,
                final_score.model_id,
                final_score.technical_depth,
                final_score.commercial_relevance,
                final_score.seniority_signal,
                final_score.evidence_quality,
                final_score.clarity,
                final_score.overall,
                json.dumps(final_score.gap_labels),
                json.dumps(final_score.rationale),
                final_score.created_at,
            ),
        )
        conn.commit()
        results.append(final_score)
        logger.info(
            "Scored atom %s (version=%s, overall=%.2f, gaps=%s)",
            atom_id,
            final_score.scorer_version,
            final_score.overall,
            final_score.gap_labels,
        )

    return results
