---
id: "6.5"
epic: 6
title: "Stale Task Recovery"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: small
depends_on: []
---

# Story 6.5 — Stale Task Recovery

## User Story
As a user, I want the server to automatically detect and mark stale background tasks as failed on startup so that ghost "running" tasks from a previous server crash do not confuse the GUI or block new task submission.

## Technical Context

Background tasks (embedding builds, regression runs, scoring, enrichment) are tracked in the `background_tasks` table (migration `009_background_tasks.sql`, expanded in `016_expand_task_types.sql`). Tasks transition through `pending` -> `running` -> `completed`/`failed`. If the server crashes or restarts while a task is `running`, that row remains stuck at `running` forever.

Decision 12 mandates lightweight durability: detect stale `running` tasks on startup and mark them `failed`.

### Implementation

**1. New function in `server/tasks.py`:**

```python
def mark_stale_tasks_failed(conn: sqlite3.Connection, stale_threshold_seconds: int = 300) -> int:
    """Mark running tasks older than threshold as failed.

    Returns the count of tasks recovered.
    """
```

The function:
- Queries `SELECT task_id, task_type, started_at FROM background_tasks WHERE status = 'running'`
- For each row, parses `started_at` (ISO 8601 UTC) and compares to `now - threshold`
- If stale: updates `status = 'failed'`, `result_json = '{"error": "Server restarted during execution"}'`, `completed_at = now`
- Returns count of recovered tasks

**2. Call from lifespan handler in `server/main.py`:**

Add after migrations and before `yield` in the `lifespan()` async context manager:

```python
stale_threshold = int(os.environ.get("CAREER_TASK_STALE_THRESHOLD_SECONDS", "300"))
conn = _get_db_connection()
try:
    recovered = mark_stale_tasks_failed(conn, stale_threshold)
    if recovered:
        logger.warning("Recovered %d stale running task(s) on startup", recovered)
finally:
    conn.close()
```

**3. Threshold configuration:**

Environment variable `CAREER_TASK_STALE_THRESHOLD_SECONDS` (default: 300 = 5 minutes). This is intentionally generous — a scoring batch of 50 atoms can take 2-3 minutes, so the threshold must exceed normal task duration.

**Schema notes:**

The `background_tasks` table (migration 009) has `started_at TEXT` which stores ISO 8601 timestamps. The `create_task()` function in `server/tasks.py` sets `started_at` at creation time. The `completed_at` column is set when a task reaches `completed` or `failed` via `update_task_status()`.

Scoring and enrichment tasks are not resumable mid-batch — they restart from scratch on the next trigger (idempotent: already-scored atoms are skipped). The deeper checkpoint-resume for generation runs is handled separately by the `run_gate_state` table (Epic 2).

## Acceptance Criteria

### AC1: Stale running task marked failed on startup
- **Given** a `background_tasks` row with `status = 'running'` and `started_at` older than 300 seconds
- **When** the server starts (lifespan handler runs)
- **Then** the task's status is `'failed'`, `result_json` contains `{"error": "Server restarted during execution"}`, and `completed_at` is set

### AC2: Recent running task left alone
- **Given** a `background_tasks` row with `status = 'running'` and `started_at` within the last 60 seconds
- **When** the server starts with default threshold (300s)
- **Then** the task's status remains `'running'`

### AC3: Completed tasks unaffected
- **Given** a `background_tasks` row with `status = 'completed'`
- **When** the server starts
- **Then** the task's status remains `'completed'` regardless of age

### AC4: Failed tasks unaffected
- **Given** a `background_tasks` row with `status = 'failed'`
- **When** the server starts
- **Then** the task's status remains `'failed'`

### AC5: Configurable threshold
- **Given** `CAREER_TASK_STALE_THRESHOLD_SECONDS=60` is set in the environment
- **When** a running task with `started_at` 90 seconds ago exists and the server starts
- **Then** the task is marked as failed (threshold was 60s, task age is 90s)

### AC6: Recovery count logged at WARNING
- **Given** 3 stale running tasks exist
- **When** the server starts and recovers them
- **Then** a WARNING-level log message is emitted containing the count "3"

### AC7: No recovery needed
- **Given** no running tasks exist in the database
- **When** the server starts
- **Then** no warning is logged, and the startup proceeds normally

## Test Definition

### Unit Tests
- `test_mark_stale_tasks_marks_old_running` — Insert a running task with started_at 600s ago, call `mark_stale_tasks_failed(conn, 300)`, verify status is `'failed'` and result_json contains the error message
- `test_mark_stale_tasks_leaves_recent_running` — Insert a running task with started_at 60s ago, call `mark_stale_tasks_failed(conn, 300)`, verify status is still `'running'`
- `test_mark_stale_tasks_ignores_completed` — Insert a completed task with old started_at, call `mark_stale_tasks_failed(conn, 300)`, verify status is still `'completed'`
- `test_mark_stale_tasks_returns_count` — Insert 3 stale running tasks and 1 recent running task, verify return value is 3
- `test_mark_stale_tasks_configurable_threshold` — Verify that a 60s threshold marks a 90s-old task as failed but leaves a 30s-old task running
- `test_mark_stale_tasks_sets_completed_at` — Verify that recovered tasks have `completed_at` set to a valid ISO 8601 timestamp

### Integration/E2E Tests
- Covered by server startup integration test: insert stale tasks into the test DB, start the server, query `GET /tasks/{task_id}` and verify `status: "failed"`.

## Files to Create/Modify
- `server/tasks.py` — Add `mark_stale_tasks_failed()` function (modify)
- `server/main.py` — Call `mark_stale_tasks_failed()` in `lifespan()` after migrations, using configurable threshold from `CAREER_TASK_STALE_THRESHOLD_SECONDS` (modify)
