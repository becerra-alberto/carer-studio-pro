---
id: "15.1"
epic: 15
title: "Status Dashboard CLI Command"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: large
depends_on: ["13.1"]
---

# Story 15.1 --- Status Dashboard CLI Command

## User Story
As a user managing my job search, I want to run `status` and immediately see a summary of where I am: applications by status, time since last application, weekly and monthly counts, average lint score, and applications in intermediate states, so that my job search becomes legible without leaving the terminal.

## Technical Context

The pipeline CLI (`pipeline/cli.py`) currently defines entry points for `ingest-artifacts`, `review-atoms`, `analyze-jd`, `generate-assets`, `list-runs`, `show-run`, `run-regressions`, `show-regression-report`, `diff-regression-reports`, `pin-prompts`, `build-embeddings`, and `start-server`. Each follows the same pattern: parse args, resolve DB path via `Settings`, open a connection through `pipeline.db.migrator`, delegate to an implementation module, and close the connection in a `finally` block (see `pipeline/cli.py` lines 25--69 for the canonical pattern).

The dashboard needs to query across multiple tables:

- `applications` (defined in `db/migrations/001_initial_schema.sql` lines 79--90) -- application count by status. After migration 011 (Story 13.1), the status CHECK includes `('captured', 'drafted', 'applied', 'interviewing', 'rejected', 'offer')`.
- `applications.captured_at` -- time since last application and weekly/monthly counts.
- `runs` (defined in `db/migrations/006_runs_pipeline.sql` lines 12--27) -- joined with `run_outputs` to compute average lint score.
- `run_outputs.lint_report_json` (defined in `db/migrations/006_runs_pipeline.sql` lines 47--55) -- contains the serialized lint report including `overall_score`. The linter (`pipeline/linter.py`) produces a `LintResult` with an `overall_score` float field.
- Intermediate-state detection: applications with `status = 'captured'` that have no rows in `runs`, and applications with `status = 'drafted'` that have no rows in `run_outputs`.

The implementation goes in a new `pipeline/dashboard.py` module. The public function `dashboard_summary(conn)` returns a dict with all dashboard data. A companion `format_dashboard(summary)` function renders the dict as a formatted terminal table using string formatting only (no external dependency like `rich` or `tabulate`).

Per PRD DD-6, dashboard queries are read-only and bounded by the number of applications (typically <100), so they complete in single-digit milliseconds. The `idx_applications_status` index (recreated in migration 011) covers the status grouping. The `idx_runs_application_id` and `idx_runs_started_at` indexes (from `006_runs_pipeline.sql` lines 29--31) cover the run joins.

### Key References

- `pipeline/cli.py` lines 25--69 -- canonical CLI entry point pattern (Settings, db_path, get_connection, run_migrations).
- `pipeline/cli.py` lines 292--409 -- `list_runs` CLI: example of formatted table output using string formatting.
- `db/migrations/001_initial_schema.sql` lines 79--90 -- `applications` table schema.
- `db/migrations/006_runs_pipeline.sql` lines 12--27 -- `runs` table schema.
- `db/migrations/006_runs_pipeline.sql` lines 47--55 -- `run_outputs` table schema.
- `db/migrations/011_expand_application_status.sql` -- expanded status CHECK (Story 13.1 dependency).
- `pipeline/config.py` lines 36--89 -- `Settings` dataclass with `db_path_resolved` property.
- PRD FR-6 -- full specification of the `status` dashboard command.
- PRD DD-6 -- rationale for dashboard query performance approach (CTEs, no views, new index).

## Acceptance Criteria

### AC1: `status` CLI Entry Point Exists
- **Given** the pipeline package is installed
- **When** I run `status --help`
- **Then** the command prints usage information including `--db` and `--debug` options

### AC2: Application Counts by Status
- **Given** a database with 3 captured, 2 drafted, 4 applied, 1 interviewing, 2 rejected, 1 offer applications
- **When** I run `status`
- **Then** the output includes a row for each status with its count: `captured: 3`, `drafted: 2`, `applied: 4`, `interviewing: 1`, `rejected: 2`, `offer: 1`

### AC3: Time Since Last Application
- **Given** the most recent application was captured 3 days ago
- **When** I run `status`
- **Then** the output includes "Last application: 3 days ago" (or equivalent relative time)

### AC4: Weekly and Monthly Counts
- **Given** 2 applications captured in the current calendar week and 5 in the current calendar month
- **When** I run `status`
- **Then** the output includes "This week: 2" and "This month: 5"

### AC5: Average Lint Score
- **Given** 10 completed runs with `run_outputs.lint_report_json` containing `overall_score` values averaging 0.82
- **When** I run `status`
- **Then** the output includes "Avg lint score (last 10): 0.82" (or equivalent)

### AC6: Intermediate-State Applications
- **Given** 2 applications with `status = 'captured'` that have no runs, and 1 application with `status = 'drafted'` that has no `run_outputs` row
- **When** I run `status`
- **Then** the output includes a section listing these applications as needing attention

### AC7: Empty Database
- **Given** a freshly migrated database with zero applications
- **When** I run `status`
- **Then** the output shows all counts as 0 and "No applications yet" (or equivalent), without errors

### AC8: Performance
- **Given** a database with 100 applications and associated runs
- **When** I run `status`
- **Then** the command completes in under 2 seconds

## Test Definition

### Unit Tests (`tests/unit/test_dashboard.py` -- create)

- `test_dashboard_summary_counts` -- Seed a temp DB with applications in each status. Call `dashboard_summary(conn)`. Assert returned dict has correct counts per status.

- `test_dashboard_summary_last_application` -- Seed a temp DB with applications at known `captured_at` timestamps. Call `dashboard_summary(conn)`. Assert `last_application_at` matches the most recent timestamp.

- `test_dashboard_summary_weekly_monthly` -- Seed applications with `captured_at` values spanning current week and month. Call `dashboard_summary(conn)`. Assert `this_week_count` and `this_month_count` are correct.

- `test_dashboard_summary_avg_lint_score` -- Seed 10 completed runs with `run_outputs.lint_report_json` containing known `overall_score` values. Call `dashboard_summary(conn)`. Assert `avg_lint_score` matches expected average (within 0.01 tolerance).

- `test_dashboard_summary_intermediate_states` -- Seed applications in `captured` status with no runs and `drafted` status with no `run_outputs`. Call `dashboard_summary(conn)`. Assert `intermediate_state_applications` list contains the expected application IDs.

- `test_dashboard_summary_empty_db` -- Call `dashboard_summary(conn)` on a freshly migrated empty DB. Assert all counts are 0 and no exceptions raised.

- `test_format_dashboard_output` -- Call `format_dashboard(summary_dict)` with a known summary dict. Assert the returned string contains expected section headers and formatted values.

- `test_status_cli_entry_point` -- Verify that `status_cli` function exists in `pipeline.cli` and is callable.

## Files to Create/Modify
- `pipeline/dashboard.py` -- New module: `dashboard_summary(conn) -> dict`, `format_dashboard(summary) -> str` (create)
- `pipeline/cli.py` -- Add `status_cli` entry point following the canonical pattern (modify)
- `pyproject.toml` -- Add `status = "pipeline.cli:status_cli"` to `[project.scripts]` (modify)
- `tests/unit/test_dashboard.py` -- Unit tests for dashboard queries and formatting (create)
