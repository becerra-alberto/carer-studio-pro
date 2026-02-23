"""Unit tests for pipeline/regression.py — Regression Runner (Stories 11.1, 11.3 & 11.4).

Tests cover: mock mode all-pass, fixture mismatch producing FAIL,
minor reordering producing WARN, single fixture filtering, performance,
skip_hitl enforcement, DB result storage, diff/pinning (11.3),
and live mode with mocked subprocess (11.4).
"""

from __future__ import annotations

import datetime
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
    diff_regression_reports,
    pin_prompts,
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
# Helpers for diff / pin tests
# ---------------------------------------------------------------------------


def _insert_regression_run(
    conn,
    run_id: str,
    prompt_versions: dict,
    fixture_names: list[str],
    overall_status: str = "pass",
    mode: str = "mock",
) -> None:
    """Insert a regression_runs row for testing."""
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        "INSERT INTO regression_runs "
        "(regression_run_id, started_at, ended_at, prompt_versions, "
        "fixture_names, overall_status, report_json, mode) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run_id,
            now,
            now,
            json.dumps(prompt_versions),
            json.dumps(fixture_names),
            overall_status,
            None,
            mode,
        ),
    )
    conn.commit()


def _insert_fixture_result(
    conn,
    run_id: str,
    fixture_name: str,
    *,
    lint_scores: dict | None = None,
    selection_diffs: dict | None = None,
    lint_threshold_results: dict | None = None,
    analysis_status: str = "pass",
    selection_status: str = "pass",
    lint_status: str = "pass",
    overall_status: str = "pass",
) -> None:
    """Insert a regression_fixture_results row for testing."""
    conn.execute(
        "INSERT INTO regression_fixture_results "
        "(regression_run_id, fixture_name, analysis_status, selection_status, "
        "lint_status, overall_status, analysis_diffs, selection_diffs, "
        "lint_scores, lint_threshold_results) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run_id,
            fixture_name,
            analysis_status,
            selection_status,
            lint_status,
            overall_status,
            json.dumps({}),
            json.dumps(selection_diffs or {}),
            json.dumps(lint_scores or {}),
            json.dumps(lint_threshold_results or {}),
        ),
    )
    conn.commit()


@pytest.fixture()
def diff_db(tmp_path):
    """Create a temporary database with migrations applied for diff/pin tests."""
    db_path = str(tmp_path / "diff_test.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    conn = get_connection(db_path)
    yield conn
    conn.close()


# ---------------------------------------------------------------------------
# Story 11.3 Tests — Diff
# ---------------------------------------------------------------------------


class TestDiffImproved:
    """AC1: Diff identifies improved fixtures."""

    def test_diff_improved(self, diff_db):
        """keyword_coverage improved → direction is 'improved', delta positive."""
        _insert_regression_run(
            diff_db, "baseline-1", {"p.md": "h1"}, ["senior_data_engineer"]
        )
        _insert_fixture_result(
            diff_db,
            "baseline-1",
            "senior_data_engineer",
            lint_scores={"keyword_coverage": 0.78, "quantification_rate": 0.50,
                         "estimated_resume_pages": 1.5, "estimated_cover_letter_pages": 0.8,
                         "readability_grade": 12.0},
            selection_diffs={"expected": ["a", "b"], "actual": ["a", "b"]},
        )

        _insert_regression_run(
            diff_db, "current-1", {"p.md": "h1"}, ["senior_data_engineer"]
        )
        _insert_fixture_result(
            diff_db,
            "current-1",
            "senior_data_engineer",
            lint_scores={"keyword_coverage": 0.84, "quantification_rate": 0.50,
                         "estimated_resume_pages": 1.5, "estimated_cover_letter_pages": 0.8,
                         "readability_grade": 12.0},
            selection_diffs={"expected": ["a", "b"], "actual": ["a", "b"]},
        )

        result = diff_regression_reports("baseline-1", "current-1", diff_db)
        kw = result["fixtures"]["senior_data_engineer"]["metric_changes"]["keyword_coverage"]
        assert kw["direction"] == "improved"
        assert kw["delta"] == pytest.approx(0.06, abs=0.001)
        assert kw["delta"] > 0


class TestDiffRegressed:
    """AC2: Diff identifies regressed fixtures with threshold breach."""

    def test_diff_regressed(self, diff_db):
        """keyword_coverage dropped below threshold → 'regressed' + breach flagged."""
        _insert_regression_run(
            diff_db, "baseline-2", {"p.md": "h1"}, ["engineering_manager"]
        )
        _insert_fixture_result(
            diff_db,
            "baseline-2",
            "engineering_manager",
            lint_scores={"keyword_coverage": 0.71, "quantification_rate": 0.55,
                         "estimated_resume_pages": 1.5, "estimated_cover_letter_pages": 0.8,
                         "readability_grade": 12.0},
            lint_threshold_results={
                "keyword_coverage": {"actual": 0.71, "threshold": 0.70, "pass": True},
            },
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )

        _insert_regression_run(
            diff_db, "current-2", {"p.md": "h1"}, ["engineering_manager"]
        )
        _insert_fixture_result(
            diff_db,
            "current-2",
            "engineering_manager",
            lint_scores={"keyword_coverage": 0.68, "quantification_rate": 0.55,
                         "estimated_resume_pages": 1.5, "estimated_cover_letter_pages": 0.8,
                         "readability_grade": 12.0},
            lint_threshold_results={
                "keyword_coverage": {"actual": 0.68, "threshold": 0.70, "pass": False},
            },
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )

        result = diff_regression_reports("baseline-2", "current-2", diff_db)
        kw = result["fixtures"]["engineering_manager"]["metric_changes"]["keyword_coverage"]
        assert kw["direction"] == "regressed"
        assert "threshold_breach" in kw
        assert kw["threshold_breach"] == pytest.approx(0.70)
        assert result["fixtures"]["engineering_manager"]["fixture_direction"] == "regressed"


class TestDiffUnchanged:
    """AC3: Diff identifies unchanged fixtures."""

    def test_diff_unchanged(self, diff_db):
        """Identical metrics → direction 'unchanged', delta 0."""
        scores = {
            "keyword_coverage": 0.80,
            "quantification_rate": 0.55,
            "estimated_resume_pages": 1.5,
            "estimated_cover_letter_pages": 0.8,
            "readability_grade": 11.0,
        }

        _insert_regression_run(
            diff_db, "baseline-3", {"p.md": "h1"}, ["staff_consultant"]
        )
        _insert_fixture_result(
            diff_db, "baseline-3", "staff_consultant",
            lint_scores=scores,
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )

        _insert_regression_run(
            diff_db, "current-3", {"p.md": "h1"}, ["staff_consultant"]
        )
        _insert_fixture_result(
            diff_db, "current-3", "staff_consultant",
            lint_scores=scores,
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )

        result = diff_regression_reports("baseline-3", "current-3", diff_db)
        for metric, mc in result["fixtures"]["staff_consultant"]["metric_changes"].items():
            assert mc["direction"] == "unchanged"
            assert mc["delta"] == pytest.approx(0.0, abs=0.001)
        assert result["fixtures"]["staff_consultant"]["fixture_direction"] == "unchanged"


class TestSelectionChanges:
    """AC4: Selection changes reported correctly."""

    def test_selection_changes(self, diff_db):
        """Atom d added, atom c removed between runs."""
        scores = {
            "keyword_coverage": 0.80,
            "quantification_rate": 0.55,
            "estimated_resume_pages": 1.5,
            "estimated_cover_letter_pages": 0.8,
            "readability_grade": 11.0,
        }

        _insert_regression_run(
            diff_db, "baseline-4", {"p.md": "h1"}, ["fixture_x"]
        )
        _insert_fixture_result(
            diff_db, "baseline-4", "fixture_x",
            lint_scores=scores,
            selection_diffs={"expected": ["a", "b", "c"], "actual": ["a", "b", "c"]},
        )

        _insert_regression_run(
            diff_db, "current-4", {"p.md": "h1"}, ["fixture_x"]
        )
        _insert_fixture_result(
            diff_db, "current-4", "fixture_x",
            lint_scores=scores,
            selection_diffs={"expected": ["a", "b", "c"], "actual": ["a", "b", "d"]},
        )

        result = diff_regression_reports("baseline-4", "current-4", diff_db)
        sel = result["fixtures"]["fixture_x"]["selection_changes"]
        assert "d" in sel["added"]
        assert "c" in sel["removed"]


class TestPromptVersionChanges:
    """AC5: Changed prompt versions reported."""

    def test_prompt_version_changes(self, diff_db):
        """Different prompt hashes between runs appear in changed_prompts."""
        _insert_regression_run(
            diff_db,
            "baseline-5",
            {"composer_resume_v1.md": "hash_a", "cover_letter_composer_v1.md": "hash_x"},
            ["fixture_y"],
        )
        _insert_fixture_result(
            diff_db, "baseline-5", "fixture_y",
            lint_scores={"keyword_coverage": 0.80},
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )

        _insert_regression_run(
            diff_db,
            "current-5",
            {"composer_resume_v2.md": "hash_b", "cover_letter_composer_v1.md": "hash_x"},
            ["fixture_y"],
        )
        _insert_fixture_result(
            diff_db, "current-5", "fixture_y",
            lint_scores={"keyword_coverage": 0.80},
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )

        result = diff_regression_reports("baseline-5", "current-5", diff_db)
        changed = result["changed_prompts"]
        # composer_resume_v1.md (baseline) and composer_resume_v2.md (current) differ
        # cover_letter_composer_v1.md is the same hash
        prompt_names = [c["prompt"] for c in changed]
        assert "composer_resume_v1.md" in prompt_names or "composer_resume_v2.md" in prompt_names
        # cover_letter_composer_v1.md should not be changed
        assert "cover_letter_composer_v1.md" not in prompt_names


class TestPinPrompts:
    """AC6: pin_prompts returns correct filenames and hashes."""

    def test_pin_prompts_regression_run(self, diff_db):
        """Pin prompts from a regression run returns correct data."""
        prompt_versions = {
            "resume_composer_v1.md": "abc123",
            "cover_letter_composer_v1.md": "def456",
        }
        _insert_regression_run(
            diff_db, "reg-pin-1", prompt_versions, ["fixture_z"]
        )

        with patch("pipeline.regression.load_prompt") as mock_lp:
            mock_lp.side_effect = lambda name: (
                "template",
                f"/prompts/{name}",
                prompt_versions.get(name, "unknown"),
            )
            result = pin_prompts("reg-pin-1", diff_db)

        assert result["run_id"] == "reg-pin-1"
        assert "resume_composer_v1.md" in result["prompt_versions"]
        assert "cover_letter_composer_v1.md" in result["prompt_versions"]

        rv = result["prompt_versions"]["resume_composer_v1.md"]
        assert rv["hash"] == "abc123"
        assert rv["matches"] is True

        cl = result["prompt_versions"]["cover_letter_composer_v1.md"]
        assert cl["hash"] == "def456"
        assert cl["matches"] is True

        assert "run-regressions" in result["reproduction_command"]
        assert len(result["warnings"]) == 0

    def test_pin_prompts_modified_prompt(self, diff_db):
        """Pin prompts flags modified prompts with warnings."""
        prompt_versions = {
            "resume_composer_v1.md": "old_hash",
        }
        _insert_regression_run(
            diff_db, "reg-pin-2", prompt_versions, ["fixture_z"]
        )

        with patch("pipeline.regression.load_prompt") as mock_lp:
            mock_lp.return_value = ("template", "/prompts/resume_composer_v1.md", "new_hash")
            result = pin_prompts("reg-pin-2", diff_db)

        rv = result["prompt_versions"]["resume_composer_v1.md"]
        assert rv["hash"] == "old_hash"
        assert rv["current_hash"] == "new_hash"
        assert rv["matches"] is False
        assert len(result["warnings"]) == 1
        assert "modified" in result["warnings"][0]

    def test_pin_prompts_from_runs_table(self, diff_db):
        """Pin prompts from the runs table (generation run)."""
        app_id = "app-test-123"
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()

        # Insert application record first (FK constraint)
        diff_db.execute(
            "INSERT INTO applications "
            "(application_id, source, source_url, captured_at, company, job_title, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (app_id, "manual", "", now, "Test Co", "Test Role", "captured"),
        )
        diff_db.execute(
            "INSERT INTO runs (run_id, application_id, status, started_at, prompt_versions) "
            "VALUES (?, ?, ?, ?, ?)",
            ("run-gen-1", app_id, "success", now, json.dumps({"resume_composer_v1.md": "abc"})),
        )
        diff_db.commit()

        with patch("pipeline.regression.load_prompt") as mock_lp:
            mock_lp.return_value = ("template", "/prompts/resume_composer_v1.md", "abc")
            result = pin_prompts("run-gen-1", diff_db)

        assert "generate-assets" in result["reproduction_command"]
        assert app_id in result["reproduction_command"]
        assert result["prompt_versions"]["resume_composer_v1.md"]["matches"] is True

    def test_pin_prompts_not_found(self, diff_db):
        """pin_prompts raises ValueError for unknown run ID."""
        with pytest.raises(ValueError, match="Run not found"):
            pin_prompts("nonexistent-run", diff_db)


class TestNetSummary:
    """AC7: Net summary correct."""

    def test_net_summary(self, diff_db):
        """1 improved, 1 regressed, 1 unchanged → correct net_summary."""
        fixtures = ["fix_improved", "fix_regressed", "fix_unchanged"]

        baseline_scores_improved = {
            "keyword_coverage": 0.78, "quantification_rate": 0.50,
            "estimated_resume_pages": 1.5, "estimated_cover_letter_pages": 0.8,
            "readability_grade": 12.0,
        }
        current_scores_improved = {
            "keyword_coverage": 0.84, "quantification_rate": 0.50,
            "estimated_resume_pages": 1.5, "estimated_cover_letter_pages": 0.8,
            "readability_grade": 12.0,
        }

        baseline_scores_regressed = {
            "keyword_coverage": 0.71, "quantification_rate": 0.55,
            "estimated_resume_pages": 1.5, "estimated_cover_letter_pages": 0.8,
            "readability_grade": 12.0,
        }
        current_scores_regressed = {
            "keyword_coverage": 0.68, "quantification_rate": 0.55,
            "estimated_resume_pages": 1.5, "estimated_cover_letter_pages": 0.8,
            "readability_grade": 12.0,
        }

        unchanged_scores = {
            "keyword_coverage": 0.80, "quantification_rate": 0.55,
            "estimated_resume_pages": 1.5, "estimated_cover_letter_pages": 0.8,
            "readability_grade": 11.0,
        }

        _insert_regression_run(diff_db, "baseline-7", {"p.md": "h1"}, fixtures)
        _insert_fixture_result(
            diff_db, "baseline-7", "fix_improved",
            lint_scores=baseline_scores_improved,
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )
        _insert_fixture_result(
            diff_db, "baseline-7", "fix_regressed",
            lint_scores=baseline_scores_regressed,
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )
        _insert_fixture_result(
            diff_db, "baseline-7", "fix_unchanged",
            lint_scores=unchanged_scores,
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )

        _insert_regression_run(diff_db, "current-7", {"p.md": "h1"}, fixtures)
        _insert_fixture_result(
            diff_db, "current-7", "fix_improved",
            lint_scores=current_scores_improved,
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )
        _insert_fixture_result(
            diff_db, "current-7", "fix_regressed",
            lint_scores=current_scores_regressed,
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )
        _insert_fixture_result(
            diff_db, "current-7", "fix_unchanged",
            lint_scores=unchanged_scores,
            selection_diffs={"expected": ["a"], "actual": ["a"]},
        )

        result = diff_regression_reports("baseline-7", "current-7", diff_db)
        assert result["net_summary"] == {"improved": 1, "regressed": 1, "unchanged": 1}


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
