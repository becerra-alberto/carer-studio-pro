"""Unit tests for pipeline/quality_gate.py (Stories 4.2 and 4.4)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest
from pydantic import ValidationError

from pipeline.models.lint import LintResult, LintScores
from pipeline.models.quality import BulletQualityScore, QualityGateResult
from pipeline.quality_gate import (
    DEFAULT_THRESHOLD,
    EVALUATOR_PROMPT,
    FAILING_SCORE_THRESHOLD,
    REPAIR_PROMPT,
    evaluate_quality,
    repair_quality,
    run_quality_gate_step,
)

# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------

PROMPTS_DIR = Path(__file__).resolve().parent.parent.parent / "prompts"


def _mock_provider(response: str | list | dict) -> MagicMock:
    """Build a mock IntelligenceProvider that returns *response* from invoke()."""
    provider = MagicMock()
    provider.provider_name = "mock_provider"
    provider.model = "test-model"
    if isinstance(response, (list, dict)):
        provider.invoke.return_value = json.dumps(response)
    else:
        provider.invoke.return_value = response
    provider.health_check.return_value = True
    return provider


def _make_bullet_score(
    location: str,
    overall: float,
    issues: list[str] | None = None,
    revision_instruction: str | None = None,
) -> BulletQualityScore:
    return BulletQualityScore(
        location=location,
        technical_depth=overall,
        commercial_relevance=overall,
        seniority_signal=overall,
        evidence_quality=overall,
        clarity=overall,
        overall=overall,
        issues=issues or [],
        revision_instruction=revision_instruction,
    )


# Minimal valid resume JSON for testing
FIXTURE_RESUME = {
    "header": {
        "name": "Jane Doe",
        "email": "jane@example.com",
    },
    "summary": {
        "text": "Experienced engineer with Python expertise.",
        "atom_ids": ["atom-001"],
    },
    "experiences": [
        {
            "company": "Acme Corp",
            "title": "Senior Engineer",
            "start_date": "Jan 2020",
            "end_date": "Present",
            "location": "Remote",
            "bullets": [
                {
                    "text": "Led Kubernetes migration reducing deploy time by 40%.",
                    "atom_ids": ["atom-001"],
                    "keywords_covered": ["Kubernetes"],
                },
                {
                    "text": "Helped with backend systems.",
                    "atom_ids": ["atom-002"],
                    "keywords_covered": [],
                },
            ],
        }
    ],
    "skills": {
        "atom_ids": ["atom-001"],
        "categories": [{"category": "Languages", "skills": ["Python"]}],
    },
    "education": [],
}

FIXTURE_COVER_LETTER = {
    "recipient": {"name": "Hiring Manager", "title": "", "company": "Acme"},
    "opening": {"text": "I am excited to apply.", "atom_ids": ["atom-001"]},
    "body_paragraphs": [
        {"text": "I led migrations.", "atom_ids": ["atom-001"], "must_haves_addressed": ["Kubernetes"]},
        {"text": "I have Python skills.", "atom_ids": ["atom-002"], "must_haves_addressed": ["Python"]},
    ],
    "closing": {"text": "Thank you.", "atom_ids": ["atom-001"]},
}

FIXTURE_ANALYSIS = {
    "job_title": "Senior Software Engineer",
    "company": "Acme Corp",
    "must_haves": ["Kubernetes", "Python"],
    "nice_to_haves": ["Docker"],
}

# Two-bullet evaluator response used by multiple tests
VALID_EVALUATOR_RESPONSE = [
    {
        "location": "experience[0].bullets[0]",
        "technical_depth": 4.0,
        "commercial_relevance": 4.0,
        "seniority_signal": 4.0,
        "evidence_quality": 4.0,
        "clarity": 4.0,
        "overall": 4.0,
        "issues": [],
        "revision_instruction": None,
    },
    {
        "location": "experience[0].bullets[1]",
        "technical_depth": 1.5,
        "commercial_relevance": 1.0,
        "seniority_signal": 1.0,
        "evidence_quality": 1.0,
        "clarity": 2.0,
        "overall": 1.3,
        "issues": ["task_only_no_outcome", "vague_action_verb"],
        "revision_instruction": "Describe the outcome achieved, not just the task performed.",
    },
]


# ---------------------------------------------------------------------------
# AC1 — evaluate_quality returns valid QualityGateResult
# ---------------------------------------------------------------------------


class TestEvaluateQuality:
    def test_returns_quality_gate_result(self):
        """AC1: evaluate_quality returns a QualityGateResult."""
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
        )
        assert isinstance(result, QualityGateResult)

    def test_bullet_scores_populated(self):
        """AC1: bullet_scores has one entry per bullet in the evaluator response."""
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
        )
        assert len(result.bullet_scores) == 2
        assert result.bullet_scores[0].location == "experience[0].bullets[0]"
        assert result.bullet_scores[1].location == "experience[0].bullets[1]"

    def test_overall_score_computed(self):
        """AC1: overall_score is the mean of per-bullet overall scores."""
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
        )
        expected = (4.0 + 1.3) / 2
        assert abs(result.overall_score - expected) < 1e-6

    def test_quality_pass_verdict_correct(self):
        """AC1: quality_pass reflects the threshold verdict."""
        # 1/2 bullets fail = 50% > 30% threshold → False
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
        )
        assert result.quality_pass is False

    def test_quality_provider_name_in_result(self):
        """AC8: quality_provider reflects the provider used."""
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        provider.provider_name = "claude_subprocess"
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
        )
        assert result.quality_provider == "claude_subprocess"


# ---------------------------------------------------------------------------
# AC2 — Weak bullets flagged
# ---------------------------------------------------------------------------


class TestWeakBulletsFlagged:
    def test_weak_bullet_low_score_and_issues(self):
        """AC2: Task-only bullets have overall < 3.0, non-empty issues, and revision_instruction."""
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
        )
        weak = result.bullet_scores[1]
        assert weak.overall < 3.0
        assert len(weak.issues) > 0
        assert weak.revision_instruction is not None and weak.revision_instruction != ""


# ---------------------------------------------------------------------------
# AC3 — Strong bullets pass cleanly
# ---------------------------------------------------------------------------


class TestStrongBulletsPass:
    def test_strong_bullet_high_score_empty_issues(self):
        """AC3: Well-crafted bullets have overall > 3.0 and empty issues."""
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
        )
        strong = result.bullet_scores[0]
        assert strong.overall > 3.0
        assert strong.issues == []


# ---------------------------------------------------------------------------
# Threshold boundary tests
# ---------------------------------------------------------------------------


class TestThresholdBoundary:
    def _build_response(self, n_total: int, n_failing: int) -> list[dict]:
        """Build a response with n_failing bullets at 2.0 and the rest at 4.0."""
        result = []
        for i in range(n_total):
            score = 2.0 if i < n_failing else 4.0
            result.append({
                "location": f"experience[0].bullets[{i}]",
                "technical_depth": score,
                "commercial_relevance": score,
                "seniority_signal": score,
                "evidence_quality": score,
                "clarity": score,
                "overall": score,
                "issues": ["task_only_no_outcome"] if score < 3.0 else [],
                "revision_instruction": "Fix it." if score < 3.0 else None,
            })
        return result

    def test_3_of_10_failing_pass_at_30_percent_threshold(self):
        """3/10 failing = 30% ≤ 30% → quality_pass=True."""
        response = self._build_response(10, 3)
        provider = _mock_provider(response)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
            threshold=0.30,
        )
        assert result.quality_pass is True

    def test_5_of_10_failing_fail_at_30_percent_threshold(self):
        """5/10 failing = 50% > 30% → quality_pass=False."""
        response = self._build_response(10, 5)
        provider = _mock_provider(response)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
            threshold=0.30,
        )
        assert result.quality_pass is False


# ---------------------------------------------------------------------------
# AC4 — repair_quality returns improved bullets
# ---------------------------------------------------------------------------


class TestRepairQuality:
    def test_returns_positionally_matched_strings(self):
        """AC4: repair_quality returns list of strings, one per input."""
        failing = [
            _make_bullet_score(
                "experience[0].bullets[1]",
                2.0,
                issues=["task_only_no_outcome"],
                revision_instruction="Add outcome.",
            ),
            _make_bullet_score(
                "experience[0].bullets[2]",
                1.5,
                issues=["vague_action_verb"],
                revision_instruction="Use a stronger verb.",
            ),
        ]
        repaired_strings = [
            "Reduced deploy time by 40% by migrating to Kubernetes.",
            "Designed event-driven system handling 50K events per second.",
        ]
        provider = _mock_provider(repaired_strings)
        result = repair_quality(failing, provider=provider)
        assert result == repaired_strings
        assert len(result) == 2
        assert all(isinstance(s, str) for s in result)

    def test_empty_input_returns_empty_list(self):
        """repair_quality with no bullets returns empty list without calling provider."""
        provider = _mock_provider([])
        result = repair_quality([], provider=provider)
        assert result == []
        provider.invoke.assert_not_called()

    def test_positional_matching_preserved(self):
        """Output strings are positionally matched to input bullets."""
        failing = [
            _make_bullet_score("experience[0].bullets[0]", 2.0, revision_instruction="Fix A."),
            _make_bullet_score("experience[0].bullets[1]", 1.5, revision_instruction="Fix B."),
            _make_bullet_score("experience[1].bullets[0]", 2.5, revision_instruction="Fix C."),
        ]
        repairs = ["Bullet A improved.", "Bullet B improved.", "Bullet C improved."]
        provider = _mock_provider(repairs)
        result = repair_quality(failing, provider=provider)
        assert result[0] == "Bullet A improved."
        assert result[1] == "Bullet B improved."
        assert result[2] == "Bullet C improved."


# ---------------------------------------------------------------------------
# AC7 — Fail-closed on invalid LLM output
# ---------------------------------------------------------------------------


class TestFailClosed:
    def test_garbage_response_returns_failing_result(self):
        """AC7: Unparseable LLM output returns quality_pass=False with error in quality_failures."""
        provider = _mock_provider("not valid json !!!")
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
        )
        assert result.quality_pass is False
        assert len(result.quality_failures) > 0
        assert any("parse" in f.lower() or "validation" in f.lower() or "json" in f.lower()
                   for f in result.quality_failures)

    def test_non_array_json_returns_failing_result(self):
        """Non-array JSON (e.g. object instead of array) returns failing result."""
        provider = _mock_provider({"error": "unexpected object"})
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
        )
        assert result.quality_pass is False
        assert len(result.quality_failures) > 0

    def test_array_with_invalid_entry_returns_failing_result(self):
        """Array with an entry missing required fields returns failing result."""
        bad_response = [
            {"location": "experience[0].bullets[0]"}  # missing all score fields
        ]
        provider = _mock_provider(bad_response)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
        )
        assert result.quality_pass is False
        assert len(result.quality_failures) > 0

    def test_provider_invoke_error_returns_failing_result(self):
        """Provider RuntimeError returns failing QualityGateResult."""
        provider = MagicMock()
        provider.provider_name = "mock_provider"
        provider.invoke.side_effect = RuntimeError("provider offline")
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            provider=provider,
        )
        assert result.quality_pass is False
        assert len(result.quality_failures) > 0
        assert "offline" in result.quality_failures[0].lower() or "provider" in result.quality_failures[0].lower()


# ---------------------------------------------------------------------------
# AC8 — Provider resolved from registry
# ---------------------------------------------------------------------------


class TestProviderRegistryResolution:
    def test_evaluate_quality_resolves_stage_quality_gate(self):
        """AC8: When no provider given, evaluate_quality calls registry with 'quality_gate'."""
        mock_provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        mock_registry = MagicMock()
        mock_registry.get_provider.return_value = mock_provider

        with patch("pipeline.intelligence.registry.get_registry", return_value=mock_registry):
            result = evaluate_quality(
                FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
                # provider not passed — should resolve from registry
            )

        mock_registry.get_provider.assert_called_once_with("quality_gate")
        assert result.quality_provider == "mock_provider"

    def test_repair_quality_resolves_stage_quality_gate(self):
        """AC8: When no provider given, repair_quality calls registry with 'quality_gate'."""
        mock_provider = _mock_provider(["Improved bullet text."])
        mock_registry = MagicMock()
        mock_registry.get_provider.return_value = mock_provider

        failing = [
            _make_bullet_score(
                "experience[0].bullets[0]",
                2.0,
                revision_instruction="Fix it.",
            )
        ]

        with patch("pipeline.intelligence.registry.get_registry", return_value=mock_registry):
            result = repair_quality(failing)

        mock_registry.get_provider.assert_called_once_with("quality_gate")
        assert result == ["Improved bullet text."]


# ---------------------------------------------------------------------------
# Prompt loading tests
# ---------------------------------------------------------------------------


class TestPromptLoading:
    def test_evaluator_prompt_exists(self):
        """AC5: quality_evaluator_v1.md exists in prompts/."""
        prompt_path = PROMPTS_DIR / EVALUATOR_PROMPT
        assert prompt_path.is_file(), f"Missing prompt file: {prompt_path}"

    def test_repair_prompt_exists(self):
        """AC6: quality_repair_v1.md exists in prompts/."""
        prompt_path = PROMPTS_DIR / REPAIR_PROMPT
        assert prompt_path.is_file(), f"Missing prompt file: {prompt_path}"

    def test_evaluator_prompt_has_frontmatter(self):
        """AC5: Evaluator prompt has YAML frontmatter with required fields."""
        content = (PROMPTS_DIR / EVALUATOR_PROMPT).read_text(encoding="utf-8")
        assert content.startswith("---\n"), "Frontmatter must start with ---"
        assert "purpose:" in content
        assert "version:" in content
        assert "date:" in content
        assert "input_variables:" in content
        assert "output_schema:" in content

    def test_repair_prompt_has_frontmatter(self):
        """AC6: Repair prompt has YAML frontmatter with required fields."""
        content = (PROMPTS_DIR / REPAIR_PROMPT).read_text(encoding="utf-8")
        assert content.startswith("---\n"), "Frontmatter must start with ---"
        assert "purpose:" in content
        assert "version:" in content
        assert "date:" in content
        assert "input_variables:" in content
        assert "output_schema:" in content

    def test_evaluator_prompt_has_interpolation_variables(self):
        """AC5: Evaluator prompt body uses the required interpolation variables."""
        content = (PROMPTS_DIR / EVALUATOR_PROMPT).read_text(encoding="utf-8")
        assert "{{resume_json}}" in content
        assert "{{cover_letter_json}}" in content
        assert "{{analysis_json}}" in content
        assert "{{enriched_atoms_json}}" in content

    def test_repair_prompt_has_interpolation_variable(self):
        """AC6: Repair prompt body uses the flagged_bullets_json variable."""
        content = (PROMPTS_DIR / REPAIR_PROMPT).read_text(encoding="utf-8")
        assert "{{flagged_bullets_json}}" in content

    def test_evaluate_quality_uses_evaluator_prompt(self):
        """evaluate_quality loads prompts/quality_evaluator_v1.md."""
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        with patch("pipeline.quality_gate.load_prompt", wraps=__import__(
            "pipeline.llm", fromlist=["load_prompt"]
        ).load_prompt) as mock_load:
            evaluate_quality(
                FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
                provider=provider,
            )
        mock_load.assert_called_once_with(EVALUATOR_PROMPT)

    def test_repair_quality_uses_repair_prompt(self):
        """repair_quality loads prompts/quality_repair_v1.md."""
        failing = [
            _make_bullet_score("experience[0].bullets[0]", 2.0, revision_instruction="Fix.")
        ]
        provider = _mock_provider(["Fixed bullet."])
        with patch("pipeline.quality_gate.load_prompt", wraps=__import__(
            "pipeline.llm", fromlist=["load_prompt"]
        ).load_prompt) as mock_load:
            repair_quality(failing, provider=provider)
        mock_load.assert_called_once_with(REPAIR_PROMPT)


# ---------------------------------------------------------------------------
# enriched_atoms=None path
# ---------------------------------------------------------------------------


class TestNullEnrichedAtoms:
    def test_evaluate_quality_runs_without_enriched_atoms(self):
        """When enriched_atoms is None, evaluate_quality still runs successfully."""
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            enriched_atoms=None,
            provider=provider,
        )
        assert isinstance(result, QualityGateResult)
        assert len(result.bullet_scores) == 2

    def test_evaluate_quality_runs_with_empty_enriched_atoms(self):
        """When enriched_atoms is empty list, evaluate_quality still runs."""
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            enriched_atoms=[],
            provider=provider,
        )
        assert isinstance(result, QualityGateResult)


# ---------------------------------------------------------------------------
# Story 4.4 — Model validation tests (pipeline/models/quality.py)
# ---------------------------------------------------------------------------


class TestModelValidation:
    """AC: BulletQualityScore and QualityGateResult construction and validation."""

    def test_bullet_quality_score_valid(self):
        """Construct BulletQualityScore with valid data; all fields accessible."""
        score = BulletQualityScore(
            location="experience[0].bullets[0]",
            technical_depth=4.0,
            commercial_relevance=3.5,
            seniority_signal=4.5,
            evidence_quality=4.0,
            clarity=4.2,
            overall=4.0,
            issues=[],
            revision_instruction=None,
        )
        assert score.location == "experience[0].bullets[0]"
        assert score.technical_depth == 4.0
        assert score.overall == 4.0
        assert score.issues == []
        assert score.revision_instruction is None

    def test_bullet_quality_score_out_of_range(self):
        """Score of 6.0 raises ValidationError (max is 5.0)."""
        with pytest.raises(ValidationError):
            BulletQualityScore(
                location="experience[0].bullets[0]",
                technical_depth=6.0,
                commercial_relevance=3.0,
                seniority_signal=3.0,
                evidence_quality=3.0,
                clarity=3.0,
                overall=6.0,
            )

    def test_bullet_quality_score_negative(self):
        """Score of -1.0 raises ValidationError (min is 0.0)."""
        with pytest.raises(ValidationError):
            BulletQualityScore(
                location="experience[0].bullets[0]",
                technical_depth=-1.0,
                commercial_relevance=3.0,
                seniority_signal=3.0,
                evidence_quality=3.0,
                clarity=3.0,
                overall=-1.0,
            )

    def test_quality_gate_result_round_trip(self):
        """JSON serialize and deserialize QualityGateResult; assert equality."""
        original = QualityGateResult(
            quality_pass=True,
            quality_provider="mock_provider",
            overall_score=4.0,
            bullet_scores=[
                BulletQualityScore(
                    location="experience[0].bullets[0]",
                    technical_depth=4.0,
                    commercial_relevance=4.0,
                    seniority_signal=4.0,
                    evidence_quality=4.0,
                    clarity=4.0,
                    overall=4.0,
                )
            ],
            quality_failures=[],
            quality_warnings=[],
        )
        json_str = original.model_dump_json()
        restored = QualityGateResult.model_validate_json(json_str)
        assert restored.quality_pass == original.quality_pass
        assert restored.quality_provider == original.quality_provider
        assert restored.overall_score == original.overall_score
        assert len(restored.bullet_scores) == 1
        assert restored.bullet_scores[0].location == "experience[0].bullets[0]"

    def test_revision_instruction_none_for_passing(self):
        """A passing bullet has revision_instruction=None."""
        score = BulletQualityScore(
            location="experience[0].bullets[0]",
            technical_depth=4.5,
            commercial_relevance=4.5,
            seniority_signal=4.5,
            evidence_quality=4.5,
            clarity=4.5,
            overall=4.5,
            issues=[],
            revision_instruction=None,
        )
        assert score.revision_instruction is None


# ---------------------------------------------------------------------------
# Story 4.4 — Evaluator tests (specific named tests from spec)
# ---------------------------------------------------------------------------


class TestEvaluatorNamedTests:
    """Named evaluator tests from the Story 4.4 test spec."""

    def test_evaluate_quality_weak_bullets(self):
        """Mock provider returns weak scores; assert quality_pass=False, correct issue count."""
        weak_response = [
            {
                "location": f"experience[0].bullets[{i}]",
                "technical_depth": 1.5,
                "commercial_relevance": 1.0,
                "seniority_signal": 1.0,
                "evidence_quality": 1.0,
                "clarity": 1.5,
                "overall": 1.2,
                "issues": ["task_only_no_outcome", "vague_action_verb"],
                "revision_instruction": "Describe outcome achieved.",
            }
            for i in range(5)
        ]
        provider = _mock_provider(weak_response)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS, provider=provider
        )
        assert result.quality_pass is False
        assert all(len(b.issues) > 0 for b in result.bullet_scores)

    def test_evaluate_quality_strong_bullets(self):
        """Mock provider returns strong scores; assert quality_pass=True, zero issues."""
        strong_response = [
            {
                "location": f"experience[0].bullets[{i}]",
                "technical_depth": 4.5,
                "commercial_relevance": 4.5,
                "seniority_signal": 4.5,
                "evidence_quality": 4.5,
                "clarity": 4.5,
                "overall": 4.5,
                "issues": [],
                "revision_instruction": None,
            }
            for i in range(5)
        ]
        provider = _mock_provider(strong_response)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS, provider=provider
        )
        assert result.quality_pass is True
        assert all(len(b.issues) == 0 for b in result.bullet_scores)

    def test_evaluate_quality_invalid_llm_output(self):
        """Mock provider returns garbage; quality_pass=False, quality_failures non-empty."""
        provider = _mock_provider("not json at all !!!")
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS, provider=provider
        )
        assert result.quality_pass is False
        assert len(result.quality_failures) > 0

    def test_evaluate_quality_without_enriched_atoms(self):
        """Pass None for enriched_atoms; evaluator still returns valid result."""
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS,
            enriched_atoms=None,
            provider=provider,
        )
        assert isinstance(result, QualityGateResult)
        assert len(result.bullet_scores) == 2

    def test_evaluate_quality_provider_recorded(self):
        """quality_provider in result matches mock provider name."""
        provider = _mock_provider(VALID_EVALUATOR_RESPONSE)
        provider.provider_name = "test_mock_provider"
        result = evaluate_quality(
            FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS, provider=provider
        )
        assert result.quality_provider == "test_mock_provider"


# ---------------------------------------------------------------------------
# Story 4.4 — Repair tests (specific named tests from spec)
# ---------------------------------------------------------------------------


class TestRepairNamedTests:
    """Named repair tests from the Story 4.4 test spec."""

    def test_repair_quality_returns_improved_bullets(self):
        """Mock provider returns repair JSON; list length matches input, strings non-empty."""
        failing = [
            _make_bullet_score(
                "experience[0].bullets[0]",
                2.0,
                issues=["task_only_no_outcome"],
                revision_instruction="Add measurable outcome.",
            ),
            _make_bullet_score(
                "experience[0].bullets[1]",
                1.5,
                issues=["vague_action_verb"],
                revision_instruction="Use a stronger action verb.",
            ),
        ]
        repaired = [
            "Reduced deployment time by 40% by migrating to Kubernetes.",
            "Designed event-driven architecture handling 50K events/second.",
        ]
        provider = _mock_provider(repaired)
        result = repair_quality(failing, provider=provider)
        assert len(result) == len(failing)
        assert all(isinstance(s, str) and s.strip() for s in result)

    def test_repair_quality_positional_match(self):
        """Output[i] corresponds to input[i] (positional matching)."""
        failing = [
            _make_bullet_score(
                f"experience[0].bullets[{i}]",
                2.0,
                revision_instruction=f"Fix bullet {i}.",
            )
            for i in range(3)
        ]
        repaired = [f"Improved bullet {i}." for i in range(3)]
        provider = _mock_provider(repaired)
        result = repair_quality(failing, provider=provider)
        for i in range(3):
            assert result[i] == repaired[i]


# ---------------------------------------------------------------------------
# Story 4.4 — Gate logic tests (wiring from Story 4.3)
# ---------------------------------------------------------------------------


def _make_lint_result(pass_: bool = True, failures: list[str] | None = None) -> LintResult:
    """Build a minimal valid LintResult for gate logic tests."""
    effective_failures = failures or []
    return LintResult(
        **{
            "pass": pass_ and not effective_failures,
            "scores": LintScores(
                keyword_coverage=0.9,
                quantification_rate=0.8,
                repetition_count=0,
                estimated_resume_pages=1.0,
                estimated_cover_letter_pages=0.8,
                readability_grade=10.0,
            ),
            "failures": effective_failures,
        }
    )


def _make_passing_quality_result() -> QualityGateResult:
    """Build a QualityGateResult that passes (all bullets above threshold)."""
    return QualityGateResult(
        quality_pass=True,
        quality_provider="mock_provider",
        overall_score=4.2,
        bullet_scores=[
            _make_bullet_score("experience[0].bullets[0]", 4.2),
            _make_bullet_score("experience[0].bullets[1]", 4.0),
        ],
        quality_failures=[],
        quality_warnings=[],
    )


def _make_failing_quality_result() -> QualityGateResult:
    """Build a QualityGateResult that fails (bullets below threshold)."""
    return QualityGateResult(
        quality_pass=False,
        quality_provider="mock_provider",
        overall_score=2.0,
        bullet_scores=[
            _make_bullet_score(
                "experience[0].bullets[0]",
                2.0,
                issues=["task_only_no_outcome"],
                revision_instruction="Add outcome.",
            ),
            _make_bullet_score(
                "experience[0].bullets[1]",
                1.5,
                issues=["vague_action_verb"],
                revision_instruction="Use stronger verb.",
            ),
        ],
        quality_failures=["Quality failure: 2/2 bullets below 3.0 (100.0%)"],
        quality_warnings=["experience[0].bullets[0]: overall=2.0 — task_only_no_outcome"],
    )


class TestGateLogic:
    """AC3 & AC4: Gate logic — repair triggering and skip flag (Story 4.3 wiring)."""

    def test_quality_gate_pass_no_repair(self):
        """Passing quality result; repair_quality not called."""
        lint_result = _make_lint_result()
        passing_result = _make_passing_quality_result()

        with (
            patch(
                "pipeline.quality_gate.evaluate_quality",
                return_value=passing_result,
            ) as mock_eval,
            patch("pipeline.quality_gate.repair_quality") as mock_repair,
        ):
            updated = run_quality_gate_step(
                FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS, lint_result,
                provider=_mock_provider([]),
            )

        mock_eval.assert_called_once()
        mock_repair.assert_not_called()
        assert updated.quality_pass is True

    def test_quality_gate_fail_triggers_repair(self):
        """Failing quality result; repair_quality called once, then second evaluation."""
        lint_result = _make_lint_result()
        failing_result = _make_failing_quality_result()
        passing_result = _make_passing_quality_result()
        repair_output = ["Improved bullet A.", "Improved bullet B."]

        with (
            patch(
                "pipeline.quality_gate.evaluate_quality",
                side_effect=[failing_result, passing_result],
            ) as mock_eval,
            patch(
                "pipeline.quality_gate.repair_quality",
                return_value=repair_output,
            ) as mock_repair,
        ):
            updated = run_quality_gate_step(
                FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS, lint_result,
                provider=_mock_provider([]),
            )

        assert mock_eval.call_count == 2
        mock_repair.assert_called_once()
        assert updated.quality_pass is True

    def test_quality_gate_fail_after_repair_proceeds(self):
        """Both evaluations fail; pipeline proceeds with failures in lint result."""
        lint_result = _make_lint_result()
        failing_result = _make_failing_quality_result()
        repair_output = ["Partially improved bullet A.", "Partially improved bullet B."]

        with (
            patch(
                "pipeline.quality_gate.evaluate_quality",
                side_effect=[failing_result, failing_result],
            ) as mock_eval,
            patch(
                "pipeline.quality_gate.repair_quality",
                return_value=repair_output,
            ) as mock_repair,
        ):
            updated = run_quality_gate_step(
                FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS, lint_result,
                provider=_mock_provider([]),
            )

        assert mock_eval.call_count == 2
        mock_repair.assert_called_once()
        # Pipeline proceeds with quality failures visible
        assert updated.quality_pass is False
        assert len(updated.quality_failures) > 0

    def test_skip_quality_gate_flag(self):
        """Skip flag set; evaluate_quality never called, quality fields None."""
        lint_result = _make_lint_result()

        with patch("pipeline.quality_gate.evaluate_quality") as mock_eval:
            updated = run_quality_gate_step(
                FIXTURE_RESUME, FIXTURE_COVER_LETTER, FIXTURE_ANALYSIS, lint_result,
                skip=True,
                provider=_mock_provider([]),
            )

        mock_eval.assert_not_called()
        assert updated.quality_pass is None
        assert updated.quality_scores is None
        assert updated.quality_failures is None
        assert updated.quality_warnings is None
        assert updated.quality_provider is None
        assert updated.overall_quality_score is None


# ---------------------------------------------------------------------------
# Story 4.4 — Threshold tests
# ---------------------------------------------------------------------------


class TestThresholdConfiguration:
    """AC6: Threshold configuration affects the quality verdict."""

    def _build_quality_result_with_failures(
        self, n_total: int, n_failing: int
    ) -> QualityGateResult:
        """Build a QualityGateResult with n_failing bullets below 3.0."""
        bullet_scores = []
        for i in range(n_total):
            score = 2.0 if i < n_failing else 4.0
            bullet_scores.append(
                BulletQualityScore(
                    location=f"experience[0].bullets[{i}]",
                    technical_depth=score,
                    commercial_relevance=score,
                    seniority_signal=score,
                    evidence_quality=score,
                    clarity=score,
                    overall=score,
                    issues=["task_only_no_outcome"] if score < 3.0 else [],
                    revision_instruction="Fix it." if score < 3.0 else None,
                )
            )
        # Use is_passing to compute quality_pass for documentation; construct manually
        overall = sum(b.overall for b in bullet_scores) / len(bullet_scores)
        return QualityGateResult(
            quality_pass=False,  # placeholder; test uses is_passing() directly
            quality_provider="mock_provider",
            overall_score=overall,
            bullet_scores=bullet_scores,
            quality_failures=[],
            quality_warnings=[],
        )

    def test_threshold_30_percent_4_of_10_fails(self):
        """AC6: 4/10 bullets fail (40% > 30% threshold) → quality_pass=False."""
        result = self._build_quality_result_with_failures(n_total=10, n_failing=4)
        # 40% failure rate exceeds 30% threshold
        assert result.is_passing(failure_threshold=0.30) is False

    def test_threshold_50_percent_4_of_10_passes(self):
        """AC6: 4/10 bullets fail (40% ≤ 50% threshold) → quality_pass=True."""
        result = self._build_quality_result_with_failures(n_total=10, n_failing=4)
        # 40% failure rate is within 50% threshold
        assert result.is_passing(failure_threshold=0.50) is True

    def test_threshold_0_percent_always_fails(self):
        """Any bullet below 3.0 fails when threshold is 0%."""
        result = self._build_quality_result_with_failures(n_total=10, n_failing=1)
        # Even 1/10 (10%) exceeds 0% threshold
        assert result.is_passing(failure_threshold=0.0) is False

    def test_threshold_100_percent_always_passes(self):
        """All bullets below 3.0 still passes when threshold is 100%."""
        result = self._build_quality_result_with_failures(n_total=5, n_failing=5)
        # 100% failure rate ≤ 100% threshold
        assert result.is_passing(failure_threshold=1.0) is True

    def test_threshold_boundary_exact_match_passes(self):
        """Exactly at the threshold boundary passes (rate <= threshold)."""
        result = self._build_quality_result_with_failures(n_total=10, n_failing=3)
        # 3/10 = 30.0% == 30% threshold → passes (<=)
        assert result.is_passing(failure_threshold=0.30) is True


# ---------------------------------------------------------------------------
# Story 4.4 — Merge tests (pipeline/models/lint.py)
# ---------------------------------------------------------------------------


class TestLintResultMerge:
    """AC5: LintResult with quality fields — merged_pass and serialization."""

    def _base_lint(self, pass_: bool = True) -> LintResult:
        return LintResult(
            **{
                "pass": pass_,
                "scores": LintScores(
                    keyword_coverage=0.9,
                    quantification_rate=0.8,
                    repetition_count=0,
                    estimated_resume_pages=1.0,
                    estimated_cover_letter_pages=0.8,
                    readability_grade=10.0,
                ),
                "failures": [] if pass_ else ["keyword coverage below threshold"],
            }
        )

    def test_merged_pass_both_true(self):
        """pass_=True, quality_pass=True → merged_pass=True."""
        lint = self._base_lint(pass_=True)
        lint = lint.model_copy(update={"quality_pass": True})
        assert lint.merged_pass is True

    def test_merged_pass_structural_fail(self):
        """pass_=False, quality_pass=True → merged_pass=False."""
        lint = LintResult(
            **{
                "pass": False,
                "scores": LintScores(
                    keyword_coverage=0.5,
                    quantification_rate=0.8,
                    repetition_count=0,
                    estimated_resume_pages=1.0,
                    estimated_cover_letter_pages=0.8,
                    readability_grade=10.0,
                ),
                "failures": ["keyword coverage below threshold"],
                "quality_pass": True,
            }
        )
        assert lint.merged_pass is False

    def test_merged_pass_quality_fail(self):
        """pass_=True, quality_pass=False → merged_pass=False."""
        lint = self._base_lint(pass_=True)
        lint = lint.model_copy(update={"quality_pass": False})
        assert lint.merged_pass is False

    def test_merged_pass_quality_none(self):
        """pass_=True, quality_pass=None (gate skipped) → merged_pass=True."""
        lint = self._base_lint(pass_=True)
        assert lint.quality_pass is None
        assert lint.merged_pass is True

    def test_lint_result_serialization_contains_quality_fields(self):
        """AC5: Serialized LintResult JSON contains both structural and quality fields."""
        bullet = BulletQualityScore(
            location="experience[0].bullets[0]",
            technical_depth=4.0,
            commercial_relevance=4.0,
            seniority_signal=4.0,
            evidence_quality=4.0,
            clarity=4.0,
            overall=4.0,
            issues=[],
            revision_instruction=None,
        )
        lint = self._base_lint(pass_=True)
        lint = lint.model_copy(
            update={
                "quality_pass": True,
                "quality_scores": [bullet],
                "quality_failures": [],
                "quality_warnings": ["minor style warning"],
                "quality_provider": "claude_subprocess",
                "overall_quality_score": 4.0,
            }
        )
        data = lint.model_dump(by_alias=True)

        # Structural fields
        assert "pass" in data
        assert "scores" in data
        assert "failures" in data
        assert "warnings" in data
        assert "fix_suggestions" in data

        # Quality fields
        assert "quality_pass" in data
        assert "quality_scores" in data
        assert "quality_failures" in data
        assert "quality_warnings" in data
        assert "quality_provider" in data
        assert "overall_quality_score" in data

        assert data["quality_pass"] is True
        assert data["quality_provider"] == "claude_subprocess"
        assert data["overall_quality_score"] == 4.0
        assert len(data["quality_scores"]) == 1

    def test_lint_result_quality_fields_default_none(self):
        """LintResult created without quality fields has all quality fields as None."""
        lint = self._base_lint(pass_=True)
        assert lint.quality_pass is None
        assert lint.quality_scores is None
        assert lint.quality_failures is None
        assert lint.quality_warnings is None
        assert lint.quality_provider is None
        assert lint.overall_quality_score is None
