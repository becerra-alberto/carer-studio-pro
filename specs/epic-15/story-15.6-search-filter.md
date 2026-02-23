---
id: "15.6"
epic: 15
title: "Search/Filter CLI Command"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["13.1"]
---

# Story 15.6 --- Search/Filter CLI Command

## User Story
As a user, I want to search my application history by company, role title, status, date range, or atom used, so that I can quickly find specific applications without scrolling through the full list.

## Technical Context

This story creates a new `pipeline/search.py` module and a `search` CLI entry point. The search function builds a dynamic SQL query with optional, combinable WHERE clauses (AND logic).

The base query selects from `applications` (`db/migrations/001_initial_schema.sql` lines 79--90), joining with `runs` (`006_runs_pipeline.sql` lines 12--27) and `run_outputs` (`006_runs_pipeline.sql` lines 47--55) for the latest lint score.

Available filters:

1. **`--company <name>`** -- `applications.company LIKE ? COLLATE NOCASE` with `%name%` wildcard pattern. Case-insensitive matching.
2. **`--role <title>`** -- `applications.job_title LIKE ? COLLATE NOCASE` with `%title%` wildcard pattern. Note: the column is `job_title` (renamed in migration 003 from `role_title` -- see `003_add_job_metadata_columns.sql`).
3. **`--status <status>`** -- `applications.status = ?`. Validated against the expanded status set from migration 011.
4. **`--since <date>`** -- `applications.captured_at >= ?`. Date in ISO format (YYYY-MM-DD).
5. **`--until <date>`** -- `applications.captured_at <= ?`. Date in ISO format.
6. **`--atom <atom_id>`** -- Joins through `runs` and `run_selections` to find applications whose runs selected the given atom. The join path is: `applications.application_id = runs.application_id` AND `runs.run_id = run_selections.run_id` AND `run_selections.atom_id = ?`.
7. **`--limit <N>`** -- Maximum number of results (default 50).

The query builder constructs a list of WHERE conditions and parameters incrementally. All filters are optional. If none are provided, it returns the most recent 50 applications.

Results display as a formatted table: `application_id` (truncated), `company`, `job_title`, `status`, `captured_at`, and latest lint score (if available, from the most recent `run_outputs.lint_report_json` for that application). Note: the column is `job_title` (renamed from `role_title` in migration 003).

### Key References

- `db/migrations/001_initial_schema.sql` lines 79--90 -- `applications` table (company, job_title, status, captured_at).
- `db/migrations/006_runs_pipeline.sql` lines 12--27 -- `runs` table (run_id, application_id).
- `db/migrations/006_runs_pipeline.sql` lines 34--44 -- `run_selections` table (run_id, atom_id).
- `db/migrations/006_runs_pipeline.sql` lines 47--55 -- `run_outputs` table (lint_report_json).
- `db/migrations/011_expand_application_status.sql` -- expanded status CHECK (Story 13.1).
- `pipeline/cli.py` lines 292--409 -- `list_runs` CLI: reference for dynamic query building and formatted table output.
- PRD FR-11 -- full specification of the `search` command with all filter options.

## Acceptance Criteria

### AC1: `search` CLI Entry Point Exists
- **Given** the pipeline package is installed
- **When** I run `search --help`
- **Then** the command prints usage showing all filter options: `--company`, `--role`, `--status`, `--since`, `--until`, `--atom`, `--limit`, `--db`, `--debug`

### AC2: Search by Company
- **Given** applications for "Acme Corp" and "Beta Inc"
- **When** I run `search --company acme`
- **Then** only "Acme Corp" applications are returned (case-insensitive LIKE match)

### AC3: Search by Role
- **Given** applications with roles "Senior Engineer" and "Product Manager"
- **When** I run `search --role engineer`
- **Then** only "Senior Engineer" applications are returned

### AC4: Search by Status
- **Given** applications in statuses `captured`, `drafted`, `applied`
- **When** I run `search --status applied`
- **Then** only `applied` applications are returned

### AC5: Search by Date Range
- **Given** applications captured on 2026-01-15, 2026-02-10, and 2026-02-20
- **When** I run `search --since 2026-02-01 --until 2026-02-15`
- **Then** only the 2026-02-10 application is returned

### AC6: Search by Atom
- **Given** atom X was selected in runs for applications A and B, but not C
- **When** I run `search --atom <atom_x_id>`
- **Then** only applications A and B are returned

### AC7: Combined Filters (AND Logic)
- **Given** 3 "Acme Corp" applications: 1 applied, 1 drafted, 1 captured
- **When** I run `search --company acme --status applied`
- **Then** only the 1 applied Acme Corp application is returned

### AC8: Default Limit
- **Given** 60 applications in the database
- **When** I run `search` with no filters
- **Then** only the 50 most recent applications are returned (ordered by `captured_at` DESC)

### AC9: Custom Limit
- **Given** 60 applications in the database
- **When** I run `search --limit 10`
- **Then** only the 10 most recent applications are returned

### AC10: Lint Score in Results
- **Given** an application with a completed run whose `lint_report_json` contains `overall_score: 0.85`
- **When** I run `search --company <that-company>`
- **Then** the result row includes the lint score "0.85"

### AC11: No Results
- **Given** no applications match the filters
- **When** I run `search --company nonexistent`
- **Then** the output shows "No applications found." without errors

## Test Definition

### Unit Tests (`tests/unit/test_search.py` -- create)

- `test_search_by_company` -- Seed 3 applications (2 for "Acme Corp", 1 for "Beta Inc"). Call `search_applications(conn, company="acme")`. Assert 2 results for "Acme Corp".

- `test_search_by_company_case_insensitive` -- Seed an application for "Acme Corp". Call `search_applications(conn, company="ACME")`. Assert 1 result.

- `test_search_by_role` -- Seed applications with different job_titles. Call `search_applications(conn, role="engineer")`. Assert correct filtering.

- `test_search_by_status` -- Seed applications in different statuses. Call `search_applications(conn, status="applied")`. Assert only applied apps returned.

- `test_search_by_date_range` -- Seed applications with known `captured_at` dates. Call with `since` and `until`. Assert correct date filtering.

- `test_search_by_atom` -- Seed applications with runs and run_selections. Call `search_applications(conn, atom_id="atom_x")`. Assert only applications whose runs selected that atom are returned.

- `test_search_combined_filters` -- Seed applications. Call with multiple filters. Assert AND logic: only apps matching ALL filters returned.

- `test_search_default_limit` -- Seed 60 applications. Call with no limit. Assert 50 results.

- `test_search_custom_limit` -- Seed 60 applications. Call with `limit=10`. Assert 10 results.

- `test_search_no_results` -- Call with a company filter that matches nothing. Assert empty list.

- `test_search_includes_lint_score` -- Seed application with a completed run and lint_report_json. Call search. Assert result includes the lint score.

- `test_search_cli_entry_point` -- Verify that `search_cli` function exists in `pipeline.cli` and is callable.

## Files to Create/Modify
- `pipeline/search.py` -- New module: `search_applications(conn, **filters) -> list[dict]`, `format_search_results(results) -> str` (create)
- `pipeline/cli.py` -- Add `search_cli` entry point (modify)
- `pyproject.toml` -- Add `search = "pipeline.cli:search_cli"` to `[project.scripts]` (modify)
- `tests/unit/test_search.py` -- Unit tests for search query builder and filtering (create)
