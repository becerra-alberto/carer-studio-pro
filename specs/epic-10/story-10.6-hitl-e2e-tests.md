---
id: "10.6"
epic: 10
title: "HITL E2E Tests"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: large
depends_on: ["10.2", "10.3", "10.4", "10.5"]
---

# Story 10.6 — HITL E2E Tests

## User Story
As a developer, I want a comprehensive end-to-end test suite for the HITL checkpoint-resume flow so that I can verify the full pipeline round-trip (generate, gate pause, gate approval, pipeline resume, PDF delivery) works correctly through the REST API before building the GUI Pipeline view.

## Technical Context

This story creates a full e2e test suite that exercises the HITL checkpoint-resume system through the FastAPI server. Tests run against a real FastAPI subprocess with `CAREER_TEST_MODE=1` and `CAREER_DB_PATH` set to a temp database. All LLM calls (`claude -p`) are mocked via the test shim in `/tests/fixtures/`.

### E2E Port

All tests in this suite use port **18106** to avoid conflicting with the dev server (8099) or other test suites (18101-18105).

### Test Infrastructure

**Server subprocess:** Tests launch a FastAPI server as a subprocess (same pattern as existing e2e tests in `tests/e2e/test_phase1_api.py`). The server starts with migrations applied to a fresh temp DB.

**Gate state seeding helpers:** `tests/e2e/helpers/gate_seeds.py` provides helpers to:
- Create an application with a confirmed analysis (prerequisite for generation).
- Seed atoms into the database with review_status='accepted' (prerequisite for retrieval).
- Wait for a gate to be reached (poll `GET /api/v1/runs/{run_id}/pending-gate` with retry).
- Approve/reject/modify a gate via `POST /api/v1/runs/{run_id}/approve-gate`.

```python
# tests/e2e/helpers/gate_seeds.py

import httpx
import time

def create_test_application(client: httpx.Client, base_url: str) -> str:
    """Create an application via POST /capture, return application_id."""
    ...

def confirm_analysis(client: httpx.Client, base_url: str, app_id: str) -> None:
    """Trigger analysis and auto-confirm it for the test application."""
    ...

def seed_accepted_atoms(db_path: str, n: int = 15) -> list[str]:
    """Insert n accepted atoms with diverse types into the temp DB."""
    ...

def wait_for_gate(
    client: httpx.Client,
    base_url: str,
    run_id: str,
    expected_gate: str,
    timeout: float = 30.0,
    poll_interval: float = 0.5,
) -> dict:
    """Poll pending-gate endpoint until the expected gate is reached."""
    ...

def approve_gate(
    client: httpx.Client,
    base_url: str,
    run_id: str,
    gate_name: str,
    *,
    action: str = "approve",
    actor: str = "user",
    modifications: dict | None = None,
) -> dict:
    """Submit a gate approval/rejection/modification."""
    ...
```

**SSE test client:** Reuses the `tests/e2e/helpers/sse_client.py` async helper created in Story 6.4 for verifying SSE events.

### LLM Mocking

The e2e tests set `CAREER_TEST_MODE=1` which activates the LLM test shim. The shim returns pre-defined JSON responses for analyzer, composer, quality evaluator, and enricher prompts. This ensures deterministic pipeline behavior without real API calls.

For the generation pipeline, the mocked LLM returns:
- Analysis: valid `ApplicationAnalysis` JSON.
- Resume composition: valid resume JSON with experiences and bullets.
- Cover letter composition: valid cover letter JSON.
- Quality evaluation: a passing quality result (or configurable failing result for repair tests).

### Test Scenarios

The test file is structured as a class or module with shared setup (server launch, DB seed, atom creation) and individual test methods for each scenario.

**Shared setup:**
1. Launch FastAPI server subprocess on port 18106 with temp DB.
2. Apply migrations.
3. Create a test application via `POST /api/v1/capture`.
4. Trigger and confirm analysis.
5. Seed 15 accepted atoms into the DB.

### Timeout and Reliability

All gate-polling operations use a 30-second timeout with 500ms polling interval. If a gate is not reached within the timeout, the test fails with a descriptive message indicating which gate was expected. This prevents tests from hanging indefinitely on pipeline bugs.

The server subprocess is given 5 seconds to start up, verified by polling `GET /api/v1/status`.

## Acceptance Criteria

### AC1: Full skip-HITL pipeline via REST
- **Given** a test application with confirmed analysis and seeded atoms
- **When** `POST /api/v1/applications/{id}/generate` is called with `skip_hitl=true`
- **Then** the task completes within 60 seconds, the run has `status='success'`, and PDFs exist in the delivery directory

### AC2: Gate A round-trip
- **Given** a test application with unconfirmed (draft) analysis
- **When** generate is triggered with `skip_hitl=false`
- **Then** the pending-gate endpoint returns Gate A state, approving it confirms the analysis and the pipeline continues past Gate A

### AC3: Gate B round-trip
- **Given** the pipeline has passed Gate A
- **When** Gate B is reached
- **Then** the pending-gate endpoint returns Gate B state with ranked atoms and coverage, approving it resumes the pipeline to composition

### AC4: Gate C round-trip
- **Given** the pipeline has passed Gates A and B
- **When** Gate C is reached
- **Then** the pending-gate endpoint returns Gate C state with resume/cover letter JSON, lint result, and quality result, approving it proceeds to rendering and delivery

### AC5: Gate C rejection
- **Given** the pipeline has passed Gates A and B and is paused at Gate C
- **When** Gate C is rejected via `action: "reject"`
- **Then** the run is marked `status='rejected'` and the task completes

### AC6: Gate B with atom modifications
- **Given** the pipeline is paused at Gate B with 12 ranked atoms
- **When** Gate B is approved with `action: "modify"` and `modifications` containing a reordered/reduced atom list
- **Then** the pipeline resumes with the modified atom set and composition uses the modified selection

### AC7: SSE events for gate progression
- **Given** an SSE client connected to `/api/v1/events/stream`
- **When** a generation is triggered and gates are approved
- **Then** the SSE client receives `run.stage_entered`, `run.gate_reached`, and `run.completed` events in order

### AC8: Concurrent runs
- **Given** two test applications with confirmed analyses
- **When** generate is triggered for both simultaneously
- **Then** both runs proceed independently, each reaching and passing through their gates without interference

## Test Definition

### Unit Tests
- No unit tests in this story -- this is purely an e2e test suite.

### Integration/E2E Tests

All tests in `tests/e2e/test_hitl_e2e.py`:

- `test_full_pipeline_skip_hitl` -- Trigger generate with `skip_hitl=true`. Poll task until completed. Verify `runs.status='success'`. Verify delivery directory contains resume.pdf and cover_letter.pdf.

- `test_gate_a_round_trip` -- Create application without confirming analysis. Trigger generate with `skip_hitl=false`. Poll pending-gate until Gate A appears. Verify Gate A state contains analysis fields. Approve Gate A. Poll pending-gate until Gate B appears (confirming Gate A passed). Approve remaining gates with skip or approval.

- `test_gate_b_round_trip` -- Trigger generate (analysis pre-confirmed). Approve Gate A if needed. Poll pending-gate until Gate B appears. Verify Gate B state contains `ranked_atoms` list with at least 1 atom. Approve Gate B. Poll pending-gate until Gate C appears. Approve Gate C. Verify run completes.

- `test_gate_c_round_trip` -- Trigger generate. Approve Gates A and B. Poll pending-gate until Gate C appears. Verify Gate C state contains `resume_json`, `cover_letter_json`, `lint_result`. Approve Gate C. Verify task completes with `status='completed'`. Verify PDFs delivered.

- `test_gate_c_rejection` -- Trigger generate. Approve Gates A and B. Poll pending-gate until Gate C. Reject Gate C with `action: "reject"`. Verify `runs.status='rejected'`. Verify task `status='completed'` (task succeeded; user rejected).

- `test_gate_b_modification` -- Trigger generate. Approve Gate A. Poll pending-gate until Gate B. Read the ranked atoms from Gate B state. Remove 2 atoms and reorder. Approve Gate B with `action: "modify"` and modifications. Approve Gate C. Verify run completes. Verify `run_selections` table has the modified atom count.

- `test_sse_gate_events` -- Connect SSE test client. Trigger generate. Approve gates. Collect SSE events during the run. Verify at least one `run.gate_reached` event was received. Verify `run.completed` event was received.

- `test_concurrent_runs` -- Create two test applications. Trigger generate for both. Approve gates for both (interleaved). Verify both runs complete independently with `status='success'`.

All tests use `tests/e2e/helpers/gate_seeds.py` for setup and gate interaction.

## Files to Create/Modify
- `tests/e2e/test_hitl_e2e.py` -- Full e2e test suite for HITL checkpoint-resume flow (create)
- `tests/e2e/helpers/gate_seeds.py` -- Gate state seeding and interaction helpers: `create_test_application`, `confirm_analysis`, `seed_accepted_atoms`, `wait_for_gate`, `approve_gate` (create)
