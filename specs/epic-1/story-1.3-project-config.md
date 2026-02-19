---
id: "1.3"
epic: 1
title: "Create Python Project Configuration and Shared Config Module"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: critical
estimation: small
depends_on: []
---

# Story 1.3 — Create Python Project Configuration and Shared Config Module

## User Story
As a developer, I want a single `pyproject.toml` with all dependencies and CLI entry points so that the project is installable, the shared configuration is centralized, and all pipeline commands are discoverable via `--help`.

## Technical Context
This story establishes the Python packaging foundation. `pyproject.toml` declares the project metadata, all Phase 1 dependencies (fastapi, uvicorn, pdfplumber, python-docx, datasketch, pydantic, etc.), and three CLI entry points:

- `ingest-artifacts` -> `pipeline.cli:ingest_artifacts`
- `review-atoms` -> `pipeline.cli:review_atoms`
- `start-server` -> `pipeline.cli:start_server`

`pipeline/config.py` is the shared configuration module used by both the pipeline and the server. It reads environment variables with sensible defaults:
- `CARER_DB_PATH` (default: `~/Documents/JobApps/pipeline.db`)
- `CARER_INBOX_PATH` (default: `~/Documents/JobApps/inbox/artifacts/`)
- `CARER_SERVER_PORT` (default: `8099`)
- `CARER_LOG_LEVEL` (default: `INFO`)
- `CARER_DEBUG` (default: `false`)

The config module exposes a `Settings` class (Pydantic `BaseSettings` or plain dataclass) that is importable from `pipeline.config`. It resolves paths relative to the project root.

`pipeline/cli.py` uses `argparse` for the three entry points. Each command supports `--help` and a `--debug` flag that sets log level to DEBUG. `start-server` additionally accepts `--port`. The CLI functions are thin wrappers that import and delegate to the actual implementation modules.

## Acceptance Criteria

### AC1: pyproject.toml Is Valid and Installable
- **Given** the `pyproject.toml` file exists at the project root
- **When** running `pip install -e .` in a virtual environment
- **Then** the package installs successfully, all dependencies are resolved, and the three CLI entry points (`ingest-artifacts`, `review-atoms`, `start-server`) are available on PATH

### AC2: Shared Config Reads Defaults and Environment Overrides
- **Given** `pipeline/config.py` is imported
- **When** no environment variables are set
- **Then** `Settings` returns default values: DB path `~/Documents/JobApps/pipeline.db`, inbox path `~/Documents/JobApps/inbox/artifacts/`, port `8099`, log level `INFO`, debug `False`
- **When** `CARER_DB_PATH=/tmp/custom.db` is set
- **Then** `Settings.db_path` returns `/tmp/custom.db`

### AC3: CLI Entry Points Show Help and Accept --debug
- **Given** the package is installed
- **When** running `ingest-artifacts --help`
- **Then** it prints usage information including available flags and exits 0
- **When** running `ingest-artifacts --debug`
- **Then** the root logger is set to DEBUG level

### AC4: start-server CLI Accepts --port
- **Given** the package is installed
- **When** running `start-server --port 9001`
- **Then** the server starts on port 9001 (or the CLI correctly passes the port to uvicorn)

### AC5: Config Paths Resolve to Absolute Paths
- **Given** the default `CARER_DB_PATH` is `~/Documents/JobApps/pipeline.db`
- **When** `Settings.db_path_resolved` is accessed from any working directory
- **Then** it returns an absolute path with `~` expanded to the user's home directory

## Test Definition

### Unit Tests
- `test_settings_defaults` — Import `Settings`; assert default db_path is `~/Documents/JobApps/pipeline.db`, inbox_path is `~/Documents/JobApps/inbox/artifacts/`, port is 8099, log_level is INFO, debug is False.
- `test_settings_env_override` — Monkeypatch `CARER_DB_PATH`; assert `Settings.db_path` reflects the override.
- `test_settings_port_is_int` — Assert `Settings.server_port` is an integer, not a string.
- `test_settings_debug_flag_parsing` — Set `CARER_DEBUG=true`; assert `Settings.debug` is `True`. Set `CARER_DEBUG=0`; assert `False`.
- `test_resolved_path_is_absolute` — Assert `Settings.db_path_resolved` returns a `Path` object that `is_absolute()`.
- `test_cli_help_exit_code` — Invoke `ingest_artifacts(["--help"])` via `SystemExit`; assert exit code 0.
- `test_cli_debug_sets_log_level` — Invoke `ingest_artifacts(["--debug"])` with a mock; assert root logger level is DEBUG.
- `test_cli_start_server_port_arg` — Parse `["--port", "9001"]`; assert parsed port is 9001.

### Integration/E2E Tests (if applicable)
- `test_pip_install_editable` — Run `pip install -e .` in a temp venv; assert `ingest-artifacts`, `review-atoms`, `start-server` are on PATH.
- `test_cli_entry_points_importable` — Assert `pipeline.cli:ingest_artifacts`, `pipeline.cli:review_atoms`, `pipeline.cli:start_server` are importable callables.

## Files to Create/Modify
- `pyproject.toml` — Project metadata, dependencies (fastapi, uvicorn, pdfplumber, python-docx, datasketch, pydantic, etc.), dev/test dependencies (pytest, pytest-cov, reportlab, beautifulsoup4, httpx), CLI entry points, Python version requirement (create)
- `pipeline/__init__.py` — Package init with version string (create)
- `pipeline/config.py` — `Settings` class with env-backed defaults, path resolution, debug flag (create)
- `pipeline/cli.py` — argparse-based CLI: `ingest_artifacts`, `review_atoms`, `start_server` commands with `--help` and `--debug` (create)
