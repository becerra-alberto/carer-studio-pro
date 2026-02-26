---
id: "12.7"
epic: 12
title: "Run History"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: medium
estimation: medium
depends_on: ["12.2", "8.1", "8.6"]
---

# Story 12.7 — Run History

## User Story
As a user, I want to see a history of all generation runs for an application and compare drafts side-by-side so that I can track iterations and choose the best output.

## Technical Context

This is PRD Epic 7, Story 7.7. Below the active pipeline area in the main panel, a collapsible "Run History" section shows past runs for the selected application. Data comes from the `runs` array in the `ApplicationDetailResponse` (Story 8.1).

### Data Source

The application detail response (already fetched by Story 12.2) includes:

```typescript
interface ApplicationDetailResponse {
  // ... other fields
  runs: RunSummary[];
}

interface RunSummary {
  run_id: string;
  status: string;           // "completed", "rejected", "failed", "running"
  created_at: string;       // ISO timestamp
  completed_at?: string;    // ISO timestamp, null if not completed
  lint_score?: number;      // 0-1, null if not completed
  quality_passed?: boolean; // null if not completed
  output_status?: string;   // "delivered", "pending", null
}
```

Document previews for comparison are fetched from `GET /api/v1/runs/{run_id}/preview/{type}` (Story 8.6).

### Component Architecture

```
RunHistory.tsx (collapsible container)
  +-- RunHistoryRow (repeated per run)
  +-- DraftComparison.tsx (side-by-side, conditionally rendered)
```

### Collapsible Section

The Run History section is collapsible:
- Default state: collapsed (showing only the header "Run History (N runs)" with a chevron icon)
- Click header to expand/collapse
- Framer Motion `AnimatePresence` for smooth expand/collapse animation
- Only renders if the application has at least 1 past run (excludes the currently active run)
- Collapsed state persists during the current session (not across page refreshes)

### Run History List

Each `RunHistoryRow` displays:

| Field | Content | Format |
|-------|---------|--------|
| Run date | `created_at` | Formatted: "Feb 25, 2026 at 2:30 PM" |
| Lint score | `lint_score` | Formatted as percentage: "89%" with color coding (green >= 80%, amber >= 60%, red < 60%) |
| Quality | `quality_passed` | Green checkmark or red X |
| Status | `status` | StatusBadge: "completed" (green), "rejected" (red), "failed" (red), "running" (blue) |
| Select checkbox | For comparison | Disabled unless status is "completed" |

Rows are sorted by `created_at` descending (most recent first).

### Draft Comparison

The "Compare Drafts" feature allows side-by-side HTML preview of two runs:

1. User checks exactly 2 completed runs via the select checkboxes
2. "Compare Drafts" button becomes enabled
3. Clicking opens a comparison view below the run list

**Comparison layout:**

```
+----------------------------------+----------------------------------+
| Run A: Feb 25, 2026              | Run B: Feb 22, 2026              |
| Lint: 89%  Quality: Pass         | Lint: 82%  Quality: Pass         |
+----------------------------------+----------------------------------+
|  [Resume] [Cover Letter]         |  [Resume] [Cover Letter]         |
|  +----------------------------+  |  +----------------------------+  |
|  |  HTML iframe (run A)       |  |  |  HTML iframe (run B)       |  |
|  |                            |  |  |                            |  |
|  +----------------------------+  |  +----------------------------+  |
+----------------------------------+----------------------------------+
```

Each side:
- Shows run metadata (date, lint score, quality status)
- Has its own resume/cover letter tab switcher
- Renders the preview in an iframe via `GET /api/v1/runs/{run_id}/preview/{type}`
- Iframes are sandboxed (`sandbox="allow-same-origin"`)

The comparison view is dismissible via a "Close Comparison" button.

### Edge Cases

- **Only 1 completed run:** Comparison checkbox is visible but "Compare Drafts" button remains disabled with tooltip "Need 2 completed runs to compare"
- **No completed runs:** Run history shows status-only rows (no checkboxes, no compare button)
- **Active run:** The currently running generation is NOT shown in the history list (it is shown in the progress visualization above)
- **More than 2 selected:** After 2 checkboxes are checked, additional checkboxes become disabled with a tooltip "Deselect one to compare a different run"

### data-testid Attributes

| Element | data-testid |
|---------|-------------|
| Run history container | `run-history` |
| Run history header | `run-history-header` |
| Run history row | `run-history-row-{run_id}` |
| Run lint score | `run-lint-{run_id}` |
| Run quality status | `run-quality-{run_id}` |
| Run select checkbox | `run-select-{run_id}` |
| Compare button | `compare-drafts-button` |
| Comparison container | `draft-comparison` |
| Comparison left pane | `comparison-left` |
| Comparison right pane | `comparison-right` |
| Comparison close button | `comparison-close` |

## Acceptance Criteria

### AC1: Run history shows all past runs
- **Given** an application with 3 completed runs
- **When** the run history section is expanded
- **Then** all 3 runs appear with correct date, lint score, quality status, and status badge

### AC2: Run history is collapsible
- **Given** the run history section is rendered
- **When** the user clicks the header
- **Then** the section toggles between expanded and collapsed with smooth animation

### AC3: Runs sorted by most recent first
- **Given** 3 runs created on different dates
- **When** the history is expanded
- **Then** the most recent run appears first

### AC4: Compare drafts with 2 selected runs
- **Given** 2 completed runs are checked
- **When** the user clicks "Compare Drafts"
- **Then** a side-by-side comparison view appears with HTML previews for both runs

### AC5: Compare button disabled with fewer than 2 selections
- **Given** 0 or 1 completed runs are checked
- **When** the user looks at the compare button
- **Then** it is disabled

### AC6: Comparison shows both resume and cover letter tabs
- **Given** the comparison view is open
- **When** each side has resume and cover letter tabs
- **Then** switching tabs loads the correct preview for each run independently

### AC7: Active run excluded from history
- **Given** an application with a currently running generation
- **When** the run history renders
- **Then** the active run does not appear in the history list

### AC8: Run history hidden when no past runs
- **Given** an application with no past runs
- **When** the main panel renders
- **Then** the run history section is not visible

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_run_history_renders_runs` -- Render with 3 mock runs, verify 3 rows present
- `test_run_history_row_fields` -- Render a single run row, verify date, lint score, quality, and status all displayed
- `test_run_history_sorted_recent_first` -- Render with 3 runs, verify first row has the most recent `created_at`
- `test_run_history_collapsible` -- Click header, verify content toggles visibility
- `test_run_history_default_collapsed` -- Render, verify content is initially hidden
- `test_run_history_hidden_no_runs` -- Render with empty runs array, verify section not rendered
- `test_run_history_excludes_active_run` -- Render with one "running" status run, verify it does not appear
- `test_compare_button_disabled_zero_selected` -- No checkboxes checked, verify button disabled
- `test_compare_button_disabled_one_selected` -- One checkbox checked, verify button disabled
- `test_compare_button_enabled_two_selected` -- Two checkboxes checked, verify button enabled
- `test_compare_max_two_selections` -- Check 2 runs, verify additional checkboxes disabled
- `test_draft_comparison_renders_two_panes` -- Click compare with 2 runs selected, verify two comparison panes present
- `test_draft_comparison_resume_tab` -- Verify resume tab is default in both panes
- `test_draft_comparison_cover_letter_tab` -- Switch to cover letter tab, verify correct preview loaded
- `test_draft_comparison_close` -- Click close, verify comparison view dismissed
- `test_run_history_lint_score_color` -- Verify color coding: green >= 80%, amber >= 60%, red < 60%
- `test_run_history_testid_attributes` -- Verify all data-testid attributes present

### Integration/E2E Tests
- Covered by Story 12.9 (GUI E2E Integration Tests), test scenarios 13-14.

## Files to Create/Modify
- `gui/src/components/pipeline/RunHistory.tsx` -- Collapsible run history section with run rows and compare button (create)
- `gui/src/components/pipeline/DraftComparison.tsx` -- Side-by-side draft comparison with iframe previews and tab switching (create)
- `tests/gui/components/pipeline/RunHistory.test.tsx` -- Unit tests for run history list and draft comparison (create)
