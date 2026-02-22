---
id: "3.3"
epic: 3
title: "Run Tracking Initialization"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: medium
depends_on: ["1.1", "1.2"]
batch: 2
---

# Story 3.3 — Run Tracking Initialization

## User Story

As a job seeker running the generation pipeline, I want every pipeline run to be tracked in the database with a unique run ID, status, timing, and selection details so that I have a complete audit trail of what was generated, when, and with which atoms.

## Technical Context

This story creates `pipeline/run_manager.py`, the run lifecycle manager for Phase 2. It manages the `runs` and `run_selection` tables introduced by the Phase 2 database migration (assumed to exist as story 1.1/1.2 dependencies create the schema migration for `application_analysis`, `runs`, `run_selection`, and `run_outputs` tables).

**Run lifecycle:**
1. `create_run()` -- Inserts a new `runs` record with `status='in_progress'`, `started_at=now()`, and `pipeline_version` derived from the current git commit hash.
2. `update_run_status()` -- Transitions run status. Valid transitions: `in_progress -> success`, `in_progress -> failed`, `in_progress -> aborted`. Invalid transitions raise `ValueError`. On terminal states, `ended_at` is set. On `failed`, `failure_reason` is required. Accepts optional `timing_breakdown` dict.
3. `get_run()` -- Returns full run record by `run_id`.
4. `save_selection()` -- Writes the confirmed atom selection to `run_selection`. Each row records: `run_id`, `atom_id`, `rank_score`, `rank_position`, `reason_codes` (JSON list of scoring component labels that contributed > 0), `keywords_covered` (JSON list of JD keywords matched by this atom).

**Pipeline version derivation:**
```python
def _get_pipeline_version() -> str:
    """Return short git commit hash, or 'unknown' if not in a git repo."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5
        )
        return result.stdout.strip() if result.returncode == 0 else "unknown"
    except Exception:
        return "unknown"
```

**Database table schemas (from Phase 2 migration):**

```sql
-- runs
CREATE TABLE runs (
    run_id            TEXT PRIMARY KEY,
    application_id    TEXT NOT NULL REFERENCES applications(application_id),
    started_at        TEXT NOT NULL,
    ended_at          TEXT,
    pipeline_version  TEXT NOT NULL,
    template_versions TEXT NOT NULL DEFAULT '{}',
    prompt_versions   TEXT NOT NULL DEFAULT '{}',
    model_versions    TEXT NOT NULL DEFAULT '{}',
    status            TEXT NOT NULL DEFAULT 'in_progress'
                      CHECK (status IN ('in_progress', 'success', 'failed', 'aborted')),
    failure_reason    TEXT,
    hitl_overrides    TEXT NOT NULL DEFAULT '{}',
    timing_breakdown  TEXT NOT NULL DEFAULT '{}'
);

-- run_selection
CREATE TABLE run_selection (
    run_id          TEXT NOT NULL REFERENCES runs(run_id),
    atom_id         TEXT NOT NULL REFERENCES atoms(atom_id),
    rank_score      REAL NOT NULL,
    rank_position   INTEGER NOT NULL,
    reason_codes    TEXT NOT NULL DEFAULT '[]',
    keywords_covered TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, atom_id)
);
```

**Key design decisions:**
- `run_id` is a UUID4 generated via `uuid.uuid4()`.
- All timestamps use ISO 8601 format in UTC (`datetime.now(timezone.utc).isoformat()`).
- `create_run()` validates that the `application_id` exists in the `applications` table before inserting. Raises `ValueError` if not found.
- `save_selection()` wraps all inserts in a single transaction. If any insert fails, the entire selection is rolled back.
- `save_selection()` accepts a list of `ScoredAtom` instances (from `pipeline/retriever.py`) plus the run_id.
- All functions accept a `sqlite3.Connection` as first argument (dependency injection, consistent with existing codebase pattern in `pipeline/review.py`).

## Acceptance Criteria

### AC1: Create Run
- **Given** a valid `application_id` that exists in the `applications` table
- **When** `create_run(conn, application_id)` is called
- **Then** a new row is inserted into `runs` with a UUID4 `run_id`, `status='in_progress'`, `started_at` as current UTC ISO timestamp, and `pipeline_version` populated from git hash

### AC2: Create Run Validates Application
- **Given** an `application_id` that does not exist in the `applications` table
- **When** `create_run(conn, application_id)` is called
- **Then** a `ValueError` is raised with a message indicating the application was not found

### AC3: Update Run to Success
- **Given** a run with `status='in_progress'`
- **When** `update_run_status(conn, run_id, 'success')` is called
- **Then** the run's `status` is updated to `'success'`, `ended_at` is set to current UTC timestamp

### AC4: Update Run to Failed
- **Given** a run with `status='in_progress'`
- **When** `update_run_status(conn, run_id, 'failed', failure_reason='Schema validation failed')` is called
- **Then** the run's `status` is updated to `'failed'`, `ended_at` is set, and `failure_reason` is stored

### AC5: Update Run to Aborted
- **Given** a run with `status='in_progress'`
- **When** `update_run_status(conn, run_id, 'aborted')` is called
- **Then** the run's `status` is updated to `'aborted'` and `ended_at` is set

### AC6: Invalid Status Transition
- **Given** a run with `status='success'`
- **When** `update_run_status(conn, run_id, 'failed')` is called
- **Then** a `ValueError` is raised indicating the transition is invalid

### AC7: Failed Without Reason
- **Given** a run with `status='in_progress'`
- **When** `update_run_status(conn, run_id, 'failed')` is called without providing `failure_reason`
- **Then** a `ValueError` is raised requiring a failure reason for the `failed` status

### AC8: Get Run
- **Given** a run exists in the database
- **When** `get_run(conn, run_id)` is called
- **Then** a dict is returned containing all run fields including `run_id`, `application_id`, `status`, `started_at`, `ended_at`, `pipeline_version`, `failure_reason`, `timing_breakdown`

### AC9: Get Run Not Found
- **Given** a `run_id` that does not exist
- **When** `get_run(conn, run_id)` is called
- **Then** `None` is returned

### AC10: Save Selection
- **Given** a run with `status='in_progress'` and a list of 5 `ScoredAtom` instances
- **When** `save_selection(conn, run_id, scored_atoms)` is called
- **Then** 5 rows are inserted into `run_selection` with correct `rank_score`, `rank_position` (1-indexed), `reason_codes`, and `keywords_covered` for each atom

### AC11: Save Selection Transactional
- **Given** a `save_selection()` call where the 3rd atom has an invalid `atom_id` (foreign key violation)
- **When** the insert fails
- **Then** no rows are written to `run_selection` for this run (full rollback)

### AC12: Timing Breakdown
- **Given** a run with `status='in_progress'`
- **When** `update_run_status(conn, run_id, 'success', timing_breakdown={'retrieval_ms': 120, 'scoring_ms': 45})` is called
- **Then** the `timing_breakdown` field is stored as a JSON string containing the provided dict

## Test Definition

### Unit Tests

File: `tests/unit/test_run_manager.py`

- `test_create_run_returns_uuid` -- Create a run, assert run_id is a valid UUID4 string. **(AC1)**
- `test_create_run_status_in_progress` -- Create a run, fetch it, assert `status='in_progress'`. **(AC1)**
- `test_create_run_sets_started_at` -- Create a run, assert `started_at` is a valid ISO 8601 timestamp within the last 5 seconds. **(AC1)**
- `test_create_run_sets_pipeline_version` -- Create a run, assert `pipeline_version` is a non-empty string. **(AC1)**
- `test_create_run_invalid_application_id` -- Call `create_run()` with nonexistent application_id, assert `ValueError`. **(AC2)**
- `test_update_run_to_success` -- Create run, update to success, assert status and ended_at. **(AC3)**
- `test_update_run_to_failed_with_reason` -- Create run, update to failed with reason, assert status, ended_at, and failure_reason. **(AC4)**
- `test_update_run_to_aborted` -- Create run, update to aborted, assert status and ended_at. **(AC5)**
- `test_update_run_invalid_transition` -- Create run, update to success, then attempt update to failed. Assert `ValueError`. **(AC6)**
- `test_update_run_failed_without_reason` -- Create run, attempt update to failed without failure_reason. Assert `ValueError`. **(AC7)**
- `test_get_run_exists` -- Create run, fetch by run_id, assert all fields present and correct. **(AC8)**
- `test_get_run_not_found` -- Fetch nonexistent run_id, assert returns `None`. **(AC9)**
- `test_save_selection_writes_rows` -- Save 5 scored atoms, query run_selection, assert 5 rows with correct rank_position (1-5) and rank_score. **(AC10)**
- `test_save_selection_reason_codes` -- Save scored atom with keyword_coverage > 0 and leadership > 0. Assert reason_codes JSON contains both labels. **(AC10)**
- `test_save_selection_keywords_covered` -- Save scored atom with keywords_covered=["python", "aws"]. Assert stored JSON matches. **(AC10)**
- `test_save_selection_transactional_rollback` -- Attempt to save selection with one invalid atom_id. Assert no rows written for this run. **(AC11)**
- `test_update_run_timing_breakdown` -- Update run with timing_breakdown dict. Fetch and assert JSON contains expected keys. **(AC12)**

## Files to Create/Modify

- `pipeline/run_manager.py` -- New module: `create_run()`, `update_run_status()`, `get_run()`, `save_selection()`, `_get_pipeline_version()` (create)
- `tests/unit/test_run_manager.py` -- New test file with 17 unit tests covering run lifecycle, selection persistence, and error handling (create)
