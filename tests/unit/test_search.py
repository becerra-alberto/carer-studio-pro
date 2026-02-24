"""Tests for pipeline.search — search/filter CLI command."""

import json
import uuid

import pytest

from pipeline.search import format_search_results, search_applications


def _insert_application(conn, *, company="TestCo", job_title="Engineer",
                        status="captured", captured_at="2026-02-10T12:00:00Z"):
    """Helper: insert a minimal application row and return its ID."""
    app_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO applications (application_id, source, source_url, captured_at, "
        "company, job_title, location, description, status, notes) "
        "VALUES (?, 'manual', 'https://example.com', ?, ?, ?, '', 'Job desc', ?, '')",
        (app_id, captured_at, company, job_title, status),
    )
    conn.commit()
    return app_id


def _insert_run(conn, app_id, *, lint_score=None):
    """Helper: insert a run + run_outputs for an application."""
    run_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO runs (run_id, application_id, status, started_at) "
        "VALUES (?, ?, 'success', '2026-02-10T12:00:00Z')",
        (run_id, app_id),
    )
    lint_json = None
    if lint_score is not None:
        lint_json = json.dumps({"overall_score": lint_score})
    conn.execute(
        "INSERT INTO run_outputs (run_id, lint_report_json) VALUES (?, ?)",
        (run_id, lint_json),
    )
    conn.commit()
    return run_id


def _insert_run_selection(conn, run_id, atom_id):
    """Helper: insert a run_selection linking a run to an atom."""
    conn.execute(
        "INSERT INTO run_selections (run_id, atom_id, rank_score, rank_position) "
        "VALUES (?, ?, 1.0, 1)",
        (run_id, atom_id),
    )
    conn.commit()


class TestSearchByCompany:
    def test_search_by_company(self, temp_db):
        _insert_application(temp_db, company="Acme Corp")
        _insert_application(temp_db, company="Acme Corp")
        _insert_application(temp_db, company="Beta Inc")

        results = search_applications(temp_db, company="acme")
        assert len(results) == 2
        assert all(r["company"] == "Acme Corp" for r in results)

    def test_search_by_company_case_insensitive(self, temp_db):
        _insert_application(temp_db, company="Acme Corp")

        results = search_applications(temp_db, company="ACME")
        assert len(results) == 1
        assert results[0]["company"] == "Acme Corp"


class TestSearchByRole:
    def test_search_by_role(self, temp_db):
        _insert_application(temp_db, job_title="Senior Engineer")
        _insert_application(temp_db, job_title="Product Manager")

        results = search_applications(temp_db, role="engineer")
        assert len(results) == 1
        assert results[0]["job_title"] == "Senior Engineer"


class TestSearchByStatus:
    def test_search_by_status(self, temp_db):
        _insert_application(temp_db, status="captured")
        _insert_application(temp_db, status="drafted")
        _insert_application(temp_db, status="applied")

        results = search_applications(temp_db, status="applied")
        assert len(results) == 1
        assert results[0]["status"] == "applied"


class TestSearchByDateRange:
    def test_search_by_date_range(self, temp_db):
        _insert_application(temp_db, captured_at="2026-01-15T12:00:00Z")
        _insert_application(temp_db, captured_at="2026-02-10T12:00:00Z")
        _insert_application(temp_db, captured_at="2026-02-20T12:00:00Z")

        results = search_applications(temp_db, since="2026-02-01", until="2026-02-15")
        assert len(results) == 1
        assert "2026-02-10" in results[0]["captured_at"]


class TestSearchByAtom:
    def test_search_by_atom(self, temp_db):
        app_a = _insert_application(temp_db, company="AppA")
        app_b = _insert_application(temp_db, company="AppB")
        _insert_application(temp_db, company="AppC")

        atom_x = "atom_x_" + str(uuid.uuid4())[:8]
        run_a = _insert_run(temp_db, app_a)
        run_b = _insert_run(temp_db, app_b)
        _insert_run_selection(temp_db, run_a, atom_x)
        _insert_run_selection(temp_db, run_b, atom_x)

        results = search_applications(temp_db, atom_id=atom_x)
        assert len(results) == 2
        companies = {r["company"] for r in results}
        assert companies == {"AppA", "AppB"}


class TestSearchCombinedFilters:
    def test_search_combined_filters(self, temp_db):
        _insert_application(temp_db, company="Acme Corp", status="applied")
        _insert_application(temp_db, company="Acme Corp", status="drafted")
        _insert_application(temp_db, company="Acme Corp", status="captured")

        results = search_applications(temp_db, company="acme", status="applied")
        assert len(results) == 1
        assert results[0]["company"] == "Acme Corp"
        assert results[0]["status"] == "applied"


class TestSearchLimits:
    def test_search_default_limit(self, temp_db):
        for i in range(60):
            _insert_application(
                temp_db,
                company=f"Co{i}",
                captured_at=f"2026-01-{(i % 28) + 1:02d}T12:00:00Z",
            )

        results = search_applications(temp_db)
        assert len(results) == 50

    def test_search_custom_limit(self, temp_db):
        for i in range(60):
            _insert_application(
                temp_db,
                company=f"Co{i}",
                captured_at=f"2026-01-{(i % 28) + 1:02d}T12:00:00Z",
            )

        results = search_applications(temp_db, limit=10)
        assert len(results) == 10


class TestSearchNoResults:
    def test_search_no_results(self, temp_db):
        results = search_applications(temp_db, company="nonexistent")
        assert results == []


class TestSearchLintScore:
    def test_search_includes_lint_score(self, temp_db):
        app_id = _insert_application(temp_db, company="ScoreCo")
        _insert_run(temp_db, app_id, lint_score=0.85)

        results = search_applications(temp_db, company="ScoreCo")
        assert len(results) == 1
        assert results[0]["lint_score"] == "0.85"


class TestSearchCLIEntryPoint:
    def test_search_cli_entry_point(self):
        from pipeline.cli import search_cli
        assert callable(search_cli)


class TestFormatSearchResults:
    def test_format_no_results(self):
        assert format_search_results([]) == "No applications found."

    def test_format_with_results(self):
        results = [{
            "application_id": "abc123",
            "company": "TestCo",
            "job_title": "Engineer",
            "status": "captured",
            "captured_at": "2026-02-10T12:00:00Z",
            "lint_score": "0.85",
        }]
        output = format_search_results(results)
        assert "TestCo" in output
        assert "Engineer" in output
        assert "0.85" in output
