---
id: "12.4"
epic: 12
title: "Gate A Review UI"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: large
depends_on: ["12.3", "10.4", "10.3"]
---

# Story 12.4 — Gate A Review UI

## User Story
As a user, I want to review the JD analysis before generation proceeds -- seeing role requirements, optional nice-to-haves, potential concerns, and rubric weights -- so that I can confirm or adjust the analysis that will guide atom selection and composition.

## Technical Context

This is PRD Epic 7, Story 7.4. When Gate A is reached during pipeline execution, the `run.gate_reached` SSE event with `gate_name: "gate_a"` fires. The Pipeline View (Story 12.8) transitions from the progress visualization to the Gate A review UI.

### Data Source

Gate state is fetched from `GET /api/v1/runs/{run_id}/pending-gate` (Story 10.4):

```typescript
interface PendingGateResponse {
  run_id: string;
  gate_name: "gate_a";
  status: "pending";
  serialized_state: GateAState;
  created_at: string;
}

interface GateAState {
  application_id: string;
  analysis: {
    role_archetype: string;
    seniority_level: string;
    must_haves: string[];
    nice_to_haves: string[];
    keywords: string[];
    dealbreakers?: string[];  // Optional, Decision 14
    rubric: {
      keyword_coverage: number;    // 0-1 weight
      quantification: number;
      action_verb_strength: number;
      relevance_alignment: number;
      brevity: number;
    };
  };
}
```

### Component Architecture

```
GateAReview.tsx (container)
  +-- AnalysisSummary (role archetype, seniority, requirements)
  +-- DealbreakersCallout (conditional, amber advisory)
  +-- EditableFieldList (must_haves, nice_to_haves, keywords)
  +-- RubricSliders.tsx (weight sliders)
  +-- GateActions (Confirm & Continue, Re-Analyze)
```

### Analysis Summary Section

Displays the top-level analysis fields:
- **Role Archetype:** text display (e.g., "Backend Engineer")
- **Seniority Level:** text display (e.g., "Senior / IC4")
- **Must-Have Requirements:** bulleted list, each item inline-editable
- **Nice-to-Have Requirements:** bulleted list, each item inline-editable
- **Keywords:** tag list, removable and addable

Role archetype and seniority level are also inline-editable -- clicking the text transforms it into an input field. Tab or Enter commits the edit; Escape reverts.

### Dealbreakers Section (Decision 14)

The "Potential Concerns" section is **visible only when `dealbreakers` is non-empty**. It does NOT block generation.

Visual treatment:
- Amber border-left callout box (`border-l-4 border-amber-400 bg-amber-50 p-4`)
- Header: "Potential Concerns" with a warning icon
- Bulleted list of dealbreaker strings
- Subtext: "These concerns are advisory and do not block generation."

When `dealbreakers` is null, undefined, or an empty array, this section does not render.

### Editable Fields

Each must-have, nice-to-have, and keyword is individually editable:
- Click to edit (text becomes an input)
- "+" button at the end of each list to add a new item
- "x" button on each item to remove it
- Changes are tracked in local component state until the user clicks "Confirm & Continue" or "Re-Analyze"

### Rubric Weight Sliders

The `RubricSliders` component renders a slider for each rubric dimension:

| Dimension | Label | Default Weight |
|-----------|-------|---------------|
| `keyword_coverage` | Keyword Coverage | 0.30 |
| `quantification` | Quantification | 0.25 |
| `action_verb_strength` | Action Verb Strength | 0.15 |
| `relevance_alignment` | Relevance Alignment | 0.20 |
| `brevity` | Brevity | 0.10 |

Each slider:
- Range: 0.00 to 1.00, step 0.05
- Displays current value as percentage (e.g., "30%")
- All sliders are independent (they do not need to sum to 1.0 -- normalization happens server-side)
- Styled with Tailwind: `accent-blue-600` for the slider thumb

### Gate Actions

Two action buttons at the bottom:

**"Confirm & Continue" (primary):**
1. Collects all edits (analysis field changes + rubric weight changes)
2. If no edits: `POST /api/v1/runs/{run_id}/approve-gate` with `action: "approve"`, `actor: "user"`, `modifications: null`
3. If edits exist: `POST /api/v1/runs/{run_id}/approve-gate` with `action: "modify"`, `actor: "user"`, `modifications: { must_haves: [...], rubric: {...}, ... }`
4. On success: progress visualization resumes from the next stage

**"Re-Analyze" (secondary/destructive):**
1. Confirmation modal: "This will re-analyze the JD from scratch. Continue?"
2. On confirm: `POST /api/v1/runs/{run_id}/approve-gate` with `action: "reject"`, `actor: "user"`
3. On success: the run is marked rejected; the user must click "Generate" again to start a new run

### Loading State

While `GET /runs/{run_id}/pending-gate` is fetching, show a skeleton layout matching the gate structure: text lines for analysis, a rectangular skeleton for the rubric sliders area, and two button skeletons.

### data-testid Attributes

| Element | data-testid |
|---------|-------------|
| Gate A container | `gate-a-review` |
| Role archetype field | `gate-a-role-archetype` |
| Seniority level field | `gate-a-seniority-level` |
| Must-haves list | `gate-a-must-haves` |
| Nice-to-haves list | `gate-a-nice-to-haves` |
| Keywords list | `gate-a-keywords` |
| Dealbreakers section | `gate-a-dealbreakers` |
| Rubric slider | `rubric-slider-{dimension}` |
| Confirm button | `gate-a-confirm` |
| Re-Analyze button | `gate-a-reject` |

## Acceptance Criteria

### AC1: Gate A renders analysis summary
- **Given** Gate A is reached with a complete analysis
- **When** the gate state is fetched and rendered
- **Then** role archetype, seniority level, must-haves, nice-to-haves, and keywords are all displayed

### AC2: Dealbreakers shown only when present
- **Given** Gate A state with `dealbreakers: ["No Python experience mentioned"]`
- **When** the gate renders
- **Then** the "Potential Concerns" amber callout is visible with the dealbreaker text

### AC3: Dealbreakers hidden when absent
- **Given** Gate A state with `dealbreakers: null` (or empty array)
- **When** the gate renders
- **Then** no "Potential Concerns" section is visible

### AC4: Dealbreakers do not block confirmation (Decision 14)
- **Given** Gate A state with non-empty `dealbreakers`
- **When** the user clicks "Confirm & Continue"
- **Then** the gate is approved and the pipeline resumes -- dealbreakers are advisory only

### AC5: Analysis fields are inline-editable
- **Given** the must-haves list is displayed
- **When** the user clicks a must-have item
- **Then** it transforms into an editable input field

### AC6: Rubric sliders update values
- **Given** the rubric sliders are rendered with default weights
- **When** the user drags the "Keyword Coverage" slider from 0.30 to 0.40
- **Then** the displayed value updates to "40%"

### AC7: Confirm with no edits sends approve action
- **Given** the user has not modified any analysis fields or rubric weights
- **When** the user clicks "Confirm & Continue"
- **Then** `POST /approve-gate` is called with `action: "approve"` and `modifications: null`

### AC8: Confirm with edits sends modify action
- **Given** the user has added a new must-have and changed a rubric weight
- **When** the user clicks "Confirm & Continue"
- **Then** `POST /approve-gate` is called with `action: "modify"` and `modifications` containing the changes

### AC9: Re-Analyze rejects the gate
- **Given** Gate A is rendered
- **When** the user clicks "Re-Analyze" and confirms the modal
- **Then** `POST /approve-gate` is called with `action: "reject"` and the run is marked rejected

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_gate_a_renders_analysis` -- Render with mock gate state, verify role archetype, seniority, must-haves, nice-to-haves, keywords all present
- `test_gate_a_dealbreakers_visible` -- Render with non-empty `dealbreakers`, verify amber callout section present
- `test_gate_a_dealbreakers_hidden_null` -- Render with `dealbreakers: null`, verify no callout section
- `test_gate_a_dealbreakers_hidden_empty` -- Render with `dealbreakers: []`, verify no callout section
- `test_gate_a_inline_edit_must_have` -- Click a must-have item, verify it becomes an input, type new text, verify state updates
- `test_gate_a_add_must_have` -- Click "+" button on must-haves, verify new empty input appears
- `test_gate_a_remove_must_have` -- Click "x" on a must-have, verify it is removed from the list
- `test_rubric_slider_renders_dimensions` -- Render RubricSliders with default rubric, verify all 5 sliders present with correct labels
- `test_rubric_slider_value_update` -- Change slider value, verify displayed percentage updates
- `test_rubric_slider_range` -- Verify slider min=0, max=1, step=0.05
- `test_gate_a_confirm_no_edits` -- Click confirm without editing, verify approve action sent with null modifications
- `test_gate_a_confirm_with_edits` -- Edit must-haves + rubric, click confirm, verify modify action sent with modifications
- `test_gate_a_reject` -- Click Re-Analyze, confirm modal, verify reject action sent
- `test_gate_a_loading_skeleton` -- Render in loading state, verify skeleton elements present
- `test_gate_a_testid_attributes` -- Verify all data-testid attributes present

### Integration/E2E Tests
- Covered by Story 12.9 (GUI E2E Integration Tests). Gate A is optional in the full flow test; verify it renders when gate_a is reached.

## Files to Create/Modify
- `gui/src/components/pipeline/gates/GateAReview.tsx` -- Gate A review container with analysis display, editable fields, and gate actions (create)
- `gui/src/components/pipeline/gates/RubricSliders.tsx` -- Rubric weight slider group component (create)
- `gui/src/components/pipeline/gates/DealbreakersCallout.tsx` -- Conditional amber advisory callout for dealbreakers (create)
- `gui/src/components/pipeline/gates/EditableFieldList.tsx` -- Reusable inline-editable bulleted list with add/remove (create)
- `gui/src/hooks/useGateState.ts` -- TanStack Query hook wrapping GET /runs/{run_id}/pending-gate (create)
- `gui/src/hooks/useGateApproval.ts` -- TanStack Query mutation hook for POST /runs/{run_id}/approve-gate (create)
- `tests/gui/components/pipeline/gates/GateAReview.test.tsx` -- Unit tests for Gate A review and rubric sliders (create)
