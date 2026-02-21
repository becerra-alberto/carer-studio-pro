---
id: "5.2"
epic: 5
title: "Validate review_atoms CLI with simulated stdin: accept, edit, reject, confidential, merge, skip, resume"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
priority: high
estimation: medium
depends_on: ["1.2"]
batch: 3
---

# Story 5.2 — Validate review_atoms CLI with simulated stdin: accept, edit, reject, confidential, merge, skip, resume

## User Story

As a developer validating the Phase 1 pipeline,
I want automated tests that exercise every `review_atoms` interactive action by piping simulated stdin to the review loop,
so that I can verify accept, edit, reject, confidential, merge, skip, and resume behaviors produce the correct database state without manual testing.

## Technical Context

The `pipeline/review.py` module implements an interactive HITL review loop via `run_review(conn, input_fn=, output_fn=)`. The `input_fn` and `output_fn` parameters allow tests to replace `sys.stdin`/`sys.stdout` with `io.StringIO` objects, enabling fully automated testing without subprocess piping.

Key implementation details:

- **Queue order:** `_fetch_pending_atoms(conn)` returns atoms with `review_status='pending'` ordered by `rowid`.
- **Actions:** The loop reads single-character commands from `input_fn`:
  - `a` -- accept: sets `review_status='accepted'`
  - `e` -- edit: prompts for new text on the next line, sets `text_canonical` to the new value and `review_status='accepted'`
  - `r` -- reject: sets `review_status='rejected'`
  - `c` -- confidential: sets `confidential=1` and `review_status='accepted'`
  - `m` -- merge: only offered when `suggested_merge_target` is set; prompts `[1]` (keep current) or `[2]` (keep target); the canonical atom gets merged `evidence_refs`, the other is rejected
  - `s` -- skip: leaves `review_status` unchanged but advances the position pointer
- **Resume:** Progress is tracked in the `_review_meta` table via `last_reviewed_atom_id`. On restart, atoms up to and including that ID are skipped.
- **Graceful exit:** Empty input or `EOFError` ends the session without data corruption.

The `_review_meta` table is created ad-hoc by `_ensure_review_meta()` (not via migrations), as documented in the PRD.

**Key files:**
- `pipeline/review.py` -- the module under test (`run_review`, `action_accept`, `action_edit`, `action_reject`, `action_confidential`, `action_merge`)
- `pipeline/db/migrator.py` -- migration runner (needed to set up test DB schema)
- `db/migrations/001_initial_schema.sql` -- defines `atoms`, `atom_sources`, `segments`, `artifacts` tables
- `tests/unit/test_review_atoms.py` -- the test file to create

**Test setup pattern:** Each test creates a temporary SQLite database, applies migrations, inserts seed atoms (and supporting artifact/segment rows as needed), then calls `run_review()` with a `StringIO` for input and output. After `run_review()` returns, the test queries the database to verify the expected state changes.

## Acceptance Criteria

### AC1: Atoms are presented in queue order (AC-6.1, FR-27)

**Given** a database with 3 atoms having `review_status='pending'` inserted in a known order,
**When** `run_review()` is called with skip actions for all 3 atoms,
**Then** the output displays the atoms in `rowid` order, and the atom IDs appear sequentially in the output stream.

### AC2: Accept sets review_status to accepted (AC-6.2, FR-27)

**Given** a database with a single pending atom,
**When** `run_review()` is called with input `"a\n"`,
**Then** the atom's `review_status` is `'accepted'` in the database after the call returns.

### AC3: Edit updates text and accepts (AC-6.3, FR-27)

**Given** a database with a single pending atom whose `text_canonical` is `"Original text"`,
**When** `run_review()` is called with input `"e\nUpdated text\n"`,
**Then** the atom's `text_canonical` is `"Updated text"` and `review_status` is `'accepted'` in the database.

### AC4: Reject, confidential, and skip produce correct state (AC-6.4, AC-6.5, AC-6.7, FR-27)

**Given** a database with 3 pending atoms,
**When** `run_review()` is called with input `"r\nc\ns\n"` (reject first, confidential second, skip third),
**Then** the first atom has `review_status='rejected'`, the second has `review_status='accepted'` and `confidential=1`, and the third has `review_status='pending'` (unchanged).

### AC5: Merge combines atoms and updates evidence_refs (AC-6.6, FR-28)

**Given** a database with two pending atoms where atom A has `suggested_merge_target` pointing to atom B, and each has distinct `evidence_refs`,
**When** `run_review()` is called with input `"m\n1\n"` (merge, keep current as canonical),
**Then** atom A has `review_status='accepted'` with `evidence_refs` containing the union of both atoms' refs (deduplicated by `segment_id`), and atom B has `review_status='rejected'`.

## Test Definition

### Unit Tests

File: `tests/unit/test_review_atoms.py`

- `test_atoms_presented_in_rowid_order` -- Seeds 3 pending atoms. Calls `run_review()` with `"s\ns\ns\n"` input. Parses the output and asserts atom IDs appear in insertion order. **(AC1)**

- `test_accept_sets_review_status_accepted` -- Seeds 1 pending atom. Calls `run_review()` with `"a\n"`. Queries `atoms` table and asserts `review_status='accepted'`. **(AC2)**

- `test_edit_updates_text_and_accepts` -- Seeds 1 pending atom with known `text_canonical`. Calls `run_review()` with `"e\nNew canonical text\n"`. Asserts `text_canonical` is updated and `review_status='accepted'`. **(AC3)**

- `test_reject_sets_review_status_rejected` -- Seeds 1 pending atom. Calls `run_review()` with `"r\n"`. Asserts `review_status='rejected'`. **(AC4)**

- `test_confidential_sets_flag_and_accepts` -- Seeds 1 pending atom. Calls `run_review()` with `"c\n"`. Asserts `review_status='accepted'` and `confidential=1`. **(AC4)**

- `test_skip_leaves_status_unchanged` -- Seeds 1 pending atom. Calls `run_review()` with `"s\n"`. Asserts `review_status='pending'` (unchanged). **(AC4)**

- `test_merge_keeps_current_as_canonical` -- Seeds 2 atoms (A with `suggested_merge_target` pointing to B). Each has distinct `evidence_refs`. Calls `run_review()` with `"m\n1\n"`. Asserts atom A is accepted with merged refs, atom B is rejected. **(AC5)**

- `test_merge_keeps_target_as_canonical` -- Same setup as above. Calls `run_review()` with `"m\n2\n"`. Asserts atom B is accepted with merged refs, atom A is rejected. **(AC5)**

- `test_resume_skips_already_reviewed_atoms` -- Seeds 3 pending atoms. Calls `run_review()` with `"a\n"` (reviews only the first, then input ends). Verifies `_review_meta` has `last_reviewed_atom_id` set to atom 1. Then calls `run_review()` again with `"a\n"`. Asserts the second call starts from atom 2 (atom 1 is skipped), and atom 2 is now accepted. **(AC1, AC-6.7, FR-29)**

- `test_empty_input_ends_session_gracefully` -- Seeds 1 pending atom. Calls `run_review()` with empty `StringIO("")`. Asserts the function returns without error. Asserts `review_status` remains `'pending'` (no data corruption). **(FR-30)**

## Files to Create/Modify

- `tests/unit/test_review_atoms.py` -- New test file with 10 unit tests validating all `review_atoms` interactive actions, merge behavior, resume capability, and graceful exit (create)
