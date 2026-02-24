"""Unit tests for Story 17.3: Cross-Run Diff for Real Applications.

Tests diff_runs(conn, baseline, current) and format_run_diff(diff) from
pipeline/diff.py. Verifies atom selection diffs, rank position changes,
lint score directions, must-have coverage changes, and error handling.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

import pytest

from pipeline.db.migrator import run_migrations
from pipeline.diff import diff_runs, format_run_diff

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
    conn.commit()
    return app_id


def _insert_run(
    conn: sqlite3.Connection,
    run_id: str,
    app_id: str,
    status: str = "success",
) -> None:
    conn.execute(
        """INSERT INTO runs
           (run_id, application_id, started_at, pipeline_version, status)
           VALUES (?, ?, ?, 'test-1.0', ?)""",
        (run_id, app_id, NOW, status),
    )
    conn.commit()


def _insert_selections(
    conn: sqlite3.Connection,
    run_id: str,
    atoms: list[tuple[str, int, float]],  # (atom_id, rank_position, rank_score)
) -> None:
    """Insert run_selections rows: [(atom_id, rank_position, rank_score), ...]."""
    for atom_id, rank_pos, rank_score in atoms:
        conn.execute(
            """INSERT INTO run_selections
               (run_id, atom_id, rank_score, rank_position)
               VALUES (?, ?, ?, ?)""",
            (run_id, atom_id, rank_score, rank_pos),
        )
    conn.commit()


def _insert_run_outputs(
    conn: sqlite3.Connection,
    run_id: str,
    lint_report: dict | None = None,
) -> None:
    lint_json = json.dumps(lint_report) if lint_report is not None else None
    conn.execute(
        """INSERT INTO run_outputs (run_id, lint_report_json)
           VALUES (?, ?)""",
        (run_id, lint_json),
    )
    conn.commit()


def _make_lint_report(
    keyword_coverage: float = 0.75,
    quantification_rate: float = 0.60,
    estimated_resume_pages: float = 1.0,
    must_have_coverage: list[str] | None = None,
) -> dict:
    return {
        "scores": {
            "keyword_coverage": keyword_coverage,
            "quantification_rate": quantification_rate,
            "estimated_resume_pages": estimated_resume_pages,
        },
        "must_have_coverage": must_have_coverage or [],
    }


# ---------------------------------------------------------------------------
# Story 17.3 Tests (from spec Test Definition)
# ---------------------------------------------------------------------------


class TestDiffRunsCore:
    """Core diff_runs tests (Story 17.3 ACs)."""

    def test_diff_runs_same_app(self, tmp_path):
        """Seed two runs for same app with different selections and lint scores; verify correct diff output."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-a-001"
        run_b = "run-b-001"

        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        _insert_selections(conn, run_a, [("a1", 1, 0.9), ("a2", 2, 0.8), ("a3", 3, 0.7)])
        _insert_selections(conn, run_b, [("a1", 1, 0.9), ("a2", 2, 0.8), ("a4", 3, 0.7)])
        _insert_run_outputs(conn, run_a, _make_lint_report(keyword_coverage=0.75))
        _insert_run_outputs(conn, run_b, _make_lint_report(keyword_coverage=0.85))

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        assert diff["baseline_id"] == run_a
        assert diff["current_id"] == run_b
        assert diff["application_id"] == app_id
        assert "a4" in diff["atoms_added"]
        assert "a3" in diff["atoms_removed"]
        assert diff["metric_changes"]["keyword_coverage"]["direction"] == "improved"

    def test_diff_runs_different_app_error(self, tmp_path):
        """Two runs for different applications should raise ValueError with correct message."""
        conn, _ = _open_db(tmp_path)
        app_id_1 = _insert_application(conn)
        app_id_2 = _insert_application(conn)
        run_a = "run-diff-a"
        run_b = "run-diff-b"
        _insert_run(conn, run_a, app_id_1)
        _insert_run(conn, run_b, app_id_2)
        _insert_run_outputs(conn, run_a)
        _insert_run_outputs(conn, run_b)

        with pytest.raises(ValueError, match="different applications"):
            diff_runs(conn, run_a, run_b)
        conn.close()

    def test_diff_runs_failed_run_error(self, tmp_path):
        """One successful run and one failed run should raise ValueError."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-ok"
        run_b = "run-fail"
        _insert_run(conn, run_a, app_id, status="success")
        _insert_run(conn, run_b, app_id, status="failed")
        _insert_run_outputs(conn, run_a)

        with pytest.raises(ValueError, match="failed"):
            diff_runs(conn, run_a, run_b)
        conn.close()

    def test_diff_runs_not_found_error(self, tmp_path):
        """Nonexistent run_id should raise ValueError with 'not found' message."""
        conn, _ = _open_db(tmp_path)

        with pytest.raises(ValueError, match="not found|Run not found"):
            diff_runs(conn, "nonexistent-run-x", "nonexistent-run-y")
        conn.close()

    def test_atoms_added_removed(self, tmp_path):
        """Verify atoms_added and atoms_removed lists are correct and sorted."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-ar-a"
        run_b = "run-ar-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)

        # baseline: a1, a2, a3, a4
        _insert_selections(conn, run_a, [("a1", 1, 0.9), ("a2", 2, 0.8), ("a3", 3, 0.7), ("a4", 4, 0.6)])
        # current: a1, a2, a5, a6
        _insert_selections(conn, run_b, [("a1", 1, 0.9), ("a2", 2, 0.8), ("a5", 3, 0.7), ("a6", 4, 0.6)])
        _insert_run_outputs(conn, run_a)
        _insert_run_outputs(conn, run_b)

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        assert diff["atoms_added"] == ["a5", "a6"]
        assert diff["atoms_removed"] == ["a3", "a4"]

    def test_rank_position_changes(self, tmp_path):
        """Same atoms at different ranks should produce rank change entries."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-rank-a"
        run_b = "run-rank-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        _insert_selections(conn, run_a, [("a1", 1, 0.9), ("a2", 2, 0.8)])
        _insert_selections(conn, run_b, [("a2", 1, 0.9), ("a1", 3, 0.6)])
        _insert_run_outputs(conn, run_a)
        _insert_run_outputs(conn, run_b)

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        rank_changes = {rc["atom_id"]: rc for rc in diff["rank_changes"]}
        assert "a1" in rank_changes
        assert rank_changes["a1"]["baseline_rank"] == 1
        assert rank_changes["a1"]["current_rank"] == 3
        assert "a2" in rank_changes
        assert rank_changes["a2"]["baseline_rank"] == 2
        assert rank_changes["a2"]["current_rank"] == 1

    def test_lint_score_directions(self, tmp_path):
        """Verify direction classification uses _METRIC_HIGHER_IS_BETTER semantics."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-lint-a"
        run_b = "run-lint-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        _insert_selections(conn, run_a, [("a1", 1, 0.9)])
        _insert_selections(conn, run_b, [("a1", 1, 0.9)])

        baseline_lint = {
            "scores": {
                "keyword_coverage": 0.75,  # higher is better
                "quantification_rate": 0.60,  # higher is better
                "estimated_resume_pages": 2.0,  # lower is better
            },
            "must_have_coverage": [],
        }
        current_lint = {
            "scores": {
                "keyword_coverage": 0.85,  # +0.10 → improved
                "quantification_rate": 0.55,  # -0.05 → regressed
                "estimated_resume_pages": 1.5,  # -0.5 → improved (lower is better)
            },
            "must_have_coverage": [],
        }
        _insert_run_outputs(conn, run_a, baseline_lint)
        _insert_run_outputs(conn, run_b, current_lint)

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        assert diff["metric_changes"]["keyword_coverage"]["direction"] == "improved"
        assert diff["metric_changes"]["quantification_rate"]["direction"] == "regressed"
        assert diff["metric_changes"]["estimated_resume_pages"]["direction"] == "improved"

    def test_must_have_coverage_diff(self, tmp_path):
        """Verify must-have coverage gained/lost lists are correct."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-mh-a"
        run_b = "run-mh-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        _insert_selections(conn, run_a, [("a1", 1, 0.9)])
        _insert_selections(conn, run_b, [("a1", 1, 0.9)])

        _insert_run_outputs(conn, run_a, {
            "scores": {}, "must_have_coverage": ["Python", "Docker"],
        })
        _insert_run_outputs(conn, run_b, {
            "scores": {}, "must_have_coverage": ["Python", "Docker", "Kubernetes"],
        })

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        assert diff["must_haves_gained"] == ["Kubernetes"]
        assert diff["must_haves_lost"] == []

    def test_format_run_diff(self, tmp_path):
        """format_run_diff output must include header, sections, and summary."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-fmt-a"
        run_b = "run-fmt-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        _insert_selections(conn, run_a, [("a1", 1, 0.9), ("a2", 2, 0.8)])
        _insert_selections(conn, run_b, [("a1", 1, 0.9), ("a3", 2, 0.8)])
        _insert_run_outputs(conn, run_a, _make_lint_report(keyword_coverage=0.75))
        _insert_run_outputs(conn, run_b, _make_lint_report(keyword_coverage=0.85))

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        output = format_run_diff(diff)
        assert f"=== Run Diff: {run_a} -> {run_b} ===" in output
        assert "Summary:" in output

    def test_identical_runs_diff(self, tmp_path):
        """Two runs with identical selections and scores produce empty changes and 'unchanged' directions."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-id-a"
        run_b = "run-id-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        _insert_selections(conn, run_a, [("a1", 1, 0.9), ("a2", 2, 0.8)])
        _insert_selections(conn, run_b, [("a1", 1, 0.9), ("a2", 2, 0.8)])
        lint = _make_lint_report(keyword_coverage=0.75, quantification_rate=0.60)
        _insert_run_outputs(conn, run_a, lint)
        _insert_run_outputs(conn, run_b, lint)

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        assert diff["atoms_added"] == []
        assert diff["atoms_removed"] == []
        assert diff["rank_changes"] == []
        for mc in diff["metric_changes"].values():
            assert mc["direction"] == "unchanged"


# ---------------------------------------------------------------------------
# Story 17.4 Edge Case Tests
# ---------------------------------------------------------------------------


class TestDiffRunsEdgeCases:
    """Edge case tests added by Story 17.4."""

    def test_diff_runs_different_app_error_message_contains_app_ids(self, tmp_path):
        """ValueError message should identify both application IDs."""
        conn, _ = _open_db(tmp_path)
        app_id_1 = _insert_application(conn)
        app_id_2 = _insert_application(conn)
        run_a = "run-ca-a"
        run_b = "run-ca-b"
        _insert_run(conn, run_a, app_id_1)
        _insert_run(conn, run_b, app_id_2)
        _insert_run_outputs(conn, run_a)
        _insert_run_outputs(conn, run_b)

        with pytest.raises(ValueError) as exc_info:
            diff_runs(conn, run_a, run_b)
        conn.close()

        error_msg = str(exc_info.value)
        assert app_id_1 in error_msg
        assert app_id_2 in error_msg

    def test_run_with_no_lint_report(self, tmp_path):
        """A run with NULL lint_report_json produces a diff without lint score sections (no error)."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-nl-a"
        run_b = "run-nl-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        _insert_selections(conn, run_a, [("a1", 1, 0.9)])
        _insert_selections(conn, run_b, [("a1", 1, 0.9), ("a2", 2, 0.8)])
        # NULL lint reports (no outputs inserted, or null json)
        _insert_run_outputs(conn, run_a, None)
        _insert_run_outputs(conn, run_b, None)

        # Should not raise an exception
        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        assert diff["atoms_added"] == ["a2"]
        assert diff["metric_changes"] == {}  # no lint data
        assert diff["must_haves_gained"] == []
        assert diff["must_haves_lost"] == []

    def test_diff_runs_with_empty_baseline_selections(self, tmp_path):
        """Baseline has no selections; current has selections → all as added."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-es-a"
        run_b = "run-es-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        # Baseline: no selections
        _insert_selections(conn, run_a, [])
        # Current: 3 atoms
        _insert_selections(conn, run_b, [("b1", 1, 0.9), ("b2", 2, 0.8), ("b3", 3, 0.7)])
        _insert_run_outputs(conn, run_a)
        _insert_run_outputs(conn, run_b)

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        assert diff["atoms_added"] == ["b1", "b2", "b3"]
        assert diff["atoms_removed"] == []

    def test_diff_runs_with_empty_current_selections(self, tmp_path):
        """Current has no selections; baseline has selections → all as removed."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-ec-a"
        run_b = "run-ec-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        _insert_selections(conn, run_a, [("c1", 1, 0.9), ("c2", 2, 0.8)])
        _insert_selections(conn, run_b, [])
        _insert_run_outputs(conn, run_a)
        _insert_run_outputs(conn, run_b)

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        assert diff["atoms_removed"] == ["c1", "c2"]
        assert diff["atoms_added"] == []

    def test_must_have_coverage_lost(self, tmp_path):
        """Verify must_haves_lost when current covers fewer must-haves than baseline."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-ml-a"
        run_b = "run-ml-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        _insert_selections(conn, run_a, [("a1", 1, 0.9)])
        _insert_selections(conn, run_b, [("a1", 1, 0.9)])
        _insert_run_outputs(conn, run_a, {
            "scores": {}, "must_have_coverage": ["Python", "AWS", "Kubernetes"],
        })
        _insert_run_outputs(conn, run_b, {
            "scores": {}, "must_have_coverage": ["Python"],
        })

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        assert "AWS" in diff["must_haves_lost"]
        assert "Kubernetes" in diff["must_haves_lost"]
        assert diff["must_haves_gained"] == []

    def test_empty_database_diff_raises_not_found(self, tmp_path):
        """diff_runs on empty DB with any run IDs raises ValueError (run not found)."""
        conn, _ = _open_db(tmp_path)

        with pytest.raises(ValueError, match="not found|Run not found"):
            diff_runs(conn, "ghost-run-1", "ghost-run-2")
        conn.close()

    def test_format_run_diff_no_changes(self, tmp_path):
        """format_run_diff on a diff with no changes still produces valid output."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-fnc-a"
        run_b = "run-fnc-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        _insert_selections(conn, run_a, [("a1", 1, 0.9)])
        _insert_selections(conn, run_b, [("a1", 1, 0.9)])
        _insert_run_outputs(conn, run_a)
        _insert_run_outputs(conn, run_b)

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        output = format_run_diff(diff)
        assert f"=== Run Diff: {run_a} -> {run_b} ===" in output
        # Should not crash and should contain summary
        assert "Summary:" in output

    def test_lint_score_unchanged_direction(self, tmp_path):
        """Equal scores should produce direction = 'unchanged'."""
        conn, _ = _open_db(tmp_path)
        app_id = _insert_application(conn)
        run_a = "run-unch-a"
        run_b = "run-unch-b"
        _insert_run(conn, run_a, app_id)
        _insert_run(conn, run_b, app_id)
        _insert_selections(conn, run_a, [("a1", 1, 0.9)])
        _insert_selections(conn, run_b, [("a1", 1, 0.9)])
        same_lint = _make_lint_report(keyword_coverage=0.8, quantification_rate=0.7)
        _insert_run_outputs(conn, run_a, same_lint)
        _insert_run_outputs(conn, run_b, same_lint)

        diff = diff_runs(conn, run_a, run_b)
        conn.close()

        for mc in diff["metric_changes"].values():
            assert mc["direction"] == "unchanged"
            assert abs(mc["delta"]) < 1e-9
