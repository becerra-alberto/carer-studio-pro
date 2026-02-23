---
id: "15.7"
epic: 15
title: "Pre-Application Checklist Integrated into generate_assets()"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["16.1"]
---

# Story 15.7 --- Pre-Application Checklist Integrated into generate_assets()

## User Story
As a user, I want a pre-application checklist that warns me before generating assets if my atom database is stale, the review queue is backlogged, the JD is old, or the analysis contains dealbreakers, so that I can make an informed decision about whether to proceed.

## Technical Context

The generation pipeline orchestrator (`pipeline/generate.py`) runs through 11 stages (lines 1--21 docstring). This story inserts a new "Stage 0" before Stage 1 (analysis validation, line 361) that runs diagnostic checks and displays warnings to the user.

The checklist runs inside `run_generation_pipeline()` (`pipeline/generate.py` line 301). It executes after the function has opened the connection and resolved settings, but before Stage 1 retrieves the confirmed analysis. The checklist queries the database directly, since all the needed data is in the `atoms`, `applications`, and `application_analysis` tables.

**Checks (per PRD FR-12):**

1. **Stale database check:** Query `SELECT MAX(COALESCE(updated_at, created_at)) FROM atoms WHERE review_status = 'accepted'`. If the most recent date is older than 60 days from now, warn: "Atom database has not been updated in {N} days. Consider running `ingest-artifacts` or `add-atom`."

2. **Review queue check:** Query `SELECT COUNT(*) FROM atoms WHERE review_status = 'pending'`. If count > 10, warn: "{N} atoms are pending review. Run `review-atoms` to process them."

3. **Stale JD check:** Query `SELECT captured_at FROM applications WHERE application_id = ?`. If `captured_at` is > 14 days ago, warn: "This JD was captured {N} days ago. It may no longer be active."

4. **Dealbreaker check:** Query `application_analysis` for the application. If the analysis contains a `dealbreakers` field (stored in the JSON `rubric` or as a separate column if added by Story 16.1's atom_health infrastructure), warn about unacknowledged dealbreakers. Per PRD OQ-2, the dealbreaker field is deferred; this check is implemented as a hook that activates when the field exists, but does not require it.

All warnings are advisory (non-blocking). After displaying warnings, the user is prompted: "Press Enter to proceed, or 'a' to abort." In `--skip-hitl` mode, the checklist is skipped entirely. A `--skip-checklist` flag is also added to `generate-assets` for explicit bypass.

The checklist implementation belongs in a new function `run_pre_application_checklist(conn, application_id, settings, skip_hitl, skip_checklist, input_fn, output_fn)` inside `pipeline/generate.py` (or a new `pipeline/checklist.py` module to keep `generate.py` focused on orchestration). The function returns a bool: `True` to proceed, `False` to abort.

Story 16.1 creates `pipeline/atom_health.py` with the `atom_health_report(conn)` function. The stale database check and pending review count can delegate to that module's queries for consistency. If Story 16.1 is not yet implemented, the checklist performs the queries directly as a fallback.

### Key References

- `pipeline/generate.py` lines 301--347 -- `run_generation_pipeline()` function signature and Stage 1 start point.
- `pipeline/generate.py` lines 358--403 -- Stage 1: validate confirmed analysis (the checklist runs before this).
- `pipeline/generate.py` lines 226--278 -- `_gate_b()`: reference for HITL prompt pattern with `input_fn`/`output_fn`.
- `db/migrations/001_initial_schema.sql` lines 47--65 -- `atoms` table (`review_status`, `created_at`, `updated_at`).
- `db/migrations/001_initial_schema.sql` lines 79--90 -- `applications` table (`captured_at`).
- `db/migrations/005_phase2_tables.sql` lines 12--30 -- `application_analysis` table.
- `pipeline/config.py` lines 36--89 -- `Settings` dataclass.
- PRD FR-12 -- full specification of the pre-application checklist.
- PRD FR-13 -- `atom-health` report (Story 16.1) with staleness and pending count queries.

## Acceptance Criteria

### AC1: Stale Database Warning
- **Given** all accepted atoms have `updated_at` and `created_at` older than 60 days
- **When** `run_generation_pipeline()` executes with `skip_hitl=False, skip_checklist=False`
- **Then** the output includes a warning: "Atom database has not been updated in {N} days."

### AC2: Review Queue Warning
- **Given** 15 atoms with `review_status = 'pending'`
- **When** the checklist runs
- **Then** the output includes: "15 atoms are pending review. Run `review-atoms` to process them."

### AC3: Stale JD Warning
- **Given** the application's `captured_at` is 21 days ago
- **When** the checklist runs
- **Then** the output includes: "This JD was captured 21 days ago. It may no longer be active."

### AC4: No Warnings When All Checks Pass
- **Given** atoms updated recently, fewer than 10 pending, JD captured 3 days ago
- **When** the checklist runs
- **Then** no warnings are displayed and the pipeline proceeds directly to Stage 1

### AC5: User Can Proceed After Warnings
- **Given** warnings are displayed
- **When** the user presses Enter
- **Then** the pipeline proceeds to Stage 1

### AC6: User Can Abort at Checklist
- **Given** warnings are displayed
- **When** the user types 'a' and presses Enter
- **Then** the pipeline returns with `status = 'aborted'` and the run record is marked aborted

### AC7: `--skip-checklist` Flag Bypasses Checklist
- **Given** conditions that would trigger warnings
- **When** `generate-assets` is run with `--skip-checklist`
- **Then** no checklist is displayed and Stage 1 begins immediately

### AC8: `--skip-hitl` Bypasses Checklist
- **Given** conditions that would trigger warnings
- **When** `generate-assets` is run with `--skip-hitl`
- **Then** the checklist is skipped (same as `--skip-checklist`)

### AC9: Checklist Runs Before Stage 1
- **Given** conditions that trigger warnings and the user aborts at the checklist
- **When** the pipeline returns
- **Then** no run record has been created (the abort happens before `_create_run()`)

### AC10: Multiple Warnings Displayed Together
- **Given** stale database AND 15 pending atoms AND stale JD
- **When** the checklist runs
- **Then** all three warnings are displayed before the proceed/abort prompt

## Test Definition

### Unit Tests (`tests/unit/test_checklist.py` -- create)

- `test_checklist_stale_db_warning` -- Seed atoms with `updated_at` 90 days ago. Call `run_pre_application_checklist()` with a mock `input_fn` that returns `""` (Enter). Assert the output contains the stale database warning. Assert the function returns `True` (proceed).

- `test_checklist_pending_review_warning` -- Seed 15 pending atoms. Call checklist. Assert output contains the pending review warning.

- `test_checklist_stale_jd_warning` -- Seed an application with `captured_at` 21 days ago. Call checklist. Assert output contains the stale JD warning.

- `test_checklist_no_warnings` -- Seed recent atoms, few pending, recent JD. Call checklist. Assert no warnings in output and function returns `True`.

- `test_checklist_user_abort` -- Seed warnings. Provide mock `input_fn` returning `"a"`. Assert function returns `False`.

- `test_checklist_skip_checklist_flag` -- Call with `skip_checklist=True`. Assert no output and function returns `True` immediately.

- `test_checklist_skip_hitl_flag` -- Call with `skip_hitl=True`. Assert checklist is skipped.

- `test_checklist_multiple_warnings` -- Seed all warning conditions. Assert all three warnings appear in the output.

- `test_checklist_before_run_creation` -- Call `run_generation_pipeline()` with checklist conditions triggering abort via mock input. Assert no row exists in the `runs` table.

- `test_generate_assets_skip_checklist_arg` -- Verify that `generate-assets --skip-checklist` is accepted as a valid CLI argument.

## Files to Create/Modify
- `pipeline/checklist.py` -- New module: `run_pre_application_checklist(conn, application_id, settings, skip_hitl, skip_checklist, input_fn, output_fn) -> bool` (create)
- `pipeline/generate.py` -- Insert checklist call before Stage 1 in `run_generation_pipeline()`; add `skip_checklist` parameter (modify)
- `pipeline/cli.py` -- Add `--skip-checklist` argument to `generate_assets` entry point (modify)
- `tests/unit/test_checklist.py` -- Unit tests for pre-application checklist (create)
