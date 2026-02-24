---
id: "15.2"
epic: 15
title: "update-status CLI + Status History Tracking"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: medium
depends_on: ["13.1"]
---

# Story 15.2 --- update-status CLI + Status History Tracking

## User Story
As a user, I want to update an application's status with a single command and optional note, and have every transition recorded with a timestamp, so that I can track the progression of each application through my job search pipeline.

## Technical Context

The `applications` table (`db/migrations/001_initial_schema.sql` lines 79--90) stores the current status of each application. After migration 011 (Story 13.1), the status CHECK allows `('captured', 'drafted', 'applied', 'interviewing', 'rejected', 'offer')`. Migration 011 also creates the `application_status_history` table (PRD Section 8, Migration 011) with columns: `history_id`, `application_id`, `old_status`, `new_status`, `changed_at`, `changed_by`, `note`.

This story adds a CLI command that performs two operations in a single transaction:
1. UPDATE `applications.status` to the new value.
2. INSERT a row into `application_status_history` recording the transition.

Status transitions must be validated against a defined state machine (PRD FR-7):

```
captured    -> drafted, rejected
drafted     -> applied, rejected
applied     -> interviewing, rejected, offer
interviewing -> rejected, offer
rejected    -> (terminal)
offer       -> (terminal)
```

Invalid transitions (e.g., `offer -> captured`) are rejected with a clear error message listing the valid outbound transitions from the current status.

The implementation logic belongs in a new `pipeline/status.py` module. The CLI entry point in `pipeline/cli.py` follows the canonical pattern (see lines 25--69 for `ingest_artifacts` as the reference). The module provides:

- `VALID_TRANSITIONS: dict[str, list[str]]` -- the state machine as a dict mapping current status to list of valid next statuses.
- `update_application_status(conn, application_id, new_status, note="") -> dict` -- validates the transition, performs the UPDATE + INSERT in a transaction, returns a summary dict.
- `validate_transition(current_status, new_status) -> bool` -- pure function for transition validation.

The `history_id` uses `uuid.uuid4()`. The `changed_at` uses `datetime.now(timezone.utc).isoformat()`. The `changed_by` defaults to `'user'` for CLI-driven transitions.

### Key References

- `db/migrations/001_initial_schema.sql` lines 79--90 -- `applications` table with status column.
- `db/migrations/011_expand_application_status.sql` -- expanded CHECK constraint and `application_status_history` table (Story 13.1).
- `pipeline/cli.py` lines 25--69 -- canonical CLI entry point pattern.
- `pipeline/cli.py` lines 120--209 -- `analyze_jd` CLI: example of `--application_id` argument and error handling.
- PRD FR-7 -- full specification of `update-status` including valid transitions and error messages.
- PRD DD-5 -- rationale for expanded status CHECK.

## Acceptance Criteria

### AC1: `update-status` CLI Entry Point Exists
- **Given** the pipeline package is installed
- **When** I run `update-status --help`
- **Then** the command prints usage with `--application-id`, `--status`, `--note`, `--db`, and `--debug` options

### AC2: Valid Transition Updates Status
- **Given** an application with `status = 'captured'`
- **When** I run `update-status --application-id <uuid> --status drafted`
- **Then** `applications.status` is updated to `'drafted'`
- **And** a row is inserted into `application_status_history` with `old_status = 'captured'`, `new_status = 'drafted'`, `changed_by = 'user'`

### AC3: Optional Note Recorded
- **Given** an application with `status = 'applied'`
- **When** I run `update-status --application-id <uuid> --status interviewing --note "Phone screen scheduled"`
- **Then** the `application_status_history` row has `note = 'Phone screen scheduled'`

### AC4: Invalid Transition Rejected
- **Given** an application with `status = 'offer'`
- **When** I run `update-status --application-id <uuid> --status captured`
- **Then** the command exits with a non-zero status code
- **And** prints an error message: "Invalid transition: offer -> captured. 'offer' is a terminal status with no outbound transitions."

### AC5: Invalid Transition Lists Valid Options
- **Given** an application with `status = 'applied'`
- **When** I run `update-status --application-id <uuid> --status captured`
- **Then** the error message includes "Valid transitions from 'applied': interviewing, rejected, offer"

### AC6: Non-Existent Application
- **Given** no application with `application_id = 'nonexistent'`
- **When** I run `update-status --application-id nonexistent --status drafted`
- **Then** the command exits with an error: "Application not found: nonexistent"

### AC7: Transaction Atomicity
- **Given** an application with `status = 'captured'`
- **When** the history INSERT fails (e.g., simulated constraint violation)
- **Then** the `applications.status` is NOT updated (both operations roll back)

### AC8: All Transitions Covered
- **Given** applications in each non-terminal status (`captured`, `drafted`, `applied`, `interviewing`)
- **When** I perform each valid transition
- **Then** all succeed and are recorded in history

## Test Definition

### Unit Tests (`tests/unit/test_status.py` -- create)

- `test_valid_transitions_captured` -- Create an application with `status = 'captured'`. Call `update_application_status(conn, app_id, 'drafted')`. Assert `applications.status` is `'drafted'` and a history row exists with correct old/new status.

- `test_valid_transitions_applied_to_interviewing` -- Create an application with `status = 'applied'`. Call `update_application_status(conn, app_id, 'interviewing')`. Assert success and history row.

- `test_valid_transitions_interviewing_to_offer` -- Create an application with `status = 'interviewing'`. Call `update_application_status(conn, app_id, 'offer')`. Assert success.

- `test_invalid_transition_terminal` -- Create an application with `status = 'offer'`. Call `update_application_status(conn, app_id, 'captured')`. Assert raises `ValueError` with message containing "terminal".

- `test_invalid_transition_wrong_direction` -- Create an application with `status = 'drafted'`. Call `update_application_status(conn, app_id, 'captured')`. Assert raises `ValueError` with message listing valid transitions.

- `test_note_recorded` -- Call `update_application_status(conn, app_id, 'drafted', note='Test note')`. Assert the history row has `note = 'Test note'`.

- `test_nonexistent_application` -- Call `update_application_status(conn, 'nonexistent', 'drafted')`. Assert raises `ValueError` with "not found".

- `test_validate_transition_pure_function` -- Call `validate_transition('captured', 'drafted')`. Assert `True`. Call `validate_transition('offer', 'captured')`. Assert `False`.

- `test_all_valid_transitions_exhaustive` -- Iterate through every key in `VALID_TRANSITIONS`. For each, verify that all listed target statuses are accepted and unlisted statuses are rejected.

- `test_update_status_cli_entry_point` -- Verify that `update_status_cli` function exists in `pipeline.cli` and is callable.

## Files to Create/Modify
- `pipeline/status.py` -- New module: `VALID_TRANSITIONS`, `validate_transition()`, `update_application_status()` (create)
- `pipeline/cli.py` -- Add `update_status_cli` entry point (modify)
- `pyproject.toml` -- Add `update-status = "pipeline.cli:update_status_cli"` to `[project.scripts]` (modify)
- `tests/unit/test_status.py` -- Unit tests for status transitions and validation (create)
