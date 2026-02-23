---
id: "8.1"
epic: 8
title: "Migration 007: atom_embeddings Table"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: critical
estimation: small
depends_on: []
---

# Story 8.1 — Migration 007: atom_embeddings Table

## User Story
As a pipeline developer, I want a dedicated `atom_embeddings` table to store semantic embedding vectors for accepted atoms so that the hybrid retriever can perform cosine similarity searches against pre-computed embeddings.

## Technical Context

Phase 3 introduces local semantic embeddings via `sentence-transformers/all-MiniLM-L6-v2`. This story creates the storage table and adds the required Python dependencies.

The migration continues the numbered sequence after `006_runs_pipeline.sql`. The table schema follows FR-8 from the PRD:

- `embedding_id` TEXT PRIMARY KEY (UUID)
- `atom_id` TEXT NOT NULL UNIQUE, FK to `atoms(atom_id)` -- one embedding per atom
- `embedding` BLOB NOT NULL -- raw float32 array from `ndarray.tobytes()`, 384 dims = 1536 bytes
- `text_canonical_hash` TEXT NOT NULL -- SHA-256 of `atoms.text_canonical` at embedding time, used for staleness detection
- `model_version` TEXT NOT NULL -- e.g. `"all-MiniLM-L6-v2"`
- `generated_at` TEXT NOT NULL -- ISO 8601 timestamp

The UNIQUE constraint on `atom_id` enforces the one-embedding-per-atom invariant. The FK constraint ensures referential integrity with the `atoms` table.

Dependencies added to `pyproject.toml`:
- `sentence-transformers>=2.2.0` -- embedding model library (DD-1)
- `numpy>=1.24.0` -- vector serialization and cosine similarity (DD-2)

## Acceptance Criteria

### AC1: Pre-flight -- Dependencies Resolve
- **Given** the updated `pyproject.toml` with `sentence-transformers` and `numpy`
- **When** I run `pip install -e .` from the project root
- **Then** the install succeeds and `python -c "import sentence_transformers; import numpy"` exits 0

### AC2: Migration Applies Cleanly
- **Given** a fresh SQLite database with migrations 001 through 006 applied
- **When** migration `007_atom_embeddings.sql` is applied via the migration runner
- **Then** the migration completes without errors and `PRAGMA table_info(atom_embeddings)` returns exactly 6 columns matching the schema above

### AC3: Schema Matches PRD
- **Given** migration 007 has been applied
- **When** I inspect `atom_embeddings` via `PRAGMA table_info`
- **Then** column names, types, and NOT NULL constraints match: `embedding_id TEXT PK`, `atom_id TEXT NOT NULL`, `embedding BLOB NOT NULL`, `text_canonical_hash TEXT NOT NULL`, `model_version TEXT NOT NULL`, `generated_at TEXT NOT NULL`

### AC4: Foreign Key Constraint Enforced
- **Given** an empty `atom_embeddings` table with `PRAGMA foreign_keys = ON`
- **When** I attempt to INSERT a row with an `atom_id` that does not exist in the `atoms` table
- **Then** the INSERT raises an `IntegrityError` (FK violation)

### AC5: Unique Constraint on atom_id Enforced
- **Given** an `atom_embeddings` row exists for a given `atom_id`
- **When** I attempt to INSERT a second row with the same `atom_id` (different `embedding_id`)
- **Then** the INSERT raises an `IntegrityError` (UNIQUE violation)

## Test Definition

### Unit Tests
- `test_migration_007_applies_cleanly` -- Apply migrations 001-007 on a fresh temp DB; verify no errors; verify `atom_embeddings` exists via `SELECT name FROM sqlite_master WHERE type='table'`.
- `test_migration_007_schema_columns` -- After applying 007, run `PRAGMA table_info(atom_embeddings)` and assert column names, types, notnull flags, and pk flag match the spec.
- `test_migration_007_fk_constraint` -- With `PRAGMA foreign_keys = ON`, insert into `atom_embeddings` with a non-existent `atom_id`; assert `sqlite3.IntegrityError` is raised.
- `test_migration_007_unique_atom_id` -- Insert a valid row, then insert a second row with the same `atom_id` but different `embedding_id`; assert `sqlite3.IntegrityError`.
- `test_pyproject_dependencies` -- Parse `pyproject.toml` and verify `sentence-transformers` and `numpy` appear in `[project.dependencies]`.

### Integration/E2E Tests
- N/A -- migration-only story; integration coverage comes via Story 8.3.

## Files to Create/Modify
- `db/migrations/007_atom_embeddings.sql` -- Create `atom_embeddings` table with FK and UNIQUE constraints (create)
- `pyproject.toml` -- Add `sentence-transformers>=2.2.0` and `numpy>=1.24.0` to `[project.dependencies]` (modify)
