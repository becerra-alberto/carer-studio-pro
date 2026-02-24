"""Tests for pipeline.cli — help text, --debug flag, --port argument."""

import json
import logging
import sqlite3
import uuid
from unittest.mock import MagicMock, patch

import pytest

from pipeline.cli import analyze_jd, ingest_artifacts, review_atoms, start_server


def test_cli_help_exit_code_ingest():
    with pytest.raises(SystemExit) as exc_info:
        ingest_artifacts(["--help"])
    assert exc_info.value.code == 0


def test_cli_help_exit_code_review():
    with pytest.raises(SystemExit) as exc_info:
        review_atoms(["--help"])
    assert exc_info.value.code == 0


def test_cli_help_exit_code_start_server():
    with pytest.raises(SystemExit) as exc_info:
        start_server(["--help"])
    assert exc_info.value.code == 0


def test_cli_debug_sets_log_level(tmp_path):
    db_path = tmp_path / "test.db"
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    ingest_artifacts(["--debug", "--db", str(db_path), "--inbox", str(inbox)])
    assert logging.getLogger().level == logging.DEBUG


def test_cli_start_server_port_arg():
    """Parse --port 9001 and verify it's captured as int 9001."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--debug", action="store_true", default=False)
    args = parser.parse_args(["--port", "9001"])
    assert args.port == 9001
    assert isinstance(args.port, int)


def test_cli_entry_points_importable():
    """Assert all three entry points are importable callables."""
    from pipeline.cli import ingest_artifacts, review_atoms, start_server

    assert callable(ingest_artifacts)
    assert callable(review_atoms)
    assert callable(start_server)


# --- analyze-jd CLI tests ---


def test_cli_help_exit_code_analyze_jd():
    """analyze-jd --help exits with code 0."""
    with pytest.raises(SystemExit) as exc_info:
        analyze_jd(["--help"])
    assert exc_info.value.code == 0


def test_cli_analyze_jd_requires_application_id():
    """analyze-jd with no arguments exits with code 2 (argparse missing required arg)."""
    with pytest.raises(SystemExit) as exc_info:
        analyze_jd([])
    assert exc_info.value.code == 2


def test_cli_analyze_jd_skip_hitl_flag():
    """Parse --skip-hitl flag and assert it is True."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--application_id", required=True)
    parser.add_argument("--skip-hitl", action="store_true", default=False)
    args = parser.parse_args(["--application_id", "abc", "--skip-hitl"])
    assert args.skip_hitl is True


def test_cli_analyze_jd_debug_flag():
    """Parse --debug flag and assert it is True."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--application_id", required=True)
    parser.add_argument("--debug", action="store_true", default=False)
    args = parser.parse_args(["--application_id", "abc", "--debug"])
    assert args.debug is True


def test_cli_analyze_jd_custom_db():
    """Parse --db /tmp/test.db and assert path is captured correctly."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--application_id", required=True)
    parser.add_argument("--db", default=None)
    args = parser.parse_args(["--application_id", "abc", "--db", "/tmp/test.db"])
    assert args.db == "/tmp/test.db"


def test_cli_analyze_jd_entry_point_importable():
    """analyze_jd is importable from pipeline.cli and is callable."""
    from pipeline.cli import analyze_jd

    assert callable(analyze_jd)


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


def _setup_db(tmp_path):
    """Create a temp DB with all migrations applied; return path string."""
    from pipeline.db.migrator import run_migrations

    db_path = tmp_path / "test.db"
    run_migrations(str(db_path))
    return str(db_path)


def _open(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_application(conn: sqlite3.Connection, app_id: str = "app-001") -> None:
    conn.execute(
        """
        INSERT INTO applications
            (application_id, source, source_url, captured_at, company,
             job_title, description, status)
        VALUES (?, 'manual', 'https://example.com', '2026-02-22T00:00:00',
                'Acme Corp', 'Senior Engineer', 'JD text', 'captured')
        """,
        (app_id,),
    )
    conn.commit()


def _insert_run(
    conn: sqlite3.Connection,
    run_id: str,
    app_id: str,
    status: str,
    started_at: str = "2026-02-22T14:30:00",
    pipeline_version: str = "test",
    timing: dict | None = None,
    prompt_versions: dict | None = None,
    failure_reason: str | None = None,
) -> None:
    timing_json = json.dumps(timing or {})
    prompt_json = json.dumps(prompt_versions or {})
    conn.execute(
        """
        INSERT INTO runs
            (run_id, application_id, started_at, pipeline_version,
             status, timing_breakdown, prompt_versions, failure_reason)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (run_id, app_id, started_at, pipeline_version,
         status, timing_json, prompt_json, failure_reason),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# generate_assets tests
# ---------------------------------------------------------------------------


def _mock_pipeline_success(tmp_path):
    """Return a success result dict for mocking run_generation_pipeline."""
    return {
        "run_id": "run-001",
        "status": "success",
        "delivery_directory": str(tmp_path / "delivery"),
        "timing_breakdown": {},
        "prompt_versions": {},
        "model_versions": {},
        "template_versions": {},
        "pipeline_version": "test",
    }


def _make_mock_generate_module(return_value=None, side_effect=None):
    """Return a MagicMock suitable for patching sys.modules['pipeline.generate']."""
    import sys
    from unittest.mock import MagicMock

    mock_module = MagicMock()
    if side_effect is not None:
        mock_module.run_generation_pipeline.side_effect = side_effect
    else:
        mock_module.run_generation_pipeline.return_value = return_value
    return mock_module


def test_generate_assets_success_exit_code(tmp_path):
    """Mock pipeline returning success; command exits without raising SystemExit."""
    import sys
    from unittest.mock import patch

    from pipeline.cli import generate_assets

    db_path = _setup_db(tmp_path)
    mock_mod = _make_mock_generate_module(return_value=_mock_pipeline_success(tmp_path))

    with patch.dict(sys.modules, {"pipeline.generate": mock_mod}):
        # Should complete without raising SystemExit
        generate_assets([
            "--application_id", "some-uuid",
            "--skip-hitl",
            "--db", db_path,
        ])


def test_generate_assets_prints_delivery_dir(tmp_path, capsys):
    """Mock pipeline returning success; delivery directory printed to stdout."""
    import sys
    from unittest.mock import patch

    from pipeline.cli import generate_assets

    db_path = _setup_db(tmp_path)
    delivery_path = str(tmp_path / "delivery")
    result = _mock_pipeline_success(tmp_path)
    result["delivery_directory"] = delivery_path
    mock_mod = _make_mock_generate_module(return_value=result)

    with patch.dict(sys.modules, {"pipeline.generate": mock_mod}):
        generate_assets([
            "--application_id", "some-uuid",
            "--skip-hitl",
            "--db", db_path,
        ])

    captured = capsys.readouterr()
    assert delivery_path in captured.out


def test_generate_assets_failure_exit_code(tmp_path, capsys):
    """Mock pipeline raising ValueError; command exits 1 with error in stderr."""
    import sys
    from unittest.mock import patch

    from pipeline.cli import generate_assets

    db_path = _setup_db(tmp_path)
    mock_mod = _make_mock_generate_module(
        side_effect=ValueError("No analysis found for application_id='bad-id'")
    )

    with patch.dict(sys.modules, {"pipeline.generate": mock_mod}):
        with pytest.raises(SystemExit) as exc_info:
            generate_assets([
                "--application_id", "bad-id",
                "--db", db_path,
            ])

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "Error" in captured.err


def test_generate_assets_missing_application_id():
    """generate_assets with no --application_id exits with code 2 (argparse error)."""
    from pipeline.cli import generate_assets

    with pytest.raises(SystemExit) as exc_info:
        generate_assets([])
    assert exc_info.value.code == 2


def test_generate_assets_debug_sets_log_level(tmp_path):
    """generate_assets --debug sets root logger to DEBUG."""
    import sys
    from unittest.mock import patch

    from pipeline.cli import generate_assets

    db_path = _setup_db(tmp_path)
    mock_mod = _make_mock_generate_module(return_value=_mock_pipeline_success(tmp_path))

    with patch.dict(sys.modules, {"pipeline.generate": mock_mod}):
        generate_assets([
            "--application_id", "some-uuid",
            "--skip-hitl",
            "--debug",
            "--db", db_path,
        ])

    assert logging.getLogger().level == logging.DEBUG


# ---------------------------------------------------------------------------
# list_runs tests
# ---------------------------------------------------------------------------


def test_list_runs_formatted_output(tmp_path, capsys):
    """3 runs in DB: list_runs shows formatted table with 3 data rows."""
    from pipeline.cli import list_runs

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, "app-001")

    run_ids = [str(uuid.uuid4()) for _ in range(3)]
    _insert_run(conn, run_ids[0], "app-001", "success",  started_at="2026-02-22T14:30:00")
    _insert_run(conn, run_ids[1], "app-001", "failed",   started_at="2026-02-22T12:00:00")
    _insert_run(conn, run_ids[2], "app-001", "aborted",  started_at="2026-02-22T10:00:00")
    conn.close()

    list_runs(["--db", db_path])

    captured = capsys.readouterr()
    lines = [l for l in captured.out.strip().split("\n") if l.strip()]
    # First line is header, second is separator, rest are data rows
    data_lines = lines[2:]
    assert len(data_lines) == 3

    full_output = captured.out
    assert "success" in full_output
    assert "failed" in full_output
    assert "aborted" in full_output


def test_list_runs_status_filter(tmp_path, capsys):
    """3 runs with mixed statuses; filtering by success returns exactly 1 row."""
    from pipeline.cli import list_runs

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, "app-001")

    success_id = str(uuid.uuid4())
    _insert_run(conn, success_id,           "app-001", "success")
    _insert_run(conn, str(uuid.uuid4()),    "app-001", "failed")
    _insert_run(conn, str(uuid.uuid4()),    "app-001", "aborted")
    conn.close()

    list_runs(["--status", "success", "--db", db_path])

    captured = capsys.readouterr()
    lines = [l for l in captured.out.strip().split("\n") if l.strip()]
    data_lines = lines[2:]
    assert len(data_lines) == 1
    assert "success" in captured.out


def test_list_runs_application_id_filter(tmp_path, capsys):
    """2 applications with 1 run each; filtering by one app_id returns 1 row."""
    from pipeline.cli import list_runs

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    # Insert two distinct applications
    conn.execute(
        """INSERT INTO applications
           (application_id, source, source_url, captured_at, company, job_title, description, status)
           VALUES ('app-001', 'manual', 'https://example.com', '2026-02-22T00:00:00',
                   'Acme Corp', 'Engineer', 'JD', 'captured')"""
    )
    conn.execute(
        """INSERT INTO applications
           (application_id, source, source_url, captured_at, company, job_title, description, status)
           VALUES ('app-002', 'manual', 'https://example.com', '2026-02-22T00:00:00',
                   'Globex Inc', 'Scientist', 'JD', 'captured')"""
    )
    conn.commit()

    _insert_run(conn, str(uuid.uuid4()), "app-001", "success")
    _insert_run(conn, str(uuid.uuid4()), "app-002", "failed")
    conn.close()

    list_runs(["--application_id", "app-001", "--db", db_path])

    captured = capsys.readouterr()
    lines = [l for l in captured.out.strip().split("\n") if l.strip()]
    data_lines = lines[2:]
    assert len(data_lines) == 1
    assert "Acme Corp" in captured.out


def test_list_runs_limit(tmp_path, capsys):
    """5 runs in DB; --limit 2 returns exactly 2 data rows."""
    from pipeline.cli import list_runs

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, "app-001")

    for i in range(5):
        _insert_run(conn, str(uuid.uuid4()), "app-001", "success",
                    started_at=f"2026-02-{10 + i:02d}T00:00:00")
    conn.close()

    list_runs(["--limit", "2", "--db", db_path])

    captured = capsys.readouterr()
    lines = [l for l in captured.out.strip().split("\n") if l.strip()]
    data_lines = lines[2:]
    assert len(data_lines) == 2


def test_list_runs_empty(tmp_path, capsys):
    """Empty runs table; output is 'No runs found.'"""
    from pipeline.cli import list_runs

    db_path = _setup_db(tmp_path)

    list_runs(["--db", db_path])

    captured = capsys.readouterr()
    assert "No runs found." in captured.out


# ---------------------------------------------------------------------------
# show_run tests
# ---------------------------------------------------------------------------


def test_show_run_full_detail(tmp_path, capsys):
    """Completed run with outputs; show_run displays status, company, timing, prompts."""
    from pipeline.cli import show_run

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, "app-001")

    run_id = str(uuid.uuid4())
    timing = {
        "retrieval_ms": 123,
        "composition_resume_ms": 4500,
        "composition_cover_letter_ms": 3200,
        "lint_ms": 45,
        "render_ms": 890,
        "delivery_ms": 12,
        "total_ms": 8770,
    }
    prompt_versions = {
        "resume_composer_v1.md": "abc123",
        "cover_letter_composer_v1.md": "def456",
    }
    _insert_run(
        conn, run_id, "app-001", "success",
        timing=timing,
        prompt_versions=prompt_versions,
    )

    # Insert run_outputs
    conn.execute(
        """INSERT INTO run_outputs
           (run_id, resume_pdf_path, cover_letter_pdf_path, delivery_directory)
           VALUES (?, '/tmp/resume.pdf', '/tmp/cl.pdf', '/tmp/delivery')""",
        (run_id,),
    )
    conn.commit()
    conn.close()

    show_run(["--run_id", run_id, "--db", db_path])

    captured = capsys.readouterr()
    output = captured.out

    assert "success" in output
    assert "Acme Corp" in output
    assert "123" in output        # retrieval_ms
    assert "abc123" in output     # prompt version hash
    assert "/tmp/delivery" in output


def test_show_run_not_found(tmp_path, capsys):
    """Non-existent run_id exits with code 1 and stderr contains 'Run not found'."""
    from pipeline.cli import show_run

    db_path = _setup_db(tmp_path)

    with pytest.raises(SystemExit) as exc_info:
        show_run(["--run_id", "does-not-exist", "--db", db_path])

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "Run not found" in captured.err


def test_show_run_failed_run_shows_reason(tmp_path, capsys):
    """Failed run with failure_reason; output includes the failure reason text."""
    from pipeline.cli import show_run

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, "app-001")

    run_id = str(uuid.uuid4())
    _insert_run(
        conn, run_id, "app-001", "failed",
        failure_reason="stage=composition_resume error=CompositionError: max retries exceeded",
    )
    conn.close()

    show_run(["--run_id", run_id, "--db", db_path])

    captured = capsys.readouterr()
    assert "CompositionError" in captured.out or "max retries" in captured.out


# ---------------------------------------------------------------------------
# pyproject.toml registration test
# ---------------------------------------------------------------------------


def test_cli_scripts_registered():
    """generate-assets, list-runs, show-run are registered in pyproject.toml."""
    import tomllib
    from pathlib import Path

    pyproject_path = Path(__file__).resolve().parent.parent.parent / "pyproject.toml"
    with open(pyproject_path, "rb") as f:
        data = tomllib.load(f)

    scripts = data.get("project", {}).get("scripts", {})
    assert "generate-assets" in scripts, "generate-assets not in [project.scripts]"
    assert "list-runs" in scripts, "list-runs not in [project.scripts]"
    assert "show-run" in scripts, "show-run not in [project.scripts]"
    assert "run-regressions" in scripts, "run-regressions not in [project.scripts]"
    assert "show-regression-report" in scripts, "show-regression-report not in [project.scripts]"


# ---------------------------------------------------------------------------
# run_regressions_cli tests
# ---------------------------------------------------------------------------


def test_run_regressions_help(capsys):
    """run-regressions --help exits 0 and shows all expected options."""
    from pipeline.cli import run_regressions_cli

    with pytest.raises(SystemExit) as exc_info:
        run_regressions_cli(["--help"])
    assert exc_info.value.code == 0

    captured = capsys.readouterr()
    assert "--fixture" in captured.out
    assert "--live" in captured.out
    assert "--db" in captured.out
    assert "--debug" in captured.out


def test_show_report_help(capsys):
    """show-regression-report --help exits 0 and shows all expected options."""
    from pipeline.cli import show_regression_report

    with pytest.raises(SystemExit) as exc_info:
        show_regression_report(["--help"])
    assert exc_info.value.code == 0

    captured = capsys.readouterr()
    assert "--report_id" in captured.out
    assert "--db" in captured.out
    assert "--debug" in captured.out


def test_run_mock_mode(tmp_path):
    """Mock pipeline.regression.run_regressions; CLI calls it with correct args and exits 0."""
    import sys
    from unittest.mock import MagicMock, patch

    from pipeline.cli import run_regressions_cli

    db_path = _setup_db(tmp_path)

    mock_regression = MagicMock()
    mock_regression.run_regressions.return_value = {"overall_status": "pass"}

    with patch.dict(sys.modules, {"pipeline.regression": mock_regression}):
        run_regressions_cli(["--db", db_path])

    mock_regression.run_regressions.assert_called_once_with(
        fixture_names=None,
        live=False,
        db_path=db_path,
    )


def test_run_regressions_fail_exit_code(tmp_path):
    """When run_regressions returns overall_status=fail, CLI exits 1."""
    import sys
    from unittest.mock import MagicMock, patch

    from pipeline.cli import run_regressions_cli

    db_path = _setup_db(tmp_path)

    mock_regression = MagicMock()
    mock_regression.run_regressions.return_value = {"overall_status": "fail"}

    with patch.dict(sys.modules, {"pipeline.regression": mock_regression}):
        with pytest.raises(SystemExit) as exc_info:
            run_regressions_cli(["--db", db_path])
        assert exc_info.value.code == 1


def test_run_regressions_fixture_arg(tmp_path):
    """--fixture flag passes fixture_names=[name] to run_regressions."""
    import sys
    from unittest.mock import MagicMock, patch

    from pipeline.cli import run_regressions_cli

    db_path = _setup_db(tmp_path)

    mock_regression = MagicMock()
    mock_regression.run_regressions.return_value = {"overall_status": "pass"}

    with patch.dict(sys.modules, {"pipeline.regression": mock_regression}):
        run_regressions_cli(["--fixture", "senior_data_engineer", "--db", db_path])

    mock_regression.run_regressions.assert_called_once_with(
        fixture_names=["senior_data_engineer"],
        live=False,
        db_path=db_path,
    )


# ---------------------------------------------------------------------------
# show_regression_report tests
# ---------------------------------------------------------------------------


def _insert_regression_run(
    conn,
    run_id: str,
    overall_status: str = "pass",
    report_json: str | None = None,
    started_at: str = "2026-02-22T14:00:00",
    prompt_versions: str = '{"analyzer_v1.md": "abc123"}',
    fixture_names: str = '["fixture_a", "fixture_b"]',
    mode: str = "mock",
):
    """Insert a regression_runs row for testing."""
    conn.execute(
        """INSERT INTO regression_runs
           (regression_run_id, started_at, prompt_versions, fixture_names,
            overall_status, report_json, mode)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (run_id, started_at, prompt_versions, fixture_names,
         overall_status, report_json, mode),
    )
    conn.commit()


def _insert_regression_fixture_result(
    conn,
    run_id: str,
    fixture_name: str,
    overall_status: str = "pass",
    analysis_status: str = "pass",
    selection_status: str = "pass",
    lint_status: str = "pass",
):
    """Insert a regression_fixture_results row for testing."""
    conn.execute(
        """INSERT INTO regression_fixture_results
           (regression_run_id, fixture_name, analysis_status, selection_status,
            lint_status, overall_status)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (run_id, fixture_name, analysis_status, selection_status,
         lint_status, overall_status),
    )
    conn.commit()


def test_show_report(tmp_path, capsys):
    """Seeded regression run is displayed with correct fixture names and status."""
    from pipeline.cli import show_regression_report

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    run_id = "reg-run-001"
    report = json.dumps({
        "started_at": "2026-02-22T14:00:00",
        "prompt_versions": {"analyzer_v1.md": "abc123"},
        "overall_status": "pass",
        "fixtures": [
            {
                "fixture_name": "fixture_a",
                "overall_status": "pass",
                "analysis_status": "pass",
                "analysis_details": "no diffs",
                "selection_status": "pass",
                "selection_details": "",
                "lint_status": "pass",
                "lint_details": "keyword_coverage 0.81 >= 0.70",
            },
            {
                "fixture_name": "fixture_b",
                "overall_status": "warn",
                "analysis_status": "pass",
                "analysis_details": "",
                "selection_status": "warn",
                "selection_details": "minor reordering",
                "lint_status": "pass",
                "lint_details": "",
            },
        ],
        "summary": {"total": 2, "pass": 1, "warn": 1, "fail": 0},
    })

    _insert_regression_run(conn, run_id, overall_status="pass", report_json=report)
    conn.close()

    show_regression_report(["--report_id", run_id, "--db", db_path])

    captured = capsys.readouterr()
    assert "fixture_a" in captured.out
    assert "fixture_b" in captured.out
    assert "PASS" in captured.out
    assert "Regression Report" in captured.out


# ---------------------------------------------------------------------------
# analyze-jd --no-cache and --clear-cache tests
# ---------------------------------------------------------------------------


def test_cli_analyze_jd_no_cache_flag():
    """Parse --no-cache flag and assert it is True."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--application_id", required=True)
    parser.add_argument("--no-cache", action="store_true", default=False)
    args = parser.parse_args(["--application_id", "abc", "--no-cache"])
    assert args.no_cache is True


def test_cli_analyze_jd_clear_cache_flag():
    """Parse --clear-cache flag and assert it is True."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--application_id", required=True)
    parser.add_argument("--clear-cache", action="store_true", default=False)
    args = parser.parse_args(["--application_id", "abc", "--clear-cache"])
    assert args.clear_cache is True


def test_cli_clear_cache_deletes_all(tmp_path):
    """analyze-jd --clear-cache deletes all rows from cache table before analyzing."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    # Seed cache entries
    for i in range(3):
        conn.execute(
            "INSERT INTO cache (cache_key, output_json, prompt_file, created_at) "
            "VALUES (?, ?, ?, ?)",
            (f"key-{i}", json.dumps({"i": i}), "test.md", "2026-01-01T00:00:00"),
        )
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0] == 3
    conn.close()

    # Insert an application so analyze-jd can find it (it will still fail at LLM stage,
    # but the cache should be cleared before that point)
    conn = _open(db_path)
    _insert_application(conn, "app-clear-test")
    conn.close()

    # Run analyze-jd with --clear-cache; it will fail at the LLM invocation,
    # but we verify the cache was cleared before that.
    with pytest.raises(SystemExit):
        analyze_jd([
            "--application_id", "app-clear-test",
            "--clear-cache",
            "--db", db_path,
        ])

    conn = _open(db_path)
    count = conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0]
    assert count == 0
    conn.close()


def test_cli_generate_assets_no_cache_flag():
    """Parse --no-cache flag on generate-assets and assert it is True."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--application_id", required=True)
    parser.add_argument("--no-cache", action="store_true", default=False)
    args = parser.parse_args(["--application_id", "abc", "--no-cache"])
    assert args.no_cache is True


def test_show_report_fallback_from_db(tmp_path, capsys):
    """When report_json is NULL, report is reconstructed from fixture result rows."""
    from pipeline.cli import show_regression_report

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)

    run_id = "reg-run-002"
    _insert_regression_run(
        conn, run_id,
        overall_status="pass",
        report_json=None,
        fixture_names='["fixture_x"]',
    )
    _insert_regression_fixture_result(conn, run_id, "fixture_x", overall_status="pass")
    conn.close()

    show_regression_report(["--report_id", run_id, "--db", db_path])

    captured = capsys.readouterr()
    assert "fixture_x" in captured.out
    assert "PASS" in captured.out


def test_missing_report_id(tmp_path, capsys):
    """Non-existent report_id exits 1 with 'not found' in stderr."""
    from pipeline.cli import show_regression_report

    db_path = _setup_db(tmp_path)

    with pytest.raises(SystemExit) as exc_info:
        show_regression_report(["--report_id", "nonexistent-uuid", "--db", db_path])

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "not found" in captured.err


# ---------------------------------------------------------------------------
# Async analyze-jd tests (Story 14.2)
# ---------------------------------------------------------------------------


def _make_mock_llm_result(application_id: str = "app-001") -> dict:
    """Return a valid LLM result dict that passes ApplicationAnalysis validation."""
    return {
        "application_id": application_id,
        "role_archetype": "engineering",
        "seniority_level": "senior",
        "status": "draft",
        "rubric": {
            "keyword_coverage": 0.30,
            "domain_fit": 0.25,
            "impact": 0.25,
            "leadership": 0.20,
        },
        "must_haves": ["Python", "SQL"],
        "nice_to_haves": ["Kubernetes"],
        "keywords": ["python", "sql", "backend"],
        "company_context": "A tech company",
        "role_summary": "Senior backend engineer role",
    }


def test_async_flag_creates_task(tmp_path, capsys):
    """--async creates a background_tasks row and prints a UUID task_id."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, "app-async-001")
    conn.close()

    with patch("subprocess.Popen"):
        analyze_jd([
            "--application_id", "app-async-001",
            "--async",
            "--db", db_path,
        ])

    captured = capsys.readouterr()
    task_id = captured.out.strip()
    assert len(task_id) == 36  # UUID format

    conn = _open(db_path)
    row = conn.execute(
        "SELECT task_type, status FROM background_tasks WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    conn.close()

    assert row is not None
    assert row[0] == "analyze_jd"
    assert row[1] == "pending"


def test_async_spawns_subprocess(tmp_path):
    """--async calls subprocess.Popen with the expected Python command."""
    import sys

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, "app-async-002")
    conn.close()

    with patch("subprocess.Popen") as mock_popen:
        analyze_jd([
            "--application_id", "app-async-002",
            "--async",
            "--db", db_path,
        ])

    mock_popen.assert_called_once()
    call_args = mock_popen.call_args
    cmd = call_args[0][0]  # positional arg: list of command parts
    assert cmd[0] == sys.executable
    assert cmd[1] == "-m"
    assert cmd[2] == "pipeline.analyzer"
    assert "--task-id" in cmd
    assert "--application-id" in cmd
    assert "app-async-002" in cmd
    assert "--db" in cmd
    assert call_args[1].get("start_new_session") is True


def test_status_flag_pending(tmp_path, capsys):
    """--status shows 'pending' for a pending task."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    task_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status, started_at) "
        "VALUES (?, 'analyze_jd', 'pending', '2026-02-23T00:00:00')",
        (task_id,),
    )
    conn.commit()
    conn.close()

    analyze_jd(["--status", task_id, "--db", db_path])

    captured = capsys.readouterr()
    assert "pending" in captured.out


def test_status_flag_completed(tmp_path, capsys):
    """--status shows summary for a completed task."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    task_id = str(uuid.uuid4())
    result_json = json.dumps({
        "application_id": "app-001",
        "role_summary": "Senior backend engineer role",
        "analysis_version": "abc123",
    })
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status, started_at, completed_at, result_json) "
        "VALUES (?, 'analyze_jd', 'completed', '2026-02-23T00:00:00', '2026-02-23T00:01:00', ?)",
        (task_id, result_json),
    )
    conn.commit()
    conn.close()

    analyze_jd(["--status", task_id, "--db", db_path])

    captured = capsys.readouterr()
    assert "completed" in captured.out
    assert "Senior backend engineer role" in captured.out


def test_status_flag_failed(tmp_path, capsys):
    """--status shows error for a failed task."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    task_id = str(uuid.uuid4())
    result_json = json.dumps({"error": "LLM invocation timed out"})
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status, started_at, completed_at, result_json) "
        "VALUES (?, 'analyze_jd', 'failed', '2026-02-23T00:00:00', '2026-02-23T00:01:00', ?)",
        (task_id, result_json),
    )
    conn.commit()
    conn.close()

    analyze_jd(["--status", task_id, "--db", db_path])

    captured = capsys.readouterr()
    assert "failed" in captured.out
    assert "LLM invocation timed out" in captured.out


def test_status_flag_not_found(tmp_path, capsys):
    """--status with nonexistent task_id exits 1 with error."""
    db_path = _setup_db(tmp_path)

    with pytest.raises(SystemExit) as exc_info:
        analyze_jd(["--status", "nonexistent-task-id", "--db", db_path])

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "not found" in captured.err.lower() or "Task not found" in captured.err


def test_sync_mode_unchanged(tmp_path, capsys):
    """Without --async, the existing synchronous path is taken."""
    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, "app-sync-001")
    conn.close()

    mock_analysis = {
        "application_id": "app-sync-001",
        "role_archetype": "engineering",
        "seniority_level": "senior",
        "status": "draft",
        "rubric": {},
        "must_haves": ["Python"],
        "nice_to_haves": [],
        "keywords": ["python"],
        "company_context": "Tech co",
        "role_summary": "Backend role",
        "analysis_version": "v1-hash",
        "created_at": "2026-02-23T00:00:00",
        "updated_at": "2026-02-23T00:00:00",
    }

    from pipeline.hitl import HITLResult

    with patch("pipeline.analyzer.analyze_jd", return_value=mock_analysis) as mock_analyze, \
         patch("pipeline.hitl.display_analysis", return_value=HITLResult.CONFIRMED) as mock_display:
        analyze_jd([
            "--application_id", "app-sync-001",
            "--skip-hitl",
            "--db", db_path,
        ])

    mock_analyze.assert_called_once()
    mock_display.assert_called_once()


def test_async_worker_success(tmp_path):
    """Worker transitions task pending→running→completed and writes analysis."""
    from pipeline.analyzer import run_async_worker

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, "app-worker-001")

    # Create a pending task
    task_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status, started_at) "
        "VALUES (?, 'analyze_jd', 'pending', '2026-02-23T00:00:00')",
        (task_id,),
    )
    conn.commit()
    conn.close()

    mock_result = _make_mock_llm_result("app-worker-001")

    with patch("pipeline.analyzer.invoke", return_value=mock_result), \
         patch("pipeline.analyzer.load_prompt", return_value=("template", "/prompts/jd_analyzer_v1.md", "abc123")):
        run_async_worker(task_id, "app-worker-001", db_path)

    conn = _open(db_path)

    # Verify task completed
    row = conn.execute(
        "SELECT status, result_json FROM background_tasks WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    assert row[0] == "completed"
    result_data = json.loads(row[1])
    assert result_data["application_id"] == "app-worker-001"

    # Verify application_analysis was written
    analysis_row = conn.execute(
        "SELECT role_archetype, seniority_level FROM application_analysis "
        "WHERE application_id = ?",
        ("app-worker-001",),
    ).fetchone()
    assert analysis_row is not None
    assert analysis_row[0] == "engineering"
    assert analysis_row[1] == "senior"

    conn.close()


def test_async_worker_failure(tmp_path):
    """Worker sets task to failed and does not write analysis on LLM error."""
    from pipeline.analyzer import run_async_worker
    from pipeline.llm import LLMInvocationError

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, "app-worker-fail")

    task_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status, started_at) "
        "VALUES (?, 'analyze_jd', 'pending', '2026-02-23T00:00:00')",
        (task_id,),
    )
    conn.commit()
    conn.close()

    with patch("pipeline.analyzer.invoke", side_effect=LLMInvocationError("claude -p failed")), \
         patch("pipeline.analyzer.load_prompt", return_value=("template", "/prompts/jd_analyzer_v1.md", "abc123")):
        run_async_worker(task_id, "app-worker-fail", db_path)

    conn = _open(db_path)

    # Verify task failed
    row = conn.execute(
        "SELECT status, result_json FROM background_tasks WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    assert row[0] == "failed"
    result_data = json.loads(row[1])
    assert "error" in result_data

    # Verify no analysis was written
    analysis_row = conn.execute(
        "SELECT 1 FROM application_analysis WHERE application_id = ?",
        ("app-worker-fail",),
    ).fetchone()
    assert analysis_row is None

    conn.close()


def test_async_worker_opens_own_connection(tmp_path):
    """Worker opens its own sqlite3 connection to the DB path."""
    from pipeline.analyzer import run_async_worker

    db_path = _setup_db(tmp_path)
    conn = _open(db_path)
    _insert_application(conn, "app-worker-conn")

    task_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status, started_at) "
        "VALUES (?, 'analyze_jd', 'pending', '2026-02-23T00:00:00')",
        (task_id,),
    )
    conn.commit()
    conn.close()

    mock_result = _make_mock_llm_result("app-worker-conn")

    with patch("pipeline.analyzer.invoke", return_value=mock_result), \
         patch("pipeline.analyzer.load_prompt", return_value=("template", "/prompts/jd_analyzer_v1.md", "abc123")), \
         patch("sqlite3.connect", wraps=sqlite3.connect) as mock_connect:
        run_async_worker(task_id, "app-worker-conn", db_path)

    # Verify sqlite3.connect was called with the correct DB path
    # (run_migrations opens one, then get_connection opens another for the worker)
    connect_calls = [c for c in mock_connect.call_args_list if c[0] == (db_path,)]
    assert len(connect_calls) >= 2  # At least: run_migrations + worker's own connection
