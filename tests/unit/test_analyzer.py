"""Unit tests for the JD analyzer module (pipeline/analyzer.py).

Tests cover: valid analysis creation, rubric validation, empty required fields,
non-existent application, null description, LLM error handling, and
analysis version determinism.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import sqlite3
import uuid
from typing import Any
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from pipeline.analyzer import analyze_jd, MODEL_IDENTIFIER
from pipeline.db.migrator import get_connection, run_migrations
from pipeline.llm import LLMInvocationError, LLMParseError
from pipeline.models.analysis import (
    AnalysisStatus,
    ApplicationAnalysis,
    RoleArchetype,
    Rubric,
    SeniorityLevel,
)

MIGRATIONS_DIR = pathlib.Path(__file__).resolve().parent.parent.parent / "db" / "migrations"
FIXTURES_DIR = pathlib.Path(__file__).resolve().parent.parent / "fixtures"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _uuid() -> str:
    return str(uuid.uuid4())


def _make_application(
    conn: sqlite3.Connection,
    application_id: str | None = None,
    company: str = "PayCore",
    job_title: str = "Senior Backend Engineer",
    description: str = "We are looking for a Senior Backend Engineer to join PayCore...",
) -> str:
    aid = application_id or _uuid()
    conn.execute(
        """INSERT INTO applications (
               application_id, source, source_url, captured_at,
               company, job_title, description, status
           ) VALUES (?, 'linkedin', 'https://linkedin.com/jobs/1', '2026-02-22T10:00:00Z',
                     ?, ?, ?, 'captured')""",
        (aid, company, job_title, description),
    )
    conn.commit()
    return aid


def _load_fixture() -> dict[str, Any]:
    """Load the jd_analysis_response.json fixture."""
    path = FIXTURES_DIR / "jd_analysis_response.json"
    return json.loads(path.read_text())


def _valid_rubric_dict(**overrides) -> dict:
    defaults = {
        "keyword_coverage": 0.4,
        "domain_fit": 0.3,
        "impact": 0.2,
        "leadership": 0.1,
    }
    defaults.update(overrides)
    return defaults


def _valid_analysis_dict(**overrides) -> dict:
    """Build a valid LLM response dict (without application_id — injected by analyzer)."""
    defaults = {
        "role_archetype": "engineering",
        "seniority_level": "senior",
        "rubric": _valid_rubric_dict(),
        "must_haves": ["5+ years Python", "Distributed systems experience"],
        "nice_to_haves": ["Go experience"],
        "keywords": ["Python", "distributed systems", "microservices"],
        "company_context": "Mid-stage fintech startup building payments.",
        "role_summary": "Build and scale core payment infrastructure.",
    }
    defaults.update(overrides)
    return defaults


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_db(tmp_path):
    return str(tmp_path / "test.db")


@pytest.fixture
def migrated_db(tmp_db):
    run_migrations(tmp_db, MIGRATIONS_DIR)
    return tmp_db


@pytest.fixture
def db_conn(migrated_db):
    conn = get_connection(migrated_db)
    yield conn
    conn.close()


# ---------------------------------------------------------------------------
# Core analyzer tests
# ---------------------------------------------------------------------------

class TestAnalyzeJdValidResponse:
    def test_analyze_jd_valid_response_creates_draft(self, db_conn):
        """Mock LLM returning valid fixture JSON. Assert application_analysis record
        exists in DB with status='draft' and all fields match."""
        app_id = _make_application(db_conn)
        llm_response = _valid_analysis_dict()

        with patch("pipeline.analyzer.invoke", return_value=llm_response):
            record = analyze_jd(db_conn, app_id)

        assert record["application_id"] == app_id
        assert record["status"] == "draft"
        assert record["role_archetype"] == "engineering"
        assert record["seniority_level"] == "senior"
        assert record["must_haves"] == ["5+ years Python", "Distributed systems experience"]
        assert record["keywords"] == ["Python", "distributed systems", "microservices"]
        assert len(record["analysis_version"]) == 64  # SHA-256 hex

        # Verify DB record
        row = db_conn.execute(
            """SELECT application_id, role_archetype, seniority_level, status,
                      must_haves, keywords, analysis_version
               FROM application_analysis WHERE application_id = ?""",
            (app_id,),
        ).fetchone()
        assert row is not None
        assert row[0] == app_id
        assert row[1] == "engineering"
        assert row[2] == "senior"
        assert row[3] == "draft"
        assert json.loads(row[4]) == ["5+ years Python", "Distributed systems experience"]
        assert len(row[6]) == 64

    def test_analyze_jd_rubric_stored_as_json(self, db_conn):
        """The rubric is stored as a JSON object with 4 keys in the DB."""
        app_id = _make_application(db_conn)
        with patch("pipeline.analyzer.invoke", return_value=_valid_analysis_dict()):
            analyze_jd(db_conn, app_id)

        rubric_raw = db_conn.execute(
            "SELECT rubric FROM application_analysis WHERE application_id = ?",
            (app_id,),
        ).fetchone()[0]
        rubric = json.loads(rubric_raw)
        assert set(rubric.keys()) == {"keyword_coverage", "domain_fit", "impact", "leadership"}
        assert abs(sum(rubric.values()) - 1.0) <= 0.001

    def test_analyze_jd_timestamps_set(self, db_conn):
        """created_at and updated_at are ISO timestamps."""
        app_id = _make_application(db_conn)
        with patch("pipeline.analyzer.invoke", return_value=_valid_analysis_dict()):
            record = analyze_jd(db_conn, app_id)

        assert record["created_at"]
        assert record["updated_at"]
        # Basic ISO format check
        assert "T" in record["created_at"]
        assert record["created_at"] == record["updated_at"]

    def test_analyze_jd_from_fixture(self, db_conn):
        """analyze_jd works with the jd_analysis_response.json fixture data."""
        app_id = _make_application(db_conn)
        fixture = _load_fixture()

        with patch("pipeline.analyzer.invoke", return_value=fixture):
            record = analyze_jd(db_conn, app_id)

        assert record["application_id"] == app_id
        assert record["status"] == "draft"
        assert record["role_archetype"] == "engineering"
        assert len(record["must_haves"]) >= 1
        assert len(record["keywords"]) >= 1


# ---------------------------------------------------------------------------
# Rubric validation tests
# ---------------------------------------------------------------------------

class TestRubricValidation:
    def test_analyze_jd_rubric_weights_invalid(self, db_conn):
        """Mock LLM returning rubric summing to 0.8. Assert ValidationError raised.
        Assert zero rows in application_analysis."""
        app_id = _make_application(db_conn)
        llm_response = _valid_analysis_dict(
            rubric={"keyword_coverage": 0.3, "domain_fit": 0.2, "impact": 0.2, "leadership": 0.1}
        )

        with pytest.raises(ValidationError) as exc_info:
            with patch("pipeline.analyzer.invoke", return_value=llm_response):
                analyze_jd(db_conn, app_id)

        assert "sum" in str(exc_info.value).lower() or "1.0" in str(exc_info.value)

        count = db_conn.execute("SELECT COUNT(*) FROM application_analysis").fetchone()[0]
        assert count == 0

    def test_analyze_jd_rubric_sum_095_fails(self, db_conn):
        """Rubric summing to 0.95 (outside 0.001 tolerance) raises ValidationError."""
        app_id = _make_application(db_conn)
        llm_response = _valid_analysis_dict(
            rubric={
                "keyword_coverage": 0.40,
                "domain_fit": 0.30,
                "impact": 0.15,
                "leadership": 0.10,
            }
        )  # sum = 0.95

        with pytest.raises(ValidationError):
            with patch("pipeline.analyzer.invoke", return_value=llm_response):
                analyze_jd(db_conn, app_id)

        count = db_conn.execute("SELECT COUNT(*) FROM application_analysis").fetchone()[0]
        assert count == 0


# ---------------------------------------------------------------------------
# Empty required fields
# ---------------------------------------------------------------------------

class TestEmptyRequiredFields:
    def test_analyze_jd_empty_must_haves_rejected(self, db_conn):
        """Mock LLM returning empty must_haves array. Assert ValidationError raised."""
        app_id = _make_application(db_conn)
        llm_response = _valid_analysis_dict(must_haves=[])

        with pytest.raises(ValidationError) as exc_info:
            with patch("pipeline.analyzer.invoke", return_value=llm_response):
                analyze_jd(db_conn, app_id)

        assert "must_haves" in str(exc_info.value)
        count = db_conn.execute("SELECT COUNT(*) FROM application_analysis").fetchone()[0]
        assert count == 0

    def test_analyze_jd_empty_keywords_rejected(self, db_conn):
        """Mock LLM returning empty keywords array. Assert ValidationError raised."""
        app_id = _make_application(db_conn)
        llm_response = _valid_analysis_dict(keywords=[])

        with pytest.raises(ValidationError) as exc_info:
            with patch("pipeline.analyzer.invoke", return_value=llm_response):
                analyze_jd(db_conn, app_id)

        assert "keywords" in str(exc_info.value)
        count = db_conn.execute("SELECT COUNT(*) FROM application_analysis").fetchone()[0]
        assert count == 0


# ---------------------------------------------------------------------------
# Application not found / missing fields
# ---------------------------------------------------------------------------

class TestApplicationLookupErrors:
    def test_analyze_jd_nonexistent_app_id(self, db_conn):
        """Call with a UUID not in DB. Assert ValueError raised."""
        fake_id = _uuid()

        with pytest.raises(ValueError, match="not found"):
            analyze_jd(db_conn, fake_id)

    def test_analyze_jd_null_description_raises(self, db_conn):
        """Insert application with NULL description. Assert ValueError raised."""
        app_id = _make_application(db_conn, description=None)

        with pytest.raises(ValueError, match="description"):
            analyze_jd(db_conn, app_id)

    def test_analyze_jd_empty_description_raises(self, db_conn):
        """Insert application with empty string description. Assert ValueError raised."""
        app_id = _make_application(db_conn, description="   ")

        with pytest.raises(ValueError, match="description"):
            analyze_jd(db_conn, app_id)

    def test_analyze_jd_null_company_raises(self, db_conn):
        """Application with NULL company raises ValueError."""
        app_id = _make_application(db_conn, company=None)

        with pytest.raises(ValueError, match="company"):
            analyze_jd(db_conn, app_id)

    def test_analyze_jd_null_job_title_raises(self, db_conn):
        """Application with NULL job_title raises ValueError."""
        app_id = _make_application(db_conn, job_title=None)

        with pytest.raises(ValueError, match="job_title"):
            analyze_jd(db_conn, app_id)


# ---------------------------------------------------------------------------
# LLM error handling (fail-closed)
# ---------------------------------------------------------------------------

class TestLLMErrorHandling:
    def test_analyze_jd_llm_invocation_error(self, db_conn):
        """Mock llm.invoke raising LLMInvocationError. Assert no DB record, error propagated."""
        app_id = _make_application(db_conn)

        with pytest.raises(LLMInvocationError):
            with patch(
                "pipeline.analyzer.invoke",
                side_effect=LLMInvocationError("claude -p exited with code 1"),
            ):
                analyze_jd(db_conn, app_id)

        count = db_conn.execute("SELECT COUNT(*) FROM application_analysis").fetchone()[0]
        assert count == 0

    def test_analyze_jd_llm_parse_error(self, db_conn):
        """Mock llm.invoke raising LLMParseError. Assert no DB record, error propagated."""
        app_id = _make_application(db_conn)

        with pytest.raises(LLMParseError):
            with patch(
                "pipeline.analyzer.invoke",
                side_effect=LLMParseError("Failed to parse LLM output as JSON"),
            ):
                analyze_jd(db_conn, app_id)

        count = db_conn.execute("SELECT COUNT(*) FROM application_analysis").fetchone()[0]
        assert count == 0


# ---------------------------------------------------------------------------
# Analysis version determinism
# ---------------------------------------------------------------------------

class TestAnalysisVersionDeterminism:
    def test_analysis_version_deterministic(self, db_conn, tmp_path):
        """Call analyze_jd twice with same prompt. Assert analysis_version identical."""
        app_id_1 = _make_application(db_conn, application_id=_uuid())
        app_id_2 = _make_application(db_conn, application_id=_uuid())

        with patch("pipeline.analyzer.invoke", return_value=_valid_analysis_dict()):
            record_1 = analyze_jd(db_conn, app_id_1)

        with patch("pipeline.analyzer.invoke", return_value=_valid_analysis_dict()):
            record_2 = analyze_jd(db_conn, app_id_2)

        assert record_1["analysis_version"] == record_2["analysis_version"]

    def test_analysis_version_is_sha256_hex(self, db_conn):
        """analysis_version is a 64-character hex string (SHA-256)."""
        app_id = _make_application(db_conn)

        with patch("pipeline.analyzer.invoke", return_value=_valid_analysis_dict()):
            record = analyze_jd(db_conn, app_id)

        version = record["analysis_version"]
        assert len(version) == 64
        assert all(c in "0123456789abcdef" for c in version)

    def test_analysis_version_computation(self, db_conn):
        """analysis_version matches SHA-256 of '{prompt_hash}:{model_identifier}'."""
        from pipeline.llm import load_prompt
        from pipeline.analyzer import JD_ANALYZER_PROMPT, MODEL_IDENTIFIER

        app_id = _make_application(db_conn)

        with patch("pipeline.analyzer.invoke", return_value=_valid_analysis_dict()):
            record = analyze_jd(db_conn, app_id)

        _, _, prompt_hash = load_prompt(JD_ANALYZER_PROMPT)
        expected_version = hashlib.sha256(
            f"{prompt_hash}:{MODEL_IDENTIFIER}".encode("utf-8")
        ).hexdigest()

        assert record["analysis_version"] == expected_version


# ---------------------------------------------------------------------------
# Pydantic model tests (AC9-12 per spec)
# ---------------------------------------------------------------------------

class TestApplicationAnalysisModel:
    def test_application_analysis_model_valid(self):
        """Construct ApplicationAnalysis from valid data. Assert no errors."""
        analysis = ApplicationAnalysis(
            application_id=_uuid(),
            role_archetype="engineering",
            seniority_level="senior",
            rubric=_valid_rubric_dict(),
            must_haves=["Python experience", "Distributed systems"],
            nice_to_haves=["Go knowledge"],
            keywords=["Python", "microservices"],
            company_context="Fintech startup.",
            role_summary="Build payment APIs.",
        )
        assert analysis.status == AnalysisStatus.DRAFT
        total = sum(analysis.rubric.model_dump().values())
        assert abs(total - 1.0) <= 0.001

    def test_application_analysis_model_rubric_tolerance(self):
        """Rubric weights summing to 1.0005 pass; weights summing to 1.002 fail."""
        # Within tolerance (1.0005)
        rubric_ok = Rubric(
            keyword_coverage=0.4,
            domain_fit=0.3,
            impact=0.2,
            leadership=0.1005,
        )
        assert rubric_ok is not None

        # Outside tolerance (1.002)
        with pytest.raises(ValidationError, match="sum"):
            Rubric(
                keyword_coverage=0.4,
                domain_fit=0.3,
                impact=0.2,
                leadership=0.102,
            )

    def test_role_archetype_enum_values(self):
        """All 7 RoleArchetype values accepted; invalid string rejected."""
        valid_archetypes = [
            "engineering", "product", "data", "design",
            "operations", "leadership", "other",
        ]
        for archetype in valid_archetypes:
            ra = RoleArchetype(archetype)
            assert ra.value == archetype

        with pytest.raises(ValueError):
            RoleArchetype("finance")

    def test_seniority_level_enum_values(self):
        """All 10 SeniorityLevel values accepted; invalid string rejected."""
        valid_levels = [
            "junior", "mid", "senior", "staff", "principal",
            "lead", "manager", "director", "vp", "exec",
        ]
        for level in valid_levels:
            sl = SeniorityLevel(level)
            assert sl.value == level

        with pytest.raises(ValueError):
            SeniorityLevel("intern")


# ---------------------------------------------------------------------------
# Story 2.5: Comprehensive unit tests
# ---------------------------------------------------------------------------

INVALID_FIXTURES_PATH = FIXTURES_DIR / "jd_analysis_invalid.json"


class TestValidFixtureDbRecordFields:
    def test_valid_fixture_db_record_fields(self, db_conn):
        """Full field-by-field assertion of the DB record created from the valid fixture.

        AC1: valid fixture -> correct DB record with all fields.
        """
        app_id = _make_application(db_conn)
        fixture = _load_fixture()

        with patch("pipeline.analyzer.invoke", return_value=fixture):
            analyze_jd(db_conn, app_id)

        row = db_conn.execute(
            """SELECT application_id, role_archetype, seniority_level, status,
                      rubric, must_haves, nice_to_haves, keywords,
                      company_context, role_summary, analysis_version,
                      created_at, updated_at
               FROM application_analysis WHERE application_id = ?""",
            (app_id,),
        ).fetchone()

        assert row is not None, "No record found in application_analysis"

        # application_id
        assert row[0] == app_id

        # role_archetype: valid enum string
        valid_archetypes = {"engineering", "product", "data", "design", "operations", "leadership", "other"}
        assert row[1] in valid_archetypes

        # seniority_level: valid enum string
        valid_levels = {"junior", "mid", "senior", "staff", "principal", "lead", "manager", "director", "vp", "exec"}
        assert row[2] in valid_levels

        # status: 'draft'
        assert row[3] == "draft"

        # rubric: JSON object with exactly 4 keys
        rubric = json.loads(row[4])
        assert set(rubric.keys()) == {"keyword_coverage", "domain_fit", "impact", "leadership"}
        assert abs(sum(rubric.values()) - 1.0) <= 0.001

        # must_haves: non-empty JSON array
        must_haves = json.loads(row[5])
        assert isinstance(must_haves, list)
        assert len(must_haves) >= 1

        # nice_to_haves: JSON array
        nice_to_haves = json.loads(row[6])
        assert isinstance(nice_to_haves, list)

        # keywords: non-empty JSON array
        keywords = json.loads(row[7])
        assert isinstance(keywords, list)
        assert len(keywords) >= 1

        # analysis_version: 64-char hex string (SHA-256)
        assert len(row[10]) == 64
        assert all(c in "0123456789abcdef" for c in row[10])

        # timestamps: ISO format, equal on creation
        assert "T" in row[11]
        assert "T" in row[12]
        assert row[11] == row[12]


class TestInvalidFixtureValidationErrors:
    def test_invalid_fixture_validation_errors(self, db_conn):
        """ValidationError from jd_analysis_invalid.json enumerates all three failures.

        Invalid fixture has:
          - role_archetype: "finance" (invalid enum value)
          - rubric weights summing to 0.70 (fails sum-to-1.0 constraint)
          - must_haves: [] (empty list fails must_haves_nonempty validator)

        AC2: invalid fixture -> ValidationError, zero DB rows.
        """
        import json as _json

        app_id = _make_application(db_conn)
        invalid_fixture = _json.loads(INVALID_FIXTURES_PATH.read_text())

        with pytest.raises(ValidationError) as exc_info:
            with patch("pipeline.analyzer.invoke", return_value=invalid_fixture):
                analyze_jd(db_conn, app_id)

        error_str = str(exc_info.value)
        # All three invalid aspects should be mentioned in the error
        assert "must_haves" in error_str
        assert "role_archetype" in error_str
        # rubric sum error - check for 'rubric' or 'sum' mention
        assert "rubric" in error_str or "sum" in error_str.lower()

        # Zero rows in application_analysis (fail-closed)
        count = db_conn.execute("SELECT COUNT(*) FROM application_analysis").fetchone()[0]
        assert count == 0


class TestIdempotencySecondCall:
    def test_idempotency_second_call(self, db_conn):
        """Second call to analyze_jd for same application_id raises descriptive ValueError.

        The error must be a ValueError (not a raw sqlite3.IntegrityError crash)
        to surface a meaningful message.
        """
        app_id = _make_application(db_conn)

        with patch("pipeline.analyzer.invoke", return_value=_valid_analysis_dict()):
            analyze_jd(db_conn, app_id)

        # Second call must raise ValueError, not IntegrityError
        with pytest.raises(ValueError, match="already"):
            with patch("pipeline.analyzer.invoke", return_value=_valid_analysis_dict()):
                analyze_jd(db_conn, app_id)

        # Exactly one record, not two
        count = db_conn.execute("SELECT COUNT(*) FROM application_analysis").fetchone()[0]
        assert count == 1


class TestDescriptionErrorMessages:
    def test_null_description_error_message(self, db_conn):
        """ValueError for NULL description message contains 'no job description'."""
        app_id = _make_application(db_conn, description=None)

        with pytest.raises(ValueError) as exc_info:
            analyze_jd(db_conn, app_id)

        assert "no job description" in str(exc_info.value)

    def test_empty_description_error_message(self, db_conn):
        """ValueError for whitespace-only description message contains 'no job description'."""
        app_id = _make_application(db_conn, description="   ")

        with pytest.raises(ValueError) as exc_info:
            analyze_jd(db_conn, app_id)

        assert "no job description" in str(exc_info.value)


# ---------------------------------------------------------------------------
# Story 2.5: Cross-Component Tests
# ---------------------------------------------------------------------------

class TestCrossComponentHappyPath:
    def test_full_happy_path_mocked(self, db_conn):
        """Full happy path: create application -> analyze_jd (mocked LLM) ->
        display_analysis (auto-confirm via skip_hitl) -> status = 'confirmed'.
        """
        from pipeline.hitl import HITLResult, display_analysis

        app_id = _make_application(db_conn)

        with patch("pipeline.analyzer.invoke", return_value=_valid_analysis_dict()):
            analysis = analyze_jd(db_conn, app_id)

        assert analysis["status"] == "draft"

        # Fetch application metadata for display_analysis
        row = db_conn.execute(
            "SELECT company, job_title FROM applications WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        application = {"application_id": app_id, "company": row[0], "job_title": row[1]}

        # Auto-confirm via skip_hitl=True
        result = display_analysis(analysis, application, conn=db_conn, skip_hitl=True)

        assert result == HITLResult.CONFIRMED

        # Verify final DB state
        status = db_conn.execute(
            "SELECT status FROM application_analysis WHERE application_id = ?",
            (app_id,),
        ).fetchone()[0]
        assert status == "confirmed"


class TestCrossComponentErrorPropagation:
    def test_error_propagation_no_db_write(self, db_conn):
        """LLMInvocationError from mocked LLM -> no analysis record written to DB."""
        from pipeline.llm import LLMInvocationError

        app_id = _make_application(db_conn)

        with pytest.raises(LLMInvocationError):
            with patch(
                "pipeline.analyzer.invoke",
                side_effect=LLMInvocationError("simulated LLM failure"),
            ):
                analyze_jd(db_conn, app_id)

        count = db_conn.execute("SELECT COUNT(*) FROM application_analysis").fetchone()[0]
        assert count == 0
