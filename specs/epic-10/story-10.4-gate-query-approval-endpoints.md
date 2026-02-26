---
id: "10.4"
epic: 10
title: "Gate Query and Approval Endpoints"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: critical
estimation: large
depends_on: ["6.2", "6.6", "10.2"]
---

# Story 10.4 — Gate Query and Approval Endpoints

## User Story
As a GUI developer, I want REST endpoints to query the current pending gate state and submit approvals so that the React Pipeline view can render gate review UIs and drive the checkpoint-resume flow without any terminal interaction.

## Technical Context

Two new endpoints enable the GUI to interact with pipeline HITL gates. These are mounted on the versioned router only (`/api/v1/`) -- there is no compat route needed since the Chrome extension does not use HITL gates.

### Endpoint 1: GET /api/v1/runs/{run_id}/pending-gate

Returns the serialized state of the current pending gate for a run.

**Response (200):**
```json
{
  "run_id": "uuid",
  "gate_name": "gate_b",
  "status": "pending",
  "serialized_state": { "...gate-specific JSON..." },
  "created_at": "2026-02-25T12:00:00Z"
}
```

**Response (404):**
```json
{
  "detail": "No pending gate for run {run_id}"
}
```

The endpoint queries `run_gate_state` for the most recent row where `run_id` matches and `status = 'pending'`. If no such row exists (run is complete, still processing before a gate, or all gates have been resolved), it returns 404.

The `serialized_state` field contains the full gate state JSON as described in Story 10.2 (Gate A, B, or C payloads).

### Endpoint 2: POST /api/v1/runs/{run_id}/approve-gate

Submits an approval, rejection, or modification for a pending gate.

**Request body:**
```json
{
  "gate_name": "gate_b",
  "action": "approve",
  "actor": "user",
  "modifications": null
}
```

**Fields:**
- `gate_name` -- Must be one of `"gate_a"`, `"gate_b"`, `"gate_c"`. Must match the currently pending gate for this run.
- `action` -- One of `"approve"`, `"reject"`, `"modify"`. `"modify"` is an approval with edits.
- `actor` -- Who resolved the gate. Closed enum: `"user"`, `"system"`, `"auto_orchestration"`. The GUI always sends `"user"`. Decision 11: all mutation paths record actor + timestamp.
- `modifications` -- JSON object with gate-specific edits. Required when `action = "modify"`, must be `null` when `action = "approve"` or `"reject"`.

**Action behaviors:**

| Action | DB Status | Pipeline Behavior |
|--------|-----------|-------------------|
| `approve` | `approved` | Pipeline resumes with original state |
| `modify` | `modified` | Pipeline resumes with user modifications applied |
| `reject` | `rejected` | Pipeline raises `GateRejectedError`; run marked `rejected` |

**Gate-specific modifications:**

- **Gate A:** `{"must_haves": [...], "rubric": {...}, "nice_to_haves": [...], "keywords": [...], "role_archetype": "...", "seniority_level": "..."}` -- Any subset of editable analysis fields.
- **Gate B:** `{"ranked_atoms": [{"atom_id": "...", ...}], "recommended_count": 10}` -- Reordered atom list, added/removed atoms, changed count.
- **Gate C:** `{"notes": "..."}` -- Accepted with notes. Rejection at Gate C uses `action: "reject"`.

**Response (200):**
```json
{
  "run_id": "uuid",
  "gate_name": "gate_b",
  "status": "approved",
  "resolved_at": "2026-02-25T12:05:00Z"
}
```

**Error responses:**
- **404:** No pending gate for this run, or no gate with the specified `gate_name`.
- **409:** Gate already resolved (not pending).
- **422:** Invalid `gate_name`, invalid `action`, or `modifications` provided with `action != "modify"`.

### Approval Flow

The endpoint performs these steps atomically:

1. Query `run_gate_state` for the row matching `run_id` + `gate_name`.
2. Validate: row exists, `status = 'pending'`, `gate_name` matches.
3. Update the row:
   - `status` = `'approved'` | `'rejected'` | `'modified'`
   - `user_modifications` = JSON-serialized modifications (or null)
   - `actor` = request actor
   - `resolved_at` = current UTC timestamp
4. Commit the DB transaction.
5. Signal the pipeline to resume: `signal_gate(run_id)` from `pipeline/generate.py`.

Step 5 imports `signal_gate` from `pipeline.generate` (added in Story 10.2). The function calls `threading.Event.set()` on the run's gate event, which unblocks the pipeline thread.

### Rejection at Gate C

Rejection is only meaningful at Gate C (generation review). At Gates A and B, rejection is technically allowed but the expected GUI behavior is to reject at Gate C only. When Gate C is rejected:
- `run_gate_state.status` is set to `'rejected'`.
- The pipeline's `event.wait()` unblocks.
- The pipeline reads `status='rejected'` and raises `GateRejectedError("gate_c")`.
- The top-level handler in `generate.py` catches `GateRejectedError` and updates `runs.status = 'rejected'`.
- A new run must be triggered separately via `POST /api/v1/applications/{id}/generate`.

### Pydantic Models

Add to `server/models.py`:

```python
class PendingGateResponse(BaseModel):
    """Response for GET /runs/{run_id}/pending-gate."""
    run_id: str
    gate_name: str
    status: str  # always "pending"
    serialized_state: dict[str, Any]
    created_at: str

class GateApprovalRequest(BaseModel):
    """Request body for POST /runs/{run_id}/approve-gate."""
    gate_name: str = Field(..., pattern="^gate_[abc]$")
    action: Literal["approve", "reject", "modify"]
    actor: Literal["user", "system", "auto_orchestration"]
    modifications: dict[str, Any] | None = None

class GateApprovalResponse(BaseModel):
    """Response for POST /runs/{run_id}/approve-gate."""
    run_id: str
    gate_name: str
    status: str
    resolved_at: str
```

## Acceptance Criteria

### AC1: Pending gate returns serialized state
- **Given** a run with a pending Gate B in `run_gate_state`
- **When** `GET /api/v1/runs/{run_id}/pending-gate` is called
- **Then** the response is 200 with `gate_name: "gate_b"`, `status: "pending"`, and the full serialized state JSON

### AC2: No pending gate returns 404
- **Given** a run with no pending gates (all resolved or run not yet at a gate)
- **When** `GET /api/v1/runs/{run_id}/pending-gate` is called
- **Then** the response is 404

### AC3: Approve updates gate state and signals pipeline
- **Given** a run blocked at Gate B in REST mode
- **When** `POST /api/v1/runs/{run_id}/approve-gate` is called with `action: "approve"`, `actor: "user"`
- **Then** `run_gate_state.status` is updated to `'approved'`, `actor` is `'user'`, `resolved_at` is set, and `signal_gate(run_id)` is called

### AC4: Reject at Gate C marks run rejected
- **Given** a run blocked at Gate C in REST mode
- **When** `POST /api/v1/runs/{run_id}/approve-gate` is called with `action: "reject"`, `gate_name: "gate_c"`, `actor: "user"`
- **Then** `run_gate_state.status` is `'rejected'`, the pipeline raises `GateRejectedError`, and `runs.status` is updated to `'rejected'`

### AC5: Modify applies user modifications
- **Given** a run blocked at Gate B in REST mode
- **When** `POST /api/v1/runs/{run_id}/approve-gate` is called with `action: "modify"` and `modifications: {"recommended_count": 8}`
- **Then** `run_gate_state.status` is `'modified'`, `user_modifications` is persisted, and the pipeline resumes with the modifications accessible

### AC6: Invalid gate_name returns 422
- **Given** any run
- **When** `POST /api/v1/runs/{run_id}/approve-gate` is called with `gate_name: "gate_d"`
- **Then** the response is 422 with a validation error

### AC7: Invalid action returns 422
- **Given** any run
- **When** `POST /api/v1/runs/{run_id}/approve-gate` is called with `action: "restart"`
- **Then** the response is 422 with a validation error

### AC8: Already resolved gate returns 409
- **Given** a run where Gate B has already been approved
- **When** `POST /api/v1/runs/{run_id}/approve-gate` is called again for Gate B
- **Then** the response is 409 indicating the gate is already resolved

### AC9: Actor is recorded on every resolution
- **Given** Gate B is approved with `actor: "auto_orchestration"`
- **When** the `run_gate_state` row is queried
- **Then** `actor = 'auto_orchestration'` and `resolved_at` is set (Decision 11)

### AC10: Modifications with approve action rejected
- **Given** any pending gate
- **When** `POST /api/v1/runs/{run_id}/approve-gate` is called with `action: "approve"` and `modifications: {"foo": "bar"}`
- **Then** the response is 422 indicating modifications are not allowed with `approve` action

## Test Definition

### Unit Tests
- `test_pending_gate_response_model` -- `PendingGateResponse` validates correctly with all required fields.
- `test_gate_approval_request_valid` -- `GateApprovalRequest` validates with `gate_name="gate_b"`, `action="approve"`, `actor="user"`.
- `test_gate_approval_request_invalid_gate` -- `GateApprovalRequest` rejects `gate_name="gate_d"`.
- `test_gate_approval_request_invalid_action` -- `GateApprovalRequest` rejects `action="restart"`.
- `test_gate_approval_request_invalid_actor` -- `GateApprovalRequest` rejects `actor="bot"`.
- `test_get_pending_gate_returns_state` -- Write a pending gate state row, call GET endpoint via TestClient, verify 200 with correct state.
- `test_get_pending_gate_404_no_pending` -- No pending gate row, call GET endpoint, verify 404.
- `test_approve_gate_updates_db` -- POST approve, verify `run_gate_state.status`, `actor`, `resolved_at` updated.
- `test_approve_gate_signals_pipeline` -- POST approve, verify `signal_gate(run_id)` is called (mock).
- `test_reject_gate_c_updates_status` -- POST reject for gate_c, verify `run_gate_state.status='rejected'`.
- `test_modify_gate_persists_modifications` -- POST modify with modifications, verify `user_modifications` column set.
- `test_already_resolved_gate_409` -- Approve a gate, try approving again, verify 409.
- `test_modifications_with_approve_rejected` -- POST approve with non-null modifications, verify 422.

### Integration/E2E Tests
- Covered by Story 10.6 (HITL E2E Tests), test scenarios 2-6.

## Files to Create/Modify
- `server/main.py` -- Add `GET /api/v1/runs/{run_id}/pending-gate` and `POST /api/v1/runs/{run_id}/approve-gate` endpoint handlers on the versioned router (modify)
- `server/models.py` -- Add `PendingGateResponse`, `GateApprovalRequest`, `GateApprovalResponse` Pydantic models (modify)
- `tests/unit/test_gate_endpoints.py` -- Unit tests for endpoint handlers, request validation, DB state transitions (create)
