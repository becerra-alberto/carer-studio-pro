---
id: "14.5"
epic: 14
title: "Streamlined HITL Gate UX — Enter = Confirm Default"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: small
depends_on: []
---

# Story 14.5 — Streamlined HITL Gate UX — Enter = Confirm Default

## User Story
As a user, I want HITL gates to feel like decisions, not ceremonies. Pressing Enter at any gate should confirm the most common action. Typing a hotkey should be required only for less common actions (edit, abort).

## Technical Context

### Gate A: Analysis Review (pipeline/hitl.py)

`display_analysis()` (line 36) renders analysis and prompts the user. The prompt is rendered at line 145:

```python
out.write("[C]onfirm  [E]dit  [A]bort > ")
```

The input handler at lines 76--91 requires explicit `c`/`confirm` to confirm:

```python
choice = line.strip().lower()

if choice in ("c", "confirm"):
    _confirm(conn, application_id)
    return HITLResult.CONFIRMED

elif choice in ("a", "abort"):
    out.write("Aborted. Analysis remains as draft.\n")
    return HITLResult.ABORTED

elif choice in ("e", "edit"):
    _edit_flow(analysis, conn, application_id, inp, out)

else:
    out.write(f"Invalid choice {choice!r}. Enter C to confirm, E to edit, or A to abort.\n")
```

Currently, empty input (pressing Enter without typing) hits the `else` branch and shows an error.

### Gate B: Atom Selection (pipeline/generate.py)

`_gate_b()` (line 226) and `_display_gate_b()` (line 189) handle atom selection review. The prompt is at line 221:

```python
out.write("\n[C]onfirm  [A]bort > ")
```

The input handler at lines 264--278:

```python
line = inp.readline()
if not line:
    _abort_run_db(conn, run_id)
    return [], True

choice = line.strip().lower()
if choice in ("a", "abort"):
    _abort_run_db(conn, run_id)
    out.write("Aborted at Gate B.\n")
    return [], True

# Default: confirm (any other input treated as confirm)
selection = ranked_atoms[:RESUME_ATOM_COUNT]
```

Gate B already treats empty input as confirm (line 276: any non-abort input confirms). However, the prompt text still shows `[C]onfirm` which does not communicate the Enter-to-confirm behavior.

### Gate C: Generation Review (pipeline/hitl.py)

`display_generation_review()` (line 273) renders lint results and prompts. The prompt is at line 427:

```python
out.write("[P]review HTML  [R]ender and save  [A]bort > ")
```

The input handler at lines 326--349 requires explicit `r` to render:

```python
choice = line.strip().lower()

if choice == "p":
    _preview_html(resume_json, out)

elif choice == "r":
    if not lint_result.pass_:
        _log_override(conn, run_id, lint_result.failures)
    return "render"

elif choice == "a":
    _abort_run(conn, run_id)
    return "abort"

else:
    out.write(
        f"Invalid choice {choice!r}. Enter P to preview, R to render, or A to abort.\n"
    )
```

Empty input at Gate C also hits the `else` branch and shows an error.

### Changes required

For all three gates, modify the prompt text and input handling so that:
- Empty input (just Enter) triggers the default/confirm action.
- All existing hotkeys remain unchanged.
- The prompt text communicates the Enter-to-confirm behavior.

Default actions per gate:
- **Gate A**: Confirm analysis. Prompt: `[Enter=Confirm]  [E]dit  [A]bort >`
- **Gate B**: Confirm selection. Prompt: `[Enter=Confirm]  [A]bort >`
- **Gate C**: Render and save. Prompt: `[Enter=Render]  [P]review HTML  [A]bort >`

## Acceptance Criteria

### AC1: Gate A — Enter confirms
- **Given** Gate A is displayed with a draft analysis
- **When** the user presses Enter (empty input)
- **Then** the analysis is confirmed (status set to `confirmed`)
- **And** `HITLResult.CONFIRMED` is returned

### AC2: Gate A — existing hotkeys unchanged
- **Given** Gate A is displayed
- **When** the user enters `c`, `e`, or `a`
- **Then** the behavior is identical to the current implementation (confirm, edit, abort respectively)

### AC3: Gate A — prompt text updated
- **Given** Gate A is rendered
- **Then** the prompt reads `[Enter=Confirm]  [E]dit  [A]bort > ` (not `[C]onfirm  [E]dit  [A]bort >`)

### AC4: Gate B — Enter confirms (behavior already correct, prompt updated)
- **Given** Gate B is displayed with ranked atoms
- **When** the user presses Enter (empty input)
- **Then** the selection is confirmed (already the case)
- **And** the prompt reads `[Enter=Confirm]  [A]bort > ` (not `[C]onfirm  [A]bort >`)

### AC5: Gate C — Enter renders
- **Given** Gate C is displayed with lint results
- **When** the user presses Enter (empty input)
- **Then** the "render" action is triggered (proceeds to PDF rendering)
- **And** if lint failed, the override is logged (same as pressing `r`)

### AC6: Gate C — existing hotkeys unchanged
- **Given** Gate C is displayed
- **When** the user enters `p`, `r`, or `a`
- **Then** the behavior is identical to the current implementation (preview, render, abort respectively)

### AC7: Gate C — prompt text updated
- **Given** Gate C is rendered
- **Then** the prompt reads `[Enter=Render]  [P]review HTML  [A]bort > ` (not `[P]review HTML  [R]ender and save  [A]bort >`)

### AC8: skip_hitl mode unaffected
- **Given** `skip_hitl=True`
- **When** any gate is reached
- **Then** the gate is auto-confirmed without any user prompt (unchanged behavior)

## Test Definition

### Unit Tests

- `test_gate_a_enter_confirms` — Simulate empty input (just `\n`) at Gate A. Verify `HITLResult.CONFIRMED` is returned and analysis status is `confirmed`.
- `test_gate_a_c_still_confirms` — Simulate `c\n` input. Verify `HITLResult.CONFIRMED`.
- `test_gate_a_e_still_edits` — Simulate `e\n` input. Verify edit flow is entered.
- `test_gate_a_a_still_aborts` — Simulate `a\n` input. Verify `HITLResult.ABORTED`.
- `test_gate_a_prompt_text` — Capture output. Verify prompt contains `[Enter=Confirm]` and does not contain `[C]onfirm`.
- `test_gate_b_enter_confirms` — Simulate empty input at Gate B. Verify selection is confirmed and atoms are returned.
- `test_gate_b_prompt_text` — Capture output. Verify prompt contains `[Enter=Confirm]` and does not contain `[C]onfirm`.
- `test_gate_c_enter_renders` — Simulate empty input at Gate C. Verify `"render"` is returned.
- `test_gate_c_enter_renders_with_lint_failure` — Simulate empty input at Gate C when lint failed. Verify override is logged and `"render"` is returned.
- `test_gate_c_p_still_previews` — Simulate `p\n` then `r\n` input. Verify preview is triggered, then render.
- `test_gate_c_a_still_aborts` — Simulate `a\n`. Verify `"abort"` is returned.
- `test_gate_c_prompt_text` — Capture output. Verify prompt contains `[Enter=Render]` and does not contain `[R]ender`.

## Files to Create/Modify

- `pipeline/hitl.py` — Modify `display_analysis()` input handler (line 76): treat empty `choice` as confirm; update prompt text at line 145 to `[Enter=Confirm]  [E]dit  [A]bort > `. Modify `display_generation_review()` input handler (line 326): treat empty `choice` as render; update prompt text at line 427 to `[Enter=Render]  [P]review HTML  [A]bort > ` (modify)
- `pipeline/generate.py` — Update `_display_gate_b()` prompt text at line 221 from `[C]onfirm  [A]bort > ` to `[Enter=Confirm]  [A]bort > ` (modify)
- `tests/unit/test_hitl.py` — Add tests for Enter-to-confirm at Gates A and C; verify prompt text changes (modify)
- `tests/unit/test_generate.py` — Add tests for Gate B prompt text update and Enter-to-confirm behavior (modify)
