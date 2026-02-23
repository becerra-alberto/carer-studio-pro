"""Tests for pipeline.atom_health — atom database health report."""

from __future__ import annotations

import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from pipeline.atom_health import atom_health_report, format_health_report


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _iso_ago(months: float) -> str:
    """Return an ISO timestamp approximately `months` months ago."""
    dt = datetime.now(timezone.utc) - timedelta(days=months * 30.44)
    return dt.isoformat()


def _insert_role(conn, role_id: str, company: str, title: str) -> None:
    conn.execute(
        "INSERT INTO roles (role_id, company, title) VALUES (?, ?, ?)",
        (role_id, company, title),
    )
    conn.commit()


def _insert_atom(
    conn,
    *,
    atom_id: str | None = None,
    role_id: str | None = None,
    review_status: str = "accepted",
    metrics: str | None = None,
    retirement_status: str | None = None,
    retirement_reason: str | None = None,
    created_at: str | None = None,
) -> str:
    aid = atom_id or str(uuid.uuid4())
    now = _now_iso()
    conn.execute(
        "INSERT INTO atoms "
        "(atom_id, role_id, atom_type, text_canonical, review_status, "
        "metrics, retirement_status, retirement_reason, created_at, updated_at) "
        "VALUES (?, ?, 'achievement', 'test atom', ?, ?, ?, ?, ?, ?)",
        (
            aid,
            role_id,
            review_status,
            metrics,
            retirement_status,
            retirement_reason,
            created_at or now,
            now,
        ),
    )
    conn.commit()
    return aid


def _insert_run_selection(conn, atom_id: str) -> str:
    """Insert a run + run_selection linking to the given atom."""
    # Need a run first, which needs an application
    app_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, description) "
        "VALUES (?, 'manual', 'http://example.com', ?, 'Acme Corp', 'Engineer', 'JD text')",
        (app_id, _now_iso()),
    )
    conn.execute(
        "INSERT INTO runs (run_id, application_id, status, started_at) "
        "VALUES (?, ?, 'success', ?)",
        (run_id, app_id, _now_iso()),
    )
    conn.execute(
        "INSERT INTO run_selections (run_id, atom_id, rank_score, rank_position) "
        "VALUES (?, ?, 1.0, 1)",
        (run_id, atom_id),
    )
    conn.commit()
    return run_id


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestAtomHealthReportAllFields:
    """AC1: atom_health_report returns complete report dict."""

    def test_atom_health_report_all_fields(self, temp_db):
        role_id = "role-1"
        _insert_role(temp_db, role_id, "Acme", "Engineer")
        _insert_role(temp_db, "role-2", "Beta Corp", "Manager")
        _insert_role(temp_db, "role-3", "Gamma Inc", "Designer")

        # Accepted atoms linked to role-1
        a1 = _insert_atom(temp_db, role_id=role_id, review_status="accepted")
        a2 = _insert_atom(temp_db, role_id=role_id, review_status="accepted")
        # Pending atom
        _insert_atom(temp_db, review_status="pending")
        # Retired atom
        _insert_atom(
            temp_db, role_id=role_id, review_status="accepted",
            retirement_status="retired", retirement_reason="stale",
        )

        # Selection for a1
        _insert_run_selection(temp_db, a1)

        report = atom_health_report(temp_db)

        expected_keys = {
            "last_created_at",
            "last_updated_at",
            "recency_buckets",
            "pending_count",
            "unquantified_count",
            "zero_selection_count",
            "retired_count",
            "coverage_gaps",
        }
        assert set(report.keys()) == expected_keys
        assert report["last_created_at"] is not None
        assert report["last_updated_at"] is not None
        assert report["pending_count"] == 1
        assert report["retired_count"] == 1
        # a2 is accepted + non-retired + never selected
        assert report["zero_selection_count"] == 1
        # role-2 and role-3 have no accepted atoms
        assert len(report["coverage_gaps"]) == 2


class TestRecencyBuckets:
    """AC2: Recency buckets are correct."""

    def test_recency_buckets(self, temp_db):
        # Seed 10 accepted atoms across all four buckets
        # <6mo: 3 atoms
        for _ in range(3):
            _insert_atom(temp_db, created_at=_iso_ago(2))
        # 6-18mo: 2 atoms
        for _ in range(2):
            _insert_atom(temp_db, created_at=_iso_ago(12))
        # 18-36mo: 3 atoms
        for _ in range(3):
            _insert_atom(temp_db, created_at=_iso_ago(24))
        # 3+yr: 2 atoms
        for _ in range(2):
            _insert_atom(temp_db, created_at=_iso_ago(48))

        report = atom_health_report(temp_db)
        buckets = report["recency_buckets"]

        assert buckets["<6mo"] == 3
        assert buckets["6-18mo"] == 2
        assert buckets["18-36mo"] == 3
        assert buckets["3+yr"] == 2
        assert sum(buckets.values()) == 10


class TestPendingCount:
    """AC3: Pending count accurate."""

    def test_pending_count(self, temp_db):
        for _ in range(5):
            _insert_atom(temp_db, review_status="pending")
        for _ in range(10):
            _insert_atom(temp_db, review_status="accepted")

        report = atom_health_report(temp_db)
        assert report["pending_count"] == 5


class TestUnquantifiedCount:
    """AC4: Unquantified count accurate."""

    def test_unquantified_count(self, temp_db):
        # 3 with NULL metrics
        for _ in range(3):
            _insert_atom(temp_db, metrics=None)
        # 2 with empty string
        for _ in range(2):
            _insert_atom(temp_db, metrics="")
        # 1 with empty JSON object
        _insert_atom(temp_db, metrics="{}")
        # 4 with real metrics
        for _ in range(4):
            _insert_atom(temp_db, metrics='{"revenue": "$500K"}')

        report = atom_health_report(temp_db)
        assert report["unquantified_count"] == 6


class TestZeroSelectionCount:
    """AC5: Zero-selection count accurate."""

    def test_zero_selection_count(self, temp_db):
        atoms = []
        for _ in range(8):
            atoms.append(_insert_atom(temp_db))

        # Select 3 of them
        for atom_id in atoms[:3]:
            _insert_run_selection(temp_db, atom_id)

        report = atom_health_report(temp_db)
        assert report["zero_selection_count"] == 5


class TestRetiredCount:
    """AC6: Retired count accurate."""

    def test_retired_count(self, temp_db):
        for _ in range(2):
            _insert_atom(
                temp_db, retirement_status="retired",
                retirement_reason="outdated",
            )
        for _ in range(8):
            _insert_atom(temp_db)

        report = atom_health_report(temp_db)
        assert report["retired_count"] == 2


class TestCoverageGaps:
    """AC7: Coverage gaps detected."""

    def test_coverage_gaps(self, temp_db):
        _insert_role(temp_db, "r1", "Alpha Co", "Developer")
        _insert_role(temp_db, "r2", "Beta Co", "Designer")
        _insert_role(temp_db, "r3", "Gamma Co", "Manager")

        # r1 and r2 have accepted atoms
        _insert_atom(temp_db, role_id="r1")
        _insert_atom(temp_db, role_id="r2")

        report = atom_health_report(temp_db)
        gaps = report["coverage_gaps"]

        assert len(gaps) == 1
        assert gaps[0]["role_id"] == "r3"
        assert gaps[0]["company"] == "Gamma Co"
        assert gaps[0]["title"] == "Manager"


class TestRetiredExcludedFromZeroSelection:
    """AC9: Retired atoms excluded from zero-selection count."""

    def test_retired_excluded_from_zero_selection(self, temp_db):
        # Retired atom with no selections — should NOT count in zero_selection
        _insert_atom(
            temp_db, retirement_status="retired",
            retirement_reason="stale",
        )
        # Active accepted atom with no selections — should count
        _insert_atom(temp_db)

        report = atom_health_report(temp_db)
        assert report["zero_selection_count"] == 1
        assert report["retired_count"] == 1


class TestEmptyDatabase:
    """Edge case: empty DB after migrations."""

    def test_empty_database(self, temp_db):
        report = atom_health_report(temp_db)

        assert report["last_created_at"] is None
        assert report["last_updated_at"] is None
        assert report["pending_count"] == 0
        assert report["unquantified_count"] == 0
        assert report["zero_selection_count"] == 0
        assert report["retired_count"] == 0
        assert report["coverage_gaps"] == []
        assert sum(report["recency_buckets"].values()) == 0


class TestFormatHealthReport:
    """format_health_report produces readable output."""

    def test_format_contains_sections(self, temp_db):
        _insert_atom(temp_db, review_status="pending")
        report = atom_health_report(temp_db)
        output = format_health_report(report)

        assert "Atom Health Report" in output
        assert "Freshness" in output
        assert "Recency" in output
        assert "Counts" in output
        assert "Coverage Gaps" in output


class TestCLIEntryPoint:
    """AC8: CLI entry point works."""

    def test_cli_entry_point(self, tmp_path):
        from pipeline.db.migrator import run_migrations

        db_path = tmp_path / "cli_test.db"
        run_migrations(str(db_path))

        result = subprocess.run(
            [
                sys.executable, "-c",
                "from pipeline.cli import atom_health_cli; "
                f"atom_health_cli(['--db', '{db_path}'])",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, f"stderr: {result.stderr}"
        assert "Atom Health Report" in result.stdout
        assert "Freshness" in result.stdout
        assert "Recency" in result.stdout
        assert "Counts" in result.stdout
        assert "Coverage Gaps" in result.stdout
