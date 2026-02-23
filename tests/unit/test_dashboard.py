"""Unit tests for pipeline/dashboard.py — Company History + Atom Usage Analytics (Story 15.3)."""

from __future__ import annotations

import datetime
import uuid

import pytest

from pipeline.dashboard import atom_company_matrix, atom_usage, company_history


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _insert_application(
    conn,
    *,
    company: str,
    captured_at: str | None = None,
    status: str = "captured",
    application_id: str | None = None,
) -> str:
    app_id = application_id or str(uuid.uuid4())
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (app_id, "manual", "", captured_at or _now(), company, "Engineer", status),
    )
    conn.commit()
    return app_id


def _insert_atom(
    conn,
    *,
    atom_id: str | None = None,
    atom_type: str = "achievement",
    text_canonical: str = "Did something great",
    review_status: str = "accepted",
) -> str:
    aid = atom_id or str(uuid.uuid4())
    now = _now()
    conn.execute(
        "INSERT INTO atoms "
        "(atom_id, atom_type, text_canonical, review_status, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (aid, atom_type, text_canonical, review_status, now, now),
    )
    conn.commit()
    return aid


def _insert_run(conn, *, run_id: str, application_id: str) -> str:
    conn.execute(
        "INSERT INTO runs (run_id, application_id, status, started_at) "
        "VALUES (?, ?, ?, ?)",
        (run_id, application_id, "success", _now()),
    )
    conn.commit()
    return run_id


def _insert_run_selection(conn, *, run_id: str, atom_id: str, rank_score: float = 1.0) -> None:
    conn.execute(
        "INSERT INTO run_selections (run_id, atom_id, rank_score, rank_position) "
        "VALUES (?, ?, ?, ?)",
        (run_id, atom_id, rank_score, 1),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Company History Tests
# ---------------------------------------------------------------------------


class TestCompanyHistoryCounts:
    """AC1+AC2: Correct counts, sorted by count descending."""

    def test_company_history_counts(self, temp_db):
        _insert_application(temp_db, company="Acme Corp")
        _insert_application(temp_db, company="Acme Corp")
        _insert_application(temp_db, company="Acme Corp")
        _insert_application(temp_db, company="Beta Inc")

        result = company_history(temp_db)

        assert len(result) == 2
        assert result[0]["company"] == "Acme Corp"
        assert result[0]["count"] == 3
        assert result[0]["repeat"] is True
        assert result[1]["company"] == "Beta Inc"
        assert result[1]["count"] == 1
        assert result[1]["repeat"] is False

    def test_company_history_sorted_descending(self, temp_db):
        _insert_application(temp_db, company="Alpha")
        _insert_application(temp_db, company="Alpha")
        _insert_application(temp_db, company="Alpha")
        _insert_application(temp_db, company="Gamma")
        _insert_application(temp_db, company="Gamma")
        _insert_application(temp_db, company="Beta")

        result = company_history(temp_db)

        counts = [r["count"] for r in result]
        assert counts == [3, 2, 1]


class TestCompanyHistoryLastApplied:
    """AC1: last_applied matches most recent timestamp."""

    def test_company_history_last_applied(self, temp_db):
        _insert_application(temp_db, company="Acme Corp", captured_at="2025-01-01T00:00:00Z")
        _insert_application(temp_db, company="Acme Corp", captured_at="2025-06-15T12:00:00Z")

        result = company_history(temp_db)

        assert len(result) == 1
        assert result[0]["last_applied"] == "2025-06-15T12:00:00Z"


class TestCompanyHistoryEmpty:
    """AC7: Empty database returns empty list."""

    def test_company_history_empty_db(self, temp_db):
        result = company_history(temp_db)
        assert result == []


# ---------------------------------------------------------------------------
# Atom Usage Tests
# ---------------------------------------------------------------------------


class TestAtomUsageRanking:
    """AC4: Atoms ranked by selection count, dead weight flagged."""

    def test_atom_usage_ranking(self, temp_db):
        atom_a = _insert_atom(temp_db, atom_id="atom-a", text_canonical="Atom A")
        atom_b = _insert_atom(temp_db, atom_id="atom-b", text_canonical="Atom B")
        atom_c = _insert_atom(temp_db, atom_id="atom-c", text_canonical="Atom C")

        # Create 5 runs selecting atom_a, 2 selecting atom_b, 0 selecting atom_c
        for i in range(5):
            app_id = _insert_application(temp_db, company=f"Co-{i}")
            run_id = f"run-a-{i}"
            _insert_run(temp_db, run_id=run_id, application_id=app_id)
            _insert_run_selection(temp_db, run_id=run_id, atom_id=atom_a)

        for i in range(2):
            app_id = _insert_application(temp_db, company=f"Co-b-{i}")
            run_id = f"run-b-{i}"
            _insert_run(temp_db, run_id=run_id, application_id=app_id)
            _insert_run_selection(temp_db, run_id=run_id, atom_id=atom_b)

        result = atom_usage(temp_db)

        assert len(result) == 3
        assert result[0]["atom_id"] == "atom-a"
        assert result[0]["selection_count"] == 5
        assert result[0]["dead_weight"] is False
        assert result[1]["atom_id"] == "atom-b"
        assert result[1]["selection_count"] == 2
        assert result[1]["dead_weight"] is False
        assert result[2]["atom_id"] == "atom-c"
        assert result[2]["selection_count"] == 0
        assert result[2]["dead_weight"] is True


class TestAtomUsageExcludesRejected:
    """AC5: Rejected atoms excluded from results."""

    def test_atom_usage_excludes_rejected(self, temp_db):
        accepted_id = _insert_atom(temp_db, atom_id="atom-accepted", review_status="accepted")
        rejected_id = _insert_atom(temp_db, atom_id="atom-rejected", review_status="rejected")

        # Both atoms have run selections
        app_id = _insert_application(temp_db, company="TestCo")
        run_id = "run-mixed"
        _insert_run(temp_db, run_id=run_id, application_id=app_id)
        _insert_run_selection(temp_db, run_id=run_id, atom_id=accepted_id)
        _insert_run_selection(temp_db, run_id=run_id, atom_id=rejected_id)

        result = atom_usage(temp_db)

        atom_ids = [r["atom_id"] for r in result]
        assert "atom-accepted" in atom_ids
        assert "atom-rejected" not in atom_ids


class TestAtomUsageEmpty:
    """AC7: Empty database returns empty list."""

    def test_atom_usage_empty_db(self, temp_db):
        result = atom_usage(temp_db)
        assert result == []


# ---------------------------------------------------------------------------
# Atom-Company Matrix Tests
# ---------------------------------------------------------------------------


class TestAtomCompanyMatrix:
    """AC6: Correct atom-to-company-to-count mapping."""

    def test_atom_company_matrix(self, temp_db):
        atom_a = _insert_atom(temp_db, atom_id="atom-a", text_canonical="Atom A")
        atom_b = _insert_atom(temp_db, atom_id="atom-b", text_canonical="Atom B")

        # Atom A used for Acme Corp (2 runs) and Beta Inc (1 run)
        acme_app_1 = _insert_application(temp_db, company="Acme Corp")
        acme_app_2 = _insert_application(temp_db, company="Acme Corp")
        beta_app = _insert_application(temp_db, company="Beta Inc")

        _insert_run(temp_db, run_id="run-acme-1", application_id=acme_app_1)
        _insert_run_selection(temp_db, run_id="run-acme-1", atom_id=atom_a)
        _insert_run_selection(temp_db, run_id="run-acme-1", atom_id=atom_b)

        _insert_run(temp_db, run_id="run-acme-2", application_id=acme_app_2)
        _insert_run_selection(temp_db, run_id="run-acme-2", atom_id=atom_a)

        _insert_run(temp_db, run_id="run-beta-1", application_id=beta_app)
        _insert_run_selection(temp_db, run_id="run-beta-1", atom_id=atom_a)

        result = atom_company_matrix(temp_db)

        assert len(result) == 2

        # Atom A has 3 total usages (most used), atom B has 1
        atom_a_entry = next(r for r in result if r["atom_id"] == "atom-a")
        atom_b_entry = next(r for r in result if r["atom_id"] == "atom-b")

        assert atom_a_entry["companies"] == {"Acme Corp": 2, "Beta Inc": 1}
        assert atom_b_entry["companies"] == {"Acme Corp": 1}

        # Verify ordering: atom_a first (3 total) then atom_b (1 total)
        assert result[0]["atom_id"] == "atom-a"
        assert result[1]["atom_id"] == "atom-b"

    def test_atom_company_matrix_empty(self, temp_db):
        result = atom_company_matrix(temp_db)
        assert result == []

    def test_atom_company_matrix_excludes_rejected(self, temp_db):
        _insert_atom(temp_db, atom_id="atom-accepted", review_status="accepted")
        _insert_atom(temp_db, atom_id="atom-rejected", review_status="rejected")

        app_id = _insert_application(temp_db, company="TestCo")
        _insert_run(temp_db, run_id="run-1", application_id=app_id)
        _insert_run_selection(temp_db, run_id="run-1", atom_id="atom-accepted")
        _insert_run_selection(temp_db, run_id="run-1", atom_id="atom-rejected")

        result = atom_company_matrix(temp_db)

        atom_ids = [r["atom_id"] for r in result]
        assert "atom-accepted" in atom_ids
        assert "atom-rejected" not in atom_ids
