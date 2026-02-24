"""Unit tests for pipeline.hitl — Gate A and Gate C HITL display and interaction.

Covers: display section ordering, edit-rubric persist-and-revalidate flow,
EOF/graceful-exit handling, skip_hitl auto-confirm, confirm/abort flows,
invalid input re-prompting, HITLResult enum values, and Gate C generation
review display, actions, skip-hitl behavior, and override logging.
"""

from __future__ import annotations

import io
import json
import pathlib
import sqlite3
import uuid
from unittest.mock import patch

import pytest

from pipeline.hitl import HITLResult, display_analysis, display_generation_review
from pipeline.db.migrator import get_connection, run_migrations
from pipeline.models.lint import FixSuggestion, LintResult, LintScores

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
                     ?, ?, 'Seeking a skilled engineer.', 'captured')""",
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
            "[Enter=Confirm]",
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


# ---------------------------------------------------------------------------
# Gate C helpers
# ---------------------------------------------------------------------------


def _make_run(
    conn: sqlite3.Connection,
    application_id: str,
    run_id: str | None = None,
) -> dict:
    """Insert a run record in 'in_progress' state and return its dict."""
    rid = run_id or str(uuid.uuid4())
    now = "2026-02-22T10:00:00+00:00"
    conn.execute(
        """INSERT INTO runs
               (run_id, application_id, started_at, pipeline_version, status)
           VALUES (?, ?, ?, 'test', 'in_progress')""",
        (rid, application_id, now),
    )
    conn.commit()
    return {"run_id": rid, "application_id": application_id}


def _make_lint_result(
    pass_: bool = True,
    keyword_coverage: float = 0.85,
    quantification_rate: float = 0.60,
    estimated_resume_pages: float = 1.5,
    estimated_cover_letter_pages: float = 0.8,
    readability_grade: float = 11.2,
    failures: list[str] | None = None,
    warnings: list[str] | None = None,
    fix_suggestions: list[FixSuggestion] | None = None,
) -> LintResult:
    """Build a LintResult with configurable fields for Gate C tests."""
    scores = LintScores(
        keyword_coverage=keyword_coverage,
        quantification_rate=quantification_rate,
        repetition_count=0,
        estimated_resume_pages=estimated_resume_pages,
        estimated_cover_letter_pages=estimated_cover_letter_pages,
        readability_grade=readability_grade,
    )
    return LintResult(
        **{"pass": pass_},
        scores=scores,
        failures=failures or [],
        warnings=warnings or [],
        fix_suggestions=fix_suggestions or [],
    )


def _minimal_analysis(must_haves: list[str] | None = None) -> dict:
    """Return a minimal analysis dict for Gate C tests."""
    return {"must_haves": must_haves or [], "keywords": []}


def _call_gate_c(
    db_conn: sqlite3.Connection,
    lint: LintResult,
    analysis: dict,
    selection: list[dict],
    run: dict,
    user_input: str,
    *,
    skip_hitl: bool = False,
) -> tuple[str, str]:
    """Helper: call display_generation_review and return (result, output_text)."""
    out = io.StringIO()
    inp = io.StringIO(user_input)
    result = display_generation_review(
        lint, analysis, selection, run, {}, {},
        conn=db_conn,
        input_fn=inp,
        output_fn=out,
        skip_hitl=skip_hitl,
    )
    return result, out.getvalue()


# ---------------------------------------------------------------------------
# Story 5.5: Gate C — Display tests
# ---------------------------------------------------------------------------


class TestGateCDisplay:
    def test_display_shows_lint_pass(self, db_conn):
        """Passing LintResult → 'PASS' in output."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(pass_=True)

        _, text = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "a\n")
        assert "PASS" in text

    def test_display_shows_lint_fail(self, db_conn):
        """Failing LintResult → 'FAIL' in output."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(
            pass_=False, failures=["Keyword coverage 60% below 70% threshold"]
        )

        _, text = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "a\n")
        assert "FAIL" in text

    def test_display_shows_keyword_coverage(self, db_conn):
        """keyword_coverage=0.85 → 'Keywords: 85%' in output."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(keyword_coverage=0.85)

        _, text = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "a\n")
        assert "Keywords: 85%" in text

    def test_display_shows_quantification_rate(self, db_conn):
        """quantification_rate=0.60 → 'Bullets: 60% quantified' in output."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(quantification_rate=0.60)

        _, text = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "a\n")
        assert "Bullets: 60% quantified" in text

    def test_display_shows_page_estimates(self, db_conn):
        """Page estimates display with ~ notation."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(
            estimated_resume_pages=1.5, estimated_cover_letter_pages=0.8
        )

        _, text = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "a\n")
        assert "Resume ~1.5 pages" in text
        assert "Cover letter ~0.8 pages" in text

    def test_display_shows_readability_grade(self, db_conn):
        """readability_grade=11.2 → 'Grade: 11.2' in output."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(readability_grade=11.2)

        _, text = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "a\n")
        assert "Grade: 11.2" in text

    def test_display_shows_failures_and_suggestions(self, db_conn):
        """Failures and fix_suggestions both appear in output."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        suggestion = FixSuggestion(
            location="experience[0].bullets[2]",
            issue="exceeds 25 words",
            suggestion="Split into two bullets",
        )
        lint = _make_lint_result(
            pass_=False,
            failures=["Bullet at experience[0].bullets[2] too long"],
            fix_suggestions=[suggestion],
        )

        _, text = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "a\n")
        assert "experience[0].bullets[2]" in text
        assert "exceeds 25 words" in text
        assert "Split into two bullets" in text

    def test_display_shows_warnings(self, db_conn):
        """Warnings appear in output."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(warnings=["Repeated phrase detected: \"built and\""])

        _, text = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "a\n")
        assert "Repeated phrase" in text

    def test_display_shows_must_have_coverage(self, db_conn):
        """3 of 5 must-haves covered → '3/5 covered' and uncovered items listed."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()
        must_haves = ["Python", "Kubernetes", "CI/CD", "Stakeholder management", "Go"]
        analysis = _minimal_analysis(must_haves=must_haves)
        # Selection covers Python, Kubernetes, CI/CD but not the other two
        selection = [{"keywords_covered": ["Python", "Kubernetes", "CI/CD"]}]

        _, text = _call_gate_c(db_conn, lint, analysis, selection, run, "a\n")
        assert "3/5 covered" in text
        assert "Stakeholder management" in text
        assert "Go" in text

    def test_display_shows_atom_count(self, db_conn):
        """8 atoms in selection → 'Atoms used:       8' in output."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()
        selection = [{"keywords_covered": []} for _ in range(8)]

        _, text = _call_gate_c(db_conn, lint, _minimal_analysis(), selection, run, "a\n")
        assert "Atoms used:       8" in text

    def test_display_shows_all_must_haves_covered(self, db_conn):
        """All must-haves covered → 'Uncovered:        none' in output."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()
        must_haves = ["Python", "Docker"]
        analysis = _minimal_analysis(must_haves=must_haves)
        selection = [{"keywords_covered": ["Python", "Docker"]}]

        _, text = _call_gate_c(db_conn, lint, analysis, selection, run, "a\n")
        assert "Uncovered:        none" in text


# ---------------------------------------------------------------------------
# Story 5.5: Gate C — Action tests
# ---------------------------------------------------------------------------


class TestGateCActions:
    def test_render_action_returns_render(self, db_conn):
        """Input 'r' → function returns 'render'."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()

        result, _ = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "r\n")
        assert result == "render"

    def test_abort_action_returns_abort(self, db_conn):
        """Input 'a' → function returns 'abort'."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()

        result, _ = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "a\n")
        assert result == "abort"

    def test_abort_updates_run_status(self, db_conn):
        """Input 'a' → runs.status='aborted' and ended_at is not null."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()

        _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "a\n")

        row = db_conn.execute(
            "SELECT status, ended_at FROM runs WHERE run_id=?", (run["run_id"],)
        ).fetchone()
        assert row is not None
        assert row[0] == "aborted"
        assert row[1] is not None

    def test_override_logged_on_lint_fail_render(self, db_conn):
        """LintResult.pass=False + input 'r' → hitl_overrides contains gate_c entry."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(
            pass_=False, failures=["Keyword coverage below threshold"]
        )

        _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "r\n")

        row = db_conn.execute(
            "SELECT hitl_overrides FROM runs WHERE run_id=?", (run["run_id"],)
        ).fetchone()
        assert row is not None
        overrides = json.loads(row[0])
        assert "gate_c" in overrides
        assert overrides["gate_c"]["gate"] == "gate_c"
        assert overrides["gate_c"]["action"] == "override_lint_failure"
        assert "timestamp" in overrides["gate_c"]
        assert "Keyword coverage below threshold" in overrides["gate_c"]["overridden_failures"]

    def test_no_override_logged_on_lint_pass_render(self, db_conn):
        """LintResult.pass=True + input 'r' → hitl_overrides not modified."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(pass_=True)

        _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "r\n")

        row = db_conn.execute(
            "SELECT hitl_overrides FROM runs WHERE run_id=?", (run["run_id"],)
        ).fetchone()
        overrides = json.loads(row[0])
        assert "gate_c" not in overrides

    def test_skip_hitl_auto_renders_on_pass(self, db_conn):
        """skip_hitl=True + lint passed → returns 'render' with no output."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(pass_=True)

        out = io.StringIO()
        result = display_generation_review(
            lint, _minimal_analysis(), [], run, {}, {},
            conn=db_conn,
            output_fn=out,
            skip_hitl=True,
        )

        assert result == "render"
        assert out.getvalue() == ""

    def test_skip_hitl_fails_on_lint_failure(self, db_conn):
        """skip_hitl=True + lint failed → returns 'fail'."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(pass_=False, failures=["Keyword coverage below threshold"])

        result = display_generation_review(
            lint, _minimal_analysis(), [], run, {}, {},
            conn=db_conn,
            skip_hitl=True,
        )

        assert result == "fail"

    def test_preview_action_calls_webbrowser(self, db_conn):
        """Input 'p' then 'a' → webbrowser.open called once with a file path."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()

        with patch("webbrowser.open") as mock_open:
            _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "p\na\n")

        mock_open.assert_called_once()
        call_arg = mock_open.call_args[0][0]
        assert isinstance(call_arg, str)
        assert call_arg.startswith("file://")

    def test_preview_loops_back_to_prompt(self, db_conn):
        """Input 'p' then 'r' → preview does not exit gate; returns 'render'."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()

        with patch("webbrowser.open"):
            result, _ = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "p\nr\n")

        assert result == "render"

    def test_invalid_input_reprompts(self, db_conn):
        """Invalid input 'x' then 'r' → reprompts and ultimately returns 'render'."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()

        result, text = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "x\nr\n")

        assert result == "render"
        assert "Invalid" in text or "invalid" in text

    def test_gate_c_enter_renders(self, db_conn):
        """AC5: Empty input (Enter) at Gate C triggers render action."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()

        result, _ = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "\n")
        assert result == "render"

    def test_gate_c_enter_renders_with_lint_failure(self, db_conn):
        """AC5: Empty input at Gate C with lint failure logs override and returns render."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result(
            pass_=False, failures=["Keyword coverage below threshold"]
        )

        result, _ = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "\n")
        assert result == "render"

        row = db_conn.execute(
            "SELECT hitl_overrides FROM runs WHERE run_id=?", (run["run_id"],)
        ).fetchone()
        overrides = json.loads(row[0])
        assert "gate_c" in overrides
        assert overrides["gate_c"]["action"] == "override_lint_failure"

    def test_gate_c_prompt_text(self, db_conn):
        """AC7: Gate C prompt contains [Enter=Render] and not [R]ender."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()

        _, text = _call_gate_c(db_conn, lint, _minimal_analysis(), [], run, "a\n")
        assert "[Enter=Render]" in text
        assert "[R]ender" not in text

    def test_io_injection_pattern(self, db_conn):
        """Custom input_fn and output_fn are used instead of stdin/stdout."""
        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        lint = _make_lint_result()

        custom_out = io.StringIO()
        custom_in = io.StringIO("r\n")

        result = display_generation_review(
            lint, _minimal_analysis(), [], run, {}, {},
            conn=db_conn,
            input_fn=custom_in,
            output_fn=custom_out,
        )

        assert result == "render"
        assert len(custom_out.getvalue()) > 0  # output went to custom stream


# ---------------------------------------------------------------------------
# Story 9.3: Gate B HITL actions unchanged after display update
# ---------------------------------------------------------------------------


class TestGateBActionsUnchanged:
    """Verify Gate B confirm/abort behavior is identical to Phase 2 after display update."""

    def test_gate_b_confirm_persists_selections(self, db_conn):
        """AC7: Confirm at Gate B persists run_selections (same as Phase 2)."""
        from pipeline.generate import RESUME_ATOM_COUNT, _gate_b
        from pipeline.retriever import ScoredAtom

        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        run_id = run["run_id"]

        atoms = [
            ScoredAtom(
                atom_id=f"atom-{i:03d}",
                atom_type="achievement",
                text_canonical=f"Built system {i}",
                final_score=0.75 - i * 0.01,
                keyword_coverage_score=0.3,
                keywords_covered=["python"],
            )
            for i in range(1, RESUME_ATOM_COUNT + 1)
        ]
        coverage = []

        input_buf = io.StringIO("c\n")
        output_buf = io.StringIO()

        selected, aborted = _gate_b(
            db_conn,
            run_id,
            atoms,
            coverage,
            skip_hitl=False,
            input_fn=input_buf,
            output_fn=output_buf,
        )

        assert not aborted
        assert len(selected) == RESUME_ATOM_COUNT

        # Verify run_selections persisted
        sel_count = db_conn.execute(
            "SELECT COUNT(*) FROM run_selections WHERE run_id=?", (run_id,)
        ).fetchone()[0]
        assert sel_count == RESUME_ATOM_COUNT

    def test_gate_b_abort_marks_run_aborted(self, db_conn):
        """AC7: Abort at Gate B marks run as aborted (same as Phase 2)."""
        from pipeline.generate import _gate_b
        from pipeline.retriever import ScoredAtom

        app_id = _make_application(db_conn)
        run = _make_run(db_conn, app_id)
        run_id = run["run_id"]

        atoms = [
            ScoredAtom(
                atom_id="atom-001",
                atom_type="achievement",
                text_canonical="Built system",
                final_score=0.75,
            )
        ]
        coverage = []

        input_buf = io.StringIO("a\n")
        output_buf = io.StringIO()

        selected, aborted = _gate_b(
            db_conn,
            run_id,
            atoms,
            coverage,
            skip_hitl=False,
            input_fn=input_buf,
            output_fn=output_buf,
        )

        assert aborted
        assert selected == []

        # Run record should be aborted
        row = db_conn.execute(
            "SELECT status, ended_at FROM runs WHERE run_id=?", (run_id,)
        ).fetchone()
        assert row[0] == "aborted"
        assert row[1] is not None

        # No run_selections
        sel_count = db_conn.execute(
            "SELECT COUNT(*) FROM run_selections WHERE run_id=?", (run_id,)
        ).fetchone()[0]
        assert sel_count == 0


# ---------------------------------------------------------------------------
# Story 14.5: Enter = Confirm Default — Gate A tests
# ---------------------------------------------------------------------------


class TestGateAEnterConfirm:
    def test_gate_a_enter_confirms(self, db_conn):
        """AC1: Empty input (Enter) at Gate A confirms the analysis."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=io.StringIO("\n"),
            output_fn=io.StringIO(),
        )

        assert result == HITLResult.CONFIRMED
        row = db_conn.execute(
            "SELECT status FROM application_analysis WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        assert row[0] == "confirmed"

    def test_gate_a_c_still_confirms(self, db_conn):
        """AC2: Explicit 'c' input still confirms."""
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

    def test_gate_a_e_still_edits(self, db_conn):
        """AC2: 'e' input still enters edit flow."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        # 'e' enters edit, then EOF aborts (no field name)
        output = io.StringIO()
        result = display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=io.StringIO("e\n"),
            output_fn=output,
        )

        # After 'e' triggers edit flow, EOF causes loop back then EOF → ABORTED
        assert result == HITLResult.ABORTED
        # Edit prompt should appear in output
        assert "Edit field" in output.getvalue()

    def test_gate_a_a_still_aborts(self, db_conn):
        """AC2: 'a' input still aborts."""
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

    def test_gate_a_prompt_text(self, db_conn):
        """AC3: Gate A prompt contains [Enter=Confirm] and not [C]onfirm."""
        app_id = _make_application(db_conn)
        analysis = _make_analysis(db_conn, app_id)
        application = _make_app_dict(app_id)

        output = io.StringIO()
        display_analysis(
            analysis,
            application,
            conn=db_conn,
            input_fn=io.StringIO("c\n"),
            output_fn=output,
        )

        text = output.getvalue()
        assert "[Enter=Confirm]" in text
        assert "[C]onfirm" not in text
