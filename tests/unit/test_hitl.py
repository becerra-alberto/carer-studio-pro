"""Unit tests for pipeline.hitl — Gate A HITL display and interaction.

Covers: display section ordering, edit-rubric persist-and-revalidate flow,
EOF/graceful-exit handling, skip_hitl auto-confirm, confirm/abort flows,
invalid input re-prompting, and HITLResult enum values.
"""

from __future__ import annotations

import io
import json
import pathlib
import sqlite3
import uuid

import pytest

from pipeline.hitl import HITLResult, display_analysis
from pipeline.db.migrator import get_connection, run_migrations

MIGRATIONS_DIR = pathlib.Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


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
) -> str:
    aid = application_id or _uuid()
    conn.execute(
        """INSERT INTO applications (
               application_id, source, source_url, captured_at,
               company, job_title, description, status
           ) VALUES (?, 'linkedin', 'https://linkedin.com/jobs/1', '2026-02-22T10:00:00Z',
                     ?, ?, 'Seeking a skilled engineer.', 'new')""",
        (aid, company, job_title),
    )
    conn.commit()
    return aid


def _make_analysis(
    conn: sqlite3.Connection,
    application_id: str,
    *,
    status: str = "draft",
) -> dict:
    """Insert a draft analysis record and return its dict representation."""
    now = "2026-02-22T10:00:00+00:00"
    rubric = {"keyword_coverage": 0.4, "domain_fit": 0.3, "impact": 0.2, "leadership": 0.1}
    conn.execute(
        """INSERT INTO application_analysis (
               application_id, role_archetype, seniority_level, status,
               rubric, must_haves, nice_to_haves, keywords,
               company_context, role_summary, analysis_version,
               created_at, updated_at
           ) VALUES (?, 'engineering', 'senior', ?,
                     ?, ?, '[]', ?,
                     'Fintech startup.', 'Build payment APIs.', 'abc123def456',
                     ?, ?)""",
        (
            application_id,
            status,
            json.dumps(rubric),
            json.dumps(["5+ years Python", "Distributed systems"]),
            json.dumps(["Python", "distributed systems"]),
            now,
            now,
        ),
    )
    conn.commit()
    return {
        "application_id": application_id,
        "role_archetype": "engineering",
        "seniority_level": "senior",
        "status": status,
        "rubric": rubric,
        "must_haves": ["5+ years Python", "Distributed systems"],
        "nice_to_haves": [],
        "keywords": ["Python", "distributed systems"],
        "company_context": "Fintech startup.",
        "role_summary": "Build payment APIs.",
        "analysis_version": "abc123def456",
        "created_at": now,
        "updated_at": now,
    }


def _make_app_dict(
    application_id: str,
    company: str = "PayCore",
    job_title: str = "Senior Backend Engineer",
) -> dict:
    return {"application_id": application_id, "company": company, "job_title": job_title}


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
# HITLResult enum sanity
# ---------------------------------------------------------------------------


class TestHITLResultEnum:
    def test_hitl_result_enum_values(self):
        """HITLResult has confirmed, edited, aborted members."""
        assert HITLResult.CONFIRMED == "confirmed"
        assert HITLResult.EDITED == "edited"
        assert HITLResult.ABORTED == "aborted"


# ---------------------------------------------------------------------------
# Story 2.5: test_hitl_display_section_order
# ---------------------------------------------------------------------------


class TestHITLDisplaySectionOrder:
    def test_hitl_display_section_order(self, db_conn):
        """Captured output contains all PRD sections in the mandated order.

        Sections must appear in this order:
          1. '=== JD Analysis:'   (header)
          2. 'Seniority:'
          3. 'Archetype:'
          4. 'Must-haves:'
          5. 'Nice-to-haves:'
          6. 'Top keywords:'
          7. 'Rubric weights:'
          8. 'Dealbreakers:'
          9. '[C]onfirm'          (action prompt)
        """
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        output = io.StringIO()
        input_data = io.StringIO("c\n")  # confirm immediately

        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=input_data,
            output_fn=output,
        )

        text = output.getvalue()

        # All sections must be present in order
        required_sections = [
            "=== JD Analysis:",
            "Seniority:",
            "Archetype:",
            "Must-haves:",
            "Nice-to-haves:",
            "Top keywords:",
            "Rubric weights:",
            "Dealbreakers:",
            "[C]onfirm",
        ]

        prev_pos = -1
        for section in required_sections:
            pos = text.find(section)
            assert pos != -1, f"Section {section!r} not found in output"
            assert pos > prev_pos, (
                f"Section {section!r} at pos {pos} is out of order "
                f"(previous section ended at {prev_pos})"
            )
            prev_pos = pos

        assert result == HITLResult.CONFIRMED

    def test_hitl_display_header_contains_role_and_company(self, db_conn):
        """Header line includes job title and company name."""
        app_id = _make_application(db_conn, company="Acme Corp", job_title="Staff Engineer")
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id, company="Acme Corp", job_title="Staff Engineer")

        output = io.StringIO()
        input_data = io.StringIO("c\n")

        display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=input_data,
            output_fn=output,
        )

        text = output.getvalue()
        assert "Acme Corp" in text
        assert "Staff Engineer" in text

    def test_hitl_display_dealbreakers_none_detected(self, db_conn):
        """Analysis with no dealbreakers shows 'none detected'."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        # No 'dealbreakers' key in analysis dict -> should show "none detected"
        application = _make_app_dict(app_id)

        output = io.StringIO()
        input_data = io.StringIO("c\n")

        display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=input_data,
            output_fn=output,
        )

        text = output.getvalue()
        assert "none detected" in text

    def test_hitl_display_numbered_must_haves(self, db_conn):
        """Must-haves are displayed as a numbered list."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        output = io.StringIO()
        input_data = io.StringIO("c\n")

        display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=input_data,
            output_fn=output,
        )

        text = output.getvalue()
        # Both must-haves from _make_analysis should appear numbered
        assert "1." in text
        assert "2." in text
        assert "5+ years Python" in text
        assert "Distributed systems" in text


# ---------------------------------------------------------------------------
# Story 2.5: test_hitl_display_section_order — confirm / abort flows
# ---------------------------------------------------------------------------


class TestHITLConfirmAbortFlows:
    def test_confirm_updates_status(self, db_conn):
        """Entering 'c' updates application_analysis.status to 'confirmed'."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=io.StringIO("c\n"),
            output_fn=io.StringIO(),
        )

        assert result == HITLResult.CONFIRMED
        row = db_conn.execute(
            "SELECT status FROM application_analysis WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        assert row[0] == "confirmed"

    def test_abort_leaves_draft(self, db_conn):
        """Entering 'a' leaves status as 'draft' and returns ABORTED."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=io.StringIO("a\n"),
            output_fn=io.StringIO(),
        )

        assert result == HITLResult.ABORTED
        row = db_conn.execute(
            "SELECT status FROM application_analysis WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        assert row[0] == "draft"

    def test_skip_hitl_auto_confirms(self, db_conn):
        """skip_hitl=True auto-confirms with no output written."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        output = io.StringIO()

        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            skip_hitl=True,
            output_fn=output,
        )

        assert result == HITLResult.CONFIRMED
        assert output.getvalue() == ""  # Nothing written

        row = db_conn.execute(
            "SELECT status FROM application_analysis WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        assert row[0] == "confirmed"

    def test_invalid_input_reprompts(self, db_conn):
        """Invalid input ('x') displays error then next valid input ('c') succeeds."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        output = io.StringIO()
        input_data = io.StringIO("x\nc\n")  # invalid then confirm

        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=input_data,
            output_fn=output,
        )

        assert result == HITLResult.CONFIRMED
        # Error message should be in output
        assert "Invalid" in output.getvalue() or "invalid" in output.getvalue()


# ---------------------------------------------------------------------------
# Story 2.5: test_hitl_edit_rubric_persist_revalidate
# ---------------------------------------------------------------------------


class TestHITLEditRubric:
    def test_hitl_edit_rubric_persist_revalidate(self, db_conn):
        """Edit rubric with valid weights. Assert DB updated, status confirmed.

        Flow: 'e' -> 'rubric' -> valid JSON rubric -> 'c'
        After edit, rubric in DB reflects new values and sum re-validates to 1.0.
        """
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        new_rubric = {
            "keyword_coverage": 0.50,
            "domain_fit": 0.25,
            "impact": 0.15,
            "leadership": 0.10,
        }  # sum = 1.0

        # Feed: 'e' → select 'rubric' → provide new JSON → 'c' to confirm
        input_data = io.StringIO(
            f"e\nrubric\n{json.dumps(new_rubric)}\nc\n"
        )
        output = io.StringIO()

        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=input_data,
            output_fn=output,
        )

        assert result == HITLResult.CONFIRMED

        # Verify rubric persisted to DB
        row = db_conn.execute(
            "SELECT rubric, status FROM application_analysis WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        assert row is not None
        assert row[1] == "confirmed"

        stored_rubric = json.loads(row[0])
        assert abs(stored_rubric["keyword_coverage"] - 0.50) < 0.001
        assert abs(stored_rubric["domain_fit"] - 0.25) < 0.001
        assert abs(stored_rubric["impact"] - 0.15) < 0.001
        assert abs(stored_rubric["leadership"] - 0.10) < 0.001
        assert abs(sum(stored_rubric.values()) - 1.0) < 0.001

    def test_hitl_edit_rubric_invalid_sum_rejected(self, db_conn):
        """Edit rubric with weights summing to 0.5 -> error message, edit rejected."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        invalid_rubric = {
            "keyword_coverage": 0.20,
            "domain_fit": 0.10,
            "impact": 0.10,
            "leadership": 0.10,
        }  # sum = 0.5

        # Feed: 'e' -> 'rubric' -> invalid weights -> 'a' (abort, since edit was rejected)
        input_data = io.StringIO(
            f"e\nrubric\n{json.dumps(invalid_rubric)}\na\n"
        )
        output = io.StringIO()

        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=input_data,
            output_fn=output,
        )

        assert result == HITLResult.ABORTED

        # DB rubric should be unchanged (original 0.4/0.3/0.2/0.1)
        row = db_conn.execute(
            "SELECT rubric, status FROM application_analysis WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        stored_rubric = json.loads(row[0])
        assert abs(stored_rubric["keyword_coverage"] - 0.4) < 0.001
        assert row[1] == "draft"

        # Error message should mention the invalid rubric
        output_text = output.getvalue()
        assert "Invalid rubric" in output_text or "sum" in output_text.lower() or "1.0" in output_text

    def test_hitl_edit_must_haves(self, db_conn):
        """Edit must_haves -> new value persisted, status confirmed after 'c'."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        new_must_haves = ["10+ years Python", "PostgreSQL expertise"]

        input_data = io.StringIO(
            f"e\nmust_haves\n{json.dumps(new_must_haves)}\nc\n"
        )
        output = io.StringIO()

        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=input_data,
            output_fn=output,
        )

        assert result == HITLResult.CONFIRMED

        row = db_conn.execute(
            "SELECT must_haves FROM application_analysis WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        stored = json.loads(row[0])
        assert stored == new_must_haves


# ---------------------------------------------------------------------------
# Story 2.5: test_hitl_eof_graceful_exit
# ---------------------------------------------------------------------------


class TestHITLEOF:
    def test_hitl_eof_graceful_exit(self, db_conn):
        """EOF on input (empty StringIO) returns ABORTED without raising any exception.

        Simulates Ctrl+D from the user. Function must not raise or crash.
        """
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        # Empty StringIO simulates immediate EOF
        input_data = io.StringIO("")
        output = io.StringIO()

        # Must not raise
        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=input_data,
            output_fn=output,
        )

        assert result == HITLResult.ABORTED

        # Status unchanged (still draft)
        row = db_conn.execute(
            "SELECT status FROM application_analysis WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        assert row[0] == "draft"

    def test_hitl_eof_mid_edit_graceful(self, db_conn):
        """EOF in the middle of an edit flow (after 'e' but before field name) -> ABORTED."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        # User types 'e' then EOF (no field name provided)
        input_data = io.StringIO("e\n")
        output = io.StringIO()

        # Must not raise even with partial edit input
        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=input_data,
            output_fn=output,
        )

        # After edit flow gets EOF for field name, it returns to main loop
        # which then hits EOF -> ABORTED
        assert result == HITLResult.ABORTED
