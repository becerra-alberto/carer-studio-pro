"""Deterministic linter for composed resume and cover letter quality validation.

Runs after Module E composition and before Module F rendering. No LLM calls
are made — all checks are pure Python operating on the composed JSON structures
and the confirmed application_analysis record.
"""

from __future__ import annotations

import re
from typing import Any

from pipeline.config import Settings
from pipeline.models.analysis import ApplicationAnalysis
from pipeline.models.lint import FixSuggestion, LintResult, LintScores
from pipeline.models.quality import QualityGateResult

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_NUMERIC_RE = re.compile(r"\d")


def lint_outputs(
    resume: dict[str, Any],
    cover_letter: dict[str, Any],
    analysis: ApplicationAnalysis,
    settings: Settings | None = None,
) -> LintResult:
    """Run all lint checks and return a LintResult.

    Args:
        resume: Resume JSON dict (composed output).
        cover_letter: Cover letter JSON dict (composed output).
        analysis: Confirmed application analysis record (for keyword list).
        settings: Optional Settings instance; defaults to Settings() if None.

    Returns:
        LintResult with pass/fail status, scores, failures, warnings, and suggestions.
    """
    if settings is None:
        settings = Settings()

    failures: list[str] = []
    warnings: list[str] = []
    fix_suggestions: list[FixSuggestion] = []

    kw_coverage, kw_failures = _check_keyword_coverage(resume, analysis, settings)
    failures.extend(kw_failures)

    quant_rate, quant_failures = _check_quantification_rate(resume, settings)
    failures.extend(quant_failures)

    rep_count, rep_warnings = _check_repetition(resume)
    warnings.extend(rep_warnings)

    resume_pages, cl_pages, len_failures = _check_length_estimate(
        resume, cover_letter, settings
    )
    failures.extend(len_failures)

    sec_failures = _check_section_completeness(resume, cover_letter)
    failures.extend(sec_failures)

    bullet_failures, bullet_suggestions = _check_bullet_length(resume, settings)
    failures.extend(bullet_failures)
    fix_suggestions.extend(bullet_suggestions)

    readability, read_warnings = _check_readability(cover_letter, settings)
    warnings.extend(read_warnings)

    scores = LintScores(
        keyword_coverage=kw_coverage,
        quantification_rate=quant_rate,
        repetition_count=rep_count,
        estimated_resume_pages=resume_pages,
        estimated_cover_letter_pages=cl_pages,
        readability_grade=readability,
    )

    return LintResult(
        pass_=len(failures) == 0,
        scores=scores,
        failures=failures,
        warnings=warnings,
        fix_suggestions=fix_suggestions,
    )


def merge_quality_result(
    lint_result: LintResult,
    quality_result: QualityGateResult,
) -> LintResult:
    """Return a new LintResult with quality gate fields populated from quality_result.

    The structural pass_ and scores fields are unchanged. Quality fields
    (quality_pass, quality_scores, quality_failures, quality_warnings,
    quality_provider, overall_quality_score) are set from quality_result.

    Args:
        lint_result: Structural lint result to augment.
        quality_result: Quality gate evaluation result to merge in.

    Returns:
        New LintResult with quality fields populated.
    """
    return LintResult(
        **{
            "pass": lint_result.pass_,
            "scores": lint_result.scores,
            "failures": list(lint_result.failures),
            "warnings": list(lint_result.warnings),
            "fix_suggestions": list(lint_result.fix_suggestions),
            "quality_pass": quality_result.quality_pass,
            "quality_scores": [b.model_dump() for b in quality_result.bullet_scores],
            "quality_failures": list(quality_result.quality_failures),
            "quality_warnings": list(quality_result.quality_warnings),
            "quality_provider": quality_result.quality_provider,
            "overall_quality_score": quality_result.overall_score,
        }
    )


# ---------------------------------------------------------------------------
# Check functions
# ---------------------------------------------------------------------------


def _check_keyword_coverage(
    resume: dict[str, Any],
    analysis: ApplicationAnalysis,
    settings: Settings,
) -> tuple[float, list[str]]:
    """Check keyword coverage against the configured threshold."""
    keywords = analysis.keywords
    if not keywords:
        return 1.0, []

    resume_text = _collect_resume_text(resume).lower()

    matched = sum(1 for kw in keywords if kw.lower() in resume_text)
    coverage = matched / len(keywords)

    failures: list[str] = []
    if coverage < settings.keyword_coverage_threshold:
        threshold_pct = round(settings.keyword_coverage_threshold * 100)
        actual_pct = round(coverage * 100)
        failures.append(
            f"Keyword coverage {actual_pct}% is below threshold {threshold_pct}%"
        )

    return coverage, failures


def _check_quantification_rate(
    resume: dict[str, Any],
    settings: Settings,
) -> tuple[float, list[str]]:
    """Check what fraction of experience bullets contain numeric metrics."""
    bullets: list[str] = []
    for exp in resume.get("experiences", []):
        if isinstance(exp, dict):
            for bullet in exp.get("bullets", []):
                text = (
                    bullet.get("text", "") if isinstance(bullet, dict) else str(bullet)
                )
                bullets.append(text)

    if not bullets:
        return 1.0, []

    quantified = sum(1 for b in bullets if _NUMERIC_RE.search(b))
    rate = quantified / len(bullets)

    failures: list[str] = []
    if rate < settings.quantification_rate_threshold:
        threshold_pct = round(settings.quantification_rate_threshold * 100)
        actual_pct = round(rate * 100)
        failures.append(
            f"Quantification rate {actual_pct}% is below threshold {threshold_pct}%"
        )

    return rate, failures


def _check_repetition(resume: dict[str, Any]) -> tuple[int, list[str]]:
    """Check for repeated 5-word sliding-window phrases in resume body."""
    parts: list[str] = []

    summary = resume.get("summary", {})
    if isinstance(summary, dict):
        parts.append(summary.get("text", ""))

    for exp in resume.get("experiences", []):
        if isinstance(exp, dict):
            for bullet in exp.get("bullets", []):
                text = (
                    bullet.get("text", "") if isinstance(bullet, dict) else str(bullet)
                )
                parts.append(text)

    full_text = " ".join(p for p in parts if p)
    words = full_text.lower().split()

    if len(words) < 5:
        return 0, []

    phrase_count: dict[str, int] = {}
    for i in range(len(words) - 4):
        phrase = " ".join(words[i : i + 5])
        phrase_count[phrase] = phrase_count.get(phrase, 0) + 1

    repeated = {p: c for p, c in phrase_count.items() if c >= 2}
    rep_count = len(repeated)

    warnings: list[str] = []
    for phrase in repeated:
        warnings.append(f'Repeated phrase detected: "{phrase}"')

    return rep_count, warnings


def _check_length_estimate(
    resume: dict[str, Any],
    cover_letter: dict[str, Any],
    settings: Settings,
) -> tuple[float, float, list[str]]:
    """Estimate page counts and check against configured thresholds."""
    words_per_page = settings.lint_words_per_page

    resume_words = _collect_resume_word_count(resume)
    cl_words = _collect_cover_letter_word_count(cover_letter)

    resume_pages = max(1e-6, resume_words / words_per_page)
    cl_pages = max(1e-6, cl_words / words_per_page)

    failures: list[str] = []
    if resume_pages > settings.max_resume_pages:
        failures.append(
            f"Resume estimated page count {resume_pages:.1f} exceeds"
            f" {settings.max_resume_pages} pages"
        )
    if cl_pages > settings.max_cover_letter_pages:
        failures.append(
            f"Cover letter estimated page count {cl_pages:.1f} exceeds"
            f" {settings.max_cover_letter_pages} page"
        )

    return resume_pages, cl_pages, failures


def _check_section_completeness(
    resume: dict[str, Any],
    cover_letter: dict[str, Any],
) -> list[str]:
    """Verify all required sections exist and are non-empty."""
    failures: list[str] = []

    # Resume: header with name
    header = resume.get("header")
    if not isinstance(header, dict) or not header.get("name", "").strip():
        failures.append("Resume is missing required section: header (with name)")

    # Resume: summary
    summary = resume.get("summary")
    if not isinstance(summary, dict) or not summary.get("text", "").strip():
        failures.append("Resume is missing required section: summary")

    # Resume: experiences (>0 entries)
    experiences = resume.get("experiences")
    if not isinstance(experiences, list) or len(experiences) == 0:
        failures.append(
            "Resume is missing required section: experience (must have >0 entries)"
        )

    # Resume: skills with >0 categories
    skills = resume.get("skills")
    if skills is None:
        failures.append("Resume is missing required section: skills")
    elif isinstance(skills, dict):
        categories = skills.get("categories", [])
        if not isinstance(categories, list) or len(categories) == 0:
            failures.append("Resume skills section has no categories")

    # Cover letter: recipient
    recipient = cover_letter.get("recipient")
    if not recipient:
        failures.append("Cover letter is missing required section: recipient")

    # Cover letter: opening
    opening = cover_letter.get("opening")
    if not isinstance(opening, dict) or not opening.get("text", "").strip():
        failures.append("Cover letter is missing required section: opening")

    # Cover letter: body (>=2 paragraphs)
    body_paragraphs = cover_letter.get("body_paragraphs") or []
    if not isinstance(body_paragraphs, list) or len(body_paragraphs) < 2:
        n = len(body_paragraphs) if isinstance(body_paragraphs, list) else 0
        failures.append(
            f"Cover letter body requires at least 2 paragraphs; got {n}"
        )

    # Cover letter: closing
    closing = cover_letter.get("closing")
    if not isinstance(closing, dict) or not closing.get("text", "").strip():
        failures.append("Cover letter is missing required section: closing")

    return failures


def _check_bullet_length(
    resume: dict[str, Any],
    settings: Settings,
) -> tuple[list[str], list[FixSuggestion]]:
    """Flag experience bullets exceeding the maximum word count."""
    max_words = settings.lint_max_bullet_words
    failures: list[str] = []
    suggestions: list[FixSuggestion] = []

    for exp_idx, exp in enumerate(resume.get("experiences", [])):
        if not isinstance(exp, dict):
            continue
        for bullet_idx, bullet in enumerate(exp.get("bullets", [])):
            text = (
                bullet.get("text", "") if isinstance(bullet, dict) else str(bullet)
            )
            word_count = len(text.split())
            if word_count > max_words:
                location = f"experience[{exp_idx}].bullets[{bullet_idx}]"
                failures.append(
                    f"Bullet at {location} exceeds {max_words} words ({word_count} words)"
                )
                suggestions.append(
                    FixSuggestion(
                        location=location,
                        issue=f"Bullet exceeds 25 words ({word_count} words)",
                        suggestion=f"Reduce bullet to at most {max_words} words",
                    )
                )

    return failures, suggestions


def _check_readability(
    cover_letter: dict[str, Any],
    settings: Settings,
) -> tuple[float, list[str]]:
    """Compute Flesch-Kincaid grade level on cover letter body paragraphs."""
    body_parts: list[str] = []
    for para in cover_letter.get("body_paragraphs", []):
        if isinstance(para, dict):
            body_parts.append(para.get("text", ""))

    body_text = " ".join(p for p in body_parts if p).strip()
    if not body_text:
        return 0.0, []

    words = body_text.split()
    if not words:
        return 0.0, []

    total_words = len(words)
    total_sentences = _count_sentences(body_text)
    total_syllables = sum(_count_syllables(w) for w in words)

    asl = total_words / total_sentences
    asw = total_syllables / total_words

    grade = 0.39 * asl + 11.8 * asw - 15.59

    warnings: list[str] = []
    if grade > settings.readability_max_grade:
        warnings.append(
            f"Cover letter readability grade {grade:.1f} exceeds"
            f" {settings.readability_max_grade} (Flesch-Kincaid grade level)"
        )

    return grade, warnings


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------


def _count_syllables(word: str) -> int:
    """Count syllables using vowel-letter counting with common English adjustments.

    Algorithm:
    1. Count all vowel letters (a, e, i, o, u, y).
    2. Subtract 1 for each pair of adjacent identical vowels (e.g. "ee", "oo").
    3. Subtract 1 for a silent-e ending (word ends in consonant + 'e').
    4. Return max(1, count) to ensure minimum of 1 syllable per word.
    """
    cleaned = "".join(c for c in word.lower() if c.isalpha())
    if not cleaned:
        return 0

    vowels = set("aeiouy")

    # Step 1: count all vowel letters
    count = sum(1 for c in cleaned if c in vowels)

    # Step 2: subtract for adjacent identical vowels
    for i in range(len(cleaned) - 1):
        if cleaned[i] == cleaned[i + 1] and cleaned[i] in vowels:
            count -= 1

    # Step 3: subtract for silent-e ending (consonant + e at word end)
    if len(cleaned) > 2 and cleaned[-1] == "e" and cleaned[-2] not in vowels:
        count -= 1

    return max(1, count)


def _count_sentences(text: str) -> int:
    """Count sentences by splitting on terminal punctuation."""
    sentences = re.split(r"[.!?]+", text.strip())
    return max(1, sum(1 for s in sentences if s.strip()))


def _collect_resume_text(resume: dict[str, Any]) -> str:
    """Collect summary, bullet, and skills text from resume for keyword matching."""
    parts: list[str] = []

    summary = resume.get("summary", {})
    if isinstance(summary, dict):
        parts.append(summary.get("text", ""))

    for exp in resume.get("experiences", []):
        if isinstance(exp, dict):
            for bullet in exp.get("bullets", []):
                text = (
                    bullet.get("text", "") if isinstance(bullet, dict) else str(bullet)
                )
                parts.append(text)

    skills = resume.get("skills", {})
    if isinstance(skills, dict):
        for cat in skills.get("categories", []):
            if isinstance(cat, dict):
                parts.extend(str(s) for s in cat.get("skills", []))

    return " ".join(p for p in parts if p)


def _collect_resume_word_count(resume: dict[str, Any]) -> int:
    """Count all words in the resume."""
    total = 0

    header = resume.get("header", {})
    if isinstance(header, dict):
        for val in header.values():
            total += len(str(val).split())

    summary = resume.get("summary", {})
    if isinstance(summary, dict):
        total += len(summary.get("text", "").split())

    for exp in resume.get("experiences", []):
        if isinstance(exp, dict):
            for bullet in exp.get("bullets", []):
                text = (
                    bullet.get("text", "") if isinstance(bullet, dict) else str(bullet)
                )
                total += len(text.split())

    skills = resume.get("skills", {})
    if isinstance(skills, dict):
        for cat in skills.get("categories", []):
            if isinstance(cat, dict):
                for skill in cat.get("skills", []):
                    total += len(str(skill).split())

    return total


def _collect_cover_letter_word_count(cover_letter: dict[str, Any]) -> int:
    """Count all words in the cover letter."""
    total = 0

    opening = cover_letter.get("opening", {})
    if isinstance(opening, dict):
        total += len(opening.get("text", "").split())

    for para in cover_letter.get("body_paragraphs", []):
        if isinstance(para, dict):
            total += len(para.get("text", "").split())

    closing = cover_letter.get("closing", {})
    if isinstance(closing, dict):
        total += len(closing.get("text", "").split())

    return total
