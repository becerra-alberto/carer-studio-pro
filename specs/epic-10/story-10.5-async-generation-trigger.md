---
id: "10.5"
epic: 10
title: "Async Generation Trigger"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: critical
estimation: large
depends_on: ["6.2", "6.4", "10.2", "10.4"]
---

# Story 10.5 — Async Generation Trigger

## User Story
As a GUI user, I want to click "Generate" in the browser and have the pipeline run in the background so that the UI remains responsive and I can interact with HITL gates through REST endpoints as the pipeline progresses, rather than needing a terminal session.

## Technical Context

New endpoint: `POST /api/v1/applications/{id}/generate`

This is the primary entry point for GUI-driven generation. It creates a background task that runs the full pipeline (`run_generation_pipeline`) with `gate_mode="rest"`, returns immediately with a `run_id` and `task_id`, and lets the GUI poll for status or listen to SSE events.

### Request/Response Contract

**Request body:**
```json
{
  "skip_hitl": false,
  "skip_quality_gate": false,
  "force_rescore": false,
  "force_reenrich": false
}
```

All fields are optional with defaults shown above.

- `skip_hitl` -- When `true`, sets `gate_mode="skip"` for the pipeline. When `false` (GUI default), sets `gate_mode="rest"`. The GUI never sends `gate_mode="stdin"`.
- `skip_quality_gate` -- When `true`, skips the quality gate evaluation (Stage 7b).
- `force_rescore` -- When `true`, forces re-scoring of all accepted atoms even if current scores exist. Forwarded to auto-orchestration (Story 9.x dependency, but the parameter is accepted now and stored).
- `force_reenrich` -- When `true`, forces re-enrichment of all accepted atoms even if current enrichments exist.

**Response (202 Accepted):**
```json
{
  "run_id": "uuid",
  "task_id": "uuid",
  "status": "running"
}
```

The 202 status code indicates the request has been accepted for processing but not yet completed. The GUI uses `task_id` to poll `GET /api/v1/tasks/{task_id}` for final status, and `run_id` to poll `GET /api/v1/runs/{run_id}/pending-gate` for gate interactions.

### Background Task Implementation

The endpoint handler:

1. Validates the application exists. Returns 404 if not found.
2. Creates a `background_tasks` row via `create_task(conn, "generate", params)`.
3. Updates the task to `status='running'` via `update_task_status(conn, task_id, "running")`.
4. Starts a background thread that:
   a. Opens a new DB connection (background threads must not share the request's connection).
   b. Determines `gate_mode`: `"skip"` if `skip_hitl=True`, else `"rest"`.
   c. Calls `run_generation_pipeline(conn, application_id, gate_mode=gate_mode, skip_quality_gate=skip_quality_gate, ...)`.
   d. On success: updates task to `status='completed'` with `result_json` containing `run_id`, `status`, `delivery_directory`.
   e. On failure: updates task to `status='failed'` with `result_json` containing error message.
   f. Always: calls `cleanup_gate_event(run_id)` to remove the threading.Event.
5. Returns the immediate 202 response with `run_id` and `task_id`.

### Gate Mode Resolution

```python
gate_mode: GateMode = "skip" if request.skip_hitl else "rest"
```

The endpoint never uses `gate_mode="stdin"` -- that mode is exclusively for CLI callers who interact via terminal IO. The GUI uses REST mode for all HITL interactions.

### Error Handling

- **Application not found:** 404 before task creation.
- **Pipeline failure:** Caught inside the background thread. Task updated to `status='failed'`. SSE event `run.completed` published with `success: false`. The `runs` record is marked `status='failed'` by the pipeline's own error handling.
- **Gate rejection:** `GateRejectedError` caught inside the background thread. Task updated to `status='completed'` (the task succeeded -- it was the user who rejected). `runs.status` set to `'rejected'`. SSE event `run.completed` published with `success: false`.

### Concurrent Runs

Multiple generate requests for different applications can run concurrently. Each gets its own `run_id`, `task_id`, and `threading.Event`. The module-level `_gate_events` dict (from Story 10.2) tracks events per run_id, supporting concurrent pipelines.

Multiple generate requests for the same application are allowed (the user might want to re-generate with different parameters). Each creates a new run record.

### SSE Events

The background task publishes SSE events at key points (via `publish_event` from Story 6.4):
- `run.stage_entered` at each stage boundary
- `run.stage_completed` at each stage completion
- `run.gate_reached` at each HITL gate (in REST mode)
- `run.completed` on pipeline finish

These events are published by the pipeline itself (wired in Story 10.2), not by the endpoint handler. The endpoint only creates the task and starts the background thread.

### Pydantic Models

Add to `server/models.py`:

```python
class GenerateRequest(BaseModel):
    """Request body for POST /applications/{id}/generate."""
    skip_hitl: bool = False
    skip_quality_gate: bool = False
    force_rescore: bool = False
    force_reenrich: bool = False

class GenerateResponse(BaseModel):
    """Immediate response from async generation trigger."""
    run_id: str
    task_id: str
    status: str  # always "running"
```

### Task Polling

After receiving the 202 response, the GUI can:
1. **Poll task status:** `GET /api/v1/tasks/{task_id}` -- returns `pending`, `running`, `completed`, or `failed`.
2. **Poll pending gate:** `GET /api/v1/runs/{run_id}/pending-gate` -- returns the current gate state when the pipeline pauses.
3. **Listen to SSE:** `GET /api/v1/events/stream` -- receives `run.stage_entered`, `run.gate_reached`, `run.completed` events.

The GUI typically combines SSE listening with polling: SSE triggers UI updates optimistically, polling confirms state.

### Decision 12: Durable Background Tasks

The `background_tasks` table tracks the task. If the server restarts while a generate task is `running`, the stale task recovery (Story 6.5) marks it `failed`. The pipeline's `run_gate_state` table preserves any gate state that was written before the crash, enabling future manual recovery (inspect the gate state, re-trigger generation).

## Acceptance Criteria

### AC1: Immediate 202 response with run_id and task_id
- **Given** an application with a confirmed analysis
- **When** `POST /api/v1/applications/{application_id}/generate` is called with default body
- **Then** the response is 202 with `run_id`, `task_id`, and `status: "running"`

### AC2: Background task runs pipeline
- **Given** the generate endpoint returns 202
- **When** the background task completes
- **Then** `GET /api/v1/tasks/{task_id}` returns `status: "completed"` with `result_json` containing `run_id` and `delivery_directory`

### AC3: skip_hitl=true runs through all gates
- **Given** `POST /api/v1/applications/{id}/generate` with `{"skip_hitl": true}`
- **When** the background task completes
- **Then** the pipeline ran with `gate_mode="skip"`, no `run_gate_state` rows were written, and the task is `completed`

### AC4: skip_hitl=false pauses at gates
- **Given** `POST /api/v1/applications/{id}/generate` with `{"skip_hitl": false}`
- **When** the pipeline reaches Gate B
- **Then** a `run_gate_state` row with `gate_name='gate_b'`, `status='pending'` is written, and the pipeline blocks until approved

### AC5: Nonexistent application returns 404
- **Given** no application with id `"nonexistent-uuid"` exists
- **When** `POST /api/v1/applications/nonexistent-uuid/generate` is called
- **Then** the response is 404

### AC6: Pipeline failure updates task to failed
- **Given** the pipeline fails during composition (e.g., LLM error)
- **When** the background task catches the exception
- **Then** `GET /api/v1/tasks/{task_id}` returns `status: "failed"` with error details

### AC7: Gate rejection updates task to completed with rejected run
- **Given** the pipeline is rejected at Gate C
- **When** the background task processes the `GateRejectedError`
- **Then** `GET /api/v1/tasks/{task_id}` returns `status: "completed"` and the `runs` record has `status: "rejected"`

### AC8: Concurrent runs for different applications
- **Given** two applications with confirmed analyses
- **When** `POST /api/v1/applications/{id1}/generate` and `POST /api/v1/applications/{id2}/generate` are called concurrently
- **Then** both return 202 with different `run_id`/`task_id` values, and both pipelines proceed independently

### AC9: force_rescore and force_reenrich parameters accepted
- **Given** `POST /api/v1/applications/{id}/generate` with `{"force_rescore": true, "force_reenrich": true}`
- **When** the request is validated
- **Then** the request is accepted (202) and the parameters are stored in the task's `params_json`

### AC10: Gate event cleanup on completion
- **Given** a pipeline run completes (success or failure)
- **When** the background task finishes
- **Then** `cleanup_gate_event(run_id)` has been called and the run's `threading.Event` is removed from `_gate_events`

## Test Definition

### Unit Tests
- `test_generate_request_defaults` -- `GenerateRequest()` has `skip_hitl=False`, `skip_quality_gate=False`, `force_rescore=False`, `force_reenrich=False`.
- `test_generate_response_model` -- `GenerateResponse` validates with `run_id`, `task_id`, `status`.
- `test_generate_endpoint_returns_202` -- POST to `/api/v1/applications/{id}/generate` via TestClient returns 202 with `run_id` and `task_id`.
- `test_generate_endpoint_404_missing_app` -- POST to nonexistent application returns 404.
- `test_generate_creates_background_task` -- After POST, a `background_tasks` row exists with `task_type='generate'` and `status='running'`.
- `test_generate_skip_hitl_sets_gate_mode_skip` -- POST with `skip_hitl=true`, verify pipeline called with `gate_mode="skip"` (mock pipeline).
- `test_generate_default_sets_gate_mode_rest` -- POST with default body, verify pipeline called with `gate_mode="rest"` (mock pipeline).
- `test_generate_failure_updates_task` -- Simulate pipeline failure, verify task status is `'failed'` with error in result_json.
- `test_generate_rejection_updates_task` -- Simulate `GateRejectedError`, verify task status is `'completed'` and run status is `'rejected'`.
- `test_generate_cleanup_gate_event` -- After pipeline completion, verify `cleanup_gate_event(run_id)` was called (mock).

### Integration/E2E Tests
- `tests/e2e/test_generate_async.py` -- POST generate with `skip_hitl=true`, poll task until completed, verify run outputs exist. Uses port 18106.
- Full HITL round-trip covered by Story 10.6.

## Files to Create/Modify
- `server/main.py` -- Add `POST /api/v1/applications/{id}/generate` endpoint handler on versioned router, implement background task logic with gate mode resolution, error handling, and cleanup (modify)
- `server/models.py` -- Add `GenerateRequest` and `GenerateResponse` Pydantic models (modify)
- `tests/unit/test_generate_endpoint.py` -- Unit tests for endpoint handler, request validation, task creation, gate mode resolution (create)
- `tests/e2e/test_generate_async.py` -- E2E test for async generation with skip_hitl (create)
