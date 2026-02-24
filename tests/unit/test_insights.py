"""Unit tests for Story 17.2: Low-Traction Pattern Detection in Insights.

Tests the low_traction_patterns(conn) function added to pipeline/insights.py.
Verifies detection of archetype/seniority groups with consistently low traction,
edge cases for insufficient data, and warning message format.
"""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import pytest

from pipeline.db.migrator import run_migrations
from pipeline.insights import low_traction_patterns

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"

NOW = "2026-02-23T10:00:00+00:00"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _open_db(tmp_path, suffix: str = "") -> tuple[sqlite3.Connection, str]:
    """Create fully-migrated temp DB; return (conn, db_path_str)."""
    db_path = str(tmp_path / f"test_{uuid.uuid4().hex[:8]}{suffix}.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn, db_path


def _insert_application(
    conn: sqlite3.Connection,
    app_id: str | None = None,
    status: str = "applied",
) -> str:
    if app_id is None:
        app_id = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO applications
           (application_id, source, source_url, captured_at, company, job_title, description, status)
           VALUES (?, 'manual', 'https://example.com/job', ?, 'Acme Corp', 'Engineer', 'JD text', ?)""",
        (app_id, NOW, status),
    )
    return app_id


def _insert_analysis(
    conn: sqlite3.Connection,
    app_id: str,
    role_archetype: str = "engineering",
    seniority_level: str = "senior",
    analysis_status: str = "confirmed",
) -> None:
    conn.execute(
        """INSERT INTO application_analysis
           (application_id, role_archetype, seniority_level, status,
            rubric, must_haves, keywords, analysis_version, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            app_id, role_archetype, seniority_level, analysis_status,
            '{"keyword_coverage": 0.5}', '["Python"]', '["python"]',
            "abc123:claude", NOW, NOW,
        ),
    )


def _seed_group(
    conn: sqlite3.Connection,
    count: int,
    role_archetype: str,
    seniority_level: str,
    status: str,
) -> list[str]:
    """Seed `count` applications with given archetype/seniority/status combo."""
    app_ids = []
    for _ in range(count):
        app_id = _insert_application(conn, status=status)
        _insert_analysis(conn, app_id, role_archetype=role_archetype, seniority_level=seniority_level)
        app_ids.append(app_id)
    conn.commit()
    return app_ids


# ---------------------------------------------------------------------------
# Story 17.2 Tests (from spec Test Definition)
# ---------------------------------------------------------------------------


class TestLowTractionDetection:
    """Tests for low_traction_patterns function (Story 17.2 ACs)."""

    def test_low_traction_detected(self, tmp_path):
        """Seed DB with 4 rejected applications in same archetype/seniority; verify pattern detected."""
        conn, _ = _open_db(tmp_path)
        _seed_group(conn, 4, "engineering", "senior", "rejected")

        patterns = low_traction_patterns(conn)
        conn.close()

        assert len(patterns) == 1
        p = patterns[0]
        assert p["role_archetype"] == "engineering"
        assert p["seniority_level"] == "senior"
        assert p["total_applications"] == 4
        assert p["progressed_count"] == 0

    def test_no_traction_when_progressed(self, tmp_path):
        """Seed 5 applications where 2 have interviewing status; verify no pattern for that group."""
        conn, _ = _open_db(tmp_path)
        _seed_group(conn, 3, "product", "mid", "rejected")
        _seed_group(conn, 2, "product", "mid", "interviewing")

        patterns = low_traction_patterns(conn)
        conn.close()

        # product/mid has 2 interviewing — not low traction
        product_mid = [p for p in patterns if p["role_archetype"] == "product" and p["seniority_level"] == "mid"]
        assert len(product_mid) == 0

    def test_insufficient_data_excluded(self, tmp_path):
        """Seed 2 applications in a group; verify no pattern returned (below threshold)."""
        conn, _ = _open_db(tmp_path)
        _seed_group(conn, 2, "data", "senior", "rejected")

        patterns = low_traction_patterns(conn)
        conn.close()

        assert len(patterns) == 0

    def test_multiple_groups_detected(self, tmp_path):
        """Seed multiple groups: some low-traction, some not. Verify correct groups flagged."""
        conn, _ = _open_db(tmp_path)
        # Low traction: engineering/senior (3 rejected)
        _seed_group(conn, 3, "engineering", "senior", "rejected")
        # Low traction: operations/mid (4 applied, none progressed)
        _seed_group(conn, 4, "operations", "mid", "applied")
        # Not low traction: product/senior (5 apps, 2 interviewing)
        _seed_group(conn, 3, "product", "senior", "rejected")
        _seed_group(conn, 2, "product", "senior", "interviewing")

        patterns = low_traction_patterns(conn)
        conn.close()

        flagged_keys = {(p["role_archetype"], p["seniority_level"]) for p in patterns}
        assert ("engineering", "senior") in flagged_keys
        assert ("operations", "mid") in flagged_keys
        assert ("product", "senior") not in flagged_keys

    def test_in_progress_apps_excluded(self, tmp_path):
        """Seed apps in captured/drafted status; verify they are not counted toward minimum."""
        conn, _ = _open_db(tmp_path)
        # 5 captured/drafted apps — not counted
        _seed_group(conn, 3, "design", "mid", "captured")
        _seed_group(conn, 2, "design", "mid", "drafted")

        patterns = low_traction_patterns(conn)
        conn.close()

        # captured/drafted should not be counted — no terminal data
        assert len(patterns) == 0

    def test_empty_database(self, tmp_path):
        """Call low_traction_patterns on empty DB; verify empty list returned without exception."""
        conn, _ = _open_db(tmp_path)

        patterns = low_traction_patterns(conn)
        conn.close()

        assert patterns == []

    def test_warning_message_format(self, tmp_path):
        """Verify the warning string matches the PRD-specified format."""
        conn, _ = _open_db(tmp_path)
        _seed_group(conn, 3, "engineering", "senior", "rejected")

        patterns = low_traction_patterns(conn)
        conn.close()

        assert len(patterns) == 1
        warning = patterns[0]["warning"]
        assert "Low traction detected:" in warning
        assert "engineering/senior" in warning
        assert "3 applications" in warning
        assert "no interviews" in warning

    def test_mixed_statuses_in_group_flagged(self, tmp_path):
        """Seed group with applied + rejected (none progressed); verify flagged."""
        conn, _ = _open_db(tmp_path)
        _seed_group(conn, 2, "leadership", "director", "applied")
        _seed_group(conn, 1, "leadership", "director", "rejected")

        patterns = low_traction_patterns(conn)
        flagged = any(p["role_archetype"] == "leadership" and p["seniority_level"] == "director" for p in patterns)
        conn.close()

        assert flagged

    def test_mixed_statuses_not_flagged_when_one_progresses(self, tmp_path):
        """Add one interviewing to a previously low-traction group; verify no longer flagged."""
        conn, _ = _open_db(tmp_path)
        _seed_group(conn, 2, "leadership", "director", "applied")
        _seed_group(conn, 1, "leadership", "director", "rejected")
        _seed_group(conn, 1, "leadership", "director", "interviewing")

        patterns = low_traction_patterns(conn)
        conn.close()

        flagged = any(p["role_archetype"] == "leadership" and p["seniority_level"] == "director" for p in patterns)
        assert not flagged


# ---------------------------------------------------------------------------
# Story 17.4 Edge Case Tests
# ---------------------------------------------------------------------------


class TestLowTractionEdgeCases:
    """Edge case tests added by Story 17.4."""

    def test_no_feedback_in_traction_analysis(self, tmp_path):
        """Applications with status transitions but no feedback: traction analysis works correctly."""
        conn, db_path = _open_db(tmp_path)
        _seed_group(conn, 3, "engineering", "mid", "rejected")
        # No application_feedback records inserted

        patterns = low_traction_patterns(conn)
        conn.close()

        # Should detect pattern based on status alone
        assert len(patterns) == 1
        assert patterns[0]["role_archetype"] == "engineering"
        assert patterns[0]["seniority_level"] == "mid"

    def test_application_without_analysis_excluded(self, tmp_path):
        """Applications with runs but no analysis record are excluded from traction analysis."""
        conn, _ = _open_db(tmp_path)
        # Insert apps without analysis records
        for _ in range(5):
            app_id = _insert_application(conn, status="rejected")
            # Intentionally NO analysis record inserted
        conn.commit()

        patterns = low_traction_patterns(conn)
        conn.close()

        # No analysis → no archetype/seniority → not included
        assert len(patterns) == 0

    def test_feedback_plus_traction_independence(self, tmp_path):
        """Verify low_traction_patterns uses status data only; feedback does not affect traction detection."""
        conn, db_path = _open_db(tmp_path)
        app_ids = _seed_group(conn, 3, "product", "senior", "rejected")

        # Insert feedback records for these applications
        for app_id in app_ids:
            conn.execute(
                """INSERT INTO application_feedback
                   (feedback_id, application_id, feedback_text, feedback_source, recorded_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (str(uuid.uuid4()), app_id, "Need more cloud experience", "recruiter", NOW),
            )
        conn.commit()

        patterns = low_traction_patterns(conn)
        conn.close()

        # Traction is still detected (status-based)
        assert len(patterns) == 1
        p = patterns[0]
        assert p["role_archetype"] == "product"
        assert p["seniority_level"] == "senior"
        # The warning should NOT reference feedback text
        assert "cloud experience" not in p["warning"]
        assert "recruiter" not in p["warning"]

    def test_empty_database_all_features_no_crash(self, tmp_path):
        """Run low_traction_patterns against completely empty DB; verify no crashes."""
        conn, _ = _open_db(tmp_path)

        # Should return empty list without any exception
        patterns = low_traction_patterns(conn)
        conn.close()

        assert patterns == []

    def test_exactly_three_threshold(self, tmp_path):
        """Verify exactly 3 applications triggers analysis (boundary condition)."""
        conn, _ = _open_db(tmp_path)
        _seed_group(conn, 3, "data", "mid", "rejected")

        patterns = low_traction_patterns(conn)
        conn.close()

        assert len(patterns) == 1
        assert patterns[0]["total_applications"] == 3

    def test_offer_counts_as_progressed(self, tmp_path):
        """Applications with 'offer' status count as progressed (not low traction)."""
        conn, _ = _open_db(tmp_path)
        _seed_group(conn, 3, "product", "mid", "rejected")
        _seed_group(conn, 1, "product", "mid", "offer")

        patterns = low_traction_patterns(conn)
        conn.close()

        # 1 offer = progressed > 0 → not low traction
        flagged = any(p["role_archetype"] == "product" and p["seniority_level"] == "mid" for p in patterns)
        assert not flagged
