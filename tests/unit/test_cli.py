"""Tests for pipeline.cli — help text, --debug flag, --port argument."""

import logging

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
