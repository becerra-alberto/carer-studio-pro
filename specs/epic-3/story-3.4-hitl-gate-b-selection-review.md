---
id: "3.4"
epic: 3
title: "HITL Gate B — Atom Selection Review"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["3.1", "3.2", "3.3", "2.2"]
batch: 4
---

# Story 3.4 — HITL Gate B — Atom Selection Review

## User Story

As a job seeker reviewing automatically selected atoms, I want an interactive terminal gate where I can see the ranked selection, check coverage of must-have requirements, and swap/add/remove atoms before confirming so that the composition step uses exactly the evidence I approve.

## Technical Context

This story extends `pipeline/hitl.py` (new file -- the existing Phase 1 `pipeline/review.py` handles atom review, not selection review). HITL Gate B is the human-in-the-loop checkpoint between retrieval (story 3.1) and composition (Module E, Phase 2 Epic 4).

Gate B presents:
1. A ranked table of selected atoms showing rank position, final score, atom type, and a text preview (first 50 chars of `text_canonical`).
2. The coverage checklist (from story 3.2) showing each must-have as covered or uncovered, with covering atom IDs.
3. An action prompt supporting: `[C]onfirm`, `[S]wap`, `[A]dd`, `[R]emove`, `[A]bort`.

**Display format (from PRD):**
```
=== Atom Selection: [Role Title] at [Company] ===

Selected atoms (ranked):

 #   Score  Type                    Preview
 1   0.94   achievement             Reduced deployment time by 40%...
 2   0.91   project                 Built internal analytics dashboard...
 3   0.88   skill_evidence          Extensive use of dbt, Airflow...
 ...

Coverage checklist:
  [check] Python                 (covered by atoms #3, #7)
  [check] Data pipeline design   (covered by atom #2)
  [x] Stakeholder management (NOT COVERED -- no matching atom found)

[C]onfirm  [S]wap <#> <replacement_rank>  [A]dd <atom_id>  [R]emove <#>  [A]bort >
```

**Action details:**

- **Confirm (`c`):** Writes the current selection to `run_selection` via `save_selection()` (story 3.3). Pipeline proceeds to composition.
- **Swap (`s <position> <replacement_rank>`):** Replaces the atom at `<position>` with the atom ranked at `<replacement_rank>` from the full ranked list (atoms not currently in the selection). Shows a numbered list of the next 10 candidates not in the current selection as swap candidates. After swap, the display refreshes.
- **Add (`a <atom_id>`):** Adds a specific atom by its atom_id to the selection. Validates the atom exists and is eligible (accepted, not confidential). After add, the display refreshes.
- **Remove (`r <position>`):** Removes the atom at `<position>` from the selection. After removal, remaining atoms are renumbered. Display refreshes.
- **Abort (`abort`):** Updates the run status to `'aborted'` via `update_run_status()`. Pipeline halts. No selection is saved.

**`--skip-hitl` bypass:**

When the pipeline runs with `--skip-hitl` (for automated testing or non-interactive mode), Gate B is skipped entirely. The selection from `rank_atoms()` is automatically saved to `run_selection` without user interaction. This is controlled by the caller passing `skip_hitl=True` to the gate function.

**Function signature:**
```python
def gate_b_selection_review(
    conn: sqlite3.Connection,
    run_id: str,
    application_analysis: dict,
    scored_atoms: list[ScoredAtom],
    all_ranked_atoms: list[ScoredAtom],
    *,
    skip_hitl: bool = False,
    input_fn: TextIO | None = None,
    output_fn: TextIO | None = None,
) -> list[ScoredAtom] | None:
    """Present selection for review. Returns confirmed selection or None if aborted."""
```

The function receives both `scored_atoms` (the top-N selection) and `all_ranked_atoms` (the full ranked list, needed for swap candidates). The `input_fn` and `output_fn` parameters follow the pattern established in `pipeline/review.py` for testability.

**Key design decisions:**
- `pipeline/hitl.py` is a new file. It will eventually hold Gate A (JD analysis review, Epic 2), Gate B (this story), and Gate C (generation review, Epic 4). This story only implements Gate B.
- The display uses plain-text formatting with fixed-width columns for terminal readability.
- Coverage checklist uses Unicode check marks in the display but the function itself works with `CoverageItem` dataclass instances.
- After any mutation (swap/add/remove), the coverage checklist is recomputed and the display refreshes.
- The module imports from `pipeline/retriever.py` (for `ScoredAtom`, `coverage_checklist`) and `pipeline/run_manager.py` (for `save_selection`, `update_run_status`).

## Acceptance Criteria

### AC1: Display Format
- **Given** a selection of 5 scored atoms and an application analysis with company "Acme Corp" and role "Senior Engineer"
- **When** Gate B is displayed
- **Then** the output contains the header `=== Atom Selection: Senior Engineer at Acme Corp ===`, a ranked table with columns `#`, `Score`, `Type`, `Preview`, and the coverage checklist

### AC2: Confirm Action
- **Given** Gate B is displayed with 5 selected atoms
- **When** the user enters `c`
- **Then** `save_selection()` is called with the current selection, and the function returns the confirmed list of `ScoredAtom` instances

### AC3: Swap Action
- **Given** Gate B is displayed with atom at position 2 and 15 alternate candidates available
- **When** the user enters `s 2`
- **Then** a numbered list of the next 10 available candidates (not in current selection) is shown, the user selects one, the atom at position 2 is replaced, the display refreshes with updated ranking and coverage

### AC4: Add Action
- **Given** Gate B is displayed and atom `atom-xyz` exists with `review_status='accepted'` and `confidential=0`
- **When** the user enters `a atom-xyz`
- **Then** the atom is added to the selection, the display refreshes showing the new atom and updated coverage

### AC5: Add Invalid Atom
- **Given** an atom_id that does not exist or has `review_status != 'accepted'` or `confidential=1`
- **When** the user enters `a <invalid-atom-id>`
- **Then** an error message is displayed and the selection is unchanged

### AC6: Remove Action
- **Given** Gate B is displayed with 5 atoms
- **When** the user enters `r 3`
- **Then** the atom at position 3 is removed, remaining atoms are renumbered 1-4, coverage is recomputed, display refreshes

### AC7: Abort Action
- **Given** Gate B is displayed with a run in `status='in_progress'`
- **When** the user enters `abort`
- **Then** `update_run_status(conn, run_id, 'aborted')` is called and the function returns `None`

### AC8: Skip HITL
- **Given** `skip_hitl=True` is passed
- **When** `gate_b_selection_review()` is called
- **Then** no terminal output is produced, no user input is awaited, `save_selection()` is called with the original selection, and the function returns the original list

### AC9: Coverage Recomputation After Mutation
- **Given** an uncovered must-have `"Kubernetes"`
- **When** the user adds an atom with `tool_tags=["kubernetes"]`
- **Then** the refreshed coverage checklist shows `"Kubernetes"` as covered

### AC10: Empty Selection Prevention
- **Given** a selection with 1 atom remaining
- **When** the user enters `r 1` (attempting to remove the last atom)
- **Then** an error message is displayed: `"Cannot remove last atom. Use [A]bort to cancel the run."` and the selection is unchanged

## Test Definition

### Unit Tests

File: `tests/unit/test_hitl.py`

- `test_gate_b_display_header` -- Call gate_b with mock atoms and analysis. Assert output contains the formatted header with company and role title. **(AC1)**
- `test_gate_b_display_ranked_table` -- Assert output contains rank numbers, scores (formatted to 2 decimal places), atom types, and preview text (truncated at 50 chars with `...`). **(AC1)**
- `test_gate_b_display_coverage_checklist` -- Assert output contains covered items with check marks and uncovered items with `NOT COVERED` label. **(AC1)**
- `test_gate_b_confirm_saves_selection` -- Provide input `"c\n"`, assert `save_selection()` is called and function returns the selection list. **(AC2)**
- `test_gate_b_swap_replaces_atom` -- Provide input `"s 2\n1\nc\n"` (swap position 2, pick first candidate, then confirm). Assert position 2 now contains the swap candidate. **(AC3)**
- `test_gate_b_add_valid_atom` -- Provide input `"a <valid-atom-id>\nc\n"`. Assert selection now includes the added atom. **(AC4)**
- `test_gate_b_add_invalid_atom_error` -- Provide input `"a nonexistent-id\nc\n"`. Assert error message in output and selection unchanged. **(AC5)**
- `test_gate_b_add_confidential_atom_error` -- Provide input for adding a confidential atom. Assert error message. **(AC5)**
- `test_gate_b_remove_atom` -- Provide input `"r 3\nc\n"`. Assert selection has one fewer atom and remaining are renumbered. **(AC6)**
- `test_gate_b_remove_last_atom_error` -- Selection with 1 atom, provide input `"r 1\nc\n"`. Assert error message and selection unchanged. **(AC10)**
- `test_gate_b_abort` -- Provide input `"abort\n"`. Assert function returns `None` and run status is updated to aborted. **(AC7)**
- `test_gate_b_skip_hitl` -- Call with `skip_hitl=True`. Assert no output produced, save_selection called, returns original selection. **(AC8)**
- `test_gate_b_coverage_recomputed_after_add` -- Add atom covering a previously uncovered must-have. Assert refreshed display shows it as covered. **(AC9)**
- `test_gate_b_coverage_recomputed_after_remove` -- Remove atom that was the sole cover for a must-have. Assert refreshed display shows it as uncovered. **(AC9)**

## Files to Create/Modify

- `pipeline/hitl.py` -- Add `gate_b_selection_review()` function with display formatting, action loop (confirm/swap/add/remove/abort), coverage recomputation, and `--skip-hitl` bypass. Module already created by Story 2.2 with Gate A and generic HITL abstractions (modify)
- `tests/unit/test_hitl.py` -- Add 14 unit tests for Gate B covering display format, all actions, error handling, skip mode, and coverage recomputation. Test file already created by Story 2.2 (modify)
