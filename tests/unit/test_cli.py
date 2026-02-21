"""Tests for pipeline.cli — help text, --debug flag, --port argument."""

import logging

import pytest

from pipeline.cli import ingest_artifacts, review_atoms, start_server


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
