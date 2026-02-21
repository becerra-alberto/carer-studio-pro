---
id: "1.2"
epic: 1
title: "Add integration test for CHECK constraint compatibility with dedup statuses"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
covers: ["OQ-2", "OQ-4", "FR-21", "FR-22"]
priority: critical
estimation: small
depends_on: []
batch: 1
---

# Story 1.2 — Add integration test for CHECK constraint compatibility with dedup statuses

## User Story
As a developer, I want tests that verify the atoms table CHECK constraint allows all review statuses used by the dedup module — so that exact-duplicate and near-duplicate marking never fails at the database level, and any missing migration is caught before runtime.

## Technical Context
The `atoms` table in `001_initial_schema.sql` defines a CHECK constraint on `review_status` that only allows `('pending', 'accepted', 'rejected', 'merged')`. The dedup module (`pipeline/dedup.py`) writes `'duplicate'` and `'near_duplicate'` to this column during its exact-dedup and near-dedup passes (FR-21, FR-22). Without an additional migration to extend the CHECK constraint, these writes will raise `sqlite3.IntegrityError` at runtime.

Migration `002_add_dedup_review_statuses.sql` already exists in the main repo and resolves this by recreating the atoms table with the extended constraint `('pending', 'accepted', 'rejected', 'merged', 'duplicate', 'near_duplicate')`. However, this worktree branch may not have it applied, and no test currently verifies the constraint compatibility end-to-end.

This story creates tests that:
1. Verify writing `'duplicate'` and `'near_duplicate'` to `review_status` succeeds after all migrations are applied.
2. Verify that the raw `001_initial_schema.sql` alone rejects these values (proving the migration is necessary).
3. Verify that `004_extend_review_status_check.sql` (if needed as a standalone migration in this branch) correctly extends the constraint.
4. Exercise the dedup module's actual UPDATE statements against a fully-migrated database to confirm no IntegrityError is raised.

Key files:
- `db/migrations/001_initial_schema.sql` — original schema with restrictive CHECK constraint
- `db/migrations/002_add_dedup_review_statuses.sql` — migration that extends the CHECK constraint (exists in main repo)
- `pipeline/dedup.py` — writes `review_status='duplicate'` (line 160) and `review_status='near_duplicate'` (lines 189, 200)
- `pipeline/db/migrator.py` — migration runner applied before any database operation

## Acceptance Criteria

### AC1: Dedup statuses accepted after full migration
- **Given** a fresh SQLite database with all migrations applied (001 through the latest)
- **When** a row is inserted into `atoms` with `review_status='duplicate'`
- **Then** the insert succeeds without raising `IntegrityError`

### AC2: Dedup statuses accepted for near_duplicate after full migration
- **Given** a fresh SQLite database with all migrations applied
- **When** a row is inserted into `atoms` with `review_status='near_duplicate'`
- **Then** the insert succeeds without raising `IntegrityError`

### AC3: Original schema rejects dedup statuses
- **Given** a fresh SQLite database with only `001_initial_schema.sql` applied (no subsequent migrations)
- **When** a row is inserted into `atoms` with `review_status='duplicate'`
- **Then** the insert raises `sqlite3.IntegrityError` due to the CHECK constraint violation

### AC4: Dedup module UPDATE statements succeed against migrated database
- **Given** a fully-migrated database containing atoms with `review_status='pending'`
- **When** `run_dedup(conn)` executes and marks exact duplicates and near-duplicates
- **Then** the affected atoms have `review_status` values of `'duplicate'` or `'near_duplicate'` respectively, and no `IntegrityError` is raised

### AC5: Migration 004 extends constraint if 002 is absent from this branch
- **Given** the worktree branch does not include `002_add_dedup_review_statuses.sql`
- **When** migration `004_extend_review_status_check.sql` is applied after `001_initial_schema.sql`
- **Then** the atoms table accepts all six valid `review_status` values: `'pending'`, `'accepted'`, `'rejected'`, `'merged'`, `'duplicate'`, `'near_duplicate'`

## Test Definition

### Unit Tests
- `test_migrated_db_accepts_duplicate_status`: Apply all migrations, insert atom with `review_status='duplicate'`, assert no error and row exists.
- `test_migrated_db_accepts_near_duplicate_status`: Apply all migrations, insert atom with `review_status='near_duplicate'`, assert no error and row exists.
- `test_001_only_rejects_duplicate_status`: Apply only `001_initial_schema.sql`, insert atom with `review_status='duplicate'`, assert `IntegrityError` is raised.
- `test_001_only_rejects_near_duplicate_status`: Apply only `001_initial_schema.sql`, insert atom with `review_status='near_duplicate'`, assert `IntegrityError` is raised.
- `test_001_only_accepts_original_statuses`: Apply only `001_initial_schema.sql`, insert atoms with each of `'pending'`, `'accepted'`, `'rejected'`, `'merged'`, assert all succeed.
- `test_dedup_exact_duplicate_no_integrity_error`: Insert two atoms with identical `text_canonical` into a fully-migrated DB, run `run_dedup()`, assert no exception and the duplicate atom has `review_status='duplicate'`.
- `test_dedup_near_duplicate_no_integrity_error`: Insert two atoms with similar `text_canonical` (SimHash Hamming distance <= 3) into a fully-migrated DB, run `run_dedup()`, assert no exception and both atoms have `review_status='near_duplicate'`.
- `test_all_valid_review_statuses_accepted`: Parameterized test inserting each of the six valid statuses, asserting all succeed against the fully-migrated schema.

### Integration/E2E Tests (if applicable)
- Not applicable — constraint compatibility is fully testable at the unit level with isolated SQLite databases.

## Files to Create/Modify
- `tests/unit/test_migration_constraints.py` -- New test file verifying CHECK constraint compatibility between the schema and dedup module (create)
- `db/migrations/004_extend_review_status_check.sql` -- New migration to extend the CHECK constraint if migration 002 is absent from this branch (create, conditional)
