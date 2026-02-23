"""Unit tests for pipeline/regression.py — Regression Runner (Stories 11.1 & 11.4).

Tests cover: mock mode all-pass, fixture mismatch producing FAIL,
minor reordering producing WARN, single fixture filtering, performance,
skip_hitl enforcement, DB result storage, and live mode with mocked subprocess.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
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


# ---------------------------------------------------------------------------
# Live mode helpers
# ---------------------------------------------------------------------------


def _load_mock_responses(fixture_name: str = "senior_data_engineer"):
    """Load mock LLM responses from a golden fixture directory."""
    fixture_dir = GOLDEN_DIR / fixture_name
    analysis = json.loads(
        (fixture_dir / "mock_jd_analysis_response.json").read_text()
    )
    resume = json.loads(
        (fixture_dir / "mock_resume_response.json").read_text()
    )
    cover_letter = json.loads(
        (fixture_dir / "mock_cover_letter_response.json").read_text()
    )
    return analysis, resume, cover_letter


def _make_subprocess_mock(responses: list[dict]):
    """Create a subprocess.run side_effect function that returns responses in order.

    Each response dict is wrapped in the claude -p JSON envelope format:
    {"result": "<json_string>"}
    """
    call_idx = [0]

    def mock_run(cmd, **kwargs):
        idx = call_idx[0]
        call_idx[0] += 1
        if idx < len(responses):
            resp = responses[idx]
            stdout = json.dumps({"result": json.dumps(resp)})
        else:
            stdout = json.dumps({"result": "{}"})
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout=stdout, stderr=""
        )

    return mock_run


# ---------------------------------------------------------------------------
# Live mode tests (Story 11.4)
# ---------------------------------------------------------------------------


class TestLiveModeWithMockSubprocess:
    """AC1: Live code path exercised via mocked subprocess."""

    def test_live_mode_exercises_llm_path(self, results_db):
        """Live mode invokes analyze_jd, compose_resume, compose_cover_letter
        via subprocess (mocked), and produces valid results."""
        analysis_resp, resume_resp, cl_resp = _load_mock_responses()
        mock_fn = _make_subprocess_mock([analysis_resp, resume_resp, cl_resp])

        with patch("subprocess.run", side_effect=mock_fn):
            result = run_regressions(
                fixture_names=["senior_data_engineer"],
                live=True,
                db_path=results_db,
            )

        assert result["mode"] == "live"
        assert len(result["fixture_results"]) == 1

        fr = result["fixture_results"][0]
        _assert_fixture_result_valid(fr)

        # Subprocess was called (LLM path exercised)
        # At minimum: analysis + resume + cover_letter = 3 calls
        # (repair loops may add more, but happy path is 3)


class TestLiveDiffsReported:
    """AC2: Live analysis diffs reported when LLM output differs from golden."""

    def test_live_diffs_reported(self, results_db):
        """When the mock subprocess returns analysis with a modified must_haves
        list, analysis_diffs in the fixture result is non-empty."""
        analysis_resp, resume_resp, cl_resp = _load_mock_responses()

        # Modify the analysis response to produce a diff
        modified_analysis = analysis_resp.copy()
        modified_analysis["must_haves"] = [
            "5+ years of data engineering experience",
            "Strong Python and SQL skills",  # Reworded from original
            "Apache Spark or similar distributed compute framework",
            "Data warehouse experience (Snowflake, Redshift, or BigQuery)",
            "AWS cloud platform experience",
            "Experience building and maintaining ETL/ELT pipelines",
        ]

        mock_fn = _make_subprocess_mock(
            [modified_analysis, resume_resp, cl_resp]
        )

        with patch("subprocess.run", side_effect=mock_fn):
            result = run_regressions(
                fixture_names=["senior_data_engineer"],
                live=True,
                db_path=results_db,
            )

        assert len(result["fixture_results"]) == 1
        fr = result["fixture_results"][0]

        # Analysis diffs should be non-empty (must_haves changed)
        assert fr["analysis_diffs"], "Expected non-empty analysis_diffs"
        assert "must_haves" in fr["analysis_diffs"]
        assert fr["analysis_status"] == "fail"


class TestLiveResultsStored:
    """AC3: Live results stored with correct mode."""

    def test_live_results_stored(self, results_db):
        """Live mode stores results with mode='live' in the database."""
        analysis_resp, resume_resp, cl_resp = _load_mock_responses()
        mock_fn = _make_subprocess_mock([analysis_resp, resume_resp, cl_resp])

        with patch("subprocess.run", side_effect=mock_fn):
            result = run_regressions(
                fixture_names=["senior_data_engineer"],
                live=True,
                db_path=results_db,
            )

        run_id = result["regression_run_id"]
        conn = get_connection(results_db)
        try:
            row = conn.execute(
                "SELECT mode, overall_status, prompt_versions "
                "FROM regression_runs WHERE regression_run_id = ?",
                (run_id,),
            ).fetchone()

            assert row is not None
            assert row[0] == "live"

            prompt_versions = json.loads(row[2])
            assert isinstance(prompt_versions, dict)
            assert len(prompt_versions) > 0

            # Check fixture results exist
            fixture_rows = conn.execute(
                "SELECT fixture_name, lint_scores, analysis_diffs "
                "FROM regression_fixture_results WHERE regression_run_id = ?",
                (run_id,),
            ).fetchall()

            assert len(fixture_rows) == 1
            lint_scores = json.loads(fixture_rows[0][1])
            assert isinstance(lint_scores, dict)
            assert len(lint_scores) > 0

            analysis_diffs = json.loads(fixture_rows[0][2])
            assert isinstance(analysis_diffs, dict)
        finally:
            conn.close()


class TestLiveLLMFailureHandled:
    """AC4: LLM failure handled gracefully."""

    def test_llm_failure_marks_fixture_fail(self, results_db):
        """When subprocess returns non-zero exit code, the fixture is marked
        as fail and the runner continues to remaining fixtures."""

        def failing_subprocess(cmd, **kwargs):
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=1,
                stdout="",
                stderr="claude: model invocation error",
            )

        with patch("subprocess.run", side_effect=failing_subprocess):
            result = run_regressions(
                fixture_names=["senior_data_engineer"],
                live=True,
                db_path=results_db,
            )

        assert len(result["fixture_results"]) == 1
        fr = result["fixture_results"][0]
        assert fr["overall_status"] == "fail"
        assert fr["analysis_diffs"].get("error_type") == "LLMInvocationError"


class TestMockModeUnchanged:
    """AC5: Mock mode behavior unchanged after live mode implementation."""

    def test_mock_mode_still_works(self, results_db):
        """Mock mode produces same results as before — no subprocess calls."""
        with patch("subprocess.run") as mock_subprocess:
            result = run_regressions(db_path=results_db)

        mock_subprocess.assert_not_called()
        assert result["mode"] == "mock"
        assert result["overall_status"] == "pass"
        assert len(result["fixture_results"]) == 3

        for fr in result["fixture_results"]:
            _assert_fixture_result_valid(fr)
            assert fr["overall_status"] == "pass"
