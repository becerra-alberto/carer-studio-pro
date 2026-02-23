---
id: "11.2"
epic: 11
title: "Regression CLI Commands"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: high
estimation: small
depends_on: ["11.1"]
batch: 3
---

# Story 11.2 --- Regression CLI Commands

## User Story
As a developer, I want CLI commands for `run_regressions` and `show_regression_report` so that I can execute regression checks and view reports directly from the terminal without writing Python.

## Technical Context

### CLI Additions to `pipeline/cli.py`

Add two new CLI entry functions following the established pattern in `pipeline/cli.py`. Each function uses `argparse`, delegates to implementation modules, and follows the existing conventions:
- `_add_common_args(parser)` for `--debug`
- `_configure_logging(args.debug)` for log level setup
- DB connection via `pipeline.db.migrator.get_connection` and `run_migrations`
- Lazy imports inside the function body (consistent with existing `ingest_artifacts`, `analyze_jd`, `generate_assets`)

#### `run_regressions_cli` CLI Entry

**IMPORTANT:** The CLI function is named `run_regressions_cli` (not `run_regressions`) to avoid shadowing `pipeline.regression.run_regressions` when imported inside the function body. This follows the pattern established by `build_embeddings_cli` (Story 8.4).

```python
def run_regressions_cli(argv: list[str] | None = None) -> None:
```

**Arguments:**
- `--fixture <name>` (optional): Run only the named golden fixture. If omitted, all discovered fixtures are run.
- `--live` (flag, default False): Use real `claude -p` calls for analysis and composition instead of mock fixture responses.
- `--db <path>` (optional): Path to SQLite database for storing regression results. Default: `data/pipeline.db` via `Settings.db_path_resolved`.
- `--debug` (flag): Set log level to DEBUG (via `_add_common_args`).

**Behavior:**
1. Parse arguments.
2. Resolve DB path (same pattern as `generate_assets` CLI).
3. Ensure migrations are applied (`run_migrations(str(db_path))`).
4. Call `pipeline.regression.run_regressions(fixture_names=[args.fixture] if args.fixture else None, live=args.live, db_path=str(db_path))`.
5. The runner prints the terminal report to stdout (FR-13 format).
6. Exit code 0 on overall PASS/WARN, exit code 1 on overall FAIL.

**pyproject.toml entry:**
```toml
run-regressions = "pipeline.cli:run_regressions_cli"
```

#### `show_regression_report` CLI Entry

```python
def show_regression_report(argv: list[str] | None = None) -> None:
```

**Arguments:**
- `--report_id <uuid>` (required): UUID of the regression run to display.
- `--db <path>` (optional): Path to SQLite database. Default: `data/pipeline.db`.
- `--debug` (flag): Set log level to DEBUG.

**Behavior:**
1. Parse arguments.
2. Resolve DB path, ensure migrations are applied.
3. Query `regression_runs` for the given `report_id`.
4. If not found, print `"Regression report not found: <report_id>"` to stderr and exit 1.
5. If found, deserialize `report_json` and print the formatted regression report to stdout (same FR-13 terminal format used by `run_regressions`).

**pyproject.toml entry:**
```toml
show-regression-report = "pipeline.cli:show_regression_report"
```

### Error Handling

Both commands follow the same error-exit pattern as existing CLI commands:
- Missing required arguments: argparse auto-prints usage and exits 2.
- Database errors: print to stderr, exit 1.
- `show_regression_report` with non-existent `report_id`: print error to stderr, exit 1.

## Acceptance Criteria

### AC0: Pre-flight Check
- **Given** the spec references `pipeline.cli._add_common_args`, `pipeline.cli._configure_logging`, `pipeline.db.migrator.get_connection`, `pipeline.db.migrator.run_migrations`, and `pipeline.regression.run_regressions`
- **When** the developer verifies these imports resolve
- **Then** all referenced functions exist with signatures matching the current codebase and story 11.1

### AC1: run-regressions --help
- **Given** the `run-regressions` CLI entry is registered in `pyproject.toml` pointing to `pipeline.cli:run_regressions_cli`
- **When** `run-regressions --help` is invoked
- **Then** the help output shows `--fixture`, `--live`, `--db`, and `--debug` options with descriptions

### AC2: show-regression-report --help
- **Given** the `show-regression-report` CLI entry is registered in `pyproject.toml`
- **When** `show-regression-report --help` is invoked
- **Then** the help output shows `--report_id` as required and `--db`, `--debug` as optional

### AC3: run-regressions Mock Mode Completes
- **Given** 3 golden fixtures exist with consistent expected outputs
- **When** `run-regressions --db <temp_db>` is invoked
- **Then** the command completes with exit code 0, prints a regression report to stdout matching FR-13 format, and stores results in the temp database

### AC4: show-regression-report Displays Correct Report
- **Given** a regression run has been stored in the database with a known `regression_run_id`
- **When** `show-regression-report --report_id <id> --db <temp_db>` is invoked
- **Then** the output matches the FR-13 terminal report format with correct fixture statuses, prompt versions, and lint scores

### AC5: show-regression-report Error on Missing report_id
- **Given** no regression run exists with the given UUID
- **When** `show-regression-report --report_id <nonexistent_uuid> --db <temp_db>` is invoked
- **Then** the command prints an error to stderr and exits with code 1

## Test Definition

### Unit Tests (`tests/unit/test_cli.py` -- modify)

- `test_run_regressions_help` -- Invoke `run_regressions_cli(["--help"])` via `SystemExit` catch. Assert exit code 0. Assert `--fixture`, `--live`, `--db`, `--debug` appear in captured output.
- `test_show_report_help` -- Invoke `show_regression_report(["--help"])` via `SystemExit` catch. Assert exit code 0. Assert `--report_id`, `--db`, `--debug` appear in captured output.
- `test_run_mock_mode` -- Mock `pipeline.regression.run_regressions` to return a successful result dict. Call the CLI function `run_regressions_cli` with `["--db", temp_db_path]`. Assert the mock was called with `fixture_names=None, live=False, db_path=temp_db_path`. Assert exit code 0.
- `test_show_report` -- Seed a `regression_runs` row in a temp DB. Call `show_regression_report(["--report_id", run_id, "--db", temp_db_path])`. Assert stdout contains the fixture names and overall status from the seeded row.
- `test_missing_report_id` -- Call `show_regression_report(["--report_id", "nonexistent-uuid", "--db", temp_db_path])`. Assert exit code 1 and stderr contains "not found".

## Files to Create/Modify
- `pipeline/cli.py` -- Add `run_regressions_cli` and `show_regression_report` CLI entry functions (modify)
- `pyproject.toml` -- Add `run-regressions = "pipeline.cli:run_regressions_cli"` and `show-regression-report = "pipeline.cli:show_regression_report"` script entries (modify)
- `tests/unit/test_cli.py` -- Add tests for both new CLI commands (modify)
