---
id: "3.7"
epic: 3
title: "Implement review_atoms HITL CLI"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["1.1", "1.4"]
---

# Story 3.7 — Implement review_atoms HITL CLI

## User Story
As a job seeker, I want an interactive command-line tool to review, accept, edit, reject, or merge pending career atoms one at a time so that I maintain full control over what enters my canonical atom library, with my progress saved automatically so I can resume anytime.

## Technical Context
The `review_atoms` CLI presents pending atoms (those with `review_status` in `pending`, `near_duplicate`) in a sequential, one-at-a-time interactive flow. For each atom, it displays:

- `text_canonical` (the atom's canonical text)
- `atom_type` (from the atom type enum)
- `domain_tags` and `tool_tags`
- `strength_score`
- Source segment text (the original segment that produced this atom)
- Source provenance: document filename, page number, character offsets

For near-duplicate atoms, the suggested merge target's text is also displayed for comparison.

Available actions per atom:
- **accept** (`a`): Set `review_status="accepted"`
- **edit** (`e`): Inline edit of `text_canonical` (opens in terminal input), then accept
- **reject** (`r`): Set `review_status="rejected"`
- **confidential** (`c`): Set `review_status="accepted"` + `confidential=true` flag
- **merge** (`m`): Pick canonical version from near-duplicate pair, merge evidence_refs, reject the other
- **skip** (`s`): Leave as-is, defer to next session

Progress is persisted after every action — the CLI tracks the last-reviewed atom ID so that restarting resumes from where the user left off, not from the beginning. On startup, the CLI displays the count of pending atoms remaining.

The command supports `--help` and an optional `--db` flag for database path (default `~/Documents/JobApps/pipeline.db`).

## Acceptance Criteria

### AC1: Atom Display Shows Full Context
- **Given** a pending atom with associated segment and artifact records
- **When** the CLI presents the atom for review
- **Then** the display includes text_canonical, atom_type, domain_tags, tool_tags, strength_score, source segment text, source document name, page number, and character offsets

### AC2: All Review Actions Persist Correctly
- **Given** atoms in pending status
- **When** the user performs accept, edit, reject, confidential, and skip actions on separate atoms
- **Then** accepted atoms have `review_status="accepted"`, edited atoms have updated `text_canonical` and `review_status="accepted"`, rejected atoms have `review_status="rejected"`, confidential atoms have `review_status="accepted"` and `confidential=true`, skipped atoms remain unchanged

### AC3: Merge Action for Near-Duplicate Pairs
- **Given** two atoms flagged as `near_duplicate` with `suggested_merge_target` pointing to each other
- **When** the user selects merge and picks atom A as canonical
- **Then** atom A's `evidence_refs` includes refs from both atoms, atom A is set to `review_status="accepted"`, and atom B is set to `review_status="rejected"`

### AC4: Resume from Last Position
- **Given** a session where the user reviewed 10 atoms then quit
- **When** the CLI is restarted
- **Then** it resumes from atom 11, not atom 1, and displays "N atoms remaining for review"

### AC5: CLI Help and Pending Count
- **Given** the `review_atoms` command
- **When** run with `--help`
- **Then** it prints usage information describing all actions and flags; when run normally, it displays the pending atom count before starting the review loop

## Test Definition

### Unit Tests
- `test_display_format_contains_all_fields`: Rendered atom display includes all required fields
- `test_accept_sets_status`: Accept action sets `review_status="accepted"`
- `test_edit_updates_text_and_accepts`: Edit action updates `text_canonical` and sets accepted
- `test_reject_sets_status`: Reject action sets `review_status="rejected"`
- `test_confidential_sets_flag`: Confidential action sets accepted + confidential=true
- `test_skip_leaves_unchanged`: Skip action does not modify the atom
- `test_merge_combines_evidence_refs`: Merge action unions evidence_refs into survivor
- `test_merge_rejects_non_canonical`: Non-canonical atom in merge pair set to rejected
- `test_resume_position_persisted`: After reviewing N atoms, resume offset stored in DB
- `test_resume_skips_already_reviewed`: On restart, already-reviewed atoms are not re-presented
- `test_pending_count_accurate`: Displayed count matches actual pending atoms in DB
- `test_no_pending_atoms_message`: When no atoms pending, displays "No atoms to review" and exits
- `test_help_flag_exits_zero`: `--help` prints usage and exits with code 0

### Integration/E2E Tests (if applicable)
- `test_full_review_session`: Insert 5 pending atoms, simulate accept/reject/skip sequence via mocked stdin, verify DB states match expected outcomes
- `test_near_duplicate_merge_flow`: Insert a near-duplicate pair, simulate merge action, verify evidence merge and status updates
- `test_resume_across_sessions`: Review 2 of 5 atoms, restart CLI, verify it presents atom 3 first

## Files to Create/Modify
- `pipeline/review.py` — Interactive CLI for HITL atom review: display formatting, action handlers, progress persistence, merge logic, resume support (create)
