---
id: "16.1"
epic: 16
title: "Atom Health CLI Command"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: medium
depends_on: ["13.2"]
---

# Story 16.1 — Atom Health CLI Command

## User Story
As a user, I want to run `atom-health` and see a summary of my atom database's freshness, coverage, and quality so that I can identify stale areas, dead-weight atoms, and roles with no accepted atoms before starting a new application.

## Technical Context

The atom database (`atoms` table, defined in `db/migrations/001_initial_schema.sql`) accumulates structured career claims over time. Without visibility into the database's health, atoms go stale, unreviewed atoms pile up, and coverage gaps go unnoticed.

This story creates `pipeline/atom_health.py` with a single public function `atom_health_report(conn)` that queries the `atoms`, `roles`, and `run_selections` tables and returns a structured health report. It also adds the `atom-health` CLI entry point to `pipeline/cli.py` and `pyproject.toml`.

### Key Queries

1. **Most recent dates:** `SELECT MAX(created_at), MAX(updated_at) FROM atoms` to determine the last ingestion/update timestamp.

2. **Recency buckets:** Based on `atoms.created_at`, classify accepted atoms into four buckets: < 6 months, 6-18 months, 18-36 months, 3+ years. Uses `datetime` arithmetic against current UTC time.

3. **Pending count:** `SELECT COUNT(*) FROM atoms WHERE review_status = 'pending'`.

4. **Unquantified count:** `SELECT COUNT(*) FROM atoms WHERE review_status = 'accepted' AND (metrics IS NULL OR metrics = '' OR metrics = '{}')` -- atoms with no measurable metrics.

5. **Zero-selection count:** Accepted atoms that have never been selected in any run. Uses a LEFT JOIN against `run_selections`:
   ```sql
   SELECT COUNT(*) FROM atoms a
   LEFT JOIN run_selections rs ON a.atom_id = rs.atom_id
   WHERE a.review_status = 'accepted'
     AND (a.retirement_status IS NULL)
     AND rs.atom_id IS NULL
   ```

6. **Retired count:** `SELECT COUNT(*) FROM atoms WHERE retirement_status = 'retired'`.

7. **Coverage gaps:** Roles in the `roles` table that have no accepted, non-retired atoms:
   ```sql
   SELECT r.role_id, r.company, r.title FROM roles r
   LEFT JOIN atoms a ON r.role_id = a.role_id
     AND a.review_status = 'accepted'
     AND (a.retirement_status IS NULL)
   GROUP BY r.role_id
   HAVING COUNT(a.atom_id) = 0
   ```

### Dependency: Story 13.2

This story depends on Story 13.2 (atom retirement migration, `db/migrations/012_atom_retirement.sql`) which adds the `retirement_status` and `retirement_reason` columns to the `atoms` table. The health report queries use `retirement_status IS NULL` to filter active atoms.

### Key References

- `db/migrations/001_initial_schema.sql` -- atoms table schema: `atom_id`, `atom_type`, `text_canonical`, `review_status`, `metrics`, `created_at`, `updated_at`, `role_id`.
- `db/migrations/006_runs_pipeline.sql` -- `run_selections` table with `atom_id` column.
- `db/migrations/012_atom_retirement.sql` -- adds `retirement_status`, `retirement_reason` columns (Story 13.2).
- `pipeline/cli.py` -- existing CLI entry points pattern: argparse, `_add_common_args`, `_configure_logging`, Settings, db_path resolution, migration runner, connection lifecycle.
- `pipeline/review.py` -- `_fetch_pending_atoms` as an example of querying atoms by review_status.
- `pipeline/models/atom_type.py` -- `AtomType` enum for type labels.
- `pyproject.toml` lines 31-43 -- `[project.scripts]` section for new CLI entry point.

## Acceptance Criteria

### AC1: `atom_health_report` Returns Complete Report Dict
- **Given** a database with atoms in various states (accepted, pending, rejected, retired) and multiple roles
- **When** I call `atom_health_report(conn)`
- **Then** the returned dict contains all keys: `last_created_at`, `last_updated_at`, `recency_buckets`, `pending_count`, `unquantified_count`, `zero_selection_count`, `retired_count`, `coverage_gaps`

### AC2: Recency Buckets Are Correct
- **Given** 10 accepted atoms with `created_at` spanning from 1 month ago to 4 years ago
- **When** I call `atom_health_report(conn)`
- **Then** `recency_buckets` contains four entries (`<6mo`, `6-18mo`, `18-36mo`, `3+yr`) with correct counts summing to 10

### AC3: Pending Count Accurate
- **Given** 5 atoms with `review_status='pending'` and 10 accepted atoms
- **When** I call `atom_health_report(conn)`
- **Then** `pending_count` equals 5

### AC4: Unquantified Count Accurate
- **Given** 3 accepted atoms with `metrics IS NULL`, 2 with `metrics=''`, 1 with `metrics='{}'`, and 4 with non-empty metrics
- **When** I call `atom_health_report(conn)`
- **Then** `unquantified_count` equals 6

### AC5: Zero-Selection Count Accurate
- **Given** 8 accepted non-retired atoms, 3 of which appear in `run_selections` and 5 of which do not
- **When** I call `atom_health_report(conn)`
- **Then** `zero_selection_count` equals 5

### AC6: Retired Count Accurate
- **Given** 2 atoms with `retirement_status='retired'` and 8 active atoms
- **When** I call `atom_health_report(conn)`
- **Then** `retired_count` equals 2

### AC7: Coverage Gaps Detected
- **Given** 3 roles in `roles` table, 2 of which have accepted non-retired atoms and 1 that has no accepted atoms
- **When** I call `atom_health_report(conn)`
- **Then** `coverage_gaps` contains the one role with no accepted atoms, including `role_id`, `company`, and `title`

### AC8: CLI Entry Point Works
- **Given** the package is installed
- **When** I run `atom-health --db <test_db_path>`
- **Then** the terminal displays a formatted health report with all sections

### AC9: Retired Atoms Excluded From Zero-Selection
- **Given** a retired atom that has never been selected
- **When** I call `atom_health_report(conn)`
- **Then** the retired atom does NOT appear in `zero_selection_count` (it is counted only in `retired_count`)

## Test Definition

### Unit Tests

- `test_atom_health_report_all_fields` -- Seed a temp DB with atoms (accepted, pending, retired), roles, and run_selections. Call `atom_health_report(conn)`. Assert all expected keys are present and values match the seeded data.

- `test_recency_buckets` -- Seed 8 accepted atoms with `created_at` distributed across all four buckets. Assert bucket counts are correct. Verify buckets sum to total accepted count.

- `test_pending_count` -- Seed 3 pending atoms and 5 accepted atoms. Assert `pending_count == 3`.

- `test_unquantified_count` -- Seed accepted atoms with `metrics` set to `NULL`, `''`, `'{}'`, and `'{"revenue": "$500K"}'`. Assert `unquantified_count` counts only the first three cases.

- `test_zero_selection_count` -- Seed 6 accepted atoms. Insert `run_selections` rows for 2 of them. Assert `zero_selection_count == 4`.

- `test_retired_count` -- Seed 2 atoms with `retirement_status='retired'`. Assert `retired_count == 2`.

- `test_coverage_gaps` -- Seed 3 roles. Link accepted atoms to 2 of them. Assert `coverage_gaps` contains the third role.

- `test_retired_excluded_from_zero_selection` -- Seed a retired atom with no run_selections. Assert it is NOT counted in `zero_selection_count`.

- `test_empty_database` -- Run against a freshly migrated empty database. Assert all counts are 0 and `coverage_gaps` is empty. No exceptions raised.

- `test_cli_entry_point` -- Use `subprocess.run` to invoke `atom-health --db <temp_db>`. Assert exit code 0 and output contains expected section headers.

## Files to Create/Modify
- `pipeline/atom_health.py` -- New module: `atom_health_report(conn) -> dict`, `format_health_report(report) -> str` (create)
- `pipeline/cli.py` -- Add `atom_health_cli(argv)` entry point following existing pattern (modify)
- `pyproject.toml` -- Add `atom-health = "pipeline.cli:atom_health_cli"` to `[project.scripts]` (modify)
- `tests/unit/test_atom_health.py` -- Unit tests for health report queries and CLI (create)
