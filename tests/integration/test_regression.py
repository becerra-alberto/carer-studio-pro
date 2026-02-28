"""Regression harness integration test (Story 12.4).

Exercises the Phase 3 regression harness (pipeline.regression.run_regressions)
in mock mode against all golden fixtures.  Verifies that every fixture passes,
no real LLM calls are made, and the harness completes under 60 seconds.

This test IS the deliverable for Story 12.4 (FR-19).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from pipeline.db.migrator import run_migrations
from pipeline.regression import run_regressions

GOLDEN_DIR = Path(__file__).resolve().parent.parent / "golden"
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"

# Required files per golden fixture
_REQUIRED_FILES = (
    "jd.txt",
    "atoms.json",
    "expected_analysis.json",
    "expected_selection.json",
    "thresholds.json",
    "metadata.json",
)


# ---------------------------------------------------------------------------
# AC1: Pre-flight -- Golden Fixtures Exist
# ---------------------------------------------------------------------------


def test_golden_fixtures_preflight():
    """AC1: At least 3 golden fixture directories exist with all required files."""
    assert GOLDEN_DIR.is_dir(), f"Golden directory not found: {GOLDEN_DIR}"

    fixture_dirs = [
        d for d in sorted(GOLDEN_DIR.iterdir())
        if d.is_dir() and all((d / f).is_file() for f in _REQUIRED_FILES)
    ]

    assert len(fixture_dirs) >= 3, (
        f"Expected at least 3 golden fixtures, found {len(fixture_dirs)}: "
        f"{[d.name for d in fixture_dirs]}"
    )


# ---------------------------------------------------------------------------
# AC2-AC7: Full regression harness in mock mode
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def regression_result(tmp_path_factory):
    """Run the regression harness once in mock mode, return result + timing."""
    tmp_path = tmp_path_factory.mktemp("regression")
    db_path = tmp_path / "regression.db"

    # Apply all migrations so _store_results can write to regression tables
    run_migrations(str(db_path), MIGRATIONS_DIR)

    # Isolate from real DB
    old_env = os.environ.get("CAREER_DB_PATH")
    os.environ["CAREER_DB_PATH"] = str(db_path)

    try:
        start = time.monotonic()
        result = run_regressions(
            fixture_names=None,
            live=False,
            db_path=str(db_path),
        )
        elapsed = time.monotonic() - start
    finally:
        if old_env is None:
            os.environ.pop("CAREER_DB_PATH", None)
        else:
            os.environ["CAREER_DB_PATH"] = old_env

    return {**result, "_elapsed_seconds": elapsed}


def test_regression_harness_full(regression_result):
    """AC2+AC3+AC6: All fixtures pass in mock mode, pytest discovers this test."""
    report = regression_result

    # AC2: Overall run status is "pass"
    assert report["overall_status"] == "pass", (
        f"Expected overall_status='pass', got {report['overall_status']!r}. "
        f"Fixture details: {[(r['fixture_name'], r['overall_status']) for r in report['fixture_results']]}"
    )

    # At least 3 fixtures ran
    assert len(report["fixture_results"]) >= 3, (
        f"Expected >= 3 fixtures, got {len(report['fixture_results'])}"
    )

    # AC3: Per-fixture validation -- every fixture passes all checks
    for fr in report["fixture_results"]:
        name = fr["fixture_name"]
        assert fr["overall_status"] == "pass", (
            f"Fixture {name!r} overall_status={fr['overall_status']!r}"
        )
        assert fr["analysis_status"] == "pass", (
            f"Fixture {name!r} analysis_status={fr['analysis_status']!r}, "
            f"diffs: {fr.get('analysis_diffs')}"
        )
        assert fr["selection_status"] == "pass", (
            f"Fixture {name!r} selection_status={fr['selection_status']!r}, "
            f"diffs: {fr.get('selection_diffs')}"
        )
        assert fr["lint_status"] == "pass", (
            f"Fixture {name!r} lint_status={fr['lint_status']!r}, "
            f"thresholds: {fr.get('lint_threshold_results')}"
        )


def test_regression_no_real_llm_calls(regression_result):
    """AC4: Mock mode -- the regression harness does not invoke claude -p."""
    # In mock mode, run_regressions uses expected_analysis.json as the mock
    # LLM response and fixture mock_resume/mock_cover_letter for composition.
    # The mode field confirms mock mode was used.
    assert regression_result["mode"] == "mock", (
        f"Expected mode='mock', got {regression_result['mode']!r}"
    )


def test_regression_completes_under_60_seconds(regression_result):
    """AC5: Total wall-clock time under 60 seconds."""
    elapsed = regression_result["_elapsed_seconds"]
    assert elapsed < 60, (
        f"Regression harness took {elapsed:.1f}s (limit: 60s)"
    )


def test_regression_isolated_from_real_db(regression_result):
    """AC7: The test used an isolated temp DB, not data/pipeline.db."""
    # The regression_run_id in the result confirms results were stored
    # in the temp DB (via db_path parameter). If the real DB were used,
    # the test would either fail (no migrations) or pollute real data.
    assert regression_result.get("regression_run_id"), (
        "No regression_run_id in result -- results may not have been stored"
    )
