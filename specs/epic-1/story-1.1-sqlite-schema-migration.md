---
id: "1.1"
epic: 1
title: "Create SQLite Schema Migration and Migration Runner"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: critical
estimation: medium
depends_on: []
---

# Story 1.1 — Create SQLite Schema Migration and Migration Runner

## User Story
As a developer, I want a versioned SQLite schema with an automated migration runner so that the database structure is reproducible, consistent, and evolves safely across environments.

## Technical Context
The entire pipeline shares a single SQLite database. This story creates the foundational schema covering all Phase 1 tables: `artifacts`, `segments`, `roles`, `atoms`, `atom_sources`, and `applications`. Each table uses TEXT UUIDs as primary keys (generated via `uuid4()` in Python). Enum-like columns (e.g., artifact type, atom type, application status) are enforced via CHECK constraints.

The migration runner (`pipeline/db/migrator.py`) is a standalone module callable as a CLI (`python -m pipeline.db.migrator`). It reads SQL files from `db/migrations/` in lexicographic order, tracks applied migrations in a `_migrations` meta-table, and applies only pending ones inside transactions. The server and CLI tools call this runner on startup to guarantee the schema is current.

Foreign keys are enforced (`PRAGMA foreign_keys = ON`). Indexes are added on frequently queried columns: `artifacts.file_hash`, `atoms.atom_type`, `applications.status`, and `atom_sources.atom_id`.

## Acceptance Criteria

### AC1: Full Schema Created
- **Given** the file `db/migrations/001_initial_schema.sql` exists
- **When** the migration is applied to a fresh SQLite database
- **Then** seven tables are created (`artifacts`, `segments`, `roles`, `atoms`, `atom_sources`, `applications`, `failed_atomization`) with all columns, UUID primary keys, CHECK constraints for enums, foreign keys, NOT NULL constraints, and default values as specified in the PRD (FR-40 through FR-44). The `atoms` table includes `confidential` (boolean default false), `suggested_merge_target` (nullable text), `domain_tags` (text/JSON), `tool_tags` (text/JSON), and `strength_score` (real) columns. The `segments` table includes `boilerplate_status` (text) and `boilerplate_reclassified` (boolean default false) columns.

### AC2: Migration Runner Applies Pending Migrations
- **Given** a database with no `_migrations` table (fresh state)
- **When** the migration runner executes
- **Then** it creates the `_migrations` tracking table, applies `001_initial_schema.sql`, records it in `_migrations` with filename and applied-at timestamp, and the database contains all expected tables

### AC3: Migration Runner Is Idempotent
- **Given** a database where `001_initial_schema.sql` has already been applied
- **When** the migration runner executes again
- **Then** it detects the migration is already applied, skips it, makes no schema changes, and exits successfully without error

### AC4: Migration Runner Handles Ordered Multi-File Migrations
- **Given** multiple SQL files in `db/migrations/` (e.g., `001_*.sql`, `002_*.sql`)
- **When** only `001` has been applied previously
- **Then** the runner applies only `002` and records it, preserving order

### AC5: Foreign Key and Index Validation
- **Given** the schema has been applied
- **When** querying `PRAGMA foreign_key_list` and `PRAGMA index_list` for each table
- **Then** all declared foreign keys reference valid parent tables and columns, and indexes exist on `artifacts(file_hash)`, `atoms(atom_type)`, `applications(status)`, and `atom_sources(atom_id)`

## Test Definition

### Unit Tests
- `test_fresh_migration_creates_all_tables` — Apply migrations to an in-memory SQLite DB; assert all 7 tables (`artifacts`, `segments`, `roles`, `atoms`, `atom_sources`, `applications`, `failed_atomization`) plus `_migrations` exist.
- `test_migrations_table_records_applied` — After running, assert `_migrations` contains one row with filename `001_initial_schema.sql` and a valid ISO timestamp.
- `test_idempotent_rerun` — Run migrator twice on the same DB; assert no errors and `_migrations` still has exactly one row.
- `test_column_constraints` — Insert a row into `artifacts` with an invalid `artifact_type` value; assert CHECK constraint raises an error.
- `test_foreign_key_enforcement` — Insert an `atom_sources` row referencing a non-existent `atom_id`; assert foreign key violation with `PRAGMA foreign_keys = ON`.
- `test_uuid_primary_keys` — Insert rows into each table with valid UUID strings; assert they are retrievable by PK.
- `test_indexes_exist` — Query `sqlite_master` for expected index names on `file_hash`, `atom_type`, `status`, `atom_id`.
- `test_migration_ordering` — Place two migration files in the directory; apply only the first manually; run the runner; assert only the second is applied.

### Integration/E2E Tests (if applicable)
- `test_cli_invocation` — Run `python -m pipeline.db.migrator --db-path /tmp/test.db` and assert exit code 0 and schema is applied.
- `test_migrator_with_real_file_db` — Use a temp file-based SQLite DB (not in-memory) to verify WAL mode and file locking behavior.

## Files to Create/Modify
- `db/migrations/001_initial_schema.sql` — Full DDL for artifacts, segments, roles, atoms, atom_sources, applications, and failed_atomization tables with constraints and indexes. The `atoms` table must include `confidential` (boolean), `suggested_merge_target` (text nullable), `domain_tags` (text/JSON), `tool_tags` (text/JSON), and `strength_score` (real). The `segments` table must include `boilerplate_status` (text) and `boilerplate_reclassified` (boolean) columns. (create)
- `pipeline/db/migrator.py` — Migration runner: reads migration dir, tracks applied in `_migrations`, applies pending in order, callable as CLI (create)
- `pipeline/db/__init__.py` — Package init, exports `run_migrations` and DB connection helper (create)
