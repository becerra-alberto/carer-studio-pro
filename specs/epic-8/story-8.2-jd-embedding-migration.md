---
id: "8.2"
epic: 8
title: "Migration 008: jd_embedding Column on application_analysis"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: critical
estimation: small
depends_on: []
---

# Story 8.2 — Migration 008: jd_embedding Column on application_analysis

## User Story
As a pipeline developer, I want a `jd_embedding` BLOB column on the `application_analysis` table so that JD query embeddings can be cached and reused across retrieval calls without recomputation.

## Technical Context

The Phase 2 `application_analysis` table (created in `005_phase2_tables.sql`) stores the structured analysis of each job description. Phase 3 adds semantic retrieval, which requires a query embedding derived from the concatenated `must_haves` and `keywords` fields (FR-4).

This migration adds a single nullable BLOB column via `ALTER TABLE`. The column is nullable because:
- Pre-Phase-3 records will not have embeddings.
- The embedding is generated lazily at retrieval time if absent (FR-4).

The BLOB stores a raw float32 array (384 dimensions = 1536 bytes) serialized via `numpy.ndarray.tobytes()`, identical to the atom embedding format (DD-2).

The migration file is `008_jd_embedding.sql`, continuing the sequence after `007_atom_embeddings.sql`.

## Acceptance Criteria

### AC1: Pre-flight -- Migration File Exists
- **Given** migrations 001-007 have been applied
- **When** the migration runner scans `db/migrations/`
- **Then** `008_jd_embedding.sql` is detected as a pending migration

### AC2: Migration Applies on Top of 001-007
- **Given** a fresh SQLite database with migrations 001 through 007 applied
- **When** migration `008_jd_embedding.sql` is applied
- **Then** the migration completes without errors

### AC3: Column Exists After Migration
- **Given** migration 008 has been applied
- **When** I run `PRAGMA table_info(application_analysis)`
- **Then** the result includes a row with `name='jd_embedding'`, `type='BLOB'`, `notnull=0` (nullable)

### AC4: Existing Rows Retain NULL
- **Given** an `application_analysis` row exists before migration 008 is applied
- **When** migration 008 is applied
- **Then** the existing row's `jd_embedding` value is NULL

### AC5: BLOB Write and Read Round-Trip
- **Given** migration 008 has been applied
- **When** I UPDATE a row's `jd_embedding` with a 1536-byte BLOB value
- **Then** SELECTing the same row returns the identical BLOB value byte-for-byte

## Test Definition

### Unit Tests
- `test_migration_008_applies_cleanly` -- Apply migrations 001-008 on a fresh temp DB; verify no errors.
- `test_migration_008_column_exists` -- After applying 008, run `PRAGMA table_info(application_analysis)` and assert `jd_embedding` column is present with type BLOB and notnull=0.
- `test_migration_008_existing_rows_null` -- Insert an `application_analysis` row before applying 008, then apply 008, then SELECT and verify `jd_embedding IS NULL`.
- `test_migration_008_blob_roundtrip` -- After 008, insert a row with a known 1536-byte BLOB in `jd_embedding`, SELECT it back, and assert byte equality.

### Integration/E2E Tests
- N/A -- migration-only story; integration coverage comes via Story 8.4.

## Files to Create/Modify
- `db/migrations/008_jd_embedding.sql` -- Add nullable `jd_embedding BLOB` column to `application_analysis` (create)
