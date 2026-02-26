---
id: "10.2"
epic: 10
title: "Pipeline Gate Modes"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: critical
estimation: xlarge
depends_on: ["6.4", "6.6"]
---

# Story 10.2 — Pipeline Gate Modes

## User Story
As a pipeline developer, I want the generation pipeline to support three gate resolution modes (stdin, REST, skip) so that the same pipeline code can serve CLI users via readline, GUI users via checkpoint-resume REST endpoints, and CI/test runs via auto-approve -- without maintaining separate pipeline implementations.

## Technical Context

The generation pipeline in `pipeline/generate.py` currently supports two behaviors at HITL gates: interactive (`inp.readline()` blocking) and skip (`skip_hitl=True` auto-approve). This story adds a third mode -- REST checkpoint-resume -- and formalizes all three as a `gate_mode` parameter.

### Gate Mode Parameter

Add a `gate_mode` parameter to `run_generation_pipeline()`:

```python
from typing import Literal

GateMode = Literal["stdin", "rest", "skip"]

def run_generation_pipeline(
    conn: sqlite3.Connection,
    application_id: str,
    *,
    gate_mode: GateMode = "stdin",
    skip_hitl: bool = False,       # preserved as sugar: skip_hitl=True sets gate_mode="skip"
    ...
) -> dict[str, Any]:
```

Resolution at the top of the function:
```python
if skip_hitl:
    gate_mode = "skip"
```

This preserves backward compatibility: all existing callers that pass `skip_hitl=True` continue to work unchanged. The `gate_mode` parameter is the canonical control; `skip_hitl` is sugar.

### REST Mode: Threading.Event Per Run

For REST mode, each active run gets a `threading.Event` stored in a module-level dictionary:

```python
# pipeline/generate.py (module level)
_gate_events: dict[str, threading.Event] = {}

def get_gate_event(run_id: str) -> threading.Event:
    """Get or create the gate event for a run. Thread-safe."""
    if run_id not in _gate_events:
        _gate_events[run_id] = threading.Event()
    return _gate_events[run_id]

def signal_gate(run_id: str) -> None:
    """Signal the gate event for a run (called by approval endpoint)."""
    event = _gate_events.get(run_id)
    if event is not None:
        event.set()

def cleanup_gate_event(run_id: str) -> None:
    """Remove the gate event for a completed/failed run."""
    _gate_events.pop(run_id, None)
```

The pipeline's gate function calls `event.wait()` after serializing state. The approval endpoint (Story 10.4) calls `signal_gate(run_id)` after updating `run_gate_state`.

### Gate Branching Pattern

Each gate function (`_gate_b`, `display_analysis`, `display_generation_review`) gains a branch per mode:

```python
if gate_mode == "rest":
    # 1. Serialize gate state
    state = serialize_gate_state(...)
    # 2. Write to run_gate_state table
    write_gate_state(conn, run_id, gate_name, state)
    # 3. Publish SSE event
    publish_event("run.gate_reached", {"run_id": run_id, "gate": gate_name})
    # 4. Block until approval
    event = get_gate_event(run_id)
    event.clear()
    event.wait()
    # 5. Read resolution from DB
    row = read_gate_state(conn, run_id, gate_name)
    if row["status"] == "rejected":
        raise GateRejectedError(gate_name)
    modifications = json.loads(row["user_modifications"]) if row["user_modifications"] else None
    return apply_modifications(original_state, modifications)
elif gate_mode == "stdin":
    # existing readline logic (unchanged)
elif gate_mode == "skip":
    # existing skip_hitl logic (unchanged)
```

### GateRejectedError

New exception raised when a gate is rejected in REST mode:

```python
class GateRejectedError(Exception):
    """Raised when a HITL gate is rejected via REST approval."""
    def __init__(self, gate_name: str):
        self.gate_name = gate_name
        super().__init__(f"Gate {gate_name} was rejected")
```

When `GateRejectedError` is caught by the pipeline's top-level handler, the run is marked as `status='rejected'` (not `'failed'` -- rejection is a deliberate user action, not an error).

### Gate State Serialization

Create `pipeline/gate_state.py` with serialization/deserialization helpers for each gate's state:

**Gate A state:**
```json
{
  "application_id": "uuid",
  "analysis": { "role_archetype": "...", "seniority_level": "...", "rubric": {...}, "must_haves": [...], "nice_to_haves": [...], "keywords": [...], "company_context": "...", "role_summary": "..." },
  "rubric_weights": { "keyword_coverage": 0.3, "domain_fit": 0.25, "impact": 0.25, "leadership": 0.2 },
  "dealbreakers": ["...", "..."]
}
```
The `dealbreakers` field is included only when the analysis contains it (Decision 14: advisory, not blocking). When absent, the key is omitted entirely from the serialized state.

**Gate B state:**
```json
{
  "application_id": "uuid",
  "analysis": { "..." },
  "ranked_atoms": [
    {
      "atom_id": "uuid",
      "text_canonical": "...",
      "atom_type": "...",
      "retrieval_score": 0.85,
      "enrichment_version": 2,
      "enriched_text": "...",
      "scores": { "technical_depth": 4.2, "..." },
      "covers": ["Python", "distributed systems"]
    }
  ],
  "coverage_summary": {
    "must_have_covered": ["Python", "AWS"],
    "must_have_uncovered": ["Kubernetes"],
    "nice_to_have_covered": ["React"]
  },
  "recommended_count": 12
}
```

**Gate C state:**
```json
{
  "application_id": "uuid",
  "run_id": "uuid",
  "resume_json": { "..." },
  "cover_letter_json": { "..." },
  "lint_result": { "..." },
  "quality_result": {
    "bullet_scores": ["..."],
    "failing_ratio": 0.15,
    "passed": true,
    "repairs": [
      {
        "location": "experience[0].bullets[2]",
        "original_text": "...",
        "repaired_text": "...",
        "repair_reason": "...",
        "repaired": true
      }
    ]
  },
  "selected_atom_ids": ["uuid", "..."],
  "preview_html": { "resume": "<html>...", "cover_letter": "<html>..." }
}
```

### Gate State DB Operations

`pipeline/gate_state.py` also provides read/write helpers:

```python
def write_gate_state(conn, run_id, gate_name, state: dict) -> None:
    """INSERT a pending gate state row into run_gate_state."""

def read_gate_state(conn, run_id, gate_name) -> dict | None:
    """Read the gate state row. Returns dict with status, serialized_state, user_modifications, actor, resolved_at."""

def approve_gate(conn, run_id, gate_name, actor, modifications=None) -> None:
    """Update gate state to approved/modified, set resolved_at and actor."""

def reject_gate(conn, run_id, gate_name, actor) -> None:
    """Update gate state to rejected, set resolved_at and actor."""
```

### Event Lifecycle

The `threading.Event` per run is:
1. Created when `gate_mode="rest"` and the run starts (lazy -- created on first gate reach).
2. Cleared (`event.clear()`) before each gate wait.
3. Set (`event.set()`) by the approval endpoint.
4. Cleaned up (`cleanup_gate_event(run_id)`) when the run completes, fails, or is rejected.

### Existing Behavior Preservation

- All existing tests that use `skip_hitl=True` continue to pass unchanged.
- All existing tests that use `input_fn`/`output_fn` with StringIO continue to pass unchanged.
- The `input_fn` and `output_fn` parameters remain on the function signature for `gate_mode="stdin"`.

### Dependencies

- **Story 6.4 (SSE Event Bus):** REST mode calls `publish_event("run.gate_reached", ...)` which requires the SSE bus.
- **Story 6.6 (Migrations):** REST mode writes to `run_gate_state` table (migration 017).

## Acceptance Criteria

### AC1: gate_mode parameter accepted
- **Given** `run_generation_pipeline()` is called with `gate_mode="skip"`
- **When** the pipeline reaches Gate B
- **Then** Gate B is auto-approved without any IO or DB gate state write (same as `skip_hitl=True`)

### AC2: skip_hitl sugar preserved
- **Given** `run_generation_pipeline()` is called with `skip_hitl=True` (no `gate_mode` argument)
- **When** the pipeline executes
- **Then** the effective `gate_mode` is `"skip"` and all gates are auto-approved

### AC3: stdin mode unchanged
- **Given** `run_generation_pipeline()` is called with `gate_mode="stdin"` and `input_fn=StringIO("\\n")`
- **When** the pipeline reaches Gate B
- **Then** it reads from `input_fn` and proceeds on Enter (existing behavior unchanged)

### AC4: REST mode serializes and waits
- **Given** `run_generation_pipeline()` is called with `gate_mode="rest"`
- **When** the pipeline reaches Gate B
- **Then** it writes a row to `run_gate_state` with `gate_name='gate_b'`, `status='pending'`, and serialized state JSON, publishes an SSE `run.gate_reached` event, and blocks on `threading.Event.wait()`

### AC5: Gate approval resumes pipeline
- **Given** the pipeline is blocked at Gate B in REST mode
- **When** `signal_gate(run_id)` is called (simulating the approval endpoint)
- **Then** the pipeline resumes, reads the gate resolution from `run_gate_state`, and continues to composition

### AC6: Gate rejection raises GateRejectedError
- **Given** the pipeline is blocked at Gate C in REST mode
- **When** the gate is rejected (status set to `'rejected'` in DB) and the event is signaled
- **Then** the pipeline raises `GateRejectedError("gate_c")` and the run is marked `status='rejected'`

### AC7: Gate modification applies changes
- **Given** the pipeline is blocked at Gate B in REST mode
- **When** the gate is approved with `user_modifications` containing a reordered atom list
- **Then** the pipeline resumes with the modified atom list applied

### AC8: Gate state serialization roundtrip
- **Given** a Gate B state dict with ranked atoms, coverage summary, and recommended count
- **When** it is serialized to JSON and deserialized back
- **Then** the deserialized state matches the original state exactly

### AC9: Event lifecycle cleanup
- **Given** a run completes (success or failure) in REST mode
- **When** `cleanup_gate_event(run_id)` is called
- **Then** the run's `threading.Event` is removed from `_gate_events` and subsequent `get_gate_event(run_id)` creates a new event

### AC10: Gate A dealbreakers conditional inclusion
- **Given** an analysis dict with a `dealbreakers` list
- **When** Gate A state is serialized
- **Then** the `dealbreakers` key is present in the serialized state

### AC11: Gate A dealbreakers omitted when absent
- **Given** an analysis dict without a `dealbreakers` key
- **When** Gate A state is serialized
- **Then** the `dealbreakers` key is not present in the serialized state

## Test Definition

### Unit Tests
- `test_gate_mode_skip_auto_approves` -- Pipeline with `gate_mode="skip"` runs through all gates without readline or DB gate state writes.
- `test_skip_hitl_sets_gate_mode_skip` -- Pipeline with `skip_hitl=True` resolves to `gate_mode="skip"`.
- `test_gate_mode_stdin_reads_input` -- Pipeline with `gate_mode="stdin"` and `input_fn=StringIO("\\n")` reads from input at Gate B.
- `test_gate_mode_rest_writes_gate_state` -- Pipeline with `gate_mode="rest"` writes a `run_gate_state` row with `status='pending'` at Gate B.
- `test_gate_mode_rest_publishes_sse` -- Pipeline with `gate_mode="rest"` calls `publish_event("run.gate_reached", ...)` when reaching a gate.
- `test_gate_mode_rest_blocks_on_event` -- Pipeline with `gate_mode="rest"` blocks on `threading.Event.wait()` at a gate (verified by timeout in a separate thread).
- `test_gate_approval_signals_resume` -- After writing gate state and signaling the event, the pipeline resumes.
- `test_gate_rejection_raises_error` -- Gate rejected in DB + event signaled raises `GateRejectedError`.
- `test_gate_modification_applied` -- Gate approved with modifications in DB; pipeline uses modified state.
- `test_gate_a_serialization_roundtrip` -- Serialize and deserialize Gate A state; verify equality.
- `test_gate_b_serialization_roundtrip` -- Serialize and deserialize Gate B state; verify equality.
- `test_gate_c_serialization_roundtrip` -- Serialize and deserialize Gate C state; verify equality.
- `test_gate_a_dealbreakers_present` -- Serialize Gate A with dealbreakers; key present in output.
- `test_gate_a_dealbreakers_absent` -- Serialize Gate A without dealbreakers; key absent in output.
- `test_gate_event_lifecycle` -- Create, clear, set, cleanup a gate event; verify state at each step.
- `test_cleanup_gate_event_idempotent` -- Calling `cleanup_gate_event` twice does not raise.
- `test_gate_rejected_error_attributes` -- `GateRejectedError("gate_c")` has `gate_name` attribute.
- `test_write_gate_state_unique_constraint` -- Writing two gate states for the same run_id + gate_name raises IntegrityError.

### Integration/E2E Tests
- Covered by Story 10.6 (HITL E2E Tests) which exercises all three gate modes end-to-end via the server. E2E port: 18106.

## Files to Create/Modify
- `pipeline/generate.py` -- Add `gate_mode` parameter, add REST branching to `_gate_b` and gate C logic, import gate_state helpers and SSE publish, add `_gate_events` dict and helper functions, handle `GateRejectedError` in top-level exception handler (modify)
- `pipeline/gate_state.py` -- Create serialization/deserialization functions for each gate, DB read/write helpers (`write_gate_state`, `read_gate_state`, `approve_gate`, `reject_gate`), `GateRejectedError` exception class (create)
- `pipeline/hitl.py` -- Add `gate_mode` parameter to `display_analysis` and `display_generation_review`, add REST branching alongside existing stdin/skip logic (modify)
- `tests/unit/test_gate_modes.py` -- Unit tests for gate mode branching, serialization, event lifecycle, error handling (create)
