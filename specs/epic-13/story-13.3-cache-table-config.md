---
id: "13.3"
epic: 13
title: "Content Hash Cache Table + Application Feedback Table + Config Settings (Migration 013)"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: medium
depends_on: []
---

# Story 13.3 — Content Hash Cache Table + Application Feedback Table + Config Settings (Migration 013)

## User Story
As a user, I want LLM call results to be cacheable by content hash so that re-analyzing an unchanged JD returns instantly, and I want to record qualitative feedback against applications so that I can close the loop on my job search outcomes.

## Technical Context

Migration 013 creates three schema changes and modifies the pipeline config:

### 1. `cache` Table (PRD FR-3, DD-4)

Content-hash caching for LLM outputs. The cache key is `sha256(jd_text + prompt_version + model_identifier)`, computed in `pipeline/llm.py` before any `claude -p` invocation. On cache hit, the stored JSON is returned directly (zero LLM calls). On cache miss, the LLM is invoked and the validated result is written to the cache.

The table stores: `cache_key` (TEXT PK -- the SHA-256 hex digest), `output_json` (TEXT -- full validated JSON), `prompt_file` (TEXT -- which prompt produced this entry), and `created_at` (TEXT -- ISO timestamp for future expiry policies). Phase 4 does not enforce automatic expiry; the `created_at` column enables it for later phases.

### 2. `application_feedback` Table (PRD FR-18)

Stores qualitative feedback from recruiters, interviewers, or self-assessment linked to specific applications. The `feedback_source` column has a CHECK constraint enforcing valid sources: `'recruiter'`, `'interviewer'`, `'rejection_email'`, `'self_assessment'`, `'other'`. An index on `application_id` supports efficient lookups when displaying feedback alongside application details.

### 3. `background_tasks` Table Recreation (PRD FR-2)

The existing `background_tasks` table (`db/migrations/009_background_tasks.sql`, lines 8--17) has a CHECK constraint on `task_type` allowing only `('build_embeddings', 'run_regressions')`. The async `analyze_jd` feature (FR-2) needs `'analyze_jd'` as a valid task type. Since SQLite cannot ALTER CHECK constraints, this migration uses the same CREATE-INSERT-DROP-RENAME pattern as migration 011.

**NOTE:** The `background_tasks` table has no foreign key references from other tables, so `PRAGMA foreign_keys = OFF` is not strictly required for this specific swap. However, the migration should still wrap the swap in `PRAGMA foreign_keys = OFF / ON` for safety and consistency with the pattern in migration 011. The new table must replicate ALL columns from 009: `task_id`, `task_type`, `status`, `started_at`, `completed_at`, `result_json`, `params_json`.

### 4. Config Changes (PRD FR-3, FR-4)

Two new boolean environment variables are added to `pipeline/config.py` (currently lines 35--74, `Settings` dataclass):
- `CARER_WARM_INDEX` (default `"1"` / `True`) -- Controls whether the embedding index stays warm between retrieval calls in the same session (FR-4).
- `CARER_CACHE_ENABLED` (default `"1"` / `True`) -- Controls whether the content-hash cache is active (FR-3). Set to `"0"` to disable caching globally.

These follow the existing pattern of `_env_bool()` helpers at lines 14--18 of `pipeline/config.py`.

### Key References

- `db/migrations/009_background_tasks.sql` lines 8--17 -- current `background_tasks` table with `task_type` CHECK.
- `pipeline/config.py` lines 35--74 -- `Settings` dataclass with existing env-var-backed fields.
- `pipeline/config.py` lines 14--18 -- `_env_bool()` helper function.
- PRD DD-4 -- content-hash caching design decision.
- PRD FR-3 -- content-hash caching functional requirement.
- PRD FR-4 -- warm embedding index functional requirement.
- PRD FR-18 -- application outcome recording and feedback capture.
- PRD Section 8, "Migration 013" -- full SQL for cache, feedback, and background_tasks expansion.

## Acceptance Criteria

### AC1: Migration 013 Creates Cache Table
- **Given** a database with migrations 001--012 applied
- **When** migration 013 is executed
- **Then** a `cache` table exists with columns: `cache_key` (TEXT PK), `output_json` (TEXT NOT NULL), `prompt_file` (TEXT NOT NULL), `created_at` (TEXT NOT NULL)

### AC2: Cache Table Accepts and Retrieves Entries
- **Given** migration 013 has been applied
- **When** I insert a row with `cache_key = 'abc123'`, `output_json = '{"result": true}'`, `prompt_file = 'analyzer_v2.md'`, `created_at = '2026-02-23T10:00:00Z'`
- **Then** the insert succeeds
- **And** `SELECT output_json FROM cache WHERE cache_key = 'abc123'` returns `'{"result": true}'`

### AC3: Cache Key Uniqueness Enforced
- **Given** a cache entry with `cache_key = 'abc123'` exists
- **When** I insert another row with `cache_key = 'abc123'`
- **Then** the insert fails with a primary key constraint violation (or can be used with INSERT OR REPLACE for upsert)

### AC4: Migration 013 Creates Application Feedback Table
- **Given** migration 013 has been applied
- **When** I query `PRAGMA table_info(application_feedback)`
- **Then** columns exist: `feedback_id` (TEXT PK), `application_id` (TEXT NOT NULL), `feedback_text` (TEXT NOT NULL), `feedback_source` (TEXT NOT NULL), `recorded_at` (TEXT NOT NULL)
- **And** index `idx_feedback_app_id` exists on `application_feedback(application_id)`

### AC5: Feedback Source CHECK Constraint Works
- **Given** migration 013 has been applied and an application exists
- **When** I insert a feedback row with `feedback_source = 'recruiter'`
- **Then** the insert succeeds
- **When** I insert a feedback row with `feedback_source = 'invalid_source'`
- **Then** the insert fails with a CHECK constraint violation

### AC6: Background Tasks Table Expanded
- **Given** migration 013 has been applied
- **When** I insert a row into `background_tasks` with `task_type = 'analyze_jd'`
- **Then** the insert succeeds
- **When** I insert a row with `task_type = 'build_embeddings'` or `task_type = 'run_regressions'`
- **Then** those inserts also succeed (existing types preserved)

### AC7: Existing Background Tasks Data Preserved
- **Given** a database with 2 existing `background_tasks` rows (one `build_embeddings`, one `run_regressions`)
- **When** migration 013 is executed
- **Then** both rows are present in the migrated table with identical values

### AC8: Config Reads CARER_WARM_INDEX
- **Given** `CARER_WARM_INDEX` is not set in the environment
- **When** I create a `Settings()` instance
- **Then** `settings.warm_index` is `True` (default)
- **Given** `CARER_WARM_INDEX = "0"` is set in the environment
- **When** I create a `Settings()` instance
- **Then** `settings.warm_index` is `False`

### AC9: Config Reads CARER_CACHE_ENABLED
- **Given** `CARER_CACHE_ENABLED` is not set in the environment
- **When** I create a `Settings()` instance
- **Then** `settings.cache_enabled` is `True` (default)
- **Given** `CARER_CACHE_ENABLED = "0"` is set in the environment
- **When** I create a `Settings()` instance
- **Then** `settings.cache_enabled` is `False`

## Test Definition

### Unit Tests

#### `tests/unit/test_migrations_011_012_013.py` (create or extend from Stories 13.1/13.2)

- `test_migration_013_creates_cache_table` -- Apply migrations 001--013 on a temp DB. Query `SELECT name FROM sqlite_master WHERE type='table' AND name='cache'`. Assert exists. Query `PRAGMA table_info(cache)`. Assert columns: `cache_key`, `output_json`, `prompt_file`, `created_at`.

- `test_migration_013_cache_insert_and_retrieve` -- Apply migrations 001--013. Insert a cache row. Select by `cache_key`. Assert `output_json` matches.

- `test_migration_013_cache_key_uniqueness` -- Apply migrations 001--013. Insert a cache row. Insert another with the same `cache_key`. Assert `sqlite3.IntegrityError`.

- `test_migration_013_creates_feedback_table` -- Apply migrations 001--013. Query `PRAGMA table_info(application_feedback)`. Assert columns: `feedback_id`, `application_id`, `feedback_text`, `feedback_source`, `recorded_at`. Assert index `idx_feedback_app_id` exists.

- `test_migration_013_feedback_source_check` -- Apply migrations 001--013. Insert an application. Insert feedback with `feedback_source = 'recruiter'`, assert success. Insert feedback with `feedback_source = 'invalid'`, assert `sqlite3.IntegrityError`.

- `test_migration_013_expands_background_tasks` -- Apply migrations 001--013. Insert a `background_tasks` row with `task_type = 'analyze_jd'`, assert success. Insert with `task_type = 'build_embeddings'`, assert success. Insert with `task_type = 'invalid'`, assert `sqlite3.IntegrityError`.

- `test_migration_013_preserves_existing_background_tasks` -- Apply migrations 001--012. Insert 2 `background_tasks` rows. Apply migration 013. Assert both rows are present with identical values.

#### `tests/unit/test_config.py` (modify)

- `test_warm_index_default` -- Create `Settings()` without `CARER_WARM_INDEX` in env. Assert `settings.warm_index is True`.

- `test_warm_index_disabled` -- Set `CARER_WARM_INDEX = "0"` in env. Create `Settings()`. Assert `settings.warm_index is False`.

- `test_warm_index_enabled_explicit` -- Set `CARER_WARM_INDEX = "1"` in env. Create `Settings()`. Assert `settings.warm_index is True`.

- `test_cache_enabled_default` -- Create `Settings()` without `CARER_CACHE_ENABLED` in env. Assert `settings.cache_enabled is True`.

- `test_cache_enabled_disabled` -- Set `CARER_CACHE_ENABLED = "0"` in env. Create `Settings()`. Assert `settings.cache_enabled is False`.

- `test_cache_enabled_explicit` -- Set `CARER_CACHE_ENABLED = "1"` in env. Create `Settings()`. Assert `settings.cache_enabled is True`.

## Files to Create/Modify
- `db/migrations/013_cache_and_feedback.sql` -- Migration: CREATE `cache` table; CREATE `application_feedback` table with index; CREATE-INSERT-DROP-RENAME `background_tasks` with expanded CHECK (create)
- `pipeline/config.py` -- Add `warm_index: bool` and `cache_enabled: bool` fields to `Settings` dataclass, both defaulting to `True` via `_env_bool()` (modify)
- `tests/unit/test_migrations_011_012_013.py` -- Add migration 013 tests (modify)
- `tests/unit/test_config.py` -- Add tests for `warm_index` and `cache_enabled` settings (modify)
