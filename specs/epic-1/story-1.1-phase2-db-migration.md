---
id: "1.1"
epic: 1
title: "Phase 2 Database Migration"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: medium
depends_on: []
---

# Story 1.1 — Phase 2 Database Migration

## User Story
As a developer, I want migration 005 to add the Phase 2 tables (application_analysis, runs, run_selection, run_outputs) so that JD analysis results, generation runs, atom selections, and rendered outputs have persistent, schema-enforced storage with full audit trail.

## Technical Context
Phase 1 established four migrations (001-004). Migration 005 continues the sequence and adds four new tables required by Modules C-F.

The `application_analysis` table stores structured JD analysis output keyed by `application_id` (1:1 with `applications`). It holds JSON arrays for must_haves, nice_to_haves, keywords, responsibilities, and dealbreakers, plus enum-constrained strings for role_archetype and seniority_level, a JSON rubric object, and a status lifecycle (draft/confirmed).

The `runs` table tracks each generation pipeline execution with UUID primary key, foreign key to `applications`, timestamps, version tracking (pipeline, template, prompt, model), status lifecycle (in_progress/success/failed/aborted), and JSON fields for failure reasons, HITL overrides, and timing breakdown.

The `run_selection` table is a join between runs and atoms with composite primary key (run_id, atom_id), storing the ranking score, position, reason codes, and keywords covered for each selected atom.

The `run_outputs` table stores the final generation artifacts per run: resume and cover letter JSON, lint report, PDF paths, and delivery directory.

All foreign keys reference existing Phase 1 tables (applications, atoms). The migration must be idempotent via `CREATE TABLE IF NOT EXISTS` and must include indexes on frequently queried columns (application_id lookups, run status filtering, run_selection joins).

## Acceptance Criteria

### AC1: Migration Creates All Four Tables
- **Given** the file `db/migrations/005_phase2_tables.sql` exists
- **When** the migration is applied to a database with migrations 001-004 already applied
- **Then** four tables are created: `application_analysis`, `runs`, `run_selection`, `run_outputs`, each with all columns, types, constraints, and default values as specified in the PRD

### AC2: application_analysis Table Has Correct Schema
- **Given** migration 005 has been applied
- **When** inspecting the `application_analysis` table schema
- **Then** it contains: `application_id` (TEXT PRIMARY KEY, FK to applications), `must_haves` (TEXT NOT NULL DEFAULT '[]'), `nice_to_haves` (TEXT NOT NULL DEFAULT '[]'), `keywords` (TEXT NOT NULL DEFAULT '[]'), `responsibilities` (TEXT NOT NULL DEFAULT '[]'), `role_archetype` (TEXT NOT NULL, CHECK constraint for engineering|product|data|design|operations|leadership|other), `seniority_level` (TEXT NOT NULL, CHECK constraint for junior|mid|senior|staff|principal|lead|manager|director|vp|exec), `rubric` (TEXT NOT NULL), `dealbreakers` (TEXT NOT NULL DEFAULT '[]'), `analysis_version` (TEXT NOT NULL), `status` (TEXT NOT NULL DEFAULT 'draft', CHECK constraint for draft|confirmed), `created_at` (TEXT NOT NULL), `updated_at` (TEXT NOT NULL)

### AC3: runs Table Has Correct Schema
- **Given** migration 005 has been applied
- **When** inspecting the `runs` table schema
- **Then** it contains: `run_id` (TEXT PRIMARY KEY), `application_id` (TEXT NOT NULL, FK to applications), `started_at` (TEXT NOT NULL), `ended_at` (TEXT), `pipeline_version` (TEXT NOT NULL), `template_versions` (TEXT NOT NULL DEFAULT '{}'), `prompt_versions` (TEXT NOT NULL DEFAULT '{}'), `model_versions` (TEXT NOT NULL DEFAULT '{}'), `status` (TEXT NOT NULL DEFAULT 'in_progress', CHECK constraint for in_progress|success|failed|aborted), `failure_reason` (TEXT), `hitl_overrides` (TEXT NOT NULL DEFAULT '{}'), `timing_breakdown` (TEXT NOT NULL DEFAULT '{}')

### AC4: run_selection Table Has Correct Schema
- **Given** migration 005 has been applied
- **When** inspecting the `run_selection` table schema
- **Then** it contains: `run_id` (TEXT NOT NULL, FK to runs), `atom_id` (TEXT NOT NULL, FK to atoms), `rank_score` (REAL NOT NULL), `rank_position` (INTEGER NOT NULL), `reason_codes` (TEXT NOT NULL DEFAULT '[]'), `keywords_covered` (TEXT NOT NULL DEFAULT '[]'), with composite PRIMARY KEY (run_id, atom_id)

### AC5: run_outputs Table Has Correct Schema
- **Given** migration 005 has been applied
- **When** inspecting the `run_outputs` table schema
- **Then** it contains: `run_id` (TEXT PRIMARY KEY, FK to runs), `resume_json` (TEXT), `cover_letter_json` (TEXT), `lint_report_json` (TEXT), `resume_pdf_path` (TEXT), `cover_letter_pdf_path` (TEXT), `delivery_directory` (TEXT)

### AC6: Foreign Key Integrity
- **Given** migration 005 has been applied and foreign keys are enabled
- **When** inserting an `application_analysis` row with a non-existent `application_id`
- **Then** a foreign key constraint violation error is raised

### AC7: Indexes Are Created
- **Given** migration 005 has been applied
- **When** querying `sqlite_master` for indexes
- **Then** indexes exist on `runs(application_id)`, `runs(status)`, and `run_selection(atom_id)`

### AC8: Migration Runner Integrates Cleanly
- **Given** migrations 001-004 have been applied to a database
- **When** the existing migration runner (`pipeline/db/migrator.py`) executes
- **Then** it detects 005 as pending, applies it, records it in `_migrations`, and the database contains all Phase 1 and Phase 2 tables

## Test Definition

### Unit Tests
- `test_migration_creates_all_phase2_tables` -- Apply all migrations (001-005) to a fresh in-memory DB; assert `application_analysis`, `runs`, `run_selection`, `run_outputs` tables exist via `SELECT name FROM sqlite_master WHERE type='table'`.
- `test_application_analysis_columns` -- After migration, run `PRAGMA table_info(application_analysis)` and assert all 13 columns exist with correct names, types, and not-null constraints.
- `test_runs_columns` -- After migration, run `PRAGMA table_info(runs)` and assert all 12 columns exist with correct names and types.
- `test_run_selection_columns` -- After migration, run `PRAGMA table_info(run_selection)` and assert all 6 columns exist; verify composite primary key via `PRAGMA index_list`.
- `test_run_outputs_columns` -- After migration, run `PRAGMA table_info(run_outputs)` and assert all 7 columns exist.
- `test_role_archetype_check_constraint` -- Insert a valid `application_analysis` row; then attempt to insert one with `role_archetype = 'invalid'`; assert the CHECK constraint raises `sqlite3.IntegrityError`.
- `test_seniority_level_check_constraint` -- Insert an `application_analysis` row with `seniority_level = 'intern'`; assert CHECK constraint violation.
- `test_runs_status_check_constraint` -- Attempt to insert a run with `status = 'completed'`; assert CHECK constraint violation (valid values: in_progress, success, failed, aborted).
- `test_analysis_status_check_constraint` -- Attempt to insert an `application_analysis` with `status = 'approved'`; assert CHECK constraint violation (valid values: draft, confirmed).
- `test_fk_application_analysis_to_applications` -- Insert an `application_analysis` row referencing a non-existent `application_id` with FK enforcement on; assert foreign key violation.
- `test_fk_runs_to_applications` -- Insert a `runs` row referencing a non-existent `application_id`; assert FK violation.
- `test_fk_run_selection_to_runs` -- Insert a `run_selection` row referencing a non-existent `run_id`; assert FK violation.
- `test_fk_run_selection_to_atoms` -- Insert a `run_selection` row referencing a non-existent `atom_id`; assert FK violation.
- `test_fk_run_outputs_to_runs` -- Insert a `run_outputs` row referencing a non-existent `run_id`; assert FK violation.
- `test_run_selection_composite_pk` -- Insert two `run_selection` rows with same (run_id, atom_id); assert unique constraint violation on the second insert.
- `test_indexes_created` -- After migration, query `sqlite_master` for index names; assert indexes exist on `runs(application_id)`, `runs(status)`, `run_selection(atom_id)`.
- `test_migration_idempotent_with_runner` -- Apply all migrations twice via the migration runner; assert no errors and `_migrations` contains exactly 5 rows.

### Integration/E2E Tests (if applicable)
- `test_full_migration_chain` -- Apply migrations 001 through 005 sequentially on a temp file-based SQLite DB; insert a valid `applications` row; then insert a valid `application_analysis`, `runs`, `run_selection`, and `run_outputs` row referencing it; assert all reads return correct data.

## Files to Create/Modify
- `db/migrations/005_phase2_tables.sql` -- DDL for application_analysis, runs, run_selection, run_outputs tables with all constraints, foreign keys, and indexes (create)
- `tests/unit/test_phase2_migration.py` -- Unit tests for migration 005 schema correctness, constraints, foreign keys, and indexes (create)
