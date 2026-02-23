---
id: "17.2"
epic: 17
title: "Low-Traction Pattern Detection in Insights"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["15.5", "15.2"]
---

# Story 17.2 — Low-Traction Pattern Detection in Insights

## User Story
As a user, I want the system to flag when I am repeatedly applying to similar roles with low traction, based on role archetype and seniority patterns in my rejection history, so that I can adjust my targeting strategy or improve my atom coverage for specific archetypes.

## Technical Context

Story 15.5 implements the `insights` CLI command with analytics queries (company history, atom usage, archetype distribution, lint trends). Story 15.2 implements `update-status` with status history tracking. This story adds a `low_traction_patterns(conn)` function to `pipeline/insights.py` that identifies archetype+seniority combinations where applications are being submitted without progressing beyond `applied`.

### Analysis Approach

The low-traction detection joins `applications` with `application_analysis` to group by `role_archetype` and `seniority_level`. For each group:

1. Count total applications in the group.
2. Count applications that have progressed beyond `applied` (status in `'interviewing'`, `'offer'`).
3. If total >= 3 and progressed == 0, flag as low traction.

This analysis only runs when sufficient outcome data exists — specifically, when at least 3 applications in a given archetype+seniority group have reached a terminal or advanced status (anything beyond `captured` or `drafted`). Groups where all applications are still in `captured` or `drafted` are excluded since they represent active pipeline rather than completed outcomes.

### Key References

- `pipeline/insights.py` — Analytics module (Story 15.5 creates this).
- `pipeline/cli.py` — `insights_cli` entry point (Story 15.5 adds this).
- `db/migrations/005_phase2_tables.sql` — `application_analysis` table with `role_archetype`, `seniority_level` columns.
- `db/migrations/011_expand_application_status.sql` — Expanded status CHECK constraint including `interviewing`.
- PRD FR-19 — Low-Traction Pattern Detection specification.

### Implementation Notes

- The `low_traction_patterns` function returns a list of dicts, each with: `role_archetype`, `seniority_level`, `total_applications`, `progressed_count`, and a human-readable `warning` message.
- The warning message follows the PRD format: "Low traction detected: {N} applications to {archetype}/{seniority} roles with no interviews. Consider reviewing your atom coverage for this archetype or adjusting your targeting."
- The function is called from `insights_cli` and its output is appended to the insights report.
- When no low-traction patterns are found, no warning is displayed (silent success).
- When insufficient data exists (fewer than 3 terminal/advanced-status apps in any group), no analysis is attempted and a note is printed: "Insufficient outcome data for traction analysis (need 3+ completed applications per archetype/seniority group)."

## Acceptance Criteria

### AC1: Low Traction Detected
- **Given** the database contains 4 applications with `role_archetype = 'backend_engineer'` and `seniority_level = 'senior'`, all with status `rejected` (none progressed to `interviewing` or `offer`)
- **When** `low_traction_patterns(conn)` is called
- **Then** a pattern is returned with `role_archetype = 'backend_engineer'`, `seniority_level = 'senior'`, `total_applications = 4`, `progressed_count = 0`
- **And** the warning message matches the PRD format

### AC2: No Low Traction When Applications Progress
- **Given** the database contains 5 applications with `role_archetype = 'frontend_engineer'` and `seniority_level = 'mid'`, where 2 have status `interviewing`
- **When** `low_traction_patterns(conn)` is called
- **Then** no pattern is returned for that archetype/seniority group

### AC3: Insufficient Data Excluded
- **Given** the database contains 2 applications with `role_archetype = 'data_scientist'` and `seniority_level = 'senior'`, both with status `rejected`
- **When** `low_traction_patterns(conn)` is called
- **Then** no pattern is returned for that group (fewer than 3 applications)

### AC4: Multiple Groups Detected
- **Given** the database contains:
  - 3 applications for `backend_engineer/senior`, all `rejected`
  - 4 applications for `devops/mid`, all `applied` (none progressed)
  - 5 applications for `frontend_engineer/senior`, 2 with `interviewing`
- **When** `low_traction_patterns(conn)` is called
- **Then** two patterns are returned: `backend_engineer/senior` and `devops/mid`
- **And** `frontend_engineer/senior` is not flagged

### AC5: In-Progress Applications Excluded from Analysis
- **Given** applications with status `captured` or `drafted` in a group
- **When** `low_traction_patterns(conn)` is called
- **Then** those applications are not counted toward the 3-application minimum (only applications with status `applied`, `interviewing`, `rejected`, or `offer` are counted)

### AC6: Insights CLI Displays Low-Traction Warnings
- **Given** low-traction patterns exist in the database
- **When** I run the `insights` CLI command
- **Then** the low-traction warnings are displayed after the other insights sections

### AC7: No Output When No Patterns
- **Given** no archetype/seniority group meets the low-traction criteria
- **When** `low_traction_patterns(conn)` is called
- **Then** an empty list is returned and no warning is printed by the CLI

## Test Definition

### Unit Tests
- `test_low_traction_detected` — Seed DB with 4 `rejected` applications in same archetype/seniority group, verify pattern detected with correct counts.
- `test_no_traction_when_progressed` — Seed DB with 5 applications where 2 have `interviewing` status, verify no pattern for that group.
- `test_insufficient_data_excluded` — Seed DB with 2 applications in a group, verify no pattern returned.
- `test_multiple_groups_detected` — Seed DB with multiple archetype/seniority groups, some low-traction and some not, verify correct groups flagged.
- `test_in_progress_apps_excluded` — Seed DB with applications in `captured`/`drafted` status, verify they are not counted.
- `test_empty_database` — Call `low_traction_patterns` on empty DB, verify empty list returned.
- `test_warning_message_format` — Verify the warning string matches the PRD-specified format.
- `test_mixed_statuses_in_group` — Seed a group with `applied` + `rejected` (none progressed), verify flagged. Add one `interviewing`, verify no longer flagged.

## Files to Create/Modify
- `pipeline/insights.py` — Add `low_traction_patterns(conn)` function; integrate into `format_insights_report` output (modify)
- `pipeline/cli.py` — Ensure `insights_cli` calls and displays low-traction results (modify)
- `tests/unit/test_insights.py` — Add unit tests for low-traction detection (modify)
