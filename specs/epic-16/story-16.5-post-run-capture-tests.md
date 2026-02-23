---
id: "16.5"
epic: 16
title: "Post-Run Atom Capture Prompt and Module K Tests"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["16.2", "14.1"]
---

# Story 16.5 — Post-Run Atom Capture Prompt and Module K Tests

## User Story
As a user, after a generation run that leaves must-have requirements uncovered, I want the system to prompt me to add atoms for those gaps so that every application with missing coverage improves the database for the next one, creating a compounding feedback loop.

## Technical Context

After a successful pipeline run in `generate_assets` (`pipeline/generate.py`, line 301), the system has full visibility into which must-haves were covered and which were not. Currently, this information is displayed at Gate C and recorded in the delivery manifest, but no action is taken on the gaps.

This story integrates a post-run atom capture prompt into `generate.py` after Stage 11 (finalize). When uncovered must-haves exist, the system offers to create new atoms on the spot using the same `add_atom` infrastructure from Story 16.2.

### Integration Point

The post-run prompt is inserted after `run_generation_pipeline` completes successfully (after Stage 11, finalize) but before the function returns. The coverage information is already computed at Stage 4 (Gate B) via `coverage_checklist`:

```python
coverage = coverage_checklist(analysis_dict.get("must_haves", []), ranked_atoms)
```

The `coverage` list contains `CoverageItem` objects (from `pipeline/retriever.py`, line 96) with `.must_have` (str) and `.covered` (bool) attributes. The uncovered items are those with `.covered == False`.

### Post-Run Flow

1. Compute uncovered must-haves from the `coverage` list (already available in scope).
2. If none are uncovered, skip silently.
3. If `skip_hitl` is True, skip silently.
4. Display: `"{N} must-haves were uncovered. Would you like to add atoms for them now? [y/N]"`
5. If user enters `y` or `Y`:
   - For each uncovered must-have:
     - Display the must-have text.
     - Prompt: `"Enter atom text for '{must_have}' (or press Enter to skip): "`
     - If text provided: call `add_atom(conn, atom_type='achievement', text=user_text)` with `evidence_refs` extended to include `{"source": "manual_entry", "added_at": "...", "context": "must_have: {must_have_text}"}`.
     - Print: `"Created atom {atom_id} (pending review)"`
   - After iterating all uncovered must-haves, print summary: `"Added {N} atoms. Run review-atoms to accept them."`
6. If user enters `n`, `N`, or empty: skip.

### `add_atom` Extension for Context

The `evidence_refs` for post-run atoms includes an additional `"context"` field linking the atom back to the specific must-have requirement that motivated its creation. This is additive -- `add_atom` from Story 16.2 supports the base case; this story extends the evidence_refs to carry contextual information.

Implementation approach: `add_atom` already creates `evidence_refs` with `[{"source": "manual_entry", "added_at": "..."}]`. The post-run flow either:
- (a) Calls `add_atom` then updates the `evidence_refs` in a second DB write, or
- (b) Passes an optional `context` dict to `add_atom` that gets merged into the evidence entry.

Option (b) is cleaner. Extend `add_atom` with an optional `context: dict | None = None` parameter. If provided, the context is merged into the evidence entry.

### Key References

- `pipeline/generate.py` lines 301-722 -- `run_generation_pipeline`: the orchestrator where the post-run prompt is inserted. Coverage is computed at line 467 (`coverage = coverage_checklist(...)`). The return happens at line 709.
- `pipeline/retriever.py` lines 96-119 -- `CoverageItem` dataclass and `coverage_checklist` function.
- `pipeline/atom_ops.py` -- `add_atom(conn, atom_type, text, role_id, tags)` from Story 16.2.
- `pipeline/hitl.py` lines 437-462 -- `_compute_must_have_coverage` as reference for must-have coverage logic in Gate C.
- `pipeline/cli.py` -- existing CLI entry points.

## Acceptance Criteria

### AC1: Post-Run Prompt Triggered When Must-Haves Uncovered
- **Given** a successful generation run with 2 uncovered must-haves
- **When** the pipeline reaches the post-run stage
- **Then** the prompt displays "2 must-haves were uncovered. Would you like to add atoms for them now? [y/N]"

### AC2: User Accepts and Enters Atom Text
- **Given** the post-run prompt is shown and the user enters `y`
- **When** the system iterates through uncovered must-haves and the user provides text for one and skips another
- **Then** one new atom is created in the DB with `review_status='pending'` and `atom_type='achievement'`, and the skipped must-have produces no atom

### AC3: Evidence Refs Include Must-Have Context
- **Given** an atom created via the post-run prompt for must-have "5+ years Python experience"
- **When** I read the atom's `evidence_refs`
- **Then** the JSON contains `{"source": "manual_entry", "added_at": "...", "context": "must_have: 5+ years Python experience"}`

### AC4: User Declines Prompt
- **Given** the post-run prompt is shown
- **When** the user enters `n` or presses Enter
- **Then** no atoms are created and the pipeline completes normally

### AC5: Prompt Skipped When All Must-Haves Covered
- **Given** a successful generation run with 0 uncovered must-haves
- **When** the pipeline reaches the post-run stage
- **Then** no prompt is displayed

### AC6: Prompt Skipped in `--skip-hitl` Mode
- **Given** `skip_hitl=True`
- **When** the pipeline completes with uncovered must-haves
- **Then** the post-run prompt is not displayed and no atoms are created

### AC7: Summary Printed After Atom Creation
- **Given** the user adds 3 atoms through the post-run prompt
- **When** all prompts are complete
- **Then** the output shows "Added 3 atoms. Run review-atoms to accept them."

### AC8: Created Atoms Appear in Review Queue
- **Given** atoms created via the post-run prompt
- **When** I run `review-atoms`
- **Then** the atoms appear in the review queue with `review_status='pending'`

### AC9: Post-Run Prompt Does Not Affect Run Status
- **Given** a successful pipeline run
- **When** the post-run prompt fails (e.g., keyboard interrupt during atom entry)
- **Then** the run record remains `status='success'` (the post-run prompt is advisory, not transactional)

## Test Definition

### Unit Tests (Post-Run Integration)

- `test_post_run_prompt_uncovered` -- Mock `run_generation_pipeline` internals up through Gate C. Provide coverage with 2 uncovered must-haves. Simulate user input `"y\nAtom text 1\n\n"` (accepts first, skips second). Assert 1 atom created in DB with correct evidence_refs.

- `test_post_run_prompt_all_covered` -- Provide coverage with 0 uncovered must-haves. Assert no prompt output is written and no atoms are created.

- `test_post_run_prompt_skipped_skip_hitl` -- Set `skip_hitl=True`. Provide coverage with uncovered must-haves. Assert no prompt output and no atoms created.

- `test_post_run_prompt_user_declines` -- Provide coverage with uncovered must-haves. Simulate user input `"n\n"`. Assert no atoms created.

- `test_post_run_prompt_empty_input_declines` -- Simulate user input `"\n"` (bare Enter). Assert no atoms created (default is "No").

- `test_post_run_evidence_refs_context` -- Create an atom via post-run flow. Parse `evidence_refs`. Assert `"context"` key is present with the must-have text.

- `test_post_run_prompt_summary` -- Simulate user entering text for 2 of 3 uncovered must-haves. Assert output contains "Added 2 atoms."

- `test_post_run_interrupt_safe` -- Simulate `KeyboardInterrupt` during atom text entry. Assert no atoms from that entry are written but previously entered atoms are preserved.

### Unit Tests (Module K Integration)

- `test_atom_health_with_manual_atoms` -- Create atoms via `add_atom`, some accepted, some pending. Run `atom_health_report`. Assert manual atoms are counted correctly in pending_count and other metrics.

- `test_edit_then_health` -- Create an atom, accept it, then edit it via `edit_atom` (changing text). Run `atom_health_report`. Assert the atom is still counted as accepted with correct updated_at.

- `test_retire_then_health` -- Create and accept an atom. Retire it. Run `atom_health_report`. Assert `retired_count=1` and the atom does not appear in `zero_selection_count`.

- `test_full_lifecycle_add_edit_retire` -- Add an atom via `add_atom`. Accept it via review. Edit it via `edit_atom`. Retire it via `retire_atom`. Assert each step's DB state is correct.

### Integration Tests

- `test_post_run_in_pipeline` -- Run `run_generation_pipeline` with mocked LLM calls and fixture data where one must-have is uncovered. Provide user input that accepts the prompt and enters atom text. Assert the pipeline returns `status='success'` AND a new pending atom exists in the DB.

- `test_retirement_end_to_end` -- Create an atom, accept it, build embeddings, retire it, then run `rank_atoms` and `expand_candidates`. Assert the retired atom is absent from both result sets. Run `atom_health_report` and assert it appears in `retired_count`.

## Files to Create/Modify
- `pipeline/generate.py` -- Add post-run atom capture prompt after Stage 11 finalize (modify)
- `pipeline/atom_ops.py` -- Extend `add_atom` with optional `context` parameter for evidence_refs (modify)
- `tests/unit/test_post_run_capture.py` -- Unit tests for post-run prompt behavior (create)
- `tests/unit/test_atom_ops.py` -- Add Module K integration lifecycle tests (modify)
- `tests/integration/test_module_k.py` -- Integration tests for Module K features (create)
