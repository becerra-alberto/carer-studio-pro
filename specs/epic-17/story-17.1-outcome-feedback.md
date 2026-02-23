---
id: "17.1"
epic: 17
title: "Application Outcome Recording + Feedback Capture"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["15.2", "13.3"]
---

# Story 17.1 — Application Outcome Recording + Feedback Capture

## User Story
As a user, I want to record qualitative feedback against an application (recruiter screen booked, rejected with specific feedback, etc.) linked to the application record and the atoms used, so that I can build an actionable history of why applications succeeded or failed.

## Technical Context

Story 15.2 implements the `update-status` CLI command with `--note` support and `application_status_history` tracking. Story 13.3 creates the `application_feedback` table via migration `013_cache_and_feedback.sql`. This story extends `update-status` to accept `--feedback` and `--feedback-source` flags, writing recruiter/interviewer feedback into the `application_feedback` table alongside the status transition.

### `application_feedback` Table (from migration 013)

```sql
CREATE TABLE IF NOT EXISTS application_feedback (
    feedback_id     TEXT PRIMARY KEY,
    application_id  TEXT NOT NULL REFERENCES applications(application_id),
    feedback_text   TEXT NOT NULL,
    feedback_source TEXT NOT NULL DEFAULT 'other'
                        CHECK (feedback_source IN (
                            'recruiter', 'interviewer', 'rejection_email',
                            'self_assessment', 'other')),
    recorded_at     TEXT NOT NULL
);
```

### Key References

- `pipeline/cli.py` — `update_status_cli` entry point (Story 15.2 adds this).
- `db/migrations/013_cache_and_feedback.sql` — `application_feedback` table schema (Story 13.3).
- `db/migrations/011_expand_application_status.sql` — `application_status_history` table schema (Story 13.1).
- PRD FR-18 — Application Outcome Recording + Feedback Capture specification.

### Implementation Notes

- The `--feedback` flag accepts a free-text string (recruiter/interviewer verbatim or summarized feedback).
- The `--feedback-source` flag is validated against the CHECK constraint: `recruiter`, `interviewer`, `rejection_email`, `self_assessment`, `other`. Defaults to `other` if `--feedback` is provided but `--feedback-source` is omitted.
- When `--feedback` is provided on an `update-status` call, the CLI inserts a record into `application_feedback` within the same transaction as the status update and history record.
- `--feedback` without `--status` is an error — feedback is always recorded in the context of a status transition.
- The feedback record includes a UUID `feedback_id` and the current ISO timestamp as `recorded_at`.

## Acceptance Criteria

### AC1: Feedback Recorded on Status Update
- **Given** an application with `application_id = "app-1"` in status `applied`
- **When** I run `update-status --application-id app-1 --status rejected --feedback "They wanted more cloud-native experience" --feedback-source recruiter`
- **Then** the application status is updated to `rejected`
- **And** a record exists in `application_status_history` with `old_status = 'applied'`, `new_status = 'rejected'`
- **And** a record exists in `application_feedback` with `feedback_text = "They wanted more cloud-native experience"`, `feedback_source = 'recruiter'`, and `application_id = "app-1"`

### AC2: Feedback Source Defaults to 'other'
- **Given** an application with `application_id = "app-2"` in status `interviewing`
- **When** I run `update-status --application-id app-2 --status rejected --feedback "No follow-up after final round"`
- **Then** the `application_feedback` record has `feedback_source = 'other'`

### AC3: Feedback Source Validated
- **Given** an application with `application_id = "app-3"` in status `applied`
- **When** I run `update-status --application-id app-3 --status rejected --feedback "Some feedback" --feedback-source invalid_source`
- **Then** the CLI exits with a non-zero exit code and an error message listing valid feedback sources

### AC4: Feedback Without Status is Rejected
- **Given** the `update-status` CLI
- **When** I run `update-status --application-id app-1 --feedback "Some feedback"` (no `--status` flag)
- **Then** the CLI exits with an error: `--feedback requires --status`

### AC5: Status Update Without Feedback Still Works
- **Given** an application with `application_id = "app-4"` in status `applied`
- **When** I run `update-status --application-id app-4 --status interviewing`
- **Then** the status is updated and history is recorded
- **And** no record is created in `application_feedback`

### AC6: Feedback Queryable by Application
- **Given** multiple feedback records exist for different applications
- **When** I query `SELECT * FROM application_feedback WHERE application_id = 'app-1'`
- **Then** all feedback records for that application are returned with correct `feedback_text`, `feedback_source`, and `recorded_at`

### AC7: Transaction Atomicity
- **Given** an application with `application_id = "app-5"` in status `applied`
- **When** the feedback insertion would fail (e.g., database constraint violation)
- **Then** the status update and history record are also rolled back
- **And** the application remains in status `applied`

## Test Definition

### Unit Tests
- `test_feedback_recorded_on_status_update` — Call `update-status` with `--feedback` and `--feedback-source`, verify a row exists in `application_feedback` with correct values.
- `test_feedback_source_defaults_to_other` — Call `update-status` with `--feedback` but no `--feedback-source`, verify `feedback_source = 'other'`.
- `test_feedback_source_validated` — Call `update-status` with an invalid `--feedback-source`, verify exit code is non-zero and error message lists valid sources.
- `test_feedback_without_status_rejected` — Call `update-status` with `--feedback` but no `--status`, verify error message.
- `test_status_update_without_feedback` — Call `update-status` without `--feedback`, verify no `application_feedback` row is created.
- `test_feedback_has_uuid_and_timestamp` — Verify the `feedback_id` is a valid UUID and `recorded_at` is a valid ISO timestamp.
- `test_multiple_feedback_per_application` — Record feedback on two status transitions for the same application, verify both records exist.
- `test_transaction_atomicity` — Simulate a feedback insertion failure, verify no partial records remain in `application_status_history` or `applications`.

## Files to Create/Modify
- `pipeline/cli.py` — Extend `update_status_cli` with `--feedback` and `--feedback-source` argparse flags; add feedback insertion logic within the status update transaction (modify)
- `tests/unit/test_feedback.py` — Unit tests for feedback recording (create)
