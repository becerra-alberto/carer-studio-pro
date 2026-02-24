"""Unit tests for the Composer module (pipeline/composer.py).

Covers: resume and cover letter validation, citation auditing, repair loop logic,
cross-cutting edge cases, and enrichment-aware prompt selection (Story 3.3).
All LLM calls are mocked — no network or claude binary access required.

Test classes:
  TestComposeResume             — resume composition and validation rules
  TestComposeCoverLetter        — cover letter composition and validation rules
  TestCitationAudit             — citation_audit() function in isolation
  TestRepairLoop                — single-pass repair loop behavior
  TestEdgeCases                 — error propagation and CompositionError attributes
  TestEnrichmentComposition     — v2/v1 prompt selection and enriched_atoms_json building
"""

from __future__ import annotations

import copy
import json
import pathlib
import sqlite3
import uuid
from typing import Any
from unittest.mock import patch, MagicMock

import pytest
from pydantic import ValidationError

from pipeline.composer import (
    CitationAuditResult,
    CompositionError,
    citation_audit,
    compose_cover_letter,
    compose_resume,
    repair_composition,
)
from pipeline.llm import LLMInvocationError, LLMParseError
from pipeline.models.composition import CoverLetterJSON, ResumeJSON

FIXTURES_DIR = pathlib.Path(__file__).parent.parent / "fixtures"


# ---------------------------------------------------------------------------
# Shared fixtures and helpers
# ---------------------------------------------------------------------------


def _load_resume_fixture() -> dict[str, Any]:
    """Load resume_response.json as a mutable dict."""
    path = FIXTURES_DIR / "resume_response.json"
    return json.loads(path.read_text())


def _load_cover_letter_fixture() -> dict[str, Any]:
    """Load cover_letter_response.json as a mutable dict."""
    path = FIXTURES_DIR / "cover_letter_response.json"
    return json.loads(path.read_text())


def _load_repair_fixture() -> dict[str, Any]:
    """Load repair_response.json as a mutable dict."""
    path = FIXTURES_DIR / "repair_response.json"
    return json.loads(path.read_text())


def _load_invalid_citation_fixture() -> dict[str, Any]:
    """Load composer_invalid_citation.json — passes Pydantic, fails citation audit."""
    path = FIXTURES_DIR / "composer_invalid_citation.json"
    return json.loads(path.read_text())


def _load_missing_atom_ids_fixture() -> dict[str, Any]:
    """Load composer_missing_atom_ids.json — has empty atom_ids on a bullet."""
    path = FIXTURES_DIR / "composer_missing_atom_ids.json"
    return json.loads(path.read_text())


def _valid_analysis(**overrides) -> dict[str, Any]:
    """Return a confirmed application_analysis dict for testing."""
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
    """Return a minimal list of selected atom dicts. Selection set: {atom-uuid-001, atom-uuid-002}."""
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


def _minimal_resume() -> dict[str, Any]:
    """Return a minimal valid ResumeJSON-compatible dict using only selection atom IDs."""
    return {
        "header": {
            "name": "Jane Doe",
            "email": "jane@example.com",
            "phone": "",
            "location": "",
            "linkedin_url": "",
            "portfolio_url": "",
        },
        "summary": {
            "text": "Experienced backend engineer with a focus on distributed systems.",
            "atom_ids": ["atom-uuid-001"],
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
                        "text": "Led migration of twelve microservices to Kubernetes.",
                        "atom_ids": ["atom-uuid-001"],
                        "keywords_covered": ["kubernetes"],
                    }
                ],
            }
        ],
        "skills": {
            "atom_ids": ["atom-uuid-001"],
            "categories": [{"category": "Languages", "skills": ["Python", "Go"]}],
        },
        "education": [],
    }


def _invalid_resume() -> dict[str, Any]:
    """Return a resume dict with empty summary atom_ids (triggers Pydantic ValidationError)."""
    fixture = _minimal_resume()
    fixture["summary"]["atom_ids"] = []
    return fixture


def _invalid_cover_letter() -> dict[str, Any]:
    """Return a cover letter dict with empty opening atom_ids (triggers ValidationError)."""
    fixture = _load_cover_letter_fixture()
    fixture["opening"]["atom_ids"] = []
    return fixture


# ---------------------------------------------------------------------------
# TestComposeResume
# ---------------------------------------------------------------------------


class TestComposeResume:
    def test_valid_resume_passes_schema_and_citation(self):
        """Valid resume_response.json passes Pydantic + citation audit → returns ResumeJSON."""
        fixture = _load_resume_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture):
            result = compose_resume(_valid_analysis(), _valid_atoms())

        assert isinstance(result, ResumeJSON)
        assert result.header.name == "Jane Doe"
        assert len(result.summary.atom_ids) >= 1
        assert len(result.experiences) >= 1

    def test_resume_missing_atom_ids_on_bullet(self):
        """Empty atom_ids on one bullet raises CompositionError."""
        fixture = _load_resume_fixture()
        fixture["experiences"][0]["bullets"][0]["atom_ids"] = []

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_resume(_valid_analysis(), _valid_atoms())

        assert "atom_ids" in str(exc_info.value)

    def test_resume_missing_atom_ids_on_summary(self):
        """Empty summary.atom_ids raises CompositionError."""
        fixture = _load_resume_fixture()
        fixture["summary"]["atom_ids"] = []

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_resume(_valid_analysis(), _valid_atoms())

        assert "atom_ids" in str(exc_info.value)

    def test_resume_summary_exceeds_60_words(self):
        """Summary text of 65 words raises CompositionError with word-count error."""
        fixture = _load_resume_fixture()
        fixture["summary"]["text"] = _make_text(65)

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_resume(_valid_analysis(), _valid_atoms())

        assert "60" in str(exc_info.value)

    def test_resume_bullet_exceeds_25_words(self):
        """Bullet text of 30 words raises CompositionError with word-count error."""
        fixture = _load_resume_fixture()
        fixture["experiences"][0]["bullets"][0]["text"] = _make_text(30)

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_resume(_valid_analysis(), _valid_atoms())

        assert "25" in str(exc_info.value)

    def test_resume_fewer_experience_than_roles(self):
        """distinct_role_count=5 with only 1 experience entry raises CompositionError."""
        fixture = _load_resume_fixture()  # has 1 experience entry

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_resume(_valid_analysis(), _valid_atoms(), distinct_role_count=5)

        error_str = str(exc_info.value)
        assert "5" in error_str or "experience" in error_str.lower()

    def test_resume_empty_skills_section(self):
        """skills.categories = [] raises CompositionError."""
        fixture = _load_resume_fixture()
        fixture["skills"]["categories"] = []

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_resume(_valid_analysis(), _valid_atoms())

        assert "skill" in str(exc_info.value).lower() or "categor" in str(exc_info.value).lower()


# ---------------------------------------------------------------------------
# TestComposeCoverLetter
# ---------------------------------------------------------------------------


class TestComposeCoverLetter:
    def test_valid_cover_letter_passes_schema_and_citation(self):
        """Valid cover_letter_response.json passes all checks → returns CoverLetterJSON."""
        fixture = _load_cover_letter_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture):
            result = compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert isinstance(result, CoverLetterJSON)
        assert result.recipient.company == "PayCore"
        assert len(result.body_paragraphs) >= 2

    def test_cover_letter_only_one_body_paragraph(self):
        """Only 1 body paragraph raises CompositionError stating minimum 2 required."""
        fixture = _load_cover_letter_fixture()
        fixture["body_paragraphs"] = [fixture["body_paragraphs"][0]]

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "2" in str(exc_info.value)

    def test_cover_letter_opening_exceeds_80_words(self):
        """Opening text of 85 words raises CompositionError with word-count error."""
        fixture = _load_cover_letter_fixture()
        fixture["opening"]["text"] = _make_text(85)

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "80" in str(exc_info.value)

    def test_cover_letter_body_exceeds_100_words(self):
        """One body paragraph of 110 words raises CompositionError."""
        fixture = _load_cover_letter_fixture()
        fixture["body_paragraphs"][0]["text"] = _make_text(110)

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "100" in str(exc_info.value)

    def test_cover_letter_closing_exceeds_60_words(self):
        """Closing text of 65 words raises CompositionError with word-count error."""
        fixture = _load_cover_letter_fixture()
        fixture["closing"]["text"] = _make_text(65)

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "60" in str(exc_info.value)

    def test_cover_letter_empty_atom_ids_on_opening(self):
        """Empty atom_ids on opening raises CompositionError."""
        fixture = _load_cover_letter_fixture()
        fixture["opening"]["atom_ids"] = []

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "atom_ids" in str(exc_info.value)

    def test_cover_letter_empty_atom_ids_on_body(self):
        """Empty atom_ids on one body paragraph raises CompositionError."""
        fixture = _load_cover_letter_fixture()
        fixture["body_paragraphs"][0]["atom_ids"] = []

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "atom_ids" in str(exc_info.value)

    def test_cover_letter_empty_atom_ids_on_closing(self):
        """Empty atom_ids on closing raises CompositionError."""
        fixture = _load_cover_letter_fixture()
        fixture["closing"]["atom_ids"] = []

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert "atom_ids" in str(exc_info.value)

    def test_cover_letter_no_must_haves_addressed(self):
        """No must_haves_addressed matching any analysis must-have raises CompositionError."""
        fixture = _load_cover_letter_fixture()
        for para in fixture["body_paragraphs"]:
            para["must_haves_addressed"] = []

        analysis = _valid_analysis(must_haves=["Python", "distributed systems"])

        with patch("pipeline.composer.invoke", return_value=fixture):
            with pytest.raises(CompositionError) as exc_info:
                compose_cover_letter(analysis, _valid_atoms())

        assert "must" in str(exc_info.value).lower()


# ---------------------------------------------------------------------------
# TestCitationAudit
# ---------------------------------------------------------------------------


class TestCitationAudit:
    def test_citation_audit_all_valid(self):
        """All cited atom_ids in selection → passed=True, outside_ids empty."""
        resume = ResumeJSON.model_validate(_load_resume_fixture())
        selection = {"atom-uuid-001", "atom-uuid-002"}

        result = citation_audit(resume, selection)

        assert result.passed is True
        assert len(result.outside_ids) == 0
        assert "atom-uuid-001" in result.cited_ids
        assert "atom-uuid-002" in result.cited_ids

    def test_citation_audit_outside_id_fails(self):
        """One cited atom_id outside selection → passed=False, outside_ids non-empty."""
        fixture = _load_resume_fixture()
        fixture["summary"]["atom_ids"] = ["atom-uuid-001", "bad-id"]
        resume = ResumeJSON.model_validate(fixture)
        selection = {"atom-uuid-001", "atom-uuid-002"}

        result = citation_audit(resume, selection)

        assert result.passed is False
        assert "bad-id" in result.outside_ids
        assert len(result.violations) >= 1

    def test_citation_audit_invalid_fixture(self):
        """composer_invalid_citation.json passes Pydantic but fails audit against valid selection."""
        data = _load_invalid_citation_fixture()
        resume = ResumeJSON.model_validate(data)
        selection = {"atom-uuid-001", "atom-uuid-002"}  # outside-999 not included

        result = citation_audit(resume, selection)

        assert result.passed is False
        assert "outside-999" in result.outside_ids

    def test_citation_audit_missing_atom_ids_fixture(self):
        """composer_missing_atom_ids.json has empty atom_ids — Pydantic catches it before audit."""
        data = _load_missing_atom_ids_fixture()

        with pytest.raises(ValidationError):
            ResumeJSON.model_validate(data)

    def test_citation_audit_uncited_selection_informational(self):
        """Extra atoms in selection not cited → passed=True, uncited_selection_ids populated."""
        resume = ResumeJSON.model_validate(_load_resume_fixture())
        selection = {"atom-uuid-001", "atom-uuid-002", "extra-atom-003"}

        result = citation_audit(resume, selection)

        assert result.passed is True
        assert "extra-atom-003" in result.uncited_selection_ids

    def test_citation_audit_empty_selection(self):
        """Output cites one atom, selection is empty → passed=False."""
        resume = ResumeJSON.model_validate(_load_resume_fixture())
        selection: set[str] = set()

        result = citation_audit(resume, selection)

        assert result.passed is False
        assert len(result.outside_ids) >= 1

    def test_citation_audit_cover_letter_all_sections(self):
        """Cover letter atom_ids from opening, body paragraphs, and closing all collected."""
        data = _load_cover_letter_fixture()
        cover_letter = CoverLetterJSON.model_validate(data)
        selection = {"atom-uuid-001", "atom-uuid-002"}

        result = citation_audit(cover_letter, selection)

        assert result.passed is True
        assert "atom-uuid-001" in result.cited_ids
        assert "atom-uuid-002" in result.cited_ids


# ---------------------------------------------------------------------------
# TestRepairLoop
# ---------------------------------------------------------------------------


class TestRepairLoop:
    def test_repair_invoked_on_validation_failure(self):
        """Initial Pydantic failure → repair succeeds → returns ResumeJSON, invoke called 2 times."""
        invalid = _invalid_resume()
        valid = _load_resume_fixture()

        with patch("pipeline.composer.invoke", side_effect=[invalid, valid]) as mock_invoke:
            result = compose_resume(_valid_analysis(), _valid_atoms())

        assert isinstance(result, ResumeJSON)
        assert mock_invoke.call_count == 2

    def test_repair_invoked_on_citation_failure(self):
        """Initial response passes schema but fails citation → repair succeeds → returns ResumeJSON."""
        invalid = _load_invalid_citation_fixture()   # passes Pydantic, cites outside-999
        valid = _load_resume_fixture()               # passes both Pydantic and citation

        with patch("pipeline.composer.invoke", side_effect=[invalid, valid]) as mock_invoke:
            result = compose_resume(_valid_analysis(), _valid_atoms())

        assert isinstance(result, ResumeJSON)
        assert mock_invoke.call_count == 2

    def test_double_failure_raises_composition_error(self):
        """Both initial and repair fail → CompositionError with original_errors and repair_errors."""
        invalid = _invalid_resume()

        with patch("pipeline.composer.invoke", side_effect=[invalid, invalid]):
            with pytest.raises(CompositionError) as exc_info:
                compose_resume(_valid_analysis(), _valid_atoms())

        err = exc_info.value
        assert len(err.original_errors) >= 1
        assert len(err.repair_errors) >= 1

    def test_repair_not_invoked_on_success(self):
        """Valid first response → invoke called exactly once (no repair triggered)."""
        valid = _load_resume_fixture()

        with patch("pipeline.composer.invoke", return_value=valid) as mock_invoke:
            result = compose_resume(_valid_analysis(), _valid_atoms())

        assert isinstance(result, ResumeJSON)
        assert mock_invoke.call_count == 1

    def test_repair_called_at_most_once(self):
        """Two failures → invoke called exactly 2 times, no recursive repair."""
        invalid = _invalid_resume()

        with patch("pipeline.composer.invoke", side_effect=[invalid, invalid]) as mock_invoke:
            with pytest.raises(CompositionError):
                compose_resume(_valid_analysis(), _valid_atoms())

        assert mock_invoke.call_count == 2

    def test_cover_letter_repair_on_failure(self):
        """Cover letter initial failure → repair succeeds → returns CoverLetterJSON."""
        invalid = _invalid_cover_letter()
        valid = _load_cover_letter_fixture()

        with patch("pipeline.composer.invoke", side_effect=[invalid, valid]) as mock_invoke:
            result = compose_cover_letter(_valid_analysis(), _valid_atoms())

        assert isinstance(result, CoverLetterJSON)
        assert mock_invoke.call_count == 2


# ---------------------------------------------------------------------------
# TestEdgeCases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    def test_compose_resume_llm_invocation_error_propagates(self):
        """LLMInvocationError from invoke propagates without entering repair loop."""
        with patch("pipeline.composer.invoke", side_effect=LLMInvocationError("test error")) as mock_invoke:
            with pytest.raises(LLMInvocationError):
                compose_resume(_valid_analysis(), _valid_atoms())

        # Repair loop must not have run — only one invoke attempted
        assert mock_invoke.call_count == 1

    def test_compose_resume_llm_parse_error_propagates(self):
        """LLMParseError from invoke propagates without entering repair loop."""
        with patch("pipeline.composer.invoke", side_effect=LLMParseError("bad json")) as mock_invoke:
            with pytest.raises(LLMParseError):
                compose_resume(_valid_analysis(), _valid_atoms())

        assert mock_invoke.call_count == 1

    def test_composition_error_attributes_populated(self):
        """On double failure, all CompositionError attributes are properly populated."""
        invalid = _invalid_resume()

        with patch("pipeline.composer.invoke", side_effect=[invalid, invalid]):
            with pytest.raises(CompositionError) as exc_info:
                compose_resume(_valid_analysis(), _valid_atoms())

        err = exc_info.value
        assert isinstance(err.raw_output, str)
        assert isinstance(err.errors, list)
        assert isinstance(err.prompt_version, str)
        assert len(err.original_errors) >= 1
        assert len(err.repair_errors) >= 1


# ---------------------------------------------------------------------------
# Helpers for enrichment tests (Story 3.3)
# ---------------------------------------------------------------------------

NOW_ENRICH = "2026-02-24T00:00:00"


def _make_enriched_conn(
    atom_ids: list[str],
    enriched_ids: list[str],
) -> sqlite3.Connection:
    """Create an in-memory SQLite DB with atoms and enriched_atoms tables.

    Args:
        atom_ids: All atom IDs to insert into atoms table.
        enriched_ids: Subset of atom_ids that have enrichment records.

    Returns:
        Open in-memory sqlite3.Connection.
    """
    conn = sqlite3.connect(":memory:")
    conn.execute("""
        CREATE TABLE atoms (
            atom_id TEXT PRIMARY KEY,
            atom_type TEXT,
            text_canonical TEXT
        )
    """)
    for aid in atom_ids:
        conn.execute(
            "INSERT INTO atoms VALUES (?, ?, ?)",
            (aid, "achievement", f"raw text for {aid}"),
        )
    conn.execute("""
        CREATE TABLE enriched_atoms (
            enrichment_id TEXT PRIMARY KEY,
            atom_id TEXT,
            enriched_text TEXT,
            enrichment_version TEXT,
            provider_name TEXT,
            model_id TEXT,
            score_overall REAL DEFAULT 0.0,
            gap_labels TEXT DEFAULT '[]',
            review_verdict TEXT DEFAULT 'pending_review',
            created_at TEXT,
            updated_at TEXT
        )
    """)
    for aid in enriched_ids:
        conn.execute(
            """
            INSERT INTO enriched_atoms
                (enrichment_id, atom_id, enriched_text, enrichment_version,
                 provider_name, model_id, score_overall, gap_labels,
                 review_verdict, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                aid,
                f"enriched: polished text for {aid}",
                "v1",
                "claude",
                "claude-opus-4-6",
                4.5,
                '["weak_evidence"]',
                "passed",
                NOW_ENRICH,
                NOW_ENRICH,
            ),
        )
    conn.commit()
    return conn


def _no_enriched_atoms_table_conn() -> sqlite3.Connection:
    """Return a DB that has NO enriched_atoms table (simulates pre-migration state)."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE atoms (atom_id TEXT PRIMARY KEY)")
    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# TestEnrichmentComposition (Story 3.3)
# ---------------------------------------------------------------------------


class TestEnrichmentComposition:
    """Tests for enrichment-aware v2/v1 prompt selection and payload building."""

    def test_no_conn_uses_v1_prompt(self):
        """conn=None → v1 prompt used, atoms_json passed in v1 format."""
        fixture = _load_resume_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_resume(_valid_analysis(), _valid_atoms())

        assert isinstance(result, ResumeJSON)
        prompt_file = mock_invoke.call_args[0][0]
        assert "v1" in prompt_file
        assert "v2" not in prompt_file
        invoke_vars = mock_invoke.call_args[0][1]
        assert "atoms_json" in invoke_vars
        assert "enriched_atoms_json" not in invoke_vars

    def test_empty_enriched_table_uses_v1_prompt(self):
        """conn provided but enriched_atoms table empty → v1 prompt, v1 format."""
        atom_ids = ["atom-uuid-001", "atom-uuid-002"]
        # Conn has enriched_atoms table but no rows for our atoms
        conn = _make_enriched_conn(atom_ids, enriched_ids=[])
        fixture = _load_resume_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_resume(_valid_analysis(), _valid_atoms(), conn=conn)

        assert isinstance(result, ResumeJSON)
        prompt_file = mock_invoke.call_args[0][0]
        assert "v1" in prompt_file and "v2" not in prompt_file
        invoke_vars = mock_invoke.call_args[0][1]
        assert "atoms_json" in invoke_vars
        assert "enriched_atoms_json" not in invoke_vars

    def test_all_enriched_atoms_uses_v2_prompt_resume(self):
        """All atoms have enrichments → v2 prompt, enriched_atoms_json with enriched_text."""
        atom_ids = ["atom-uuid-001", "atom-uuid-002"]
        conn = _make_enriched_conn(atom_ids, enriched_ids=atom_ids)
        fixture = _load_resume_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_resume(_valid_analysis(), _valid_atoms(), conn=conn)

        assert isinstance(result, ResumeJSON)
        prompt_file = mock_invoke.call_args[0][0]
        assert "v2" in prompt_file
        invoke_vars = mock_invoke.call_args[0][1]
        assert "enriched_atoms_json" in invoke_vars
        assert "atoms_json" not in invoke_vars

        payload = json.loads(invoke_vars["enriched_atoms_json"])
        assert len(payload) == 2
        for entry in payload:
            assert entry["enriched_text"] is not None
            assert entry["enriched_text"].startswith("enriched:")
            assert entry["text"] is not None  # raw text always present
            assert "atom_id" in entry
            assert "atom_type" in entry
            assert "quality_score" in entry
            assert "gap_labels" in entry
            assert entry["quality_score"] == pytest.approx(4.5)
            assert entry["gap_labels"] == ["weak_evidence"]

    def test_v2_prompt_includes_role_archetype_and_seniority(self):
        """When v2 prompt is selected, role_archetype and seniority_level are in invoke_vars."""
        atom_ids = ["atom-uuid-001", "atom-uuid-002"]
        conn = _make_enriched_conn(atom_ids, enriched_ids=atom_ids)
        fixture = _load_resume_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            compose_resume(_valid_analysis(), _valid_atoms(), conn=conn)

        invoke_vars = mock_invoke.call_args[0][1]
        assert "role_archetype" in invoke_vars
        assert "seniority_level" in invoke_vars
        assert "career_writing_principles" in invoke_vars
        assert invoke_vars["role_archetype"] == "engineering"
        assert invoke_vars["seniority_level"] == "senior"

    def test_mixed_enrichment_builds_partial_enriched_payload(self):
        """atom-uuid-001 enriched, atom-uuid-002 not → mixed payload with null enriched_text."""
        conn = _make_enriched_conn(
            atom_ids=["atom-uuid-001", "atom-uuid-002"],
            enriched_ids=["atom-uuid-001"],
        )
        fixture = _load_resume_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            compose_resume(_valid_analysis(), _valid_atoms(), conn=conn)

        invoke_vars = mock_invoke.call_args[0][1]
        # v2 used because at least one atom has enrichment
        assert "enriched_atoms_json" in invoke_vars

        payload = json.loads(invoke_vars["enriched_atoms_json"])
        by_id = {e["atom_id"]: e for e in payload}

        # atom-uuid-001: has enrichment
        assert by_id["atom-uuid-001"]["enriched_text"] is not None
        assert by_id["atom-uuid-001"]["quality_score"] == pytest.approx(4.5)

        # atom-uuid-002: no enrichment
        assert by_id["atom-uuid-002"]["enriched_text"] is None
        assert by_id["atom-uuid-002"]["quality_score"] is None
        assert by_id["atom-uuid-002"]["gap_labels"] == []

    def test_missing_enriched_atoms_table_falls_back_to_v1(self):
        """enriched_atoms table missing (no migration 015) → v1 fallback, no crash."""
        conn = _no_enriched_atoms_table_conn()
        fixture = _load_resume_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_resume(_valid_analysis(), _valid_atoms(), conn=conn)

        assert isinstance(result, ResumeJSON)
        prompt_file = mock_invoke.call_args[0][0]
        assert "v1" in prompt_file and "v2" not in prompt_file

    def test_cover_letter_all_enriched_uses_v2_prompt(self):
        """Cover letter: all enriched → v2 prompt, enriched_atoms_json, no distinct_role_count."""
        atom_ids = ["atom-uuid-001", "atom-uuid-002"]
        conn = _make_enriched_conn(atom_ids, enriched_ids=atom_ids)
        fixture = _load_cover_letter_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_cover_letter(_valid_analysis(), _valid_atoms(), conn=conn)

        assert isinstance(result, CoverLetterJSON)
        prompt_file = mock_invoke.call_args[0][0]
        assert "v2" in prompt_file
        invoke_vars = mock_invoke.call_args[0][1]
        assert "enriched_atoms_json" in invoke_vars
        assert "role_archetype" in invoke_vars
        assert "seniority_level" in invoke_vars
        assert "career_writing_principles" in invoke_vars
        # Cover letter v2 does NOT have distinct_role_count
        assert "distinct_role_count" not in invoke_vars

    def test_cover_letter_no_enrichment_uses_v1_prompt(self):
        """Cover letter: no enrichment → v1 prompt, atoms_json format."""
        atom_ids = ["atom-uuid-001", "atom-uuid-002"]
        conn = _make_enriched_conn(atom_ids, enriched_ids=[])
        fixture = _load_cover_letter_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_cover_letter(_valid_analysis(), _valid_atoms(), conn=conn)

        assert isinstance(result, CoverLetterJSON)
        prompt_file = mock_invoke.call_args[0][0]
        assert "v1" in prompt_file and "v2" not in prompt_file
        invoke_vars = mock_invoke.call_args[0][1]
        assert "atoms_json" in invoke_vars

    def test_cover_letter_missing_table_falls_back_to_v1(self):
        """Cover letter: missing enriched_atoms table → v1 fallback, no crash."""
        conn = _no_enriched_atoms_table_conn()
        fixture = _load_cover_letter_fixture()

        with patch("pipeline.composer.invoke", return_value=fixture) as mock_invoke:
            result = compose_cover_letter(_valid_analysis(), _valid_atoms(), conn=conn)

        assert isinstance(result, CoverLetterJSON)
        prompt_file = mock_invoke.call_args[0][0]
        assert "v1" in prompt_file and "v2" not in prompt_file

    def test_citation_audit_still_works_with_enriched_atom_ids(self):
        """citation_audit() works correctly regardless of enrichment state."""
        fixture = _load_resume_fixture()
        resume = ResumeJSON.model_validate(fixture)
        selection = {a["atom_id"] for a in _valid_atoms()}

        result = citation_audit(resume, selection)
        # Should pass — citation_audit doesn't know or care about enrichment
        assert isinstance(result, CitationAuditResult)
        assert result.passed is True
