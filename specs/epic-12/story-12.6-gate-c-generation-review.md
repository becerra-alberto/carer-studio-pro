---
id: "12.6"
epic: 12
title: "Gate C Generation Review UI"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: critical
estimation: xlarge
depends_on: ["12.3", "10.4", "7.2", "7.3", "8.6"]
---

# Story 12.6 — Gate C Generation Review UI

## User Story
As a user, I want to review the generated resume and cover letter before final PDF rendering -- seeing lint scores, quality gate results, repaired bullets with before/after diffs, and a live document preview -- so that I can approve, revert repairs, or reject the generation.

## Technical Context

This is PRD Epic 7, Story 7.6 -- the second most complex gate UI. Gate C presents the results of composition, linting, and quality gating. It combines a lint dashboard, quality gate results with repair provenance, and an HTML document preview in a split-pane layout.

### Data Sources

**Gate state** from `GET /api/v1/runs/{run_id}/pending-gate` (Story 10.4):

```typescript
interface GateCState {
  application_id: string;
  run_id: string;
  lint_result: {
    overall_score: number;         // 0-1
    metrics: Record<string, LintMetric>;  // key -> metric detail
  };
  quality_result: {
    overall_pass: boolean;
    failing_ratio: number;         // 0-1 (fraction of bullets that failed)
    bullets: QualityBullet[];
  };
}

interface LintMetric {
  value: number;                   // 0-1
  passed: boolean;
}

interface QualityBullet {
  index: number;
  text: string;                    // current (possibly repaired) text
  score: number;                   // quality score for this bullet
  passed: boolean;
  repaired: boolean;
  original_text?: string;          // pre-repair text (only when repaired=true)
  repair_reason?: string;          // why the repair was made (only when repaired=true)
}
```

**Lint metric labels** from `GET /api/v1/lint/labels` (Story 7.3):

```typescript
interface LintLabelsResponse {
  labels: Record<string, string>;  // key -> human-readable label
}
```

**Document previews** from `GET /api/v1/runs/{run_id}/preview/{type}` (Story 8.6):
- `type = "resume"` -- returns HTML string
- `type = "cover_letter"` -- returns HTML string

### Component Architecture

```
GateCGenerationReview.tsx (container, split-pane layout)
  +-- Left Panel:
  |    +-- LintDashboard.tsx (metric grid)
  |    +-- QualityResults.tsx (bullet list with repairs)
  |         +-- RepairedBulletDiff.tsx (before/after for repaired bullets)
  +-- Right Panel:
  |    +-- DocumentPreview.tsx (iframe with resume/cover letter tabs)
  +-- Bottom:
       +-- GateActions (Approve & Render, Reject & Re-Generate, Download PDF)
```

### Split-Pane Layout

The Gate C UI uses a horizontal split pane:
- **Left panel (55%):** Lint dashboard + quality gate results (scrollable)
- **Right panel (45%):** Document preview (iframe, full height)
- **Divider:** 1px gray border, not resizable (Phase 5 polish)

### Lint Dashboard

A dynamic grid of lint metrics. Metric keys come from the gate state; labels come from `GET /api/v1/lint/labels`:

```
+------------------+------------------+------------------+
| Keyword Coverage | Quantification   | Action Verbs     |
| 0.92 PASS        | 0.75 PASS        | 0.88 PASS        |
+------------------+------------------+------------------+
| Relevance        | Brevity          | Readability      |
| 0.81 PASS        | 0.65 WARN        | Grade 11.2       |
+------------------+------------------+------------------+
```

Each metric card:
- Label (from lint/labels lookup)
- Score (formatted as percentage or raw value)
- Pass/fail badge: green "PASS" or red "FAIL"

**Overall lint score** displayed prominently above the grid: large number with color coding (green >= 0.80, amber >= 0.60, red < 0.60).

The grid is responsive: 3 columns on wide screens, 2 on narrower.

### Quality Gate Results

Below the lint dashboard, the quality results section shows:

**Overall status:**
- Large pass/fail indicator: green checkmark + "Quality: Passed" or red X + "Quality: Failed"
- Failing ratio: "2 of 15 bullets below threshold" (when applicable)

**Per-bullet list:**
Each bullet is expandable (collapsed by default, showing just the index and pass/fail):

| Bullet # | Score | Status | Repaired? |
|-----------|-------|--------|-----------|
| 1 | 4.2 | Pass | No |
| 3 | 3.8 | Pass | Yes (repaired) |
| 7 | 2.1 | Fail | No |

Clicking expands to show the full bullet text. Repaired bullets are highlighted.

### Repaired Bullet Diff

Repaired bullets (where `repaired === true`) show:

- A purple "Repaired" badge next to the bullet number
- Expandable before/after diff:
  - **Original:** the `original_text` in a gray blockquote with strikethrough
  - **Repaired:** the current `text` in a green-highlighted blockquote
  - **Reason:** the `repair_reason` in italic below the diff
- **"Use Original" button:** reverts the repair for this bullet

The "Use Original" action:
1. Updates the local state to mark this bullet as reverted
2. Tracks the reversion in the modifications sent when the gate is approved
3. The "Use Original" button changes to "Use Repair" (toggleable)

Repair provenance comes from Story 7.2 (repair annotations in `resume_json`).

### Document Preview

An iframe displaying the rendered HTML for resume or cover letter:

**Tab bar:** Two tabs -- "Resume" (default) and "Cover Letter"
- Switching tabs loads the corresponding HTML from `GET /api/v1/runs/{run_id}/preview/{type}`

**Iframe setup:**
- `srcdoc` attribute with the fetched HTML string
- Sandboxed: `sandbox="allow-same-origin"` (no scripts)
- Styled to match the rest of the UI: white background, card shadow
- Loading state: skeleton rectangle until HTML loads

### Gate Actions

Three action buttons at the bottom:

**"Approve & Render PDFs" (primary):**
1. Collects any "Use Original" reversions as modifications
2. If no reversions: `POST /approve-gate` with `action: "approve"`, `modifications: null`
3. If reversions exist: `POST /approve-gate` with `action: "modify"`, `modifications: { reverted_bullets: [3, 7] }` (indices of reverted bullets)
4. On success: pipeline resumes to rendering + delivery stages

**"Reject & Re-Generate" (secondary/destructive):**
1. Confirmation modal: "This will discard the current drafts and require a new generation. Continue?"
2. On confirm: `POST /approve-gate` with `action: "reject"`, `actor: "user"`
3. The run is marked rejected; user must click "Generate" again

**"Download PDF" (appears after run completion):**
- Only visible after the run reaches "completed" status
- Links to `GET /api/v1/runs/{run_id}/outputs/resume.pdf` and `.../cover_letter.pdf`
- Opens in new tab or triggers browser download

### data-testid Attributes

| Element | data-testid |
|---------|-------------|
| Gate C container | `gate-c-generation-review` |
| Lint dashboard | `lint-dashboard` |
| Lint overall score | `lint-overall-score` |
| Lint metric card | `lint-metric-{key}` |
| Quality results container | `quality-results` |
| Quality overall status | `quality-overall-status` |
| Quality bullet row | `quality-bullet-{index}` |
| Repaired badge | `repaired-badge-{index}` |
| Repaired diff | `repaired-diff-{index}` |
| Use Original button | `use-original-{index}` |
| Document preview | `document-preview` |
| Preview tab resume | `preview-tab-resume` |
| Preview tab cover letter | `preview-tab-cover-letter` |
| Preview iframe | `preview-iframe` |
| Approve button | `gate-c-approve` |
| Reject button | `gate-c-reject` |
| Download PDF button | `gate-c-download` |

## Acceptance Criteria

### AC1: Lint dashboard renders all metrics with labels
- **Given** Gate C state with 6 lint metrics and labels from `/lint/labels`
- **When** the gate renders
- **Then** all 6 metrics appear in the grid with correct labels, scores, and pass/fail badges

### AC2: Overall lint score displayed prominently
- **Given** an overall lint score of 0.89
- **When** the lint dashboard renders
- **Then** "0.89" is displayed in a large format with green color coding

### AC3: Quality gate overall status shown
- **Given** quality result with `overall_pass: true` and `failing_ratio: 0.13`
- **When** the quality results section renders
- **Then** a green "Quality: Passed" indicator is shown with "2 of 15 bullets below threshold"

### AC4: Repaired bullets show purple badge and diff
- **Given** a bullet with `repaired: true`, `original_text`, and `repair_reason`
- **When** the bullet is expanded
- **Then** a purple "Repaired" badge is visible, and the before/after diff shows original (strikethrough) and repaired text with the reason

### AC5: "Use Original" reverts a repair
- **Given** a repaired bullet is displayed
- **When** the user clicks "Use Original"
- **Then** the bullet is marked as reverted (button changes to "Use Repair") and the reversion is tracked for gate approval

### AC6: Document preview loads resume HTML
- **Given** Gate C is rendered
- **When** the "Resume" tab is active (default)
- **Then** the iframe displays the HTML from `GET /runs/{run_id}/preview/resume`

### AC7: Document preview switches to cover letter
- **Given** the resume preview is displayed
- **When** the user clicks the "Cover Letter" tab
- **Then** the iframe loads HTML from `GET /runs/{run_id}/preview/cover_letter`

### AC8: Approve sends gate approval
- **Given** Gate C is rendered with no reversions
- **When** the user clicks "Approve & Render PDFs"
- **Then** `POST /approve-gate` is called with `action: "approve"` and `modifications: null`

### AC9: Approve with reversions sends modifications
- **Given** the user has reverted bullets 3 and 7
- **When** the user clicks "Approve & Render PDFs"
- **Then** `POST /approve-gate` is called with `action: "modify"` and `modifications: { reverted_bullets: [3, 7] }`

### AC10: Reject triggers re-generation
- **Given** Gate C is rendered
- **When** the user clicks "Reject & Re-Generate" and confirms the modal
- **Then** `POST /approve-gate` is called with `action: "reject"` and the run is marked rejected

### AC11: Download PDF available after completion
- **Given** the run has completed successfully
- **When** the completed state is reached
- **Then** "Download PDF" buttons appear for resume and cover letter

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_lint_dashboard_renders_metrics` -- Render with 6 mock metrics + labels, verify all 6 metric cards present
- `test_lint_dashboard_overall_score` -- Render with overall_score 0.89, verify large display with green color
- `test_lint_metric_pass` -- Render metric with `passed: true`, verify green "PASS" badge
- `test_lint_metric_fail` -- Render metric with `passed: false`, verify red "FAIL" badge
- `test_lint_metric_label_lookup` -- Render metric with key "keyword_coverage", verify label from lint/labels displayed
- `test_quality_results_passed` -- Render with `overall_pass: true`, verify green checkmark and "Passed" text
- `test_quality_results_failed` -- Render with `overall_pass: false`, verify red X and "Failed" text
- `test_quality_failing_ratio` -- Render with `failing_ratio: 0.13` and 15 bullets, verify "2 of 15 bullets" text
- `test_bullet_expand_collapse` -- Click bullet row, verify full text appears; click again, verify collapsed
- `test_repaired_bullet_badge` -- Render repaired bullet, verify purple "Repaired" badge present
- `test_repaired_bullet_diff` -- Expand repaired bullet, verify original (strikethrough) and repaired text shown
- `test_repaired_bullet_reason` -- Expand repaired bullet, verify repair_reason displayed
- `test_use_original_button` -- Click "Use Original", verify button changes to "Use Repair" and reversion tracked
- `test_use_repair_toggle_back` -- Click "Use Original" then "Use Repair", verify reversion cancelled
- `test_document_preview_resume` -- Render with resume tab active, verify iframe srcdoc set
- `test_document_preview_cover_letter_switch` -- Click cover letter tab, verify correct HTML loaded
- `test_document_preview_loading` -- Render while HTML is loading, verify skeleton placeholder
- `test_approve_no_reversions` -- Click approve with no reversions, verify approve action with null modifications
- `test_approve_with_reversions` -- Revert 2 bullets then approve, verify modify action with reverted_bullets
- `test_reject_gate` -- Click reject, confirm modal, verify reject action sent
- `test_download_pdf_visible_after_completion` -- Render in completed state, verify download buttons present
- `test_download_pdf_hidden_during_review` -- Render in pending state, verify no download buttons
- `test_gate_c_testid_attributes` -- Verify all data-testid attributes present

### Integration/E2E Tests
- Covered by Story 12.9 (GUI E2E Integration Tests), test scenarios 9, 11, 12.

## Files to Create/Modify
- `gui/src/components/pipeline/gates/GateCGenerationReview.tsx` -- Gate C container with split-pane layout (create)
- `gui/src/components/pipeline/gates/LintDashboard.tsx` -- Dynamic lint metric grid with labels and pass/fail (create)
- `gui/src/components/pipeline/gates/QualityResults.tsx` -- Quality gate results with bullet list, overall status, and failing ratio (create)
- `gui/src/components/pipeline/gates/RepairedBulletDiff.tsx` -- Before/after diff for repaired bullets with "Use Original" toggle (create)
- `gui/src/components/pipeline/gates/DocumentPreview.tsx` -- Iframe-based document preview with resume/cover letter tabs (create)
- `gui/src/hooks/useLintLabels.ts` -- TanStack Query hook wrapping GET /lint/labels (create)
- `gui/src/hooks/useDocumentPreview.ts` -- TanStack Query hook wrapping GET /runs/{run_id}/preview/{type} (create)
- `gui/src/hooks/useBulletReversions.ts` -- Local state hook tracking "Use Original" reversions for gate approval (create)
- `tests/gui/components/pipeline/gates/GateCGenerationReview.test.tsx` -- Unit tests for lint dashboard, quality results, repair diff, preview, and gate actions (create)
