---
id: "17.3"
epic: 17
title: "Cross-Run Diff for Real Applications"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["15.1"]
---

# Story 17.3 — Cross-Run Diff for Real Applications

## User Story
As a user, I want to compare two runs for the same application to see what changed in atom selection, coverage, and lint scores, using the existing diff infrastructure adapted for real applications, so that I can understand the impact of prompt changes, atom updates, or selection adjustments between iterations.

## Technical Context

Phase 3 implements `diff_regression_reports` in `pipeline/regression.py` (lines 860--1082) which compares two regression runs by analyzing selection diffs, metric changes (keyword_coverage, quantification_rate, etc.), rank position changes, and prompt version differences. This story adapts that same pattern for comparing two real application runs from the `runs`, `run_selections`, and `run_outputs` tables.

Story 15.1 implements the `status` dashboard infrastructure which provides the run lookup and display patterns needed for this command.

### Data Sources

The diff reads from three tables defined in `db/migrations/006_runs_pipeline.sql`:

- **`runs`** — `run_id`, `application_id`, `status`, `started_at`, `prompt_versions`, `timing_breakdown`
- **`run_selections`** — `run_id`, `atom_id`, `rank_score`, `rank_position`, `keywords_covered`
- **`run_outputs`** — `run_id`, `lint_report_json`

The lint report JSON (in `run_outputs.lint_report_json`) contains the scores object with `keyword_coverage`, `quantification_rate`, `repetition_count`, `estimated_resume_pages`, `estimated_cover_letter_pages`, `readability_grade`, and the `must_have_coverage` section.

### Key References

- `pipeline/regression.py` lines 848--1082 — `diff_regression_reports` function and `_format_diff_report` formatter. These are the template for the new `diff_runs` implementation.
- `pipeline/regression.py` lines 848--856 — `_METRIC_HIGHER_IS_BETTER` dict defining direction semantics per metric.
- `db/migrations/006_runs_pipeline.sql` — `runs`, `run_selections`, `run_outputs` table schemas.
- `pipeline/cli.py` lines 814--864 — `diff_regression_reports_cli` entry point (the CLI pattern to mirror).
- PRD FR-20 — Cross-Run Diff specification.

### Implementation Notes

- Create `pipeline/diff.py` with `diff_runs(conn, baseline_run_id, current_run_id)` and `format_run_diff(diff)`.
- Both runs must have the same `application_id`. If they differ, raise `ValueError` with a clear message.
- Both runs must have `status = 'success'`. If either has a different status, raise `ValueError`.
- The diff output includes:
  1. **Atoms added** — present in current `run_selections`, absent in baseline.
  2. **Atoms removed** — present in baseline, absent in current.
  3. **Rank position changes** — for atoms in both runs, show baseline rank vs. current rank.
  4. **Must-have coverage changes** — compare `must_have_coverage` from lint reports (items gained/lost).
  5. **Lint score changes** — per-metric baseline vs. current with delta and direction (improved/regressed/unchanged), using the same `_METRIC_HIGHER_IS_BETTER` semantics from `pipeline/regression.py`.
- The `format_run_diff` function produces terminal output in the same style as `_format_diff_report` in `pipeline/regression.py`.
- Add `diff-runs` CLI entry point in `pipeline/cli.py` with `--baseline` and `--current` flags.
- Add `diff-runs = "pipeline.cli:diff_runs_cli"` to `pyproject.toml` `[project.scripts]`.

## Acceptance Criteria

### AC1: Same Application Required
- **Given** two runs: `run-A` for `app-1` and `run-B` for `app-2`
- **When** I run `diff-runs --baseline run-A --current run-B`
- **Then** the CLI exits with error: "Runs belong to different applications: app-1 vs app-2"

### AC2: Both Runs Must Be Successful
- **Given** `run-A` has `status = 'success'` and `run-B` has `status = 'failed'`
- **When** I run `diff-runs --baseline run-A --current run-B`
- **Then** the CLI exits with error: "Run run-B has status 'failed' (expected 'success')"

### AC3: Atoms Added/Removed Detected
- **Given** baseline `run-A` selected atoms `[a1, a2, a3, a4]` and current `run-B` selected atoms `[a1, a2, a5, a6]`
- **When** `diff_runs(conn, "run-A", "run-B")` is called
- **Then** the result includes `atoms_added = ["a5", "a6"]` and `atoms_removed = ["a3", "a4"]`

### AC4: Rank Position Changes Detected
- **Given** baseline has atom `a1` at rank 1 and current has atom `a1` at rank 3
- **When** `diff_runs(conn, baseline, current)` is called
- **Then** the result includes a rank change entry: `{"atom_id": "a1", "baseline_rank": 1, "current_rank": 3}`

### AC5: Lint Score Changes with Direction
- **Given** baseline lint scores `{keyword_coverage: 0.75, quantification_rate: 0.60}` and current `{keyword_coverage: 0.85, quantification_rate: 0.55}`
- **When** `diff_runs(conn, baseline, current)` is called
- **Then** the result includes metric changes:
  - `keyword_coverage`: delta +0.10, direction `improved`
  - `quantification_rate`: delta -0.05, direction `regressed`

### AC6: Must-Have Coverage Changes
- **Given** baseline lint report has `must_have_coverage` covering items `["Python", "Docker"]` and current covers `["Python", "Docker", "Kubernetes"]`
- **When** `diff_runs(conn, baseline, current)` is called
- **Then** the result shows `must_haves_gained = ["Kubernetes"]` and `must_haves_lost = []`

### AC7: Output Format Mirrors Regression Diff
- **Given** a valid diff result
- **When** `format_run_diff(diff)` is called
- **Then** the output includes a header line `=== Run Diff: {baseline_id} -> {current_id} ===`
- **And** includes sections for selection changes, metric changes with deltas, and a summary line

### AC8: Run Not Found
- **Given** `run-X` does not exist in the `runs` table
- **When** I run `diff-runs --baseline run-X --current run-Y`
- **Then** the CLI exits with error: "Run not found: run-X"

### AC9: CLI Entry Point Works
- **Given** two successful runs for the same application
- **When** I run `diff-runs --baseline run-A --current run-B`
- **Then** the formatted diff is printed to stdout

## Test Definition

### Unit Tests
- `test_diff_runs_same_app` — Seed two runs for the same application with different selections and lint scores, verify correct diff output (atoms added/removed, rank changes, metric changes).
- `test_diff_runs_different_app_error` — Seed two runs for different applications, verify `ValueError` with correct message.
- `test_diff_runs_failed_run_error` — Seed one successful and one failed run, verify `ValueError`.
- `test_diff_runs_not_found_error` — Call with a nonexistent run_id, verify `ValueError`.
- `test_atoms_added_removed` — Seed specific selections, verify added/removed lists are correct and sorted.
- `test_rank_position_changes` — Seed same atoms at different ranks, verify rank change entries.
- `test_lint_score_directions` — Seed lint reports with known score differences, verify direction classification (improved, regressed, unchanged) uses correct `_METRIC_HIGHER_IS_BETTER` semantics.
- `test_must_have_coverage_diff` — Seed lint reports with different must-have coverage, verify gained/lost lists.
- `test_format_run_diff` — Call `format_run_diff` with a known diff dict, verify output contains expected header, sections, and summary.
- `test_identical_runs_diff` — Seed two runs with identical selections and scores, verify all changes empty and direction is `unchanged`.

## Files to Create/Modify
- `pipeline/diff.py` — `diff_runs(conn, baseline_run_id, current_run_id)` and `format_run_diff(diff)` functions (create)
- `pipeline/cli.py` — Add `diff_runs_cli` entry point with `--baseline` and `--current` flags (modify)
- `pyproject.toml` — Add `diff-runs = "pipeline.cli:diff_runs_cli"` to `[project.scripts]` (modify)
- `tests/unit/test_diff_runs.py` — Unit tests for cross-run diff (create)
