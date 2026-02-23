---
id: "13.1"
epic: 13
title: "Expand applications.status CHECK + application_status_history Table (Migration 011)"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: medium
depends_on: []
---

# Story 13.1 — Expand applications.status CHECK + application_status_history Table (Migration 011)

## User Story
As a user tracking my job search, I want the application status to include an "interviewing" state and a full history of every status transition, so that I can see where each application stands and how it got there.

## Technical Context

The `applications` table is defined in `db/migrations/001_initial_schema.sql` (lines 79--90). The current `status` column has a CHECK constraint allowing only `('captured', 'drafted', 'applied', 'rejected', 'offer')`. Module J's application tracker (PRD FR-7, US-7) requires `interviewing` as an intermediate status between `applied` and `rejected`/`offer`.

SQLite does not support `ALTER TABLE` to modify CHECK constraints. The safe migration pattern is CREATE-INSERT-DROP-RENAME: create a new table with the expanded constraint, copy all rows, drop the old table, rename the new one, and recreate indexes. This pattern is documented in the PRD (Section 8, Migration 011) and used elsewhere in the codebase (e.g., migration 013 for `background_tasks`).

The existing index `idx_applications_status` (line 107 of `001_initial_schema.sql`) must be recreated after the table swap because SQLite drops indexes when the original table is dropped.

This migration also introduces the `application_status_history` table for tracking every status transition with timestamps, actor (`changed_by`), and optional notes. This table is consumed by `update-status` (FR-7) and the `status` dashboard (FR-6).

### Key References

- `db/migrations/001_initial_schema.sql` lines 79--90 -- `applications` table with **original** column names (`role_title`, `jd_text`).
- `db/migrations/003_add_job_metadata_columns.sql` -- **CRITICAL**: Migration 003 renames `role_title` -> `job_title`, `jd_text` -> `description`, and adds columns: `linkedin_job_id`, `work_arrangement`, `employment_type`, `seniority_level`. The migration 011 new table definition MUST include all columns from the post-003 schema, not the original 001 schema.
- `db/migrations/001_initial_schema.sql` line 107 -- `idx_applications_status` index.
- `db/migrations/003_add_job_metadata_columns.sql` line 39 -- `idx_applications_linkedin_job_id` index (must also be recreated).
- PRD Section 8, "Migration 011" -- full SQL for the CREATE-INSERT-DROP-RENAME pattern.
- PRD DD-5 -- rationale for expanding the CHECK constraint via table recreation.
- PRD FR-7 -- `update-status` CLI command that writes to `application_status_history`.
- PRD FR-6 -- `status` dashboard that queries `applications` by the expanded status set.

### IMPORTANT: Current applications table schema (post-migration-003)

The CREATE-INSERT-DROP-RENAME pattern must reproduce the **current** schema, not the schema from 001. The current `applications` table columns are:

```
application_id, source, source_url, captured_at, company, job_title, location,
description, linkedin_job_id, work_arrangement, employment_type, seniority_level,
status, notes
```

The `INSERT INTO ... SELECT FROM` must copy ALL columns. Missing any column (e.g., `linkedin_job_id`) would cause silent data loss.

### IMPORTANT: PRAGMA foreign_keys = OFF required

The migration MUST begin with `PRAGMA foreign_keys = OFF` before the DROP TABLE step, because other tables reference `applications(application_id)` via foreign keys (e.g., `application_analysis`, `runs`). SQLite will refuse to drop a table with active FK references if foreign keys are enabled. After the RENAME and index recreation, `PRAGMA foreign_keys = ON` must be restored.

## Acceptance Criteria

### AC1: Migration 011 Applies Cleanly on Fresh Database
- **Given** a fresh SQLite database with migrations 001--010 applied
- **When** migration 011 is executed
- **Then** the `applications` table exists with a CHECK constraint allowing `('captured', 'drafted', 'applied', 'interviewing', 'rejected', 'offer')`
- **And** the `application_status_history` table exists with columns: `history_id`, `application_id`, `old_status`, `new_status`, `changed_at`, `changed_by`, `note`
- **And** indexes `idx_applications_status`, `idx_status_history_app_id`, and `idx_status_history_changed_at` exist

### AC2: Existing Application Data Preserved
- **Given** a database with 5 existing applications in various statuses (`captured`, `drafted`, `applied`, `rejected`, `offer`)
- **When** migration 011 is executed
- **Then** all 5 applications are present in the migrated `applications` table with identical column values
- **And** no rows are lost or modified

### AC3: New "interviewing" Status Accepted
- **Given** migration 011 has been applied
- **When** I insert a new application with `status = 'interviewing'`
- **Then** the insert succeeds without a CHECK constraint violation

### AC4: Invalid Status Still Rejected
- **Given** migration 011 has been applied
- **When** I insert an application with `status = 'invalid_status'`
- **Then** the insert fails with a CHECK constraint violation

### AC5: Status History Table Accepts Records
- **Given** migration 011 has been applied and an application exists
- **When** I insert a row into `application_status_history` with `old_status = 'applied'`, `new_status = 'interviewing'`, `changed_at = '2026-02-23T10:00:00Z'`, `changed_by = 'user'`
- **Then** the insert succeeds
- **And** the row is retrievable by `application_id`

### AC6: Foreign Key Constraint Enforced on History Table
- **Given** migration 011 has been applied and `PRAGMA foreign_keys = ON`
- **When** I insert a row into `application_status_history` with a non-existent `application_id`
- **Then** the insert fails with a foreign key constraint violation

### AC7: PRAGMA foreign_keys Restored
- **Given** migration 011 has been applied
- **When** I query `PRAGMA foreign_keys`
- **Then** the result is `1` (foreign keys are re-enabled after the migration)

### AC8: All Post-Migration-003 Columns Preserved
- **Given** a database with applications that have non-null `linkedin_job_id`, `work_arrangement`, `employment_type`, and `seniority_level` values
- **When** migration 011 is executed
- **Then** all four columns retain their original values after the table swap
- **And** the column names are `job_title` (not `role_title`) and `description` (not `jd_text`)

### AC9: `idx_applications_linkedin_job_id` Index Recreated
- **Given** migration 011 has been applied
- **When** I query `SELECT name FROM sqlite_master WHERE type='index' AND name='idx_applications_linkedin_job_id'`
- **Then** the index exists

## Test Definition

### Unit Tests (`tests/unit/test_migrations_011_012_013.py` -- create)

- `test_migration_011_creates_expanded_applications_table` -- Apply migrations 001--011 on a fresh temp DB. Query `PRAGMA table_info(applications)`. Assert `status` column exists. Insert a row with `status = 'interviewing'` and assert success. Insert a row with `status = 'invalid'` and assert `sqlite3.IntegrityError`.

- `test_migration_011_preserves_existing_data` -- Apply migrations 001--010 on a temp DB. Insert 5 applications with statuses `captured`, `drafted`, `applied`, `rejected`, `offer`. Apply migration 011. Assert all 5 rows are present with identical values.

- `test_migration_011_creates_status_history_table` -- Apply migrations 001--011. Query `SELECT name FROM sqlite_master WHERE type='table' AND name='application_status_history'`. Assert the table exists. Query `PRAGMA table_info(application_status_history)`. Assert columns: `history_id`, `application_id`, `old_status`, `new_status`, `changed_at`, `changed_by`, `note`.

- `test_migration_011_recreates_indexes` -- Apply migrations 001--011. Query `SELECT name FROM sqlite_master WHERE type='index'`. Assert `idx_applications_status`, `idx_status_history_app_id`, and `idx_status_history_changed_at` all exist.

- `test_migration_011_history_foreign_key` -- Apply migrations 001--011. Enable `PRAGMA foreign_keys = ON`. Insert a history row referencing a non-existent `application_id`. Assert `sqlite3.IntegrityError`.

- `test_migration_011_foreign_keys_restored` -- Apply migrations 001--011. Assert `PRAGMA foreign_keys` returns `1` after migration completes.

- `test_migration_011_preserves_post_003_columns` -- Apply migrations 001--010. Insert 2 applications with non-null `linkedin_job_id`, `work_arrangement`, `employment_type`, `seniority_level` values. Apply migration 011. Assert all four columns retain their values. Assert column names are `job_title` and `description` (not `role_title`/`jd_text`).

- `test_migration_011_recreates_linkedin_job_id_index` -- Apply migrations 001--011. Assert `idx_applications_linkedin_job_id` index exists.

## Files to Create/Modify
- `db/migrations/011_expand_application_status.sql` -- Migration: PRAGMA foreign_keys = OFF; CREATE new `applications` table with ALL post-003 columns (`job_title`, `description`, `linkedin_job_id`, `work_arrangement`, `employment_type`, `seniority_level`) and expanded status CHECK; INSERT-SELECT all columns; DROP old table; ALTER TABLE RENAME; recreate `idx_applications_status` AND `idx_applications_linkedin_job_id`; CREATE `application_status_history` table and indexes; PRAGMA foreign_keys = ON (create)
- `tests/unit/test_migrations_011_012_013.py` -- Unit tests for migrations 011, 012, and 013 (create)
