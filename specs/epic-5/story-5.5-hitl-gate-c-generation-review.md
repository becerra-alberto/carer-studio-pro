---
id: "5.5"
epic: 5
title: "HITL Gate C -- Generation Review"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["5.1", "2.2"]
batch: 5
---

# Story 5.5 — HITL Gate C -- Generation Review

## User Story
As a pipeline operator, I want an interactive review gate after linting that shows me lint scores, coverage statistics, and generation warnings so that I can preview the HTML output, decide whether to render and save, or abort the run before any files are delivered.

## Technical Context
HITL Gate C is the third and final human review gate in the generation pipeline. It runs after composition (Module E) and linting (Story 5.1) but before rendering (Story 5.3) and delivery (Story 5.4). Gate C serves two purposes:

1. **Quality review** -- Displays lint results, keyword coverage, must-have coverage, and any warnings/failures so the operator can assess output quality at a glance.
2. **Override gate** -- If the linter reported failures (even after the single-pass repair loop), Gate C allows the operator to override and proceed with rendering anyway, or abort. Overrides are logged.

Gate C is implemented by extending `pipeline/hitl.py` (created by Story 2.2 with Gate A, extended by Story 3.4 with Gate B) with a `display_generation_review()` function.

**Display format** (from PRD):

```
=== Generation Review: [Role Title] at [Company] ===

Lint:     PASS | FAIL
Keywords: [score]% ([threshold]% required)
Bullets:  [score]% quantified ([threshold]% required)
Length:   Resume ~[N] pages  /  Cover letter ~[N] pages
Grade:    [N]

[Warnings]
[Failures + fix suggestions]

Atoms used:       [count]
Must-haves:       [covered]/[total] covered
Uncovered:        [list or "none"]

[P]review HTML  [R]ender and save  [A]bort >
```

**Actions:**

- **[P]review HTML** -- Calls `populate_template()` to generate the HTML, writes it to a temp file, and opens it in the default browser via `webbrowser.open()`. No files are saved to the delivery directory. After preview, the prompt re-displays so the user can then choose [R]ender or [A]bort.
- **[R]ender and save** -- Proceeds to the renderer and deliverer. If lint failed, this is an explicit override: the override is recorded as a JSON entry in `runs.hitl_overrides` with timestamp, gate name ("gate_c"), action ("override_lint_failure"), and the specific failures being overridden.
- **[A]bort** -- Sets `runs.status = 'aborted'`, sets `runs.ended_at` to current UTC timestamp, and returns without rendering or delivering. The CLI prints "Run aborted." and exits.

**--skip-hitl behavior:** When the pipeline runs with `--skip-hitl`, Gate C is skipped entirely. The pipeline auto-proceeds to rendering if lint passed. If lint failed after repair, the run is halted with `status = 'failed'` (no override is possible in non-interactive mode).

**Implementation pattern:** Follows the same I/O injection pattern as `pipeline/review.py` -- `input_fn` and `output_fn` parameters for testability. The function returns an enum/string indicating the user's choice: `"render"`, `"abort"`, or `"preview"` (preview loops back).

**Data inputs to Gate C:**
- `LintResult` (from Story 5.1)
- `application_analysis` record (for keywords, must-haves)
- `run_selection` records (for atom count and must-have coverage)
- `runs` record (for run_id, company, role metadata)
- `resume_json` and `cover_letter_json` (for preview generation)
- `Settings` (for lint thresholds to display alongside scores)

**Key files:**
- `pipeline/hitl.py` -- Phase 2 HITL module created by Story 2.2 (Gate A), extended by Story 3.4 (Gate B). This story adds Gate C (separate from Phase 1's `pipeline/review.py` which handles atom review)
- `pipeline/linter.py` -- Provides `LintResult` (Story 5.1)
- `pipeline/renderer.py` -- Provides `populate_template()` for preview (Story 5.2)

## Acceptance Criteria

### AC1: Gate C Displays Lint Scores
- **Given** a `LintResult` with `keyword_coverage=0.85`, `quantification_rate=0.60`, `estimated_resume_pages=1.5`, `estimated_cover_letter_pages=0.8`, `readability_grade=11.2`
- **When** `display_generation_review()` is called
- **Then** the output contains "Keywords: 85%", "Bullets: 60% quantified", "Resume ~1.5 pages", "Cover letter ~0.8 pages", "Grade: 11.2"

### AC2: Gate C Shows PASS When Lint Passed
- **Given** a `LintResult` with `pass=True` and empty `failures`
- **When** `display_generation_review()` is called
- **Then** the output contains "Lint:     PASS"

### AC3: Gate C Shows FAIL with Failures
- **Given** a `LintResult` with `pass=False` and `failures=["Keyword coverage 60% below 70% threshold"]`
- **When** `display_generation_review()` is called
- **Then** the output contains "Lint:     FAIL" and the failure message text

### AC4: Gate C Shows Fix Suggestions
- **Given** a `LintResult` with `fix_suggestions=[{"location": "experience[0].bullets[2]", "issue": "exceeds 25 words", "suggestion": "Split into two bullets"}]`
- **When** `display_generation_review()` is called
- **Then** the output contains the location, issue, and suggestion text

### AC5: Gate C Shows Must-Have Coverage
- **Given** an analysis with 5 must-haves, of which 3 are covered by selected atoms
- **When** `display_generation_review()` is called
- **Then** the output contains "Must-haves:       3/5 covered" and lists the 2 uncovered items

### AC6: Preview Action Opens Browser Without Saving
- **Given** the user inputs "p" (preview)
- **When** `display_generation_review()` processes the input
- **Then** `webbrowser.open()` is called with a temp file path, no files are written to the delivery directory, and the prompt re-displays for further input

### AC7: Render Action Returns "render"
- **Given** the user inputs "r" (render and save)
- **When** `display_generation_review()` processes the input
- **Then** the function returns `"render"`

### AC8: Abort Action Updates Run Status
- **Given** the user inputs "a" (abort) and a run_id is provided
- **When** `display_generation_review()` processes the input
- **Then** `runs.status` is set to `"aborted"`, `runs.ended_at` is set, and the function returns `"abort"`

### AC9: Override Logged When Lint Failed and User Renders
- **Given** a `LintResult` with `pass=False` and `failures=["Keyword coverage below threshold"]`, and the user inputs "r"
- **When** `display_generation_review()` processes the input
- **Then** `runs.hitl_overrides` is updated with a JSON object containing `gate: "gate_c"`, `action: "override_lint_failure"`, a timestamp, and the list of overridden failures

### AC10: skip-hitl Auto-Renders on Lint Pass
- **Given** `skip_hitl=True` and a `LintResult` with `pass=True`
- **When** `display_generation_review()` is called
- **Then** no terminal output is produced and the function immediately returns `"render"`

### AC11: skip-hitl Fails on Lint Failure
- **Given** `skip_hitl=True` and a `LintResult` with `pass=False`
- **When** `display_generation_review()` is called
- **Then** the function returns `"fail"` (the pipeline caller sets `runs.status='failed'`)

## Test Definition

### Unit Tests

- `test_display_shows_lint_pass` -- Provide a passing `LintResult`, mock output stream. Assert "PASS" in output text.
- `test_display_shows_lint_fail` -- Provide a failing `LintResult`, mock output stream. Assert "FAIL" in output text.
- `test_display_shows_keyword_coverage` -- Assert "Keywords: 85%" appears in output for 0.85 coverage.
- `test_display_shows_quantification_rate` -- Assert "Bullets: 60% quantified" appears in output for 0.60 rate.
- `test_display_shows_page_estimates` -- Assert "Resume ~1.5 pages" and "Cover letter ~0.8 pages" appear.
- `test_display_shows_readability_grade` -- Assert "Grade: 11.2" appears.
- `test_display_shows_failures_and_suggestions` -- Provide failures and fix_suggestions. Assert both appear in output.
- `test_display_shows_warnings` -- Provide warnings. Assert they appear in output.
- `test_display_shows_must_have_coverage` -- 3 of 5 must-haves covered. Assert "3/5 covered" and uncovered items listed.
- `test_display_shows_atom_count` -- 8 atoms in selection. Assert "Atoms used:       8".
- `test_display_shows_all_must_haves_covered` -- All must-haves covered. Assert 'Uncovered:        none' in output.
- `test_preview_action_calls_webbrowser` -- Mock `webbrowser.open` and input stream returning "p" then "a". Assert `webbrowser.open` called once with a file path.
- `test_preview_loops_back_to_prompt` -- Input stream returns "p" then "r". Assert function returns "render" (preview does not exit the gate).
- `test_render_action_returns_render` -- Input "r". Assert returns "render".
- `test_abort_action_returns_abort` -- Input "a". Assert returns "abort".
- `test_abort_updates_run_status` -- Input "a". Assert `runs.status` set to "aborted" and `ended_at` is not null.
- `test_override_logged_on_lint_fail_render` -- `LintResult.pass=False`, input "r". Assert `runs.hitl_overrides` JSON contains gate_c override entry.
- `test_no_override_logged_on_lint_pass_render` -- `LintResult.pass=True`, input "r". Assert `runs.hitl_overrides` is not modified.
- `test_skip_hitl_auto_renders_on_pass` -- `skip_hitl=True`, `LintResult.pass=True`. Assert returns "render" with no output.
- `test_skip_hitl_fails_on_lint_failure` -- `skip_hitl=True`, `LintResult.pass=False`. Assert returns "fail".
- `test_invalid_input_reprompts` -- Input "x" then "r". Assert "r" is processed and function returns "render".
- `test_io_injection_pattern` -- Pass custom `input_fn` and `output_fn`. Assert output goes to the custom stream and input is read from the custom stream.

## Files to Create/Modify
- `pipeline/hitl.py` -- Add `display_generation_review()` for Gate C with display formatting, preview logic, abort/render/override handling. Module already created by Story 2.2 (Gate A) and extended by Story 3.4 (Gate B) (modify)
- `tests/unit/test_hitl.py` -- Add unit tests for Gate C display, actions, skip-hitl behavior, and override logging. Test file already created by Story 2.2 and extended by Story 3.4 (modify)
