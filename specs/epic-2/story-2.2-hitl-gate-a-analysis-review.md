---
id: "2.2"
epic: 2
title: "HITL Gate A --- Analysis Review UI"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["2.1"]
batch: 3
---

# Story 2.2 --- HITL Gate A --- Analysis Review UI

## User Story
As a job seeker, I want to review the extracted JD analysis in the terminal and confirm, edit, or abort before it is used for atom retrieval so that I can correct any LLM misinterpretations and ensure the analysis accurately reflects the job requirements.

## Technical Context

### Generic HITL Module
Create `pipeline/hitl.py` as a reusable HITL gate module. This module will be used by Gate A (analysis review), Gate B (atom selection review, Module D), and Gate C (generation review, Module F). The design must be generic enough to support all three gates while keeping gate-specific display logic separate.

Core abstractions:
- `HITLResult` -- enum: `confirmed`, `edited`, `aborted`
- `display_and_prompt(display_text, actions, *, input_fn, output_fn)` -- Generic prompt loop. Displays text, shows action menu, reads input, returns the chosen action.
- `Gate A-specific`: `display_analysis(analysis, application, *, input_fn, output_fn)` -- Formats the analysis record and application metadata into the PRD-specified display format, calls `display_and_prompt`, returns `HITLResult`.

### Display Format (PRD-specified)
```
=== JD Analysis: [Role Title] at [Company] ===

Seniority:     [level]
Archetype:     [archetype]

Must-haves:
  1. [item]
  2. [item]
  ...

Nice-to-haves:
  1. [item]
  ...

Top keywords:  [comma-separated list]

Rubric weights:
  Keyword coverage:  [weight]
  Domain fit:        [weight]
  Impact:            [weight]
  Leadership:        [weight]

Dealbreakers:
  [item or "none detected"]

[C]onfirm  [E]dit  [A]bort >
```

### Actions
- **[C]onfirm**: Update `application_analysis.status` to `confirmed` and `updated_at` to current UTC ISO timestamp. Return `HITLResult.confirmed`.
- **[E]dit**: Prompt the user for which field to edit (must_haves, nice_to_haves, keywords, rubric, dealbreakers, role_archetype, seniority_level). Display current value, accept new value, persist to DB, refresh display, and prompt again. After editing, the user must explicitly confirm. Rubric edits re-validate the weight sum constraint before persisting.
- **[A]bort**: Leave `status = 'draft'`, print message, return `HITLResult.aborted`.
- Invalid input: print error message and re-prompt (do not crash or exit).

### skip_hitl Support
When `skip_hitl=True`, the function auto-confirms without displaying anything: updates status to `confirmed` immediately and returns `HITLResult.confirmed`.

### I/O Injection
Following the pattern established in `pipeline/review.py`, accept `input_fn` and `output_fn` parameters for testability. Default to `sys.stdin` and `sys.stdout`.

## Acceptance Criteria

### AC1: Analysis Displayed in PRD Format
- **Given** a draft `application_analysis` record and its associated application
- **When** `display_analysis()` is called
- **Then** the terminal output matches the PRD-specified format with all fields populated, numbered lists for must-haves/nice-to-haves, comma-separated keywords, and aligned rubric weights

### AC2: Confirm Updates Status
- **Given** a displayed analysis with `status = 'draft'`
- **When** the user enters 'c' or 'C'
- **Then** the `application_analysis` record is updated to `status = 'confirmed'` and `updated_at` is set to the current UTC timestamp

### AC3: Abort Leaves Draft Status
- **Given** a displayed analysis with `status = 'draft'`
- **When** the user enters 'a' or 'A'
- **Then** the record remains `status = 'draft'`, a message is printed, and the function returns `HITLResult.aborted`

### AC4: Edit Field Flow
- **Given** a displayed analysis
- **When** the user enters 'e' or 'E', then selects a field (e.g., 'must_haves'), provides a new value
- **Then** the field is updated in the DB, the display refreshes with the updated value, and the user is prompted to confirm/edit/abort again

### AC5: Rubric Edit Re-validates Weights
- **Given** the user edits rubric weights
- **When** the new weights do not sum to 1.0 (within 0.001 tolerance)
- **Then** an error message is displayed, the edit is rejected, and the user is prompted to re-enter

### AC6: skip_hitl Auto-Confirms
- **Given** a draft `application_analysis` record
- **When** `display_analysis()` is called with `skip_hitl=True`
- **Then** no display output is produced, the record is updated to `status = 'confirmed'`, and `HITLResult.confirmed` is returned

### AC7: Invalid Input Handled Gracefully
- **Given** the action prompt is displayed
- **When** the user enters an invalid character (e.g., 'x')
- **Then** an error message is printed and the prompt is re-displayed without crashing

## Test Definition

### Unit Tests
- `test_display_analysis_format`: Provide mock analysis and application dicts, capture output_fn. Assert output contains all PRD display elements: header with role/company, seniority, archetype, numbered must-haves, numbered nice-to-haves, comma-separated keywords, aligned rubric weights, dealbreakers or "none detected".
- `test_confirm_updates_status`: Feed 'c' via input_fn. Assert DB record `status = 'confirmed'` and `updated_at` updated.
- `test_abort_leaves_draft`: Feed 'a' via input_fn. Assert DB record `status = 'draft'` unchanged.
- `test_edit_must_haves`: Feed 'e' then 'must_haves' then new value then 'c'. Assert DB field updated and status confirmed.
- `test_edit_rubric_invalid_sum`: Feed 'e' then 'rubric' then weights summing to 0.5. Assert error message in output, edit rejected.
- `test_edit_rubric_valid_sum`: Feed 'e' then 'rubric' then valid weights then 'c'. Assert DB rubric updated and status confirmed.
- `test_skip_hitl_auto_confirms`: Call with `skip_hitl=True`. Assert no output written, status is `confirmed`.
- `test_invalid_input_reprompts`: Feed 'x' then 'c' via input_fn. Assert error message displayed, then confirm succeeds.
- `test_hitl_result_enum_values`: Assert HITLResult has confirmed, edited, aborted members.
- `test_display_dealbreakers_none`: Analysis with empty dealbreakers list. Assert output contains "none detected".
- `test_display_dealbreakers_present`: Analysis with 2 dealbreakers. Assert both displayed.

## Files to Create/Modify
- `pipeline/hitl.py` -- Generic HITL gate module with HITLResult enum, display_and_prompt(), and Gate A-specific display_analysis(). This is the canonical creation of hitl.py; Stories 3.4 (Gate B) and 5.5 (Gate C) will extend it (create)
- `tests/unit/test_hitl.py` -- Unit tests for HITL display, confirm/edit/abort flows, skip_hitl. This is the canonical creation; Stories 3.4 and 5.5 will extend it (create)
