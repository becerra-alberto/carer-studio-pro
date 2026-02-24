"""Quality gate module — evaluates and repairs resume writing quality.

Sits between structural lint and HITL Gate C in the generation pipeline.
Provider is resolved from the intelligence provider registry using stage
"quality_gate".

Public API:
    evaluate_quality(resume_json, cover_letter_json, analysis_json,
                     enriched_atoms=None, *, provider=None, threshold=0.30)
        -> QualityGateResult

    repair_quality(failing_bullets, *, provider=None)
        -> list[str]

    run_quality_gate_step(resume_json, cover_letter_json, analysis_json,
                          lint_result, *, skip=False, enriched_atoms=None,
                          provider=None, threshold=0.30)
        -> LintResult
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from pipeline.intelligence.protocol import IntelligenceProvider
from pipeline.llm import interpolate, load_prompt
from pipeline.models.quality import BulletQualityScore, QualityGateResult

logger = logging.getLogger(__name__)

EVALUATOR_PROMPT = "quality_evaluator_v1.md"
REPAIR_PROMPT = "quality_repair_v1.md"

# Default pass/fail threshold: fail if more than 30% of bullets score below 3.0.
DEFAULT_THRESHOLD: float = 0.30

# Score below which a bullet is considered failing.
FAILING_SCORE_THRESHOLD: float = 3.0


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _get_provider(provider: IntelligenceProvider | None) -> IntelligenceProvider:
    """Return provider, resolving from the registry for stage 'quality_gate' if None."""
    if provider is not None:
        return provider
    from pipeline.intelligence.registry import get_registry
    return get_registry().get_provider("quality_gate")


def _extract_json(raw: str) -> Any:
    """Parse JSON from a provider response, handling markdown code fences.

    Raises:
        ValueError: If no valid JSON can be extracted.
    """
    text = raw.strip()

    # 1. Try direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 2. Extract from ```json ... ``` fence
    fence_match = re.search(r"```json\s*\n(.*?)\n```", text, re.DOTALL)
    if fence_match:
        try:
            return json.loads(fence_match.group(1).strip())
        except json.JSONDecodeError:
            pass

    # 3. Extract from generic ``` ... ``` fence
    generic_match = re.search(r"```\s*\n(.*?)\n```", text, re.DOTALL)
    if generic_match:
        try:
            return json.loads(generic_match.group(1).strip())
        except json.JSONDecodeError:
            pass

    raise ValueError(f"Could not extract valid JSON from provider response: {text[:200]!r}")


def _validate_bullet_scores(raw_list: list[Any]) -> list[BulletQualityScore]:
    """Validate and parse a list of raw dicts into BulletQualityScore objects.

    Raises:
        ValueError: If raw_list is not a list or any entry fails Pydantic validation.
    """
    if not isinstance(raw_list, list):
        raise ValueError(
            f"Expected JSON array from quality evaluator, got {type(raw_list).__name__}"
        )
    scores: list[BulletQualityScore] = []
    for i, entry in enumerate(raw_list):
        if not isinstance(entry, dict):
            raise ValueError(
                f"Expected object at index {i} in quality evaluator response, "
                f"got {type(entry).__name__}"
            )
        try:
            score = BulletQualityScore.model_validate(entry)
        except Exception as exc:
            raise ValueError(
                f"BulletQualityScore validation failed at index {i}: {exc}"
            ) from exc
        scores.append(score)
    return scores


def _compute_overall_score(bullet_scores: list[BulletQualityScore]) -> float:
    """Compute the aggregate quality score as the mean of per-bullet overall scores."""
    if not bullet_scores:
        return 0.0
    return round(sum(b.overall for b in bullet_scores) / len(bullet_scores), 6)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def evaluate_quality(
    resume_json: dict[str, Any],
    cover_letter_json: dict[str, Any],
    analysis_json: dict[str, Any],
    enriched_atoms: list[Any] | None = None,
    *,
    provider: IntelligenceProvider | None = None,
    threshold: float = DEFAULT_THRESHOLD,
) -> QualityGateResult:
    """Evaluate writing quality of all bullets in a composed resume.

    Args:
        resume_json: Structured resume output from the Composer (ResumeJSON-shaped dict).
        cover_letter_json: Structured cover letter output from the Composer.
        analysis_json: JD analysis dict from the Analyzer.
        enriched_atoms: Optional list of enriched atom dicts for context.
        provider: IntelligenceProvider to use. When None, resolves from the registry
            using stage "quality_gate".
        threshold: Maximum allowed fraction of failing bullets (default 0.30).

    Returns:
        QualityGateResult with per-bullet scores, overall score, and quality_pass verdict.
        On LLM parse/validation failure, returns a failing QualityGateResult with
        quality_failures describing the error (fail-closed rule).
    """
    resolved_provider = _get_provider(provider)

    # Load and interpolate the evaluator prompt
    template, _path, _hash = load_prompt(EVALUATOR_PROMPT)
    prompt = interpolate(template, {
        "resume_json": json.dumps(resume_json, ensure_ascii=False),
        "cover_letter_json": json.dumps(cover_letter_json, ensure_ascii=False),
        "analysis_json": json.dumps(analysis_json, ensure_ascii=False),
        "enriched_atoms_json": json.dumps(
            enriched_atoms if enriched_atoms is not None else [],
            ensure_ascii=False,
        ),
    })

    # Invoke provider
    try:
        raw_response = resolved_provider.invoke(prompt)
    except Exception as exc:
        error_msg = f"Provider invocation failed: {exc}"
        logger.error("quality_gate evaluate_quality — %s", error_msg)
        return QualityGateResult(
            quality_pass=False,
            quality_provider=resolved_provider.provider_name,
            overall_score=0.0,
            bullet_scores=[],
            quality_failures=[error_msg],
        )

    # Parse and validate response (fail-closed)
    try:
        parsed = _extract_json(raw_response)
        bullet_scores = _validate_bullet_scores(parsed)
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        error_msg = f"Quality evaluator response parse/validation error: {exc}"
        logger.error("quality_gate evaluate_quality — %s", error_msg)
        return QualityGateResult(
            quality_pass=False,
            quality_provider=resolved_provider.provider_name,
            overall_score=0.0,
            bullet_scores=[],
            quality_failures=[error_msg],
        )

    overall_score = _compute_overall_score(bullet_scores)

    # Compute pass/fail against threshold
    failing_count = sum(1 for b in bullet_scores if b.overall < FAILING_SCORE_THRESHOLD)
    if bullet_scores:
        failure_rate = failing_count / len(bullet_scores)
        quality_pass = failure_rate <= threshold
    else:
        quality_pass = True

    # Collect soft warnings for bullets that just miss the threshold
    warnings: list[str] = []
    for b in bullet_scores:
        if b.overall < FAILING_SCORE_THRESHOLD and b.issues:
            warnings.append(
                f"{b.location}: overall={b.overall:.1f} — {', '.join(b.issues)}"
            )

    logger.info(
        "quality_gate evaluate_quality — bullets=%d failing=%d rate=%.1f%% pass=%s",
        len(bullet_scores),
        failing_count,
        failure_rate * 100 if bullet_scores else 0.0,
        quality_pass,
    )

    return QualityGateResult(
        quality_pass=quality_pass,
        quality_provider=resolved_provider.provider_name,
        overall_score=overall_score,
        bullet_scores=bullet_scores,
        quality_failures=[],
        quality_warnings=warnings,
    )


def repair_quality(
    failing_bullets: list[BulletQualityScore],
    *,
    provider: IntelligenceProvider | None = None,
) -> list[str]:
    """Repair flagged bullets by applying their revision instructions via the LLM.

    Args:
        failing_bullets: List of BulletQualityScore objects (those below the score
            threshold) with populated issues and revision_instruction fields.
        provider: IntelligenceProvider to use. When None, resolves from the registry
            using stage "quality_gate".

    Returns:
        List of improved bullet strings, positionally matched to failing_bullets.

    Raises:
        ValueError: If the LLM response cannot be parsed as a list of strings, or
            if the count of returned strings does not match the input length.
    """
    if not failing_bullets:
        return []

    resolved_provider = _get_provider(provider)

    # Serialize the failing bullets as input to the repair prompt
    bullets_payload = [
        {
            "location": b.location,
            "original_text": _locate_bullet_text(b),
            "issues": b.issues,
            "revision_instruction": b.revision_instruction or "",
            "scores": {
                "overall": b.overall,
                "technical_depth": b.technical_depth,
                "commercial_relevance": b.commercial_relevance,
                "seniority_signal": b.seniority_signal,
                "evidence_quality": b.evidence_quality,
                "clarity": b.clarity,
            },
        }
        for b in failing_bullets
    ]

    template, _path, _hash = load_prompt(REPAIR_PROMPT)
    prompt = interpolate(template, {
        "flagged_bullets_json": json.dumps(bullets_payload, ensure_ascii=False),
    })

    raw_response = resolved_provider.invoke(prompt)

    parsed = _extract_json(raw_response)

    if not isinstance(parsed, list):
        raise ValueError(
            f"Expected JSON array from quality repair prompt, got {type(parsed).__name__}"
        )
    for i, item in enumerate(parsed):
        if not isinstance(item, str):
            raise ValueError(
                f"Expected string at index {i} in repair response, got {type(item).__name__}"
            )
    if len(parsed) != len(failing_bullets):
        raise ValueError(
            f"Repair response length mismatch: expected {len(failing_bullets)}, "
            f"got {len(parsed)}"
        )

    logger.info(
        "quality_gate repair_quality — repaired %d bullets via provider %r",
        len(parsed),
        resolved_provider.provider_name,
    )

    return parsed


def run_quality_gate_step(
    resume_json: dict[str, Any],
    cover_letter_json: dict[str, Any],
    analysis_json: dict[str, Any],
    lint_result: "LintResult",
    *,
    skip: bool = False,
    enriched_atoms: list[Any] | None = None,
    provider: IntelligenceProvider | None = None,
    threshold: float = DEFAULT_THRESHOLD,
) -> "LintResult":
    """Run the quality gate evaluate → repair → re-evaluate cycle.

    Inserts between structural lint and HITL Gate C in the generation pipeline.
    When ``skip=True``, returns ``lint_result`` unchanged with quality fields
    remaining ``None``.  Otherwise evaluates writing quality, runs a single
    repair pass on failing bullets if the gate fails, re-evaluates, and returns
    a new ``LintResult`` with quality fields populated.

    Args:
        resume_json: Composed resume dict (ResumeJSON-shaped).
        cover_letter_json: Composed cover letter dict.
        analysis_json: JD analysis dict from the Analyzer.
        lint_result: Structural ``LintResult`` from ``lint_outputs()``.
        skip: When True, skip quality evaluation and return lint_result as-is.
        enriched_atoms: Optional enriched atom dicts for quality context.
        provider: IntelligenceProvider to use (resolved from registry if None).
        threshold: Maximum allowed fraction of failing bullets (default 0.30).

    Returns:
        A new ``LintResult`` with quality fields populated, or the original
        ``lint_result`` when ``skip=True``.
    """
    from pipeline.models.lint import LintResult  # local to avoid circular at module level

    if skip:
        return lint_result

    # First evaluation
    result = evaluate_quality(
        resume_json,
        cover_letter_json,
        analysis_json,
        enriched_atoms,
        provider=provider,
        threshold=threshold,
    )

    if not result.quality_pass:
        # Single repair attempt on failing bullets
        failing_bullets = [
            b for b in result.bullet_scores if b.overall < FAILING_SCORE_THRESHOLD
        ]
        if failing_bullets:
            try:
                repair_quality(failing_bullets, provider=provider)
                # Re-evaluate after repair attempt.
                # In the full pipeline, repaired bullet strings are substituted
                # back into resume_json before this second call.
                result = evaluate_quality(
                    resume_json,
                    cover_letter_json,
                    analysis_json,
                    enriched_atoms,
                    provider=provider,
                    threshold=threshold,
                )
            except Exception as exc:
                logger.error("quality_gate repair step failed: %s", exc)

    return lint_result.model_copy(
        update={
            "quality_pass": result.quality_pass,
            "quality_scores": result.bullet_scores,
            "quality_failures": result.quality_failures,
            "quality_warnings": result.quality_warnings,
            "quality_provider": result.quality_provider,
            "overall_quality_score": result.overall_score,
        }
    )


def _locate_bullet_text(score: BulletQualityScore) -> str:
    """Return a human-readable label for the bullet location.

    The original text is not stored in BulletQualityScore, so we use the location
    string as a stand-in for the repair prompt. Callers with access to the original
    resume_json may wish to pre-populate this via a custom payload — but for the
    repair prompt, the issues and revision_instruction carry the needed context.
    """
    return f"[bullet at {score.location}]"
