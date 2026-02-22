"""Unit tests for the cover letter composer module (pipeline/composer.py).

Covers: valid composition, word-count validation failures, atom_ids validation,
minimum body paragraphs, must-haves cross-reference, case-insensitive matching,
and json_schema passthrough.
"""

from __future__ import annotations

import copy
import json
import pathlib
from typing import Any
from unittest.mock import patch, MagicMock

import pytest

from pipeline.composer import CompositionError, compose_cover_letter
from pipeline.models.composition import CoverLetterJSON

FIXTURES_DIR = pathlib.Path(__file__).parent.parent / "fixtures"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_fixture() -> dict[str, Any]:
    """Load the cover_letter_response.json fixture as a dict."""
    path = FIXTURES_DIR / "cover_letter_response.json"
    return json.loads(path.read_text())


def _valid_analysis(**overrides) -> dict[str, Any]:
    """Build a confirmed application_analysis dict for testing."""
    defaults = {
        "application_id": "app-uuid-001",
        "company": "PayCore",
        "job_title": "Senior Backend Engineer",
        "role_archetype": "engineering",
        "seniority_level": "senior",
        "must_haves": [
            "5+ years of backend engineering experience",
            "Proficiency in Python or Go",
            "Distributed systems and microservices architecture experience",
            "PostgreSQL database experience",
            "AWS cloud platform experience",
        ],
        "nice_to_haves": ["Kafka experience"],
        "keywords": ["Python", "PostgreSQL", "AWS", "distributed systems"],
        "rubric": {
            "keyword_coverage": 0.4,
            "domain_fit": 0.3,
            "impact": 0.2,
            "leadership": 0.1,
        },
        "company_context": "PayCore is a Series B fintech startup.",
        "role_summary": "Build and scale core payment infrastructure.",
    }
    defaults.update(overrides)
    return defaults


def _valid_atoms() -> list[dict[str, Any]]:
    """Return a minimal list of selected atom dicts for testing."""
    return [
        {
            "atom_id": "atom-uuid-001",
            "text_canonical": "Led migration of twelve microservices to Kubernetes cutting deploy time by 40%",
            "atom_type": "achievement",
            "domain_tags": ["cloud", "infrastructure"],
            "tool_tags": ["kubernetes", "docker"],
        },
        {
            "atom_id": "atom-uuid-002",
            "text_canonical": "Built Python payment API serving 10M requests daily with sub-50ms p99 latency",
            "atom_type": "achievement",
            "domain_tags": ["backend", "payments"],
            "tool_tags": ["python", "postgresql"],
        },
    ]


def _make_text(n_words: int) -> str:
    """Return a string with exactly n_words whitespace-delimited words."""
    return " ".join(["word"] * n_words)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestComposeCoverLetterValidResponse:
    def test_compose_cover_letter_valid_response(self):
        """Mock invoke to return fixture. Assert returns CoverLetterJSON with correct structure."""
        fixture = _load_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture):
            result = compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert isinstance(result, CoverLetterJSON)
        assert result.recipient.company == "PayCore"
        assert len(result.opening.atom_ids) >= 1
        assert len(result.body_paragraphs) >= 2
        for para in result.body_paragraphs:
            assert len(para.atom_ids) >= 1
        assert len(result.closing.atom_ids) >= 1
        # At least one body paragraph addresses a must-have
        all_addressed = [
            entry
            for para in result.body_paragraphs
            for entry in para.must_haves_addressed
        ]
        assert len(all_addressed) >= 1


class TestOpeningWordCount:
    def test_compose_cover_letter_opening_over_80_words(self):
        """Opening text with 85 words raises CompositionError with word-count error."""
        fixture = _load_fixture()
        fixture["opening"]["text"] = _make_text(85)

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "80" in str(exc_info.value)


class TestBodyParagraphWordCount:
    def test_compose_cover_letter_body_paragraph_over_100_words(self):
        """One body paragraph with 110 words raises CompositionError."""
        fixture = _load_fixture()
        fixture["body_paragraphs"][0]["text"] = _make_text(110)

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "100" in str(exc_info.value)


class TestClosingWordCount:
    def test_compose_cover_letter_closing_over_60_words(self):
        """Closing text with 65 words raises CompositionError with word-count error."""
        fixture = _load_fixture()
        fixture["closing"]["text"] = _make_text(65)

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "60" in str(exc_info.value)


class TestMinBodyParagraphs:
    def test_compose_cover_letter_only_one_body_paragraph(self):
        """Only 1 body paragraph raises CompositionError stating minimum 2 required."""
        fixture = _load_fixture()
        fixture["body_paragraphs"] = [fixture["body_paragraphs"][0]]

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        error_str = str(exc_info.value)
        assert "2" in error_str


class TestEmptyAtomIds:
    def test_compose_cover_letter_empty_atom_ids_on_opening(self):
        """Empty atom_ids on opening raises CompositionError."""
        fixture = _load_fixture()
        fixture["opening"]["atom_ids"] = []

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "atom_ids" in str(exc_info.value)

    def test_compose_cover_letter_empty_atom_ids_on_body(self):
        """Empty atom_ids on one body paragraph raises CompositionError."""
        fixture = _load_fixture()
        fixture["body_paragraphs"][0]["atom_ids"] = []

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "atom_ids" in str(exc_info.value)

    def test_compose_cover_letter_empty_atom_ids_on_closing(self):
        """Empty atom_ids on closing raises CompositionError."""
        fixture = _load_fixture()
        fixture["closing"]["atom_ids"] = []

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "atom_ids" in str(exc_info.value)


class TestMustHavesAddressed:
    def test_compose_cover_letter_no_must_haves_addressed(self):
        """No must_haves_addressed entries matching analysis must_haves raises CompositionError."""
        fixture = _load_fixture()
        for para in fixture["body_paragraphs"]:
            para["must_haves_addressed"] = []

        analysis = _valid_analysis(
            must_haves=["Python", "distributed systems", "team leadership"]
        )

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(analysis, _valid_atoms())

        error_str = str(exc_info.value)
        assert "must" in error_str.lower()

    def test_compose_cover_letter_must_haves_case_insensitive(self):
        """Case-insensitive must-haves matching: 'python' matches 'Python'."""
        fixture = _load_fixture()
        # Set only lowercase "python" in must_haves_addressed
        fixture["body_paragraphs"][0]["must_haves_addressed"] = ["python"]
        fixture["body_paragraphs"][1]["must_haves_addressed"] = []

        analysis = _valid_analysis(must_haves=["Python"])

        with patch("pipeline.composer.invoke", return_value=fixture):
            result = compose_cover_letter(analysis, _valid_atoms())

        assert isinstance(result, CoverLetterJSON)


class TestJsonSchema:
    def test_compose_cover_letter_passes_json_schema(self):
        """invoke is called with json_schema=CoverLetterJSON.model_json_schema()."""
        fixture = _load_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            compose_cover_letter(_valid_analysis(), _valid_atoms())

        mock_invoke.assert_called_once()
        call_kwargs = mock_invoke.call_args.kwargs
        assert "json_schema" in call_kwargs
        assert call_kwargs["json_schema"] == CoverLetterJSON.model_json_schema()


class TestCompositionErrorAttributes:
    def test_composition_error_carries_diagnostic_attributes(self):
        """CompositionError raised on validation failure carries raw_output, errors, prompt_version."""
        fixture = _load_fixture()
        fixture["opening"]["atom_ids"] = []  # triggers ValidationError

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        err = exc_info.value
        assert hasattr(err, "raw_output")
        assert hasattr(err, "errors")
        assert hasattr(err, "prompt_version")
        assert isinstance(err.raw_output, str)
        assert isinstance(err.errors, list)
        assert isinstance(err.prompt_version, str)
        assert len(err.errors) >= 1

    def test_composition_error_must_haves_carries_diagnostic(self):
        """CompositionError from must-haves check carries diagnostic attributes."""
        fixture = _load_fixture()
        for para in fixture["body_paragraphs"]:
            para["must_haves_addressed"] = []

        analysis = _valid_analysis(must_haves=["Python"])

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(analysis, _valid_atoms())

        err = exc_info.value
        assert isinstance(err.raw_output, str)
        assert len(err.errors) >= 1
        assert isinstance(err.prompt_version, str)


class TestNullMustHaves:
    def test_compose_cover_letter_empty_must_haves_in_analysis_skips_check(self):
        """If analysis has empty must_haves list, the cross-reference check is skipped."""
        fixture = _load_fixture()
        for para in fixture["body_paragraphs"]:
            para["must_haves_addressed"] = []

        analysis = _valid_analysis(must_haves=[])

        with patch("pipeline.composer.invoke", return_value=fixture):
            result = compose_cover_letter(analysis, _valid_atoms())

        assert isinstance(result, CoverLetterJSON)
