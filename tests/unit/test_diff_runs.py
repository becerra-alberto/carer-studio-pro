"""Unit tests for pipeline.diff — cross-run diff for real applications."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

import pytest

from pipeline.diff import diff_runs, format_run_diff


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _setup_db(tmp_path) -> str:
    from pipeline.db.migrator import run_migrations

    db_path = tmp_path / "test.db"
    run_migrations(str(db_path))
    return str(db_path)


def _open(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_application(
    conn: sqlite3.Connection,
    app_id: str | None = None,
    status: str = "captured",
    company: str = "Acme Corp",
) -> str:
    if app_id is None:
        app_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO applications
            (application_id, source, source_url, captured_at, company,
             job_title, description, status)
        VALUES (?, 'manual', 'https://example.com', '2026-01-01T00:00:00',
                ?, 'Engineer', 'JD text', ?)
        """,
        (app_id, company, status),
    )
    conn.commit()
    return app_id


def _insert_run(
    conn: sqlite3.Connection,
    run_id: str,
    app_id: str,
    status: str = "success",
    started_at: str = "2026-01-01T10:00:00",
) -> None:
    conn.execute(
        """
        INSERT INTO runs (run_id, application_id, started_at, pipeline_version, status)
        VALUES (?, ?, ?, 'test', ?)
        """,
        (run_id, app_id, started_at, status),
    )
    conn.commit()


def _insert_selection(
    conn: sqlite3.Connection,
    run_id: str,
    atom_id: str,
    rank_position: int,
    rank_score: float = 1.0,
) -> None:
    conn.execute(
        """
        INSERT INTO run_selections (run_id, atom_id, rank_score, rank_position)
        VALUES (?, ?, ?, ?)
        """,
        (run_id, atom_id, rank_score, rank_position),
    )
    conn.commit()


def _insert_output(
    conn: sqlite3.Connection,
    run_id: str,
    lint_report: dict[str, Any] | None = None,
) -> None:
    lint_json = json.dumps(lint_report) if lint_report is not None else None
    conn.execute(
        "INSERT INTO run_outputs (run_id, lint_report_json) VALUES (?, ?)",
        (run_id, lint_json),
    )
    conn.commit()


def _default_lint(scores: dict[str, float] | None = None, must_haves: Any = None) -> dict:
    report: dict[str, Any] = {
        "scores": scores or {
            "keyword_coverage": 0.75,
            "quantification_rate": 0.60,
            "estimated_resume_pages": 1.0,
        }
    }
    if must_haves is not None:
        report["must_have_coverage"] = must_haves
    return report


# ---------------------------------------------------------------------------
# test_diff_runs_same_app
# ---------------------------------------------------------------------------


def test_diff_runs_same_app(tmp_path):
    """Two runs for the same app with different selections and scores produce correct diff."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-A"
    run_b = "run-B"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)

    # Baseline: a1, a2, a3
    for i, aid in enumerate(["a1", "a2", "a3"], start=1):
        _insert_selection(conn, run_a, aid, i)
    # Current: a1, a2, a4
    for i, aid in enumerate(["a1", "a2", "a4"], start=1):
        _insert_selection(conn, run_b, aid, i)

    _insert_output(conn, run_a, _default_lint({"keyword_coverage": 0.70, "quantification_rate": 0.50}))
    _insert_output(conn, run_b, _default_lint({"keyword_coverage": 0.85, "quantification_rate": 0.55}))

    result = diff_runs(conn, run_a, run_b)

    assert result["baseline_id"] == run_a
    assert result["current_id"] == run_b
    assert result["application_id"] == app_id
    assert result["atoms_added"] == ["a4"]
    assert result["atoms_removed"] == ["a3"]

    kc = result["metric_changes"]["keyword_coverage"]
    assert kc["baseline"] == pytest.approx(0.70)
    assert kc["current"] == pytest.approx(0.85)
    assert kc["direction"] == "improved"

    qr = result["metric_changes"]["quantification_rate"]
    assert qr["direction"] == "improved"


# ---------------------------------------------------------------------------
# test_diff_runs_different_app_error
# ---------------------------------------------------------------------------


def test_diff_runs_different_app_error(tmp_path):
    """Runs from different applications raise ValueError with clear message."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app1 = _insert_application(conn)
    app2 = _insert_application(conn)
    run_a = "run-A"
    run_b = "run-B"
    _insert_run(conn, run_a, app1)
    _insert_run(conn, run_b, app2)

    with pytest.raises(ValueError, match="Runs belong to different applications"):
        diff_runs(conn, run_a, run_b)


# ---------------------------------------------------------------------------
# test_diff_runs_failed_run_error
# ---------------------------------------------------------------------------


def test_diff_runs_failed_run_error(tmp_path):
    """A failed run raises ValueError with the run's status in the message."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-A"
    run_b = "run-B"
    _insert_run(conn, run_a, app_id, status="success")
    _insert_run(conn, run_b, app_id, status="failed")

    with pytest.raises(ValueError, match="run-B.*failed.*expected 'success'"):
        diff_runs(conn, run_a, run_b)


# ---------------------------------------------------------------------------
# test_diff_runs_not_found_error
# ---------------------------------------------------------------------------


def test_diff_runs_not_found_error(tmp_path):
    """Nonexistent run IDs raise ValueError with 'Run not found' message."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    with pytest.raises(ValueError, match="Run not found: run-X"):
        diff_runs(conn, "run-X", "run-Y")


# ---------------------------------------------------------------------------
# test_atoms_added_removed
# ---------------------------------------------------------------------------


def test_atoms_added_removed(tmp_path):
    """Added and removed atom lists are correct and sorted."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-A"
    run_b = "run-B"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)

    # Baseline: a1, a2, a3, a4
    for i, aid in enumerate(["a1", "a2", "a3", "a4"], start=1):
        _insert_selection(conn, run_a, aid, i)
    # Current: a1, a2, a5, a6
    for i, aid in enumerate(["a1", "a2", "a5", "a6"], start=1):
        _insert_selection(conn, run_b, aid, i)

    _insert_output(conn, run_a)
    _insert_output(conn, run_b)

    result = diff_runs(conn, run_a, run_b)

    assert result["atoms_added"] == ["a5", "a6"]
    assert result["atoms_removed"] == ["a3", "a4"]


# ---------------------------------------------------------------------------
# test_rank_position_changes
# ---------------------------------------------------------------------------


def test_rank_position_changes(tmp_path):
    """Rank position changes are detected for common atoms."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-A"
    run_b = "run-B"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)

    # Both have same atoms, but a1 moves from rank 1 to rank 3
    _insert_selection(conn, run_a, "a1", 1)
    _insert_selection(conn, run_a, "a2", 2)
    _insert_selection(conn, run_a, "a3", 3)

    _insert_selection(conn, run_b, "a2", 1)
    _insert_selection(conn, run_b, "a3", 2)
    _insert_selection(conn, run_b, "a1", 3)

    _insert_output(conn, run_a)
    _insert_output(conn, run_b)

    result = diff_runs(conn, run_a, run_b)

    assert result["atoms_added"] == []
    assert result["atoms_removed"] == []

    rank_map = {rc["atom_id"]: rc for rc in result["rank_changes"]}
    assert "a1" in rank_map
    assert rank_map["a1"]["baseline_rank"] == 1
    assert rank_map["a1"]["current_rank"] == 3


# ---------------------------------------------------------------------------
# test_lint_score_directions
# ---------------------------------------------------------------------------


def test_lint_score_directions(tmp_path):
    """Metric directions use _METRIC_HIGHER_IS_BETTER semantics correctly."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-A"
    run_b = "run-B"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)

    _insert_output(conn, run_a, _default_lint({
        "keyword_coverage": 0.75,         # higher is better
        "quantification_rate": 0.60,      # higher is better
        "estimated_resume_pages": 2.0,    # lower is better
        "repetition_count": 3.0,          # lower is better
    }))
    _insert_output(conn, run_b, _default_lint({
        "keyword_coverage": 0.85,         # +0.10 -> improved
        "quantification_rate": 0.55,      # -0.05 -> regressed
        "estimated_resume_pages": 1.5,    # -0.50 -> improved (lower is better)
        "repetition_count": 4.0,          # +1.0  -> regressed (lower is better)
    }))

    result = diff_runs(conn, run_a, run_b)
    mc = result["metric_changes"]

    assert mc["keyword_coverage"]["direction"] == "improved"
    assert mc["quantification_rate"]["direction"] == "regressed"
    assert mc["estimated_resume_pages"]["direction"] == "improved"
    assert mc["repetition_count"]["direction"] == "regressed"

    # Check deltas
    assert mc["keyword_coverage"]["delta"] == pytest.approx(0.10)
    assert mc["quantification_rate"]["delta"] == pytest.approx(-0.05)


# ---------------------------------------------------------------------------
# test_must_have_coverage_diff
# ---------------------------------------------------------------------------


def test_must_have_coverage_diff(tmp_path):
    """Must-have coverage gained/lost lists are correct."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-A"
    run_b = "run-B"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)

    # Baseline covers Python, Docker; current adds Kubernetes
    _insert_output(conn, run_a, {
        "scores": {},
        "must_have_coverage": {"Python": True, "Docker": True, "Kubernetes": False},
    })
    _insert_output(conn, run_b, {
        "scores": {},
        "must_have_coverage": {"Python": True, "Docker": True, "Kubernetes": True},
    })

    result = diff_runs(conn, run_a, run_b)

    assert result["must_haves_gained"] == ["Kubernetes"]
    assert result["must_haves_lost"] == []


# ---------------------------------------------------------------------------
# test_format_run_diff
# ---------------------------------------------------------------------------


def test_format_run_diff(tmp_path):
    """format_run_diff produces output with required header, sections, summary."""
    diff = {
        "baseline_id": "run-A",
        "current_id": "run-B",
        "application_id": "app-1",
        "atoms_added": ["atom-x"],
        "atoms_removed": ["atom-y"],
        "rank_changes": [
            {"atom_id": "atom-z", "baseline_rank": 1, "current_rank": 3}
        ],
        "metric_changes": {
            "keyword_coverage": {
                "baseline": 0.75,
                "current": 0.85,
                "delta": 0.10,
                "direction": "improved",
            },
        },
        "must_haves_gained": ["Kubernetes"],
        "must_haves_lost": [],
        "summary": {
            "atoms_added": 1,
            "atoms_removed": 1,
            "rank_changes": 1,
            "metrics_improved": 1,
            "metrics_regressed": 0,
            "metrics_unchanged": 0,
            "overall_direction": "improved",
        },
    }

    output = format_run_diff(diff)

    assert "=== Run Diff: run-A -> run-B ===" in output
    assert "Selection Changes:" in output
    assert "Metric Changes:" in output
    assert "keyword_coverage" in output
    assert "improved" in output
    assert "Summary:" in output


# ---------------------------------------------------------------------------
# test_identical_runs_diff
# ---------------------------------------------------------------------------


def test_identical_runs_diff(tmp_path):
    """Two runs with identical selections and scores produce all-empty changes."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-A"
    run_b = "run-B"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)

    for i, aid in enumerate(["a1", "a2", "a3"], start=1):
        _insert_selection(conn, run_a, aid, i)
        _insert_selection(conn, run_b, aid, i)

    lint = _default_lint({"keyword_coverage": 0.80, "quantification_rate": 0.65})
    _insert_output(conn, run_a, lint)
    _insert_output(conn, run_b, lint)

    result = diff_runs(conn, run_a, run_b)

    assert result["atoms_added"] == []
    assert result["atoms_removed"] == []
    assert result["rank_changes"] == []
    assert result["must_haves_gained"] == []
    assert result["must_haves_lost"] == []

    for mc in result["metric_changes"].values():
        assert mc["direction"] == "unchanged"

    assert result["summary"]["overall_direction"] == "unchanged"


# ---------------------------------------------------------------------------
# Story 17.4 Edge Case Tests
# ---------------------------------------------------------------------------


def test_diff_runs_different_app_error_message_contains_app_ids(tmp_path):
    """ValueError message should identify both application IDs."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id_1 = _insert_application(conn)
    app_id_2 = _insert_application(conn)
    run_a = "run-ca-a"
    run_b = "run-ca-b"
    _insert_run(conn, run_a, app_id_1)
    _insert_run(conn, run_b, app_id_2)
    _insert_output(conn, run_a)
    _insert_output(conn, run_b)

    with pytest.raises(ValueError) as exc_info:
        diff_runs(conn, run_a, run_b)

    error_msg = str(exc_info.value)
    assert app_id_1 in error_msg
    assert app_id_2 in error_msg


def test_run_with_no_lint_report(tmp_path):
    """A run with NULL lint_report_json produces a diff without lint score sections (no error)."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-nl-a"
    run_b = "run-nl-b"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)
    _insert_selection(conn, run_a, "a1", 1, 0.9)
    _insert_selection(conn, run_b, "a1", 1, 0.9)
    _insert_selection(conn, run_b, "a2", 2, 0.8)
    # NULL lint reports
    _insert_output(conn, run_a, None)
    _insert_output(conn, run_b, None)

    diff = diff_runs(conn, run_a, run_b)

    assert diff["atoms_added"] == ["a2"]
    assert diff["metric_changes"] == {}
    assert diff["must_haves_gained"] == []
    assert diff["must_haves_lost"] == []


def test_diff_runs_with_empty_baseline_selections(tmp_path):
    """Baseline has no selections; current has selections -- all as added."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-es-a"
    run_b = "run-es-b"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)
    # Baseline: no selections
    # Current: 3 atoms
    _insert_selection(conn, run_b, "b1", 1, 0.9)
    _insert_selection(conn, run_b, "b2", 2, 0.8)
    _insert_selection(conn, run_b, "b3", 3, 0.7)
    _insert_output(conn, run_a)
    _insert_output(conn, run_b)

    diff = diff_runs(conn, run_a, run_b)

    assert diff["atoms_added"] == ["b1", "b2", "b3"]
    assert diff["atoms_removed"] == []


def test_diff_runs_with_empty_current_selections(tmp_path):
    """Current has no selections; baseline has selections -- all as removed."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-ec-a"
    run_b = "run-ec-b"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)
    _insert_selection(conn, run_a, "c1", 1, 0.9)
    _insert_selection(conn, run_a, "c2", 2, 0.8)
    _insert_output(conn, run_a)
    _insert_output(conn, run_b)

    diff = diff_runs(conn, run_a, run_b)

    assert diff["atoms_removed"] == ["c1", "c2"]
    assert diff["atoms_added"] == []


def test_must_have_coverage_lost(tmp_path):
    """Verify must_haves_lost when current covers fewer must-haves than baseline."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-ml-a"
    run_b = "run-ml-b"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)
    _insert_selection(conn, run_a, "a1", 1, 0.9)
    _insert_selection(conn, run_b, "a1", 1, 0.9)
    _insert_output(conn, run_a, {
        "scores": {}, "must_have_coverage": ["Python", "AWS", "Kubernetes"],
    })
    _insert_output(conn, run_b, {
        "scores": {}, "must_have_coverage": ["Python"],
    })

    diff = diff_runs(conn, run_a, run_b)

    assert "AWS" in diff["must_haves_lost"]
    assert "Kubernetes" in diff["must_haves_lost"]
    assert diff["must_haves_gained"] == []


def test_empty_database_diff_raises_not_found(tmp_path):
    """diff_runs on empty DB with any run IDs raises ValueError (run not found)."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    with pytest.raises(ValueError, match="not found|Run not found"):
        diff_runs(conn, "ghost-run-1", "ghost-run-2")


def test_format_run_diff_no_changes(tmp_path):
    """format_run_diff on a diff with no changes still produces valid output."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-fnc-a"
    run_b = "run-fnc-b"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)
    _insert_selection(conn, run_a, "a1", 1, 0.9)
    _insert_selection(conn, run_b, "a1", 1, 0.9)
    _insert_output(conn, run_a)
    _insert_output(conn, run_b)

    diff = diff_runs(conn, run_a, run_b)

    output = format_run_diff(diff)
    assert f"=== Run Diff: {run_a} -> {run_b} ===" in output
    assert "Summary:" in output


def test_lint_score_unchanged_direction(tmp_path):
    """Equal scores should produce direction = 'unchanged'."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    app_id = _insert_application(conn)
    run_a = "run-unch-a"
    run_b = "run-unch-b"
    _insert_run(conn, run_a, app_id)
    _insert_run(conn, run_b, app_id)
    _insert_selection(conn, run_a, "a1", 1, 0.9)
    _insert_selection(conn, run_b, "a1", 1, 0.9)
    same_lint = _default_lint({"keyword_coverage": 0.8, "quantification_rate": 0.7})
    _insert_output(conn, run_a, same_lint)
    _insert_output(conn, run_b, same_lint)

    diff = diff_runs(conn, run_a, run_b)

    for mc in diff["metric_changes"].values():
        assert mc["direction"] == "unchanged"
        assert abs(mc["delta"]) < 1e-9
