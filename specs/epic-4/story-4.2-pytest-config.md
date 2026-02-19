---
id: "4.2"
epic: 4
title: "Create pytest Configuration, Conftest with Temp DB Factory, and Coverage Config"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: small
depends_on: ["1.1", "1.3"]
---

# Story 4.2 — Create pytest Configuration, Conftest with Temp DB Factory, and Coverage Config

## User Story
As a developer, I want a pytest configuration with a temp DB factory fixture, a claude -p mock fixture, and coverage reporting so that every unit test runs in isolation with its own database and I can track code coverage.

## Technical Context
The `tests/conftest.py` file is the pytest entry point providing shared fixtures for all unit tests. The most critical fixture is `temp_db` — a factory that creates a fresh SQLite database in a temp directory, runs the migration runner from Story 1.1 to apply the full schema, yields a connection (with `PRAGMA foreign_keys = ON`), and tears down by closing the connection and deleting the temp file after each test.

A second fixture, `mock_claude`, patches the subprocess call path used by the atomizer to redirect `claude -p` invocations to the shim from Story 4.1. This uses `monkeypatch` to set `CLAUDE_CLI_PATH` to the shim's path, ensuring no real LLM calls are made.

A third fixture, `sample_artifacts_dir`, creates a temporary directory populated with copies of the fixture documents (PDF, DOCX, TXT) to simulate the inbox folder without touching real user directories.

Coverage configuration is added to `pyproject.toml` under `[tool.pytest.ini_options]` and `[tool.coverage]` sections. Coverage targets `pipeline/` and `server/` directories with HTML and terminal reporting. A minimum coverage threshold is not enforced in Phase 1 but the reporting infrastructure is in place.

## Acceptance Criteria

### AC1: Temp DB Fixture Creates Migrated Database
- **Given** a test function declares `temp_db` as a parameter
- **When** the test runs
- **Then** `temp_db` is a `sqlite3.Connection` to a temporary SQLite file with all migrations applied (all 7 tables exist: `artifacts`, `segments`, `roles`, `atoms`, `atom_sources`, `applications`, `failed_atomization`), and `PRAGMA foreign_keys` returns `1`

### AC2: Temp DB Is Isolated Per Test
- **Given** two test functions both use `temp_db`
- **When** one test inserts a row into `applications`
- **Then** the other test's `temp_db` has zero rows in `applications` — each test gets a completely independent database

### AC3: Mock Claude Fixture Prevents Real LLM Calls
- **Given** a test function declares `mock_claude` as a parameter
- **When** the pipeline code invokes `claude -p` via subprocess
- **Then** the call is redirected to `tests/fixtures/claude_shim.py` and returns pre-defined JSON; no real API call is made

### AC4: Coverage Config Reports on Pipeline and Server Code
- **Given** `pyproject.toml` contains `[tool.coverage.run]` and `[tool.coverage.report]` sections
- **When** running `pytest --cov`
- **Then** coverage is collected for `pipeline/` and `server/` source directories, and a terminal summary plus HTML report are generated in `htmlcov/`

### AC5: Test Discovery Works from Project Root
- **Given** `tests/__init__.py` and `tests/unit/__init__.py` exist
- **When** running `pytest` from the project root
- **Then** pytest discovers and runs all tests under `tests/unit/` without import errors

## Test Definition

### Unit Tests
- `test_temp_db_has_all_tables`: Use `temp_db` fixture, query `sqlite_master`, assert all 7 schema tables exist (`artifacts`, `segments`, `roles`, `atoms`, `atom_sources`, `applications`, `failed_atomization`).
- `test_temp_db_foreign_keys_enabled`: Use `temp_db`, execute `PRAGMA foreign_keys`, assert returns `1`.
- `test_temp_db_isolation`: Insert a row in one test's `temp_db`, verify a second test's `temp_db` is empty (verified by running two tests in sequence).
- `test_temp_db_teardown_cleans_file`: After the fixture scope ends, the temp DB file no longer exists on disk.
- `test_mock_claude_sets_env_var`: Use `mock_claude` fixture, assert `os.environ["CLAUDE_CLI_PATH"]` points to the shim.
- `test_sample_artifacts_dir_contains_fixtures`: Use `sample_artifacts_dir` fixture, assert the temp directory contains PDF, DOCX, and TXT files.

### Integration/E2E Tests (if applicable)
- `test_pytest_collection`: Run `pytest --collect-only tests/unit/` and assert zero collection errors.

## Files to Create/Modify
- `tests/conftest.py` — Shared pytest fixtures: `temp_db` (temp SQLite with migrations), `mock_claude` (shim monkeypatch), `sample_artifacts_dir` (temp inbox folder with fixture copies) (create)
- `tests/__init__.py` — Package init for test discovery (create)
- `tests/unit/__init__.py` — Package init for unit test subdirectory (create)
- `pyproject.toml` — Add `[tool.pytest.ini_options]` (testpaths, markers) and `[tool.coverage.run]`/`[tool.coverage.report]` sections (modify)
