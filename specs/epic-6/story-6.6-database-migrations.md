---
id: "6.6"
epic: 6
title: "Database Migrations 017-020"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: critical
estimation: small
depends_on: []
---

# Story 6.6 — Database Migrations 017-020

## User Story
As a developer, I want all Phase 4.6 database schema changes applied via numbered migrations so that every subsequent story in this phase has the required tables and columns available from the start.

## Technical Context

Phase 4.6 introduces four migrations that support HITL checkpoint-resume, enrichment versioning in run selections, provenance verification, and provider/audit tracking. All four are created in this story so downstream stories (Epics 2-5, 7) can rely on the schema being present.

Decision 4: Fresh-migration truth. Migrations are written without defensive `IF NOT EXISTS` hedging. `data/pipeline.db` is reproducible from source docs + re-ingestion. "Nuke and rebuild" is a valid recovery path.

Decision 6: `_migrations` is immutable. Applied migration filenames are permanent. Bugs are fixed via new numbered migrations, never by editing originals. These four filenames must be correct the first time.

Decision 5: `run_selections` (plural) is the canonical table name. Migration 018 references `run_selections`.

Decision 11: Auditability required. Migrations 020 adds `triggered_by` and actor tracking columns. The `atom_review_history` table records all atom review mutations with actor and timestamp.

### Migration 017: `run_gate_state`

New table for HITL checkpoint-resume (Epic 2). Stores serialized pipeline state at each gate, tracks approval status and user modifications.

- `gate_name` is constrained to `('gate_a', 'gate_b', 'gate_c')` — the three HITL gates.
- `status` tracks resolution: `('pending', 'approved', 'rejected', 'modified')`.
- `actor` records who resolved the gate (nullable until resolved).
- `UNIQUE(run_id, gate_name)` ensures one gate state per run per gate.
- `run_id` references `runs(run_id)` — requires migration 006 to have been applied.

### Migration 018: `selection_enrichment_version`

Adds `enrichment_version` column to `run_selections` to record which version of the enriched text was used when an atom was selected for a run. This fixes the provenance gap where old runs could not be reproduced after an atom was re-enriched.

- `TEXT` type. Nullable for backward compatibility with existing rows (pre-4.6 runs had no enrichment versioning). TEXT matches the upstream type: `pipeline/enricher.py` returns `"enricher:{hash16}"` (string), `pipeline/models/enrichment.py` declares `enrichment_version: str`, and `server/models.py` declares `enrichment_version: str`.

### Migration 019: `provenance_validation`

Adds two columns to `atom_sources` to support provenance chain verification:
- `provenance_verified INTEGER DEFAULT 0` — 1 if the quote/offset has been verified against the source segment text, 0 if unverified.
- `provenance_note TEXT` — Human-readable note about verification status (e.g., "exact match", "fuzzy match at 92%", "quote not found in segment").

These columns allow the provenance verifier (Epic 4) to record its findings without modifying existing data.

### Migration 020: `provider_tracking_and_audit`

Two changes:

**A. Provider tracking on mutations.** Adds `triggered_by TEXT` to `atom_scores` and `enriched_atoms` to record whether the action was triggered by `'user'` (manual API call) or `'auto_orchestration'` (generate flow). Decision 1 mandates binding provider/model overrides; the `provider_name` and `model_id` columns already exist on both tables from migration 015.

**B. Atom review audit trail.** Creates `atom_review_history` table to record every atom review action with full audit context. Decision 11 requires all mutation paths to record actor and timestamp.

- `action CHECK IN ('accepted', 'rejected', 'merged', 'unmerged', 'edited', 'accepted_repair', 'reverted_repair')` — covers all atom lifecycle transitions including quality gate repair actions.
- `actor CHECK IN ('user', 'system', 'quality_gate', 'auto_orchestration')` — closed enum per Decision 11.
- Index on `atom_id` for fast lookup of an atom's review history.

## Acceptance Criteria

### AC1: Migration 017 creates run_gate_state table
- **Given** a fresh database with migrations 001-016 applied
- **When** migration 017 is applied
- **Then** the `run_gate_state` table exists with columns: `id`, `run_id`, `gate_name`, `serialized_state`, `status`, `user_modifications`, `actor`, `created_at`, `resolved_at`

### AC2: Gate name constraint enforced
- **Given** migration 017 has been applied
- **When** an INSERT is attempted with `gate_name = 'gate_d'`
- **Then** the INSERT fails with a CHECK constraint violation

### AC3: Unique constraint on run_id + gate_name
- **Given** migration 017 has been applied and a row exists for `(run_id='r1', gate_name='gate_a')`
- **When** a second INSERT is attempted with `(run_id='r1', gate_name='gate_a')`
- **Then** the INSERT fails with a UNIQUE constraint violation

### AC4: Migration 018 adds enrichment_version column
- **Given** migrations 001-017 applied
- **When** migration 018 is applied
- **Then** `run_selections` has an `enrichment_version` column of type TEXT
- **And** existing rows have `enrichment_version = NULL` (backward compatible)

### AC5: Migration 019 adds provenance columns
- **Given** migrations 001-018 applied
- **When** migration 019 is applied
- **Then** `atom_sources` has `provenance_verified INTEGER DEFAULT 0` and `provenance_note TEXT` columns
- **And** existing rows have `provenance_verified = 0` and `provenance_note = NULL`

### AC6: Migration 020 adds triggered_by columns
- **Given** migrations 001-019 applied
- **When** migration 020 is applied
- **Then** `atom_scores` has a `triggered_by TEXT` column
- **And** `enriched_atoms` has a `triggered_by TEXT` column
- **And** existing rows have `triggered_by = NULL`

### AC7: Migration 020 creates atom_review_history table
- **Given** migration 020 has been applied
- **When** the schema is inspected
- **Then** `atom_review_history` exists with columns: `id`, `atom_id`, `action`, `actor`, `previous_status`, `new_status`, `edited_text`, `notes`, `reviewed_at`
- **And** `action` CHECK constraint allows only `('accepted', 'rejected', 'merged', 'unmerged', 'edited', 'accepted_repair', 'reverted_repair')`
- **And** `actor` CHECK constraint allows only `('user', 'system', 'quality_gate', 'auto_orchestration')`
- **And** an index exists on `atom_review_history(atom_id)`

### AC8: Full migration sequence on fresh DB
- **Given** a completely empty SQLite database
- **When** all migrations 001 through 020 are applied in order
- **Then** all tables and columns exist, no errors occur, and the migration runner records all 20 filenames in the `_migrations` table

## Test Definition

### Unit Tests
- `test_migration_017_creates_run_gate_state` — Apply 001-017, verify table exists with correct columns via `PRAGMA table_info`
- `test_migration_017_gate_name_check_constraint` — Attempt INSERT with invalid gate_name, verify IntegrityError
- `test_migration_017_unique_run_gate` — Insert two rows with same run_id + gate_name, verify IntegrityError on second
- `test_migration_018_adds_enrichment_version` — Apply 001-018, verify `enrichment_version` column exists on `run_selections`
- `test_migration_019_adds_provenance_columns` — Apply 001-019, verify `provenance_verified` and `provenance_note` columns exist on `atom_sources`
- `test_migration_020_adds_triggered_by` — Apply 001-020, verify `triggered_by` column on `atom_scores` and `enriched_atoms`
- `test_migration_020_creates_atom_review_history` — Apply 001-020, verify `atom_review_history` table with correct CHECK constraints
- `test_full_migration_sequence_fresh_db` — Apply all 001-020 on empty DB, verify no errors and all 20 entries in `_migrations`

### Integration/E2E Tests
- Server startup integration: start the server against a fresh DB, verify `GET /status` returns `migrations_applied >= 20`.

## Files to Create/Modify
- `db/migrations/017_run_gate_state.sql` — Create `run_gate_state` table (create)
- `db/migrations/018_selection_enrichment_version.sql` — ALTER `run_selections` ADD COLUMN `enrichment_version` (create)
- `db/migrations/019_provenance_validation.sql` — ALTER `atom_sources` ADD COLUMNs `provenance_verified`, `provenance_note` (create)
- `db/migrations/020_provider_tracking_and_audit.sql` — ALTER `atom_scores` and `enriched_atoms` ADD COLUMN `triggered_by`; CREATE TABLE `atom_review_history` with CHECK constraints and index (create)
