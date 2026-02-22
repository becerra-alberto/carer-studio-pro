---
id: "2.3"
epic: 2
title: "analyze_jd CLI Command"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: high
estimation: small
depends_on: ["2.1", "2.2"]
batch: 4
---

# Story 2.3 --- analyze_jd CLI Command

## User Story
As a job seeker, I want to run `analyze-jd --application_id <uuid>` from the terminal so that I can trigger JD analysis and review the results interactively before proceeding to asset generation.

## Technical Context

### CLI Entry Point
Add `analyze_jd()` function to `pipeline/cli.py` following the established pattern (see `ingest_artifacts()` and `review_atoms()`):

Arguments:
- `--application_id` (required, string) -- UUID of the captured application to analyze.
- `--skip-hitl` (optional, flag) -- Skip HITL Gate A, auto-confirm the analysis.
- `--db` (optional, string) -- Path to SQLite database. Default from `Settings.db_path_resolved`.
- `--debug` (optional, flag) -- Set log level to DEBUG.

Flow:
1. Parse arguments via `argparse`.
2. Configure logging via `_configure_logging(args.debug)`.
3. Resolve DB path via `Settings` (same pattern as existing commands).
4. Ensure DB directory exists, run migrations, get connection.
5. Call `analyzer.analyze_jd(conn, args.application_id, claude_cli=None)`.
6. If analysis succeeds, call `hitl.display_analysis(analysis, application, skip_hitl=args.skip_hitl, input_fn=sys.stdin, output_fn=sys.stdout)`.
7. If HITL returns `aborted`, print abort message and exit with code 0 (user choice, not error).
8. If HITL returns `confirmed`, print confirmation message with the analysis_version.
9. On errors (`ValueError`, `LLMInvocationError`, `LLMParseError`, `ValidationError`): print the error message to stderr and exit with code 1.

### pyproject.toml Registration
Add entry point: `analyze-jd = "pipeline.cli:analyze_jd"`

### Error Messages
- Application not found: `"Error: Application {application_id} not found in database."`
- Application has no description: `"Error: Application {application_id} has no job description text."`
- LLM failure: `"Error: JD analysis failed: {error_message}"`
- Validation failure: `"Error: JD analysis output invalid: {error_message}"`

## Acceptance Criteria

### AC1: CLI Parses All Arguments
- **Given** the `analyze-jd` command is installed
- **When** `analyze-jd --help` is run
- **Then** it exits with code 0 and the help text documents `--application_id`, `--skip-hitl`, `--db`, and `--debug`

### AC2: Successful Analysis with HITL Confirm
- **Given** a valid application exists in the DB
- **When** `analyze-jd --application_id <uuid>` is run and the user confirms at the HITL gate
- **Then** the analysis is written to DB with `status = 'confirmed'` and a success message is printed

### AC3: skip-hitl Auto-Confirms
- **Given** a valid application exists in the DB
- **When** `analyze-jd --application_id <uuid> --skip-hitl` is run
- **Then** the analysis is written with `status = 'confirmed'` without any interactive prompt

### AC4: Non-Existent Application Exits with Error
- **Given** the provided application_id does not exist in the DB
- **When** `analyze-jd --application_id <nonexistent-uuid>` is run
- **Then** the CLI prints the not-found error message to stderr and exits with code 1

### AC5: Debug Flag Sets Log Level
- **Given** the `--debug` flag is passed
- **When** the CLI initializes
- **Then** the root logger level is set to DEBUG

### AC6: Custom DB Path Used
- **Given** `--db /tmp/test.db` is passed
- **When** the CLI initializes
- **Then** it operates against `/tmp/test.db` instead of the default path

### AC7: Entry Point Registered in pyproject.toml
- **Given** the package is installed in development mode
- **When** `analyze-jd --help` is run from the shell
- **Then** it successfully invokes `pipeline.cli:analyze_jd`

## Test Definition

### Unit Tests
- `test_cli_help_exit_code_analyze_jd`: Call `analyze_jd(["--help"])`. Assert `SystemExit` with code 0.
- `test_cli_analyze_jd_requires_application_id`: Call `analyze_jd([])`. Assert `SystemExit` with code 2 (argparse missing required arg).
- `test_cli_analyze_jd_skip_hitl_flag`: Parse `["--application_id", "abc", "--skip-hitl"]`. Assert the skip_hitl flag is True.
- `test_cli_analyze_jd_debug_flag`: Parse `["--application_id", "abc", "--debug"]`. Assert debug flag is True.
- `test_cli_analyze_jd_custom_db`: Parse `["--application_id", "abc", "--db", "/tmp/test.db"]`. Assert db path is `/tmp/test.db`.
- `test_cli_analyze_jd_entry_point_importable`: Import `analyze_jd` from `pipeline.cli`. Assert callable.

## Files to Create/Modify
- `pipeline/cli.py` -- Add `analyze_jd()` CLI entry point function (modify)
- `pyproject.toml` -- Add `analyze-jd` entry point under `[project.scripts]` (modify)
- `tests/unit/test_cli.py` -- Add CLI argument parsing tests for analyze-jd (modify)
