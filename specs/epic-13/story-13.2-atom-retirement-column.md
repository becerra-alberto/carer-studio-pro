---
id: "13.2"
epic: 13
title: "Atom Retirement Column + Retriever Exclusion (Migration 012)"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: medium
depends_on: []
---

# Story 13.2 — Atom Retirement Column + Retriever Exclusion (Migration 012)

## User Story
As a user managing my career atoms, I want to retire outdated atoms so they are excluded from all retrieval and embedding generation, while preserving their historical provenance and past run selections.

## Technical Context

The `atoms` table is defined in `db/migrations/001_initial_schema.sql` (lines 47--65). Currently there is no mechanism to exclude an atom from retrieval without deleting it or changing its `review_status`. Per PRD DD-1, retirement is a separate concern from review status: a retired atom is excluded from retrieval entirely, while `review_status` controls the approval workflow. The `confidential` column is also a separate concern (content filtering, not exclusion).

The migration adds two nullable columns to `atoms` via `ALTER TABLE ADD COLUMN`:
- `retirement_status TEXT` with a CHECK constraint: `NULL` means active (all existing rows), `'retired'` means excluded.
- `retirement_reason TEXT` for human-readable retirement context.

The migration also adds `idx_run_selections_atom_id` on `run_selections(atom_id)` (from `db/migrations/006_runs_pipeline.sql`, lines 34--42). This index supports the atom-usage analytics in Module J (PRD DD-6) where `run_selections` is queried by `atom_id` to count how many runs selected each atom. Currently only `idx_run_selections_run_id` exists (line 44 of 006).

Three retrieval code paths must be updated to exclude retired atoms:

1. **`pipeline/retriever.py` `rank_atoms()`** (line 208--215): The query `SELECT ... FROM atoms WHERE review_status = 'accepted'` must add `AND (retirement_status IS NULL)`.

2. **`pipeline/hybrid_retriever.py` `_semantic_candidates()`** (lines 75--84): The query `SELECT ... FROM atom_embeddings ae JOIN atoms a ... WHERE a.review_status = 'accepted'` must add `AND (a.retirement_status IS NULL)`.

3. **`pipeline/embeddings.py` `build_embeddings()`** (lines 75--77): The query `SELECT atom_id, text_canonical FROM atoms WHERE review_status = 'accepted'` must add `AND (retirement_status IS NULL)` to skip embedding generation for retired atoms.

### Key References

- `db/migrations/001_initial_schema.sql` lines 47--65 -- `atoms` table definition.
- `db/migrations/006_runs_pipeline.sql` lines 34--44 -- `run_selections` table and existing `idx_run_selections_run_id`.
- `pipeline/retriever.py` lines 208--215 -- `rank_atoms()` SQL query.
- `pipeline/hybrid_retriever.py` lines 75--84 -- `_semantic_candidates()` SQL query.
- `pipeline/hybrid_retriever.py` lines 125--161 -- `expand_candidates()` which calls both `_semantic_candidates` and `rank_atoms`.
- `pipeline/embeddings.py` lines 75--77 -- `build_embeddings()` SQL query.
- PRD DD-1 -- rationale for `retirement_status` column vs. repurposing `confidential`.
- PRD DD-6 -- rationale for `idx_run_selections_atom_id`.
- PRD FR-16 -- `retire-atom` CLI and retriever verification.

## Acceptance Criteria

### AC1: Migration 012 Adds Retirement Columns
- **Given** a database with migrations 001--011 applied
- **When** migration 012 is executed
- **Then** the `atoms` table has a `retirement_status` column of type TEXT
- **And** the `atoms` table has a `retirement_reason` column of type TEXT
- **And** all existing atom rows have `retirement_status IS NULL` and `retirement_reason IS NULL`

### AC2: Retirement Status CHECK Constraint Works
- **Given** migration 012 has been applied
- **When** I update an atom's `retirement_status` to `'retired'`
- **Then** the update succeeds
- **When** I update an atom's `retirement_status` to `'invalid_value'`
- **Then** the update fails with a CHECK constraint violation

### AC3: Run Selections Atom ID Index Created
- **Given** migration 012 has been applied
- **When** I query `SELECT name FROM sqlite_master WHERE type='index' AND name='idx_run_selections_atom_id'`
- **Then** the index exists

### AC4: Retired Atoms Excluded from `rank_atoms()`
- **Given** a database with 5 accepted atoms, 1 of which has `retirement_status = 'retired'`
- **When** I call `rank_atoms(conn, analysis)`
- **Then** the result contains 4 atoms
- **And** the retired atom is not in the result

### AC5: Retired Atoms Excluded from `_semantic_candidates()`
- **Given** a database with 5 accepted atoms with embeddings, 1 of which has `retirement_status = 'retired'`
- **When** I call `_semantic_candidates(conn, query_embedding, top_k=10)`
- **Then** the result does not include the retired atom

### AC6: Retired Atoms Excluded from `build_embeddings()`
- **Given** a database with 5 accepted atoms, 1 of which has `retirement_status = 'retired'`
- **When** I call `build_embeddings(conn)`
- **Then** the summary shows `total_atoms: 4` (retired atom excluded)
- **And** no embedding row is generated for the retired atom

### AC7: Non-Retired Atoms Unaffected
- **Given** a database with accepted atoms where `retirement_status IS NULL`
- **When** I call `rank_atoms`, `_semantic_candidates`, or `build_embeddings`
- **Then** all non-retired accepted atoms are included (behavior identical to pre-migration)

## Test Definition

### Unit Tests

#### `tests/unit/test_migrations_011_012_013.py` (create or extend from Story 13.1)

- `test_migration_012_adds_retirement_columns` -- Apply migrations 001--012 on a temp DB. Query `PRAGMA table_info(atoms)`. Assert `retirement_status` and `retirement_reason` columns exist. Insert an atom, assert `retirement_status IS NULL` by default.

- `test_migration_012_retirement_check_constraint` -- Apply migrations 001--012. Insert an atom, update `retirement_status = 'retired'`, assert success. Update `retirement_status = 'invalid'`, assert `sqlite3.IntegrityError`.

- `test_migration_012_creates_run_selections_atom_index` -- Apply migrations 001--012. Query `SELECT name FROM sqlite_master WHERE type='index' AND name='idx_run_selections_atom_id'`. Assert exists.

- `test_migration_012_existing_atoms_unchanged` -- Apply migrations 001--011. Insert 3 atoms. Apply migration 012. Assert all 3 atoms have `retirement_status IS NULL` and `retirement_reason IS NULL`.

#### `tests/unit/test_retriever.py` (modify)

- `test_rank_atoms_excludes_retired` -- Seed DB with 5 accepted atoms. Set 1 atom's `retirement_status = 'retired'`. Call `rank_atoms(conn, analysis)`. Assert result contains exactly 4 atoms and the retired atom_id is absent.

- `test_rank_atoms_includes_null_retirement` -- Seed DB with 3 accepted atoms, all with `retirement_status IS NULL`. Call `rank_atoms(conn, analysis)`. Assert all 3 are returned (backward compatibility).

#### `tests/unit/test_hybrid_retriever.py` (modify)

- `test_semantic_candidates_excludes_retired` -- Seed DB with 5 accepted atoms with embeddings in `atom_embeddings`. Set 1 atom's `retirement_status = 'retired'`. Call `_semantic_candidates(conn, query_embedding, top_k=10)`. Assert the retired atom is not in the result.

- `test_expand_candidates_excludes_retired` -- Seed DB with 5 accepted atoms (with embeddings). Set 1 atom's `retirement_status = 'retired'`. Call `expand_candidates(conn, analysis)`. Assert the retired atom is absent from the combined candidate list.

#### `tests/unit/test_embeddings.py` (modify or create)

- `test_build_embeddings_excludes_retired` -- Seed DB with 5 accepted atoms. Set 1 atom's `retirement_status = 'retired'`. Call `build_embeddings(conn)`. Assert summary `total_atoms == 4`. Assert no `atom_embeddings` row exists for the retired atom.

## Files to Create/Modify
- `db/migrations/012_atom_retirement.sql` -- Migration: ALTER TABLE atoms ADD COLUMN retirement_status, retirement_reason; CREATE INDEX idx_run_selections_atom_id (create)
- `pipeline/retriever.py` -- Add `AND (retirement_status IS NULL)` to `rank_atoms` query at line 213 (modify)
- `pipeline/hybrid_retriever.py` -- Add `AND (a.retirement_status IS NULL)` to `_semantic_candidates` query at line 82 (modify)
- `pipeline/embeddings.py` -- Add `AND (retirement_status IS NULL)` to `build_embeddings` query at line 76 (modify)
- `tests/unit/test_migrations_011_012_013.py` -- Add migration 012 tests (modify)
- `tests/unit/test_retriever.py` -- Add retirement exclusion tests (modify)
- `tests/unit/test_hybrid_retriever.py` -- Add retirement exclusion tests (modify)
- `tests/unit/test_embeddings.py` -- Add retirement exclusion test (modify or create)
