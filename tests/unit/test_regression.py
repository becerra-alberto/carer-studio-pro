"""Unit tests for pipeline/regression.py — Regression Runner Mock Mode (Story 11.1).

Tests cover: mock mode all-pass, fixture mismatch producing FAIL,
minor reordering producing WARN, single fixture filtering, performance,
skip_hitl enforcement, and DB result storage.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from pipeline.db.migrator import get_connection, run_migrations
from pipeline.regression import (
    GOLDEN_DIR,
    _compare_selection,
    _discover_fixtures,
    _load_fixture,
    _run_fixture,
    _worst_status,
    run_regressions,
)

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


@pytest.fixture()
def results_db(tmp_path):
    """Create a temporary database for storing regression results."""
    db_path = str(tmp_path / "results.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    return db_path


# ---------------------------------------------------------------------------
# Helper assertions
# ---------------------------------------------------------------------------


def _assert_fixture_result_valid(result: dict) -> None:
    """Assert that a fixture result dict has all required fields."""
    assert "fixture_name" in result
    assert result["analysis_status"] in ("pass", "warn", "fail")
    assert result["selection_status"] in ("pass", "warn", "fail")
    assert result["lint_status"] in ("pass", "warn", "fail")
    assert result["overall_status"] in ("pass", "warn", "fail")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestWorstStatus:
    """Unit tests for _worst_status helper."""

    def test_all_pass(self):
        assert _worst_status("pass", "pass", "pass") == "pass"

    def test_warn_beats_pass(self):
        assert _worst_status("pass", "warn", "pass") == "warn"

    def test_fail_beats_all(self):
        assert _worst_status("pass", "warn", "fail") == "fail"


class TestCompareSelection:
    """Unit tests for _compare_selection helper."""

    def test_exact_match_pass(self):
        ids = ["a", "b", "c"]
        status, diffs = _compare_selection(ids, ids[:])
        assert status == "pass"

    def test_same_set_different_order_warn(self):
        expected = ["a", "b", "c"]
        actual = ["c", "a", "b"]
        status, diffs = _compare_selection(expected, actual)
        assert status == "warn"
        assert diffs.get("reordered") is True

    def test_atoms_added_fail(self):
        expected = ["a", "b"]
        actual = ["a", "b", "c"]
        status, diffs = _compare_selection(expected, actual)
        assert status == "fail"
        assert "c" in diffs.get("added", [])

    def test_atoms_removed_fail(self):
        expected = ["a", "b", "c"]
        actual = ["a", "b"]
        status, diffs = _compare_selection(expected, actual)
        assert status == "fail"
        assert "c" in diffs.get("removed", [])


class TestDiscoverFixtures:
    """Unit tests for fixture discovery."""

    def test_discovers_all_fixtures(self):
        fixtures = _discover_fixtures()
        assert len(fixtures) >= 3
        names = {f.name for f in fixtures}
        assert "senior_data_engineer" in names
        assert "engineering_manager" in names
        assert "staff_consultant" in names

    def test_filter_single_fixture(self):
        fixtures = _discover_fixtures(["senior_data_engineer"])
        assert len(fixtures) == 1
        assert fixtures[0].name == "senior_data_engineer"

    def test_filter_nonexistent_fixture(self):
        fixtures = _discover_fixtures(["nonexistent_fixture"])
        assert len(fixtures) == 0


class TestMockModeAllPass:
    """AC1: Mock mode all-pass on 3 fixtures."""

    def test_mock_mode_all_pass(self, results_db):
        """All 3 fixtures produce overall_status=pass with zero claude -p calls."""
        with patch("subprocess.run") as mock_subprocess:
            result = run_regressions(db_path=results_db)

        # No subprocess calls (no claude -p invocations)
        mock_subprocess.assert_not_called()

        assert result["mode"] == "mock"
        assert result["overall_status"] == "pass"
        assert len(result["fixture_results"]) == 3

        for fixture_result in result["fixture_results"]:
            _assert_fixture_result_valid(fixture_result)
            assert fixture_result["overall_status"] == "pass"
            assert fixture_result["analysis_status"] == "pass"
            assert fixture_result["selection_status"] == "pass"
            assert fixture_result["lint_status"] == "pass"


class TestFixtureMismatchFail:
    """AC2: Fixture mismatch produces FAIL."""

    def test_fixture_mismatch_fail(self, results_db, tmp_path):
        """When expected_selection.json includes a non-selected atom_id, selection FAIL."""
        import shutil

        # Copy the senior_data_engineer fixture to a temp location
        fixture_src = GOLDEN_DIR / "senior_data_engineer"
        fixture_dst = tmp_path / "golden" / "senior_data_engineer"
        shutil.copytree(fixture_src, fixture_dst)

        # Modify expected_selection.json to include a bogus atom_id
        selection_path = fixture_dst / "expected_selection.json"
        selection = json.loads(selection_path.read_text())
        # Replace first atom with a non-existent one
        selection["ranked_atom_ids"][0] = "nonexistent-atom-999"
        selection_path.write_text(json.dumps(selection))

        # Patch GOLDEN_DIR to point to our modified fixture
        with patch("pipeline.regression.GOLDEN_DIR", tmp_path / "golden"):
            result = run_regressions(
                fixture_names=["senior_data_engineer"],
                db_path=results_db,
            )

        assert len(result["fixture_results"]) == 1
        fr = result["fixture_results"][0]
        assert fr["selection_status"] == "fail"
        assert fr["overall_status"] == "fail"


class TestMinorReorderWarn:
    """AC3: Minor reordering produces WARN."""

    def test_minor_reorder_warn(self, results_db, tmp_path):
        """Same atom_ids in different order produces selection_status=warn."""
        import shutil

        fixture_src = GOLDEN_DIR / "senior_data_engineer"
        fixture_dst = tmp_path / "golden" / "senior_data_engineer"
        shutil.copytree(fixture_src, fixture_dst)

        # First, run the fixture normally to find out what the retriever returns
        fixture_dir = fixture_dst
        fixture = _load_fixture(fixture_dir)
        expected_selection = fixture["expected_selection"]
        ranked_ids = expected_selection["ranked_atom_ids"][:12]

        # Swap positions 0 and 1 in expected_selection
        swapped = ranked_ids[:]
        swapped[0], swapped[1] = swapped[1], swapped[0]

        selection_path = fixture_dst / "expected_selection.json"
        selection = json.loads(selection_path.read_text())
        selection["ranked_atom_ids"] = swapped + selection["ranked_atom_ids"][12:]
        selection_path.write_text(json.dumps(selection))

        with patch("pipeline.regression.GOLDEN_DIR", tmp_path / "golden"):
            result = run_regressions(
                fixture_names=["senior_data_engineer"],
                db_path=results_db,
            )

        assert len(result["fixture_results"]) == 1
        fr = result["fixture_results"][0]
        assert fr["selection_status"] == "warn"
        assert fr["overall_status"] == "warn"


class TestSingleFixture:
    """AC4: Single fixture via --fixture."""

    def test_single_fixture(self, results_db):
        """Only the named fixture is executed."""
        result = run_regressions(
            fixture_names=["senior_data_engineer"],
            db_path=results_db,
        )

        assert len(result["fixture_results"]) == 1
        assert result["fixture_results"][0]["fixture_name"] == "senior_data_engineer"
        assert result["fixture_names"] == ["senior_data_engineer"]


class TestPerformance:
    """AC5: Performance under 60 seconds."""

    def test_performance_60s(self, results_db):
        """All 3 fixtures complete in under 60 seconds."""
        start = time.monotonic()
        result = run_regressions(db_path=results_db)
        elapsed = time.monotonic() - start

        assert elapsed < 60.0, f"Regression run took {elapsed:.1f}s, exceeds 60s limit"
        assert len(result["fixture_results"]) == 3


class TestSkipHitl:
    """AC6: skip_hitl always passed."""

    def test_skip_hitl(self, results_db):
        """Verify no HITL prompts appear during regression.

        The regression runner never invokes any pipeline function that triggers
        HITL gates. It uses rank_atoms (pure function, no HITL) and lint_outputs
        (pure function, no HITL). Mock mode skips LLM calls entirely.
        This test verifies by running successfully with no interactive prompts.
        """
        # Patch input() to fail if called — this would catch any HITL prompt
        with patch("builtins.input", side_effect=AssertionError("HITL prompt triggered")):
            result = run_regressions(db_path=results_db)

        assert result["overall_status"] == "pass"
        assert len(result["fixture_results"]) == 3


class TestResultsStored:
    """AC7: Results stored in DB tables."""

    def test_results_stored(self, results_db):
        """Correct rows in regression_runs and regression_fixture_results."""
        result = run_regressions(db_path=results_db)
        run_id = result["regression_run_id"]

        conn = get_connection(results_db)
        try:
            # Check regression_runs
            row = conn.execute(
                "SELECT regression_run_id, mode, overall_status, prompt_versions, fixture_names "
                "FROM regression_runs WHERE regression_run_id = ?",
                (run_id,),
            ).fetchone()

            assert row is not None
            assert row[0] == run_id
            assert row[1] == "mock"
            assert row[2] == result["overall_status"]

            prompt_versions = json.loads(row[3])
            assert isinstance(prompt_versions, dict)
            assert len(prompt_versions) > 0

            fixture_names = json.loads(row[4])
            assert len(fixture_names) == 3

            # Check regression_fixture_results
            fixture_rows = conn.execute(
                "SELECT fixture_name, analysis_status, selection_status, "
                "lint_status, overall_status, analysis_diffs, selection_diffs, "
                "lint_scores, lint_threshold_results "
                "FROM regression_fixture_results WHERE regression_run_id = ?",
                (run_id,),
            ).fetchall()

            assert len(fixture_rows) == 3

            for frow in fixture_rows:
                fixture_name = frow[0]
                assert fixture_name in fixture_names
                assert frow[1] in ("pass", "warn", "fail")  # analysis_status
                assert frow[2] in ("pass", "warn", "fail")  # selection_status
                assert frow[3] in ("pass", "warn", "fail")  # lint_status
                assert frow[4] in ("pass", "warn", "fail")  # overall_status

                # JSON fields should be parseable
                analysis_diffs = json.loads(frow[5])
                assert isinstance(analysis_diffs, dict)
                selection_diffs = json.loads(frow[6])
                assert isinstance(selection_diffs, dict)
                lint_scores = json.loads(frow[7])
                assert isinstance(lint_scores, dict)
                threshold_results = json.loads(frow[8])
                assert isinstance(threshold_results, dict)

        finally:
            conn.close()
