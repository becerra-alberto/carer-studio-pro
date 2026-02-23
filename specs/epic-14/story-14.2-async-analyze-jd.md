---
id: "14.2"
epic: 14
title: "Async analyze_jd — Background Analysis with Run ID Return"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: large
depends_on: ["13.3"]
---

# Story 14.2 — Async analyze_jd — Background Analysis with Run ID Return

## User Story
As a user, I want to run `analyze-jd --async` and immediately move on, knowing the analysis will be ready when I come back. I should be able to queue multiple analyses without waiting.

## Technical Context

### Current synchronous flow

`pipeline/cli.py` `analyze_jd()` (line 120) parses arguments, opens a DB connection, calls `pipeline/analyzer.py` `analyze_jd()` (line 28), then presents HITL Gate A via `pipeline/hitl.py` `display_analysis()` (line 36). The entire flow blocks until the LLM subprocess completes (~30 seconds) plus user interaction time.

The `analyze_jd()` function in `pipeline/analyzer.py` (lines 28--169) performs:
1. Fetch application record (line 55)
2. Load prompt and compute hash (line 79)
3. Invoke LLM via `pipeline/llm.py` `invoke()` (line 87) — the blocking call
4. Validate output against `ApplicationAnalysis` model (line 100)
5. Check for existing analysis / idempotency guard (line 108)
6. Write to DB (line 121)

### Background task infrastructure

Migration `009_background_tasks.sql` (from Story 10.2, Phase 3) created the `background_tasks` table with columns: `task_id`, `task_type`, `status`, `started_at`, `completed_at`, `result_json`, `params_json`. The `task_type` CHECK constraint currently allows `'build_embeddings'` and `'run_regressions'`.

`server/tasks.py` provides reusable helpers: `create_task()`, `update_task_status()`, `get_task()`. These helpers use the `background_tasks` table.

### Why subprocess.Popen (per DD-3)

`os.fork()` crashes when PyTorch (loaded by `sentence-transformers` for the embedding index) has initialized its thread pool. Since Phase 3, PyTorch is a transitive dependency. `subprocess.Popen` spawns a fresh Python process with no inherited state, avoiding the fork-safety issue entirely.

### Migration requirement

Migration `013_cache_and_feedback.sql` (from story 13.3) expands the `background_tasks.task_type` CHECK constraint to include `'analyze_jd'` via table recreation. This story depends on that migration being applied.

## Acceptance Criteria

### AC1: --async flag creates background task and returns immediately
- **Given** a valid application_id with a captured JD
- **When** the user runs `analyze-jd --application_id <uuid> --async`
- **Then** a `background_tasks` record is created with `task_type='analyze_jd'` and `status='pending'`
- **And** the `task_id` is printed to stdout
- **And** the CLI exits immediately (within 2 seconds)

### AC2: Background subprocess performs full analysis
- **Given** an `--async` analysis has been launched
- **When** the spawned subprocess begins execution
- **Then** it updates the task to `status='running'`
- **And** performs the full analysis (LLM invocation, schema validation, DB write)
- **And** updates the task to `status='completed'` with `result_json` containing the analysis summary
- **And** the `application_analysis` record is written to the DB

### AC3: Background subprocess records failure
- **Given** an `--async` analysis is running and the LLM invocation fails
- **When** the subprocess catches the error
- **Then** the task is updated to `status='failed'` with `result_json` containing the error message
- **And** no `application_analysis` record is written

### AC4: --status flag polls task progress
- **Given** a background analysis has been launched with task_id `abc`
- **When** the user runs `analyze-jd --status abc`
- **Then** the current task status is printed (pending, running, completed, or failed)
- **And** if completed, the analysis summary is displayed
- **And** if failed, the error message is displayed

### AC5: Synchronous mode unchanged
- **Given** no `--async` flag is passed
- **When** the user runs `analyze-jd --application_id <uuid>`
- **Then** the behavior is identical to the existing synchronous flow (blocking LLM call + HITL Gate A)

### AC6: Multiple concurrent async analyses
- **Given** two different application IDs
- **When** the user runs `analyze-jd --async` for each in succession
- **Then** two separate `background_tasks` records are created
- **And** two separate subprocesses run concurrently
- **And** each writes its own `application_analysis` record independently

### AC7: Subprocess isolation
- **Given** an async analysis subprocess is running
- **When** the parent CLI process has exited
- **Then** the subprocess continues to run and completes independently (not killed on parent exit)

### AC8: Subprocess opens its own DB connection
- **Given** an `--async` analysis has been launched via `subprocess.Popen`
- **When** the subprocess begins execution
- **Then** it opens a fresh `sqlite3.Connection` to the DB path (resolved via `Settings().db_path_resolved`), NOT inheriting or reusing the parent's connection
- **And** it applies pending migrations before accessing the DB (to handle the case where the parent spawned the subprocess before migration 013 was applied)
- **And** it closes the connection in a `finally` block after completion or failure

## Test Definition

### Unit Tests

- `test_async_flag_creates_task` — Call `analyze_jd(["--application_id", "<id>", "--async"])` with a seeded application. Verify a `background_tasks` row exists with `task_type='analyze_jd'` and `status='pending'`. Verify stdout contains a UUID task_id.
- `test_async_spawns_subprocess` — Patch `subprocess.Popen` and verify it is called with the expected Python command to run the analysis worker.
- `test_status_flag_pending` — Seed a `background_tasks` row with `status='pending'`. Call `analyze_jd(["--status", "<task_id>"])`. Verify stdout shows `pending`.
- `test_status_flag_completed` — Seed a `background_tasks` row with `status='completed'` and `result_json`. Verify stdout shows the analysis summary.
- `test_status_flag_failed` — Seed a `background_tasks` row with `status='failed'` and `result_json` containing an error. Verify stdout shows the error.
- `test_status_flag_not_found` — Call `analyze_jd(["--status", "nonexistent"])`. Verify error message and non-zero exit.
- `test_sync_mode_unchanged` — Call `analyze_jd` without `--async`. Verify the existing synchronous path is taken (mock LLM call, mock HITL gate).
- `test_async_worker_success` — Directly invoke the background worker function with a seeded application and mocked LLM. Verify `background_tasks` row transitions from `pending` to `running` to `completed`, and `application_analysis` record is written.
- `test_async_worker_failure` — Directly invoke the background worker with a mocked LLM that raises `LLMInvocationError`. Verify task status becomes `failed` and no analysis record is written.
- `test_async_worker_opens_own_connection` — Patch `sqlite3.connect` and invoke the background worker. Verify `sqlite3.connect` is called with the correct DB path (not inherited from parent).

## Files to Create/Modify

- `pipeline/cli.py` — Add `--async` and `--status <task_id>` flags to `analyze_jd()` function; add subprocess spawn logic; add status polling display (modify)
- `pipeline/analyzer.py` — Extract a background worker function that can be invoked by the subprocess, handling task status updates (modify)
- `db/migrations/013_cache_and_feedback.sql` — Expand `background_tasks.task_type` CHECK to include `'analyze_jd'` (dependency from story 13.3; no change needed here if 13.3 is done)
- `tests/unit/test_cli.py` — Add tests for `--async` flag, `--status` polling, and background worker (modify)
