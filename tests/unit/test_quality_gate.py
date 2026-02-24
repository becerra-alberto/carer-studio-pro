"""Unit tests for pipeline/quality_gate.py (Story 4.2)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from pipeline.models.quality import BulletQualityScore, QualityGateResult
from pipeline.quality_gate import (
    DEFAULT_THRESHOLD,
    EVALUATOR_PROMPT,
    REPAIR_PROMPT,
    evaluate_quality,
    repair_quality,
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
