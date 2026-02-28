"""Unit tests for pipeline.linter — deterministic lint checks.

Covers: keyword coverage, quantification rate, repetition, length estimation,
section completeness, bullet length, readability, syllable heuristic,
threshold configurability, and LintResult schema conformance.
"""

from __future__ import annotations

import json
import os
import pathlib
import uuid

import pytest

from pipeline.config import Settings
from pipeline.linter import _count_syllables, lint_outputs
from pipeline.models.analysis import ApplicationAnalysis, Rubric

FIXTURES_DIR = pathlib.Path(__file__).parent.parent / "fixtures"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _uuid() -> str:
    return str(uuid.uuid4())


def _make_analysis(keywords: list[str], **kwargs) -> ApplicationAnalysis:
    defaults = {
        "application_id": _uuid(),
        "role_archetype": "engineering",
        "seniority_level": "senior",
        "rubric": Rubric(keyword_coverage=0.4, domain_fit=0.3, impact=0.2, leadership=0.1),
        "must_haves": ["Python"],
        "nice_to_haves": [],
        "keywords": keywords,
        "company_context": "A tech company.",
        "role_summary": "Build distributed systems.",
    }
    defaults.update(kwargs)
    return ApplicationAnalysis(**defaults)


def _make_bullet(text: str) -> dict:
    return {"text": text, "atom_ids": [_uuid()]}


def _make_experience(bullets: list[dict], company: str = "Acme") -> dict:
    return {
        "company": company,
        "title": "Engineer",
        "start_date": "Jan 2020",
        "end_date": "Present",
        "bullets": bullets,
    }


def _minimal_resume(**overrides) -> dict:
    """A minimal valid resume dict."""
    base = {
        "header": {"name": "Jane Doe", "email": "jane@example.com"},
        "summary": {"text": "Experienced engineer.", "atom_ids": [_uuid()]},
        "experiences": [
            _make_experience([_make_bullet("Built scalable infrastructure systems.")])
        ],
        "skills": {
            "atom_ids": [_uuid()],
            "categories": [{"category": "Languages", "skills": ["Python"]}],
        },
    }
    base.update(overrides)
    return base


def _minimal_cover_letter(**overrides) -> dict:
    """A minimal valid cover letter dict."""
    base = {
        "recipient": {"company": "Acme Corp"},
        "opening": {"text": "I am excited to apply.", "atom_ids": [_uuid()]},
        "body_paragraphs": [
            {"text": "I have built great systems.", "atom_ids": [_uuid()]},
            {"text": "I look forward to contributing.", "atom_ids": [_uuid()]},
        ],
        "closing": {"text": "Thank you for your consideration.", "atom_ids": [_uuid()]},
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# AC1/AC2: Keyword Coverage
# ---------------------------------------------------------------------------


def test_keyword_coverage_below_threshold_fails():
    """6/10 keywords → 60% coverage → fails at 70% threshold."""
    # Use non-overlapping keywords so substring matching doesn't cause false positives
    keywords = [
        "kubernetes", "docker", "redis", "kafka", "terraform",
        "postgresql", "monitoring", "security", "observability", "tracing"
    ]
    # Resume text includes 6 of 10 (kubernetes, docker, redis, kafka, terraform, postgresql)
    summary_text = "Built systems using kubernetes docker redis kafka terraform postgresql."
    resume = _minimal_resume(summary={"text": summary_text, "atom_ids": [_uuid()]})
    cover_letter = _minimal_cover_letter()
    analysis = _make_analysis(keywords=keywords)

    result = lint_outputs(resume, cover_letter, analysis)

    assert result.pass_ is False
    assert result.scores.keyword_coverage == pytest.approx(0.6)
    assert any("keyword coverage" in f.lower() and "60%" in f for f in result.failures)
    assert any("70%" in f for f in result.failures)


def test_keyword_coverage_above_threshold_passes():
    """8/10 keywords → 80% coverage → passes at 70% threshold."""
    keywords = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa"]
    summary_text = "alpha beta gamma delta epsilon zeta eta theta engineer."
    resume = _minimal_resume(summary={"text": summary_text, "atom_ids": [_uuid()]})
    cover_letter = _minimal_cover_letter()
    analysis = _make_analysis(keywords=keywords)

    result = lint_outputs(resume, cover_letter, analysis)

    assert result.scores.keyword_coverage == pytest.approx(0.8)
    assert not any("keyword coverage" in f.lower() for f in result.failures)


def test_keyword_coverage_case_insensitive():
    """'Python' in resume matches 'python' in keyword list."""
    keywords = ["python"]
    resume = _minimal_resume(
        summary={"text": "Expert Python developer.", "atom_ids": [_uuid()]}
    )
    cover_letter = _minimal_cover_letter()
    analysis = _make_analysis(keywords=keywords)

    result = lint_outputs(resume, cover_letter, analysis)

    assert result.scores.keyword_coverage == pytest.approx(1.0)
    assert not any("keyword coverage" in f.lower() for f in result.failures)


# ---------------------------------------------------------------------------
# AC3: Quantification Rate
# ---------------------------------------------------------------------------


def test_quantification_rate_below_threshold():
    """4/10 bullets with numbers → 40% → fails at 50% threshold."""
    quantified = [_make_bullet(f"Improved system by {i*10}%.") for i in range(1, 5)]
    non_quantified = [_make_bullet("Collaborated with cross-functional teams effectively.") for _ in range(6)]
    exp = _make_experience(quantified + non_quantified)
    resume = _minimal_resume(experiences=[exp])
    analysis = _make_analysis(keywords=["system"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.pass_ is False
    assert result.scores.quantification_rate == pytest.approx(0.4)
    assert any("quantification rate" in f.lower() for f in result.failures)


def test_quantification_rate_at_threshold():
    """5/10 bullets with numbers → exactly 50% → passes."""
    quantified = [_make_bullet(f"Achieved {i*20}% improvement.") for i in range(1, 6)]
    non_quantified = [_make_bullet("Collaborated with engineers on architecture.") for _ in range(5)]
    exp = _make_experience(quantified + non_quantified)
    resume = _minimal_resume(experiences=[exp])
    analysis = _make_analysis(keywords=["improvement"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.scores.quantification_rate == pytest.approx(0.5)
    assert not any("quantification rate" in f.lower() for f in result.failures)


def test_quantification_detects_percentages_and_dollars():
    """Bullets with '40%', '$2M', '3x' all counted as quantified."""
    bullets = [
        _make_bullet("Reduced error rate by 40%."),
        _make_bullet("Saved $2M in infrastructure costs annually."),
        _make_bullet("Achieved 3x improvement in throughput performance."),
        _make_bullet("No metrics mentioned in this bullet here."),
    ]
    exp = _make_experience(bullets)
    resume = _minimal_resume(experiences=[exp])
    analysis = _make_analysis(keywords=["improvement"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.scores.quantification_rate == pytest.approx(0.75)


# ---------------------------------------------------------------------------
# AC4: Repetition Check
# ---------------------------------------------------------------------------


def test_repetition_detects_five_word_repeat():
    """Two bullets sharing 'managed cross functional engineering teams' → warning."""
    phrase = "managed cross functional engineering teams"
    bullets = [
        _make_bullet(f"{phrase} across multiple departments."),
        _make_bullet(f"Directly oversaw {phrase} successfully."),
    ]
    exp = _make_experience(bullets)
    resume = _minimal_resume(experiences=[exp])
    analysis = _make_analysis(keywords=["engineering"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.scores.repetition_count >= 1
    assert any("managed cross functional engineering teams" in w for w in result.warnings)


def test_repetition_ignores_four_word_overlap():
    """Two bullets sharing only a 4-word phrase → no repetition warning."""
    bullets = [
        _make_bullet("Led agile development team processes effectively at scale."),
        _make_bullet("Managed agile development team with strong leadership results."),
    ]
    exp = _make_experience(bullets)
    resume = _minimal_resume(experiences=[exp])
    analysis = _make_analysis(keywords=["agile"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    # No 5-word phrase should repeat
    assert result.scores.repetition_count == 0
    assert not any("repeated phrase" in w.lower() for w in result.warnings)


# ---------------------------------------------------------------------------
# AC5/AC6: Length Estimate
# ---------------------------------------------------------------------------


def test_length_estimate_resume_over_two_pages():
    """Resume with >600 words → estimated >2 pages → failure."""
    # 30 words per bullet × 22 bullets = 660 words
    long_bullet_text = " ".join(["word"] * 20)
    bullets = [_make_bullet(long_bullet_text) for _ in range(33)]
    exp = _make_experience(bullets)
    resume = _minimal_resume(experiences=[exp])
    analysis = _make_analysis(keywords=["word"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.scores.estimated_resume_pages > 2.0
    assert any("exceeds" in f and "2 pages" in f for f in result.failures)


def test_length_estimate_resume_under_two_pages():
    """Resume with ~500 words → estimated <2 pages → no length failure."""
    bullet_text = " ".join(["word"] * 20)
    bullets = [_make_bullet(bullet_text) for _ in range(22)]
    exp = _make_experience(bullets)
    resume = _minimal_resume(experiences=[exp])
    analysis = _make_analysis(keywords=["word"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.scores.estimated_resume_pages <= 2.0
    assert not any("2 pages" in f for f in result.failures)


def test_length_estimate_cover_letter_over_one_page():
    """Cover letter with >300 words → estimated >1 page → failure."""
    long_para_text = " ".join(["word"] * 160)
    cover_letter = _minimal_cover_letter(
        body_paragraphs=[
            {"text": long_para_text, "atom_ids": [_uuid()]},
            {"text": long_para_text, "atom_ids": [_uuid()]},
        ]
    )
    resume = _minimal_resume()
    analysis = _make_analysis(keywords=["word"])

    result = lint_outputs(resume, cover_letter, analysis)

    assert result.scores.estimated_cover_letter_pages > 1.0
    assert any("cover letter" in f.lower() and "exceeds" in f for f in result.failures)


# ---------------------------------------------------------------------------
# AC7: Section Completeness
# ---------------------------------------------------------------------------


def test_section_completeness_missing_skills():
    """Resume JSON with skills key absent → failure."""
    resume = _minimal_resume()
    del resume["skills"]
    analysis = _make_analysis(keywords=["Python"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.pass_ is False
    assert any("skills" in f.lower() for f in result.failures)


def test_section_completeness_empty_experience():
    """Resume JSON with experiences: [] → failure."""
    resume = _minimal_resume(experiences=[])
    analysis = _make_analysis(keywords=["Python"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.pass_ is False
    assert any("experience" in f.lower() for f in result.failures)


def test_section_completeness_cover_letter_one_paragraph():
    """Cover letter with only 1 body paragraph → failure (minimum 2 required)."""
    cover_letter = _minimal_cover_letter(
        body_paragraphs=[
            {"text": "Only one paragraph here.", "atom_ids": [_uuid()]}
        ]
    )
    resume = _minimal_resume()
    analysis = _make_analysis(keywords=["Python"])

    result = lint_outputs(resume, cover_letter, analysis)

    assert result.pass_ is False
    assert any("2 paragraphs" in f for f in result.failures)


# ---------------------------------------------------------------------------
# AC8: Bullet Length
# ---------------------------------------------------------------------------


def test_bullet_length_flags_long_bullets():
    """Bullet with 30 words at experience[0].bullets[2] → failure + fix_suggestion."""
    long_bullet_text = " ".join(["word"] * 30)
    bullets = [
        _make_bullet("Short bullet with numbers 10%."),
        _make_bullet("Another short bullet here."),
        _make_bullet(long_bullet_text),  # index 2 — 30 words
    ]
    exp = _make_experience(bullets)
    resume = _minimal_resume(experiences=[exp])
    analysis = _make_analysis(keywords=["word"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert any("experience[0].bullets[2]" in f for f in result.failures)
    matching = [s for s in result.fix_suggestions if s.location == "experience[0].bullets[2]"]
    assert len(matching) == 1
    assert "exceeds 25 words" in matching[0].issue


def test_bullet_length_passes_at_limit():
    """Bullet with exactly 25 words → no failure."""
    exact_bullet_text = " ".join(["word"] * 25)
    bullets = [_make_bullet(exact_bullet_text)]
    exp = _make_experience(bullets)
    resume = _minimal_resume(experiences=[exp])
    analysis = _make_analysis(keywords=["word"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert not any("bullets" in f and "exceeds" in f for f in result.failures)


# ---------------------------------------------------------------------------
# AC9: Readability
# ---------------------------------------------------------------------------


def test_readability_high_grade_warns():
    """Cover letter with complex academic prose → readability grade > 14 → warning."""
    # Long sentences with polysyllabic words → high FK grade
    complex_text = (
        "The sophisticated implementation of multidimensional organizational transformation "
        "paradigms necessitates comprehensive evaluation of interdisciplinary collaboration "
        "mechanisms and systematic infrastructure optimization methodologies for operational "
        "effectiveness and organizational sustainability and institutional competitiveness."
    )
    cover_letter = _minimal_cover_letter(
        body_paragraphs=[
            {"text": complex_text, "atom_ids": [_uuid()]},
            {"text": complex_text, "atom_ids": [_uuid()]},
        ]
    )
    resume = _minimal_resume()
    analysis = _make_analysis(keywords=["implementation"])

    result = lint_outputs(resume, cover_letter, analysis)

    assert result.scores.readability_grade > 14
    assert any("readability" in w.lower() for w in result.warnings)
    # Readability is a warning, not a failure
    assert not any("readability" in f.lower() for f in result.failures)


def test_readability_normal_grade_no_warning():
    """Simple cover letter text → readability grade <= 14 → no warning."""
    simple_text = "I built good systems. I led a team. I want to join your company."
    cover_letter = _minimal_cover_letter(
        body_paragraphs=[
            {"text": simple_text, "atom_ids": [_uuid()]},
            {"text": simple_text, "atom_ids": [_uuid()]},
        ]
    )
    resume = _minimal_resume()
    analysis = _make_analysis(keywords=["systems"])

    result = lint_outputs(resume, cover_letter, analysis)

    assert result.scores.readability_grade <= 14
    assert not any("readability" in w.lower() for w in result.warnings)


# ---------------------------------------------------------------------------
# Syllable heuristic
# ---------------------------------------------------------------------------


def test_syllable_count_heuristic():
    """Verify specific syllable counts for the heuristic."""
    assert _count_syllables("experience") == 4
    assert _count_syllables("the") == 1
    assert _count_syllables("area") == 3


# ---------------------------------------------------------------------------
# AC10: Thresholds from Settings
# ---------------------------------------------------------------------------


def test_thresholds_from_settings(monkeypatch):
    """CAREER_KEYWORD_COVERAGE_THRESHOLD=0.50 → 55% coverage passes."""
    monkeypatch.setenv("CAREER_KEYWORD_COVERAGE_THRESHOLD", "0.50")
    settings = Settings()

    keywords = ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"]
    # Resume contains 55% = need careful count: 5.5 isn't possible, so 6/10 = 60% > 50% → pass
    # Actually spec says 55% → so 5.5/10 isn't possible. Let's use 6/10 = 60% > 50%
    summary_text = "a b c d e f engineer."  # 6 keywords
    resume = _minimal_resume(summary={"text": summary_text, "atom_ids": [_uuid()]})
    analysis = _make_analysis(keywords=keywords)

    result = lint_outputs(resume, _minimal_cover_letter(), analysis, settings=settings)

    # 60% >= 50% custom threshold → should pass keyword check
    assert not any("keyword coverage" in f.lower() for f in result.failures)


# ---------------------------------------------------------------------------
# AC11: Pass is True only when failures is empty
# ---------------------------------------------------------------------------


def test_pass_true_only_when_no_failures():
    """Warnings present but no failures → pass is True."""
    # Create a resume with a repeated phrase to get a warning.
    # Also ensure quantification passes (>=50% bullets with numbers).
    phrase = "managed cross functional engineering teams"
    bullets = [
        _make_bullet(f"{phrase} across multiple departments effectively."),
        _make_bullet(f"Also {phrase} in the second role here."),
        _make_bullet("Reduced deployment time by 40% using automation."),
        _make_bullet("Scaled infrastructure to handle 10 million daily requests."),
    ]
    exp = _make_experience(bullets)
    # Use keywords that all appear in the resume (>= 70% coverage)
    summary_text = "managed cross functional engineering teams distributed systems."
    resume = _minimal_resume(
        summary={"text": summary_text, "atom_ids": [_uuid()]},
        experiences=[exp],
    )
    analysis = _make_analysis(keywords=["managed", "engineering"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.pass_ is True
    assert len(result.warnings) > 0
    assert len(result.failures) == 0


def test_pass_false_with_any_failure():
    """One failure → pass is False regardless of other checks."""
    resume = _minimal_resume(experiences=[])  # missing experiences → failure
    analysis = _make_analysis(keywords=["Python"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.pass_ is False


# ---------------------------------------------------------------------------
# Schema conformance
# ---------------------------------------------------------------------------


def test_lint_result_schema_matches_prd():
    """LintResult output dict has correct keys with correct types."""
    resume = _minimal_resume()
    analysis = _make_analysis(keywords=["Python"])
    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    serialized = result.model_dump(by_alias=True)

    assert "pass" in serialized
    assert "scores" in serialized
    assert "failures" in serialized
    assert "warnings" in serialized
    assert "fix_suggestions" in serialized

    assert isinstance(serialized["pass"], bool)
    assert isinstance(serialized["scores"], dict)
    assert isinstance(serialized["failures"], list)
    assert isinstance(serialized["warnings"], list)
    assert isinstance(serialized["fix_suggestions"], list)

    scores = serialized["scores"]
    assert "keyword_coverage" in scores
    assert "quantification_rate" in scores
    assert "repetition_count" in scores
    assert "estimated_resume_pages" in scores
    assert "estimated_cover_letter_pages" in scores
    assert "readability_grade" in scores


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_fixture_resume_lints_deterministically():
    """Load linter_resume.json and run lint twice → identical results."""
    fixture_path = FIXTURES_DIR / "linter_resume.json"
    assert fixture_path.exists(), f"Fixture not found: {fixture_path}"

    resume = json.loads(fixture_path.read_text())
    cover_letter = _minimal_cover_letter()
    analysis = _make_analysis(
        keywords=["Python", "Kubernetes", "microservices", "distributed", "cloud"]
    )

    result1 = lint_outputs(resume, cover_letter, analysis)
    result2 = lint_outputs(resume, cover_letter, analysis)

    assert result1.model_dump() == result2.model_dump()


# ---------------------------------------------------------------------------
# Story 5.6 — Edge case and boundary tests
# ---------------------------------------------------------------------------


def test_keyword_coverage_at_exact_threshold_passes():
    """7/10 keywords at 70% threshold → at-threshold is a PASS (not strictly less than)."""
    keywords = [f"kw{i}" for i in range(10)]  # kw0 through kw9
    covered = keywords[:7]  # 7 of 10 = 70.0%
    summary_text = " ".join(covered) + " engineer."
    resume = _minimal_resume(summary={"text": summary_text, "atom_ids": [_uuid()]})
    analysis = _make_analysis(keywords=keywords)

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    # coverage < threshold: 0.70 < 0.70 is False → no keyword coverage failure
    assert result.scores.keyword_coverage == pytest.approx(0.70)
    assert not any("keyword coverage" in f.lower() for f in result.failures)


def test_keyword_coverage_one_below_threshold_fails():
    """69/100 keywords → 69% < 70% threshold → fails (boundary minus-one test)."""
    keywords = [f"kw{i:03d}" for i in range(100)]  # 100 unique keywords
    covered = keywords[:69]  # 69 of 100 = 69.0%
    summary_text = " ".join(covered) + " engineer."
    resume = _minimal_resume(summary={"text": summary_text, "atom_ids": [_uuid()]})
    analysis = _make_analysis(keywords=keywords)

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.pass_ is False
    assert result.scores.keyword_coverage == pytest.approx(0.69)
    assert any("keyword coverage" in f.lower() for f in result.failures)


def test_combined_failures_all_independent():
    """Resume failing keyword coverage, quantification, AND bullet length simultaneously.

    Asserts at least 3 distinct failure entries, one for each check.
    """
    # 10 keywords, only 6 in resume → 60% < 70% → keyword failure
    keywords = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta",
                "theta", "iota", "kappa", "lambda"]
    summary_text = "alpha beta gamma delta epsilon zeta developer."  # 6 keywords

    # 3 quantified + 6 short + 1 long = 10 bullets; 3/10 = 30% < 50% → quant failure
    quantified = [
        _make_bullet("Improved system performance by 30% through optimization."),
        _make_bullet("Reduced infrastructure cost by $500K annually."),
        _make_bullet("Grew engineering team to 15 people in 2 years."),
    ]
    non_quantified_short = [
        _make_bullet("Led engineering design reviews with stakeholders."),
        _make_bullet("Managed technical roadmap across multiple teams."),
        _make_bullet("Architected microservices migration strategy."),
        _make_bullet("Drove adoption of engineering best practices."),
        _make_bullet("Mentored junior developers on technical skills."),
        _make_bullet("Collaborated with product teams on planning."),
    ]
    # One bullet with 35 words > 25 word limit → bullet length failure
    long_bullet = _make_bullet(" ".join(["word"] * 35))

    exp = _make_experience(quantified + non_quantified_short + [long_bullet])
    resume = _minimal_resume(
        summary={"text": summary_text, "atom_ids": [_uuid()]},
        experiences=[exp],
    )
    analysis = _make_analysis(keywords=keywords)

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.pass_ is False
    assert len(result.failures) >= 3
    assert any("keyword coverage" in f.lower() for f in result.failures)
    assert any("quantification rate" in f.lower() for f in result.failures)
    assert any("exceeds" in f and "words" in f for f in result.failures)


def test_empty_experience_section_completeness():
    """Resume with experience: [] → section completeness failure for experience (AC3)."""
    resume = _minimal_resume(experiences=[])
    analysis = _make_analysis(keywords=["Python"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.pass_ is False
    assert any("experience" in f.lower() for f in result.failures)


def test_empty_skills_section_completeness():
    """Resume with skills.categories: [] → section completeness failure for skills (AC3)."""
    resume = _minimal_resume(
        skills={"atom_ids": [_uuid()], "categories": []}
    )
    analysis = _make_analysis(keywords=["Python"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.pass_ is False
    assert any("skills" in f.lower() for f in result.failures)


def test_quantification_rate_zero_bullets():
    """Resume with zero experience bullets → no division-by-zero crash (AC3)."""
    resume = _minimal_resume(experiences=[])
    analysis = _make_analysis(keywords=["Python"])

    # Must not raise any exception
    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    # quantification_rate is a valid float in [0, 1] regardless of value
    assert isinstance(result.scores.quantification_rate, float)
    assert 0.0 <= result.scores.quantification_rate <= 1.0


def test_repetition_normalized_whitespace():
    """Extra internal whitespace normalised via .split() → same 5-gram detected (AC4)."""
    # "led the team to deliver" in both bullets, second has multiple spaces
    bullets = [
        _make_bullet("led the team to deliver excellent results across the org."),
        _make_bullet("also led  the  team  to  deliver  outstanding outcomes here."),
    ]
    exp = _make_experience(bullets)
    resume = _minimal_resume(experiences=[exp])
    analysis = _make_analysis(keywords=["team"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    # .split() normalises whitespace → "led the team to deliver" 5-gram repeats
    assert result.scores.repetition_count >= 1
    assert any("led the team to deliver" in w for w in result.warnings)


def test_repetition_case_insensitive():
    """Same phrase with different capitalisation → repetition detected (linter lowercases)."""
    bullets = [
        _make_bullet("Led the team to deliver results globally."),
        _make_bullet("also led the team to deliver great value here."),
    ]
    exp = _make_experience(bullets)
    resume = _minimal_resume(experiences=[exp])
    analysis = _make_analysis(keywords=["team"])

    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert result.scores.repetition_count >= 1
    assert any("led the team to deliver" in w for w in result.warnings)


def test_lint_with_unicode_text():
    """Resume with accented and CJK characters → no crash, all checks complete."""
    unicode_summary = "Développeur expert avec compétences en réseaux et systèmes distribués."
    bullets = [
        _make_bullet("Amélioré les systèmes de performance par 30%."),
        _make_bullet("Dirigé une équipe de développeurs expérimentés."),
    ]
    exp = _make_experience(bullets)
    resume = _minimal_resume(
        summary={"text": unicode_summary, "atom_ids": [_uuid()]},
        experiences=[exp],
    )
    analysis = _make_analysis(keywords=["systèmes", "développeur"])

    # Must not raise any exception
    result = lint_outputs(resume, _minimal_cover_letter(), analysis)

    assert isinstance(result.pass_, bool)
    assert isinstance(result.scores.keyword_coverage, float)
    assert isinstance(result.scores.readability_grade, float)


def test_readability_with_very_short_text():
    """Cover letter with 5-word body → readability grade computed without crash."""
    short_text = "Hello world this is short"  # 5 words, no terminal punctuation
    cover_letter = _minimal_cover_letter(
        body_paragraphs=[
            {"text": short_text, "atom_ids": [_uuid()]},
            {"text": short_text, "atom_ids": [_uuid()]},
        ]
    )
    resume = _minimal_resume()
    analysis = _make_analysis(keywords=["Python"])

    result = lint_outputs(resume, cover_letter, analysis)

    assert isinstance(result.scores.readability_grade, float)
    assert result.scores.readability_grade >= 0.0


def test_readability_with_single_sentence():
    """Cover letter with a single sentence body → grade computed without error."""
    single_sentence = "I built scalable cloud systems and led engineering teams to great success."
    cover_letter = _minimal_cover_letter(
        body_paragraphs=[
            {"text": single_sentence, "atom_ids": [_uuid()]},
            {"text": single_sentence, "atom_ids": [_uuid()]},
        ]
    )
    resume = _minimal_resume()
    analysis = _make_analysis(keywords=["Python"])

    result = lint_outputs(resume, cover_letter, analysis)

    assert isinstance(result.scores.readability_grade, float)
    assert result.scores.readability_grade >= 0.0
