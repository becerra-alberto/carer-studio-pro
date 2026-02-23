---
id: "10.2"
epic: 10
title: "Migrations 009-010: background_tasks and regression tables"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: critical
estimation: small
depends_on: []
---

# Story 10.2 — Migrations 009-010: background_tasks and regression tables

## User Story
As a developer building the regression harness and server endpoints, I want the `background_tasks`, `regression_runs`, and `regression_fixture_results` database tables created via numbered migrations so that the regression runner can persist results and the server can track long-running asynchronous operations.

## Technical Context

The project uses numbered SQLite migrations in `db/migrations/`, applied sequentially by the migration runner on server startup. The current migration sequence is:

```
001_initial_schema.sql          -- artifacts, segments, atoms, atom_sources, applications, roles, failed_atomization
002_add_dedup_review_statuses.sql
003_add_job_metadata_columns.sql
004_allow_null_description.sql
005_phase2_tables.sql           -- application_analysis
006_runs_pipeline.sql           -- runs, run_selections, run_outputs
```

The PRD (Section 7, Migration Strategy) specifies four Phase 3 migrations:
- `007_atom_embeddings.sql` -- handled by a separate story in Epic 8/9
- `008_jd_embedding.sql` -- handled by a separate story in Epic 8/9
- `009_background_tasks.sql` -- **this story**
- `010_regression_tables.sql` -- **this story**

This story creates migrations 009 and 010. These migrations have no dependency on 007 or 008 (no foreign keys or references between them), so they can be implemented independently. They depend only on 001-006 being applied.

### Table schemas (from PRD FR-16)

**`background_tasks`** (009): Shared infrastructure for async server endpoints. Used by both `POST /embeddings/build` and `POST /regressions/run`. The `task_type` CHECK constraint limits to `build_embeddings` and `run_regressions`. The `status` lifecycle is: `pending` -> `running` -> `completed`|`failed`.

**`regression_runs`** (010): One row per regression run invocation. Stores the overall report, prompt versions used, fixture names tested, and whether it ran in mock or live mode. The `overall_status` is the worst status across all fixtures (pass < warn < fail).

**`regression_fixture_results`** (010): One row per fixture per regression run. Composite primary key `(regression_run_id, fixture_name)`. Foreign key to `regression_runs`. Stores per-stage status (analysis, selection, lint), diffs as JSON, and lint threshold comparison results.

### CHECK constraint values (from PRD)
- `background_tasks.task_type`: `build_embeddings`, `run_regressions`
- `background_tasks.status`: `pending`, `running`, `completed`, `failed`
- `regression_runs.overall_status`: `pass`, `warn`, `fail`
- `regression_runs.mode`: `mock`, `live`
- `regression_fixture_results.analysis_status`: `pass`, `warn`, `fail`
- `regression_fixture_results.selection_status`: `pass`, `warn`, `fail`
- `regression_fixture_results.lint_status`: `pass`, `warn`, `fail`
- `regression_fixture_results.overall_status`: `pass`, `warn`, `fail`

### Conventions (from CLAUDE.md)
- All schema changes via numbered migrations in `db/migrations/`
- `PRAGMA foreign_keys = ON;` at the top of each migration
- `CREATE TABLE IF NOT EXISTS` for idempotency
- TEXT for timestamps (ISO 8601 format)
- TEXT for JSON columns (SQLite has no native JSON type)
- TEXT with UUID for primary keys
- All writes wrapped in transactions (handled at application level, not migration level)

## Acceptance Criteria

### AC1: Pre-flight check
- **Given** the current migration directory `db/migrations/`
- **When** I list the files
- **Then** migrations 001 through 006 exist, and no files named `009_*.sql` or `010_*.sql` exist yet

### AC2: Migration 009 creates background_tasks table
- **Given** a fresh database with migrations 001-006 applied (and optionally 007-008 if they exist)
- **When** migration `009_background_tasks.sql` is applied
- **Then** the `background_tasks` table exists with columns: `task_id` (TEXT PK), `task_type` (TEXT NOT NULL with CHECK), `status` (TEXT NOT NULL with CHECK, default 'pending'), `started_at` (TEXT), `completed_at` (TEXT), `result_json` (TEXT), `params_json` (TEXT)

### AC3: Migration 010 creates regression tables
- **Given** a database with migrations 001-009 applied
- **When** migration `010_regression_tables.sql` is applied
- **Then** the `regression_runs` table exists with columns: `regression_run_id` (TEXT PK), `started_at` (TEXT NOT NULL), `ended_at` (TEXT), `prompt_versions` (TEXT NOT NULL DEFAULT '{}'), `fixture_names` (TEXT NOT NULL DEFAULT '[]'), `overall_status` (TEXT NOT NULL with CHECK), `report_json` (TEXT), `mode` (TEXT NOT NULL with CHECK); and the `regression_fixture_results` table exists with composite PK `(regression_run_id, fixture_name)`, a foreign key from `regression_run_id` to `regression_runs(regression_run_id)`, and all status/diff/score columns

### AC4: CHECK constraints enforced
- **Given** the tables created by migrations 009 and 010
- **When** an INSERT is attempted with an invalid `task_type` (e.g., `'invalid_type'`), invalid `status`, invalid `overall_status`, or invalid `mode`
- **Then** SQLite raises a constraint violation error and the row is not inserted

### AC5: Foreign key on regression_fixture_results enforced
- **Given** `PRAGMA foreign_keys = ON` and the tables created by migration 010
- **When** an INSERT into `regression_fixture_results` references a `regression_run_id` that does not exist in `regression_runs`
- **Then** SQLite raises a foreign key constraint violation error and the row is not inserted

## Test Definition

### Unit Tests
- **test_migration_009_applies_cleanly**: Apply migrations 001-006 (and 007-008 if present), then apply 009. Assert `background_tasks` table exists with all expected columns and types via `PRAGMA table_info`
- **test_migration_010_applies_cleanly**: Apply migrations 001-009, then apply 010. Assert `regression_runs` and `regression_fixture_results` tables exist with all expected columns via `PRAGMA table_info`
- **test_background_tasks_check_constraints**: Insert valid row into `background_tasks` (succeeds), then attempt inserts with invalid `task_type` and invalid `status` (both raise `sqlite3.IntegrityError`)
- **test_regression_runs_check_constraints**: Insert valid row into `regression_runs` (succeeds), then attempt inserts with invalid `overall_status` and invalid `mode` (both raise `sqlite3.IntegrityError`)
- **test_regression_fixture_results_fk_constraint**: With `PRAGMA foreign_keys = ON`, attempt insert into `regression_fixture_results` with non-existent `regression_run_id` (raises `sqlite3.IntegrityError`)
- **test_regression_fixture_results_composite_pk**: Insert a valid `regression_fixture_results` row, then attempt to insert a duplicate with the same `(regression_run_id, fixture_name)` pair (raises `sqlite3.IntegrityError`)
- **test_full_migration_sequence**: Apply all migrations 001 through 010 sequentially on a fresh database. Assert no errors and all tables exist with expected schemas

## Files to Create/Modify
- `db/migrations/009_background_tasks.sql` -- background_tasks table (create)
- `db/migrations/010_regression_tables.sql` -- regression_runs and regression_fixture_results tables (create)
