---
id: "6.2"
epic: 6
title: "generate_assets and Run Management CLI Commands"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: medium
depends_on: ["6.1"]
batch: 7
---

# Story 6.2 --- generate_assets and Run Management CLI Commands

## User Story
As a job seeker, I want CLI commands to run the full generation pipeline, list past runs, and inspect run details so that I can generate tailored application assets from the terminal and review my generation history.

## Technical Context

### CLI Entry Points

Add three new CLI commands to `pipeline/cli.py` following the existing pattern (argparse, `_add_common_args`, `_configure_logging`). Register all three in `pyproject.toml` under `[project.scripts]`.

### `generate_assets` Command

```
generate-assets --application_id <uuid> [--skip-hitl] [--db <path>] [--debug]
```

- `--application_id` (required): UUID of the captured application.
- `--skip-hitl`: Non-interactive mode. Auto-confirms all HITL gates. Required for automated testing.
- `--db`: Override database path (default from `Settings.db_path_resolved`).
- `--debug`: Set log level to DEBUG.

Behavior:
1. Resolve DB path and run migrations.
2. Open a connection.
3. Call `run_generation_pipeline(conn, application_id, skip_hitl=skip_hitl, claude_cli=None)`.
4. On success, print the delivery directory path to stdout.
5. On failure (ValueError, LLMInvocationError, etc.), print a human-readable error to stderr and exit with code 1.
6. Always close the connection in a `finally` block.

### `list_runs` Command

```
list-runs [--status <status>] [--application_id <uuid>] [--limit <N>] [--db <path>] [--debug]
```

- `--status`: Filter by run status (in_progress, success, failed, aborted).
- `--application_id`: Filter by application UUID.
- `--limit`: Maximum rows to return (default: 20).
- `--db`: Override database path.
- `--debug`: Set log level to DEBUG.

Behavior:
1. Resolve DB path and run migrations.
2. Open a connection.
3. Build a SQL query against `runs` table with optional WHERE clauses. Join with `applications` to include company and role_title. Order by `started_at DESC`. Limit by `--limit`.
4. Print a formatted table to stdout:

```
Run ID        Status    Company        Role               Started
------------- --------- -------------- ------------------ -------------------
abc123...     success   Acme Corp      Senior Engineer    2026-02-22 14:30:00
def456...     failed    Globex Inc     Data Scientist     2026-02-21 09:15:00
```

5. If no runs match the filters, print "No runs found." and exit 0.

### `show_run` Command

```
show-run --run_id <uuid> [--db <path>] [--debug]
```

- `--run_id` (required): UUID of the run to display.
- `--db`: Override database path.
- `--debug`: Set log level to DEBUG.

Behavior:
1. Resolve DB path and run migrations.
2. Open a connection.
3. Query `runs` joined with `applications`, `run_selection`, and `run_outputs`.
4. If not found, print "Run not found: {run_id}" to stderr and exit 1.
5. Print full run detail to stdout:

```
=== Run: abc123... ===
Status:       success
Application:  Senior Engineer at Acme Corp
Started:      2026-02-22 14:30:00
Ended:        2026-02-22 14:32:15

Atoms selected:  12
Delivery dir:    ~/Documents/JobApps/acme_corp/senior_engineer/2026-02-22/

Timing:
  Retrieval:            123 ms
  Resume composition:   4500 ms
  CL composition:       3200 ms
  Lint:                 45 ms
  Render:               890 ms
  Delivery:             12 ms
  Total:                8770 ms

Prompt versions:
  resume_composer_v1.md:       abc123...
  cover_letter_composer_v1.md: def456...

[Failure reason if status=failed]
```

6. For failed runs, also display `failure_reason`.
7. For aborted runs, show the stage at which abort occurred.

### pyproject.toml Registration

Add to `[project.scripts]`:
```toml
generate-assets = "pipeline.cli:generate_assets"
list-runs = "pipeline.cli:list_runs"
show-run = "pipeline.cli:show_run"
```

## Acceptance Criteria

### AC1: generate_assets Prints Delivery Directory on Success
- **Given** a populated database with confirmed analysis and accepted atoms
- **When** `generate_assets --application_id <uuid> --skip-hitl --db <temp_db>` is run
- **Then** the command exits with code 0, and the last line of stdout is the absolute delivery directory path

### AC2: generate_assets Exits 1 on Failure
- **Given** an application_id with no confirmed analysis
- **When** `generate_assets --application_id <uuid> --db <temp_db>` is run
- **Then** the command exits with code 1, and stderr contains a human-readable error message

### AC3: generate_assets --skip-hitl Requires No Input
- **Given** a valid database setup
- **When** `generate_assets --application_id <uuid> --skip-hitl --db <temp_db>` is run with stdin closed
- **Then** the command completes without blocking for input

### AC4: list_runs Displays Formatted Table
- **Given** 3 runs exist in the database (1 success, 1 failed, 1 aborted)
- **When** `list_runs --db <temp_db>` is run
- **Then** stdout contains a table with 3 rows showing run_id (truncated), status, company, role, and started_at

### AC5: list_runs Filters by Status
- **Given** 3 runs exist (1 success, 1 failed, 1 aborted)
- **When** `list_runs --status success --db <temp_db>` is run
- **Then** stdout contains exactly 1 row showing the successful run

### AC6: list_runs Shows No Runs Message
- **Given** an empty runs table
- **When** `list_runs --db <temp_db>` is run
- **Then** stdout contains "No runs found."

### AC7: show_run Displays Full Detail
- **Given** a completed run with run_outputs and run_selection
- **When** `show_run --run_id <uuid> --db <temp_db>` is run
- **Then** stdout contains the run status, application details, timing breakdown, prompt versions, delivery directory, and atom count

### AC8: show_run Exits 1 for Unknown Run
- **Given** no run with the given ID exists
- **When** `show_run --run_id <uuid> --db <temp_db>` is run
- **Then** the command exits with code 1 and stderr contains "Run not found"

### AC9: All Commands Registered in pyproject.toml
- **Given** the updated pyproject.toml
- **When** `pip install -e .` is run
- **Then** `generate-assets`, `list-runs`, and `show-run` are available as CLI commands

### AC10: --debug Flag Sets Log Level
- **Given** any of the three commands
- **When** run with `--debug`
- **Then** log output at DEBUG level appears

## Test Definition

### Unit Tests
- `test_generate_assets_success_exit_code`: Mock `run_generation_pipeline` returning success. Call `generate_assets(["--application_id", uuid, "--skip-hitl", "--db", temp_db])`. Assert no SystemExit or exit code 0.
- `test_generate_assets_prints_delivery_dir`: Mock pipeline returning `{"delivery_directory": "/tmp/test"}`. Capture stdout. Assert "/tmp/test" in output.
- `test_generate_assets_failure_exit_code`: Mock pipeline raising ValueError. Assert SystemExit with code 1. Assert error message in stderr.
- `test_generate_assets_missing_application_id`: Call without --application_id. Assert SystemExit with code 2 (argparse error).
- `test_list_runs_formatted_output`: Insert 3 fixture runs in temp DB. Call `list_runs(["--db", temp_db])`. Capture stdout. Assert table contains all 3 run IDs and statuses.
- `test_list_runs_status_filter`: Insert runs with mixed statuses. Call with `--status success`. Assert only success runs in output.
- `test_list_runs_application_id_filter`: Insert runs for 2 different applications. Call with `--application_id <uuid>`. Assert only matching runs.
- `test_list_runs_limit`: Insert 5 runs. Call with `--limit 2`. Assert exactly 2 data rows in output.
- `test_list_runs_empty`: Empty runs table. Assert "No runs found." in output.
- `test_show_run_full_detail`: Insert a complete run with outputs and selection. Call `show_run`. Assert output contains status, company, timing, prompt versions.
- `test_show_run_not_found`: Call with non-existent run_id. Assert SystemExit with code 1. Assert "Run not found" in stderr.
- `test_show_run_failed_run_shows_reason`: Insert a failed run with failure_reason. Assert failure_reason appears in output.
- `test_generate_assets_debug_sets_log_level`: Call with --debug. Assert root logger level is DEBUG.
- `test_cli_scripts_registered`: Parse pyproject.toml. Assert generate-assets, list-runs, show-run entries exist under [project.scripts].

## Files to Create/Modify
- `pipeline/cli.py` --- Add `generate_assets()`, `list_runs()`, `show_run()` CLI functions (modify)
- `pyproject.toml` --- Register generate-assets, list-runs, show-run entry points (modify)
- `tests/unit/test_cli.py` --- Tests for all three new CLI commands: argument parsing, output format, error handling (modify)
