---
id: "12.8"
epic: 12
title: "Pipeline View Assembly"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: large
depends_on: ["12.1", "12.2", "12.3", "12.4", "12.5", "12.6", "12.7"]
---

# Story 12.8 — Pipeline View Assembly

## User Story
As a user, I want the Pipeline view to seamlessly assemble the application list, detail header, progress visualization, all three gate review UIs, and run history into a cohesive two-panel layout with SSE-driven state transitions so that the entire generation flow works end-to-end in the browser.

## Technical Context

This is the assembly story that wires all Pipeline sub-components (Stories 12.1-12.7) into the complete Pipeline view. It does not create new visual components -- it orchestrates existing ones through a state machine, React Router integration, and SSE-driven transitions.

The GAS prototype's Pipeline view (`gh-GAS-Career-Studio-Pro/src/views/Pipeline.tsx`) is an 882-line monolith with 20+ useState hooks. This production implementation decomposes it into focused components with a clear state machine.

### Two-Panel Layout

```
+--------------------+------------------------------------------+
|                    |                                          |
| ApplicationList    |  Main Panel                              |
| (Story 12.1)       |  (state-dependent content)               |
| 320px, fixed       |  flex-1                                  |
|                    |                                          |
| Filter + Sort      |  [Detail Header]  (12.2)                |
| [App Row]          |  [Progress Viz]   (12.3)                |
| [App Row]          |  [Gate A/B/C]     (12.4/5/6)            |
| [App Row]          |  [Run History]    (12.7)                |
|                    |                                          |
+--------------------+------------------------------------------+
```

Layout implementation:
- Container: `flex h-full` (full height of main content area from Shell)
- Left rail: `w-80 flex-shrink-0 border-r border-gray-200 overflow-y-auto`
- Main panel: `flex-1 overflow-y-auto p-6`
- Left rail border and background match the sidebar aesthetic from Story 11.3

### Main Panel State Machine

The main panel content is driven by a state machine:

```typescript
type PipelineViewState =
  | { kind: "empty" }                                  // No application selected
  | { kind: "detail"; applicationId: string }          // Application selected, idle
  | { kind: "generating"; applicationId: string; runId: string }  // Generation in progress
  | { kind: "gate_a"; applicationId: string; runId: string }      // Gate A review
  | { kind: "gate_b"; applicationId: string; runId: string }      // Gate B review
  | { kind: "gate_c"; applicationId: string; runId: string }      // Gate C review
  | { kind: "completed"; applicationId: string; runId: string };  // Run completed
```

**State transitions:**

| From | Event | To |
|------|-------|----|
| `empty` | URL has `:applicationId` | `detail` |
| `detail` | User clicks "Generate" | `generating` |
| `generating` | SSE `run.gate_reached` (gate_a) | `gate_a` |
| `generating` | SSE `run.gate_reached` (gate_b) | `gate_b` |
| `gate_a` | Gate approved | `generating` |
| `gate_b` | Gate approved | `generating` |
| `generating` | SSE `run.gate_reached` (gate_c) | `gate_c` |
| `gate_c` | Gate approved | `generating` (briefly, then `completed`) |
| `generating` | SSE `run.completed` | `completed` |
| `generating` | SSE `run.failed` | `detail` (with error toast) |
| `gate_*` | Gate rejected | `detail` (run marked rejected) |
| any | URL changes to different `:applicationId` | `detail` |
| any | URL changes to `/pipeline` (no id) | `empty` |

The state machine is implemented via `useReducer` with SSE events dispatched through the SSE-to-Query bridge (Story 11.4). The reducer filters events by `run_id` to ensure only events for the current run trigger transitions.

### React Router Integration

Routes handled by the Pipeline view:

```typescript
// In routes.tsx
{
  path: "pipeline",
  element: <PipelineView />,
  children: [
    { index: true, element: null },  // empty state
    { path: ":applicationId", element: null },  // selected state
  ],
}
```

The `PipelineView` component reads `useParams().applicationId` to determine which application is selected. The main panel content is rendered based on the state machine (not via nested `<Outlet />`), because the state machine has more states than the router has routes. The router provides the application selection; the state machine provides the generation flow state.

URL-driven selection: navigating directly to `/pipeline/abc-123` selects that application and transitions to the `detail` state.

### SSE Event Handling

The PipelineView registers a secondary SSE handler (in addition to the global bridge in App.tsx) for pipeline-specific events:

```typescript
useSSE(useCallback((event: SSEEvent) => {
  // Only handle events for the current run
  if ('run_id' in event.data && event.data.run_id === currentRunId) {
    switch (event.type) {
      case 'run.stage_entered':
      case 'run.stage_completed':
        // Forward to PipelineProgress reducer
        dispatchProgress(event);
        break;
      case 'run.gate_reached':
        // Transition state machine to gate view
        dispatch({ type: 'GATE_REACHED', gate: event.data.gate_name });
        break;
      case 'run.completed':
        dispatch({ type: 'RUN_COMPLETED' });
        break;
      case 'run.failed':
        dispatch({ type: 'RUN_FAILED', error: event.data.error });
        break;
    }
  }
}, [currentRunId]));
```

### SSE Reconnect Reconciliation (Decision 16)

On SSE reconnect (detected by the hook's error/reopen cycle), the component reconciles by:
1. Polling `GET /api/v1/runs/{run_id}/pending-gate` to check if a gate is pending
2. If a pending gate exists: transition to the corresponding gate state
3. If no pending gate: poll `GET /api/v1/tasks/{task_id}` to check run status
4. Update the state machine accordingly

This ensures no gate transition is missed during an SSE dropout.

### Error Boundaries

Each section of the main panel is wrapped in a React error boundary:

```
<ErrorBoundary fallback={<ErrorState error="..." onRetry={...} />}>
  {mainPanelContent}
</ErrorBoundary>
```

Error boundaries prevent a failure in one component (e.g., Gate B provenance fetch) from crashing the entire Pipeline view. The `ErrorState` component from Story 11.2 provides the fallback with a retry button.

### Loading States

| State | Loading Display |
|-------|----------------|
| Application list loading | SkeletonLoader in left rail |
| Application detail loading | Skeleton in main panel |
| Gate state loading | Skeleton matching gate layout |
| SSE not yet connected | Subtle "Connecting..." indicator |

### Completed State

When a run completes (`run.completed` event):
- The progress visualization shows all stages completed with green checkmarks
- A success toast: "PDFs delivered to output directory"
- Download buttons appear for resume and cover letter
- The detail header's status is refreshed (may advance to "drafted")
- The run appears in the run history section

### data-testid Attributes

| Element | data-testid |
|---------|-------------|
| Pipeline view container | `pipeline-view` |
| Left rail | `pipeline-left-rail` |
| Main panel | `pipeline-main-panel` |
| Empty state | `pipeline-empty-state` |
| Main panel content | `pipeline-content-{state.kind}` |

## Acceptance Criteria

### AC1: Two-panel layout renders
- **Given** the Pipeline view is navigated to
- **When** the page loads
- **Then** the left rail (application list) and main panel are rendered in a flex layout

### AC2: Empty state when no application selected
- **Given** the URL is `/pipeline` (no application ID)
- **When** the Pipeline view renders
- **Then** the main panel shows the empty state: "Select an application to begin"

### AC3: Application selection via URL
- **Given** the URL is `/pipeline/abc-123`
- **When** the Pipeline view renders
- **Then** application `abc-123` is selected in the left rail and its detail header renders in the main panel

### AC4: Generate transitions to progress view
- **Given** an application is selected and the detail header is showing
- **When** the user clicks "Generate"
- **Then** the main panel transitions to the pipeline progress visualization

### AC5: Gate reached transitions to gate UI
- **Given** the pipeline is generating
- **When** `run.gate_reached` with `gate_name: "gate_b"` SSE event arrives
- **Then** the main panel transitions to the Gate B review UI

### AC6: Gate approval resumes progress
- **Given** Gate B review is displayed
- **When** the user approves the gate
- **Then** the main panel transitions back to the progress visualization with composition stages active

### AC7: Run completed shows success state
- **Given** the pipeline is generating
- **When** `run.completed` SSE event arrives
- **Then** a success toast appears, download buttons are visible, and the run appears in history

### AC8: Run failed returns to detail with error
- **Given** the pipeline is generating
- **When** `run.failed` SSE event arrives
- **Then** the main panel returns to the detail view and an error toast is displayed

### AC9: Switching applications resets state
- **Given** Gate B is being reviewed for application A
- **When** the user clicks application B in the left rail
- **Then** the main panel resets to the detail state for application B

### AC10: SSE reconnect reconciles state
- **Given** the SSE connection dropped during generation
- **When** the connection reconnects
- **Then** the component polls to determine the current run state and updates accordingly

### AC11: Error boundaries contain failures
- **Given** the Gate B provenance fetch throws an error
- **When** the error occurs during rendering
- **Then** only the gate section shows the error state; the left rail and navigation remain functional

### AC12: Full pipeline flow works end-to-end
- **Given** an application is selected
- **When** the user clicks Generate, approves Gate A, approves Gate B, approves Gate C
- **Then** the pipeline completes and PDFs are downloadable

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_pipeline_view_two_panel_layout` -- Render PipelineView, verify left rail and main panel present
- `test_pipeline_view_empty_state` -- Render at `/pipeline`, verify empty state message
- `test_pipeline_view_url_selection` -- Render at `/pipeline/abc-123`, verify application detail renders
- `test_state_machine_empty_to_detail` -- Dispatch URL change with applicationId, verify state transitions to `detail`
- `test_state_machine_detail_to_generating` -- Dispatch generate action, verify state transitions to `generating`
- `test_state_machine_generating_to_gate_b` -- Dispatch `run.gate_reached` (gate_b), verify state transitions to `gate_b`
- `test_state_machine_gate_b_to_generating` -- Dispatch gate approved, verify state returns to `generating`
- `test_state_machine_generating_to_completed` -- Dispatch `run.completed`, verify state transitions to `completed`
- `test_state_machine_generating_to_failed` -- Dispatch `run.failed`, verify state returns to `detail`
- `test_state_machine_switch_application` -- Change applicationId while in gate state, verify reset to `detail`
- `test_sse_filters_by_run_id` -- Dispatch SSE event with wrong run_id, verify state unchanged
- `test_completed_state_shows_toast` -- Transition to completed, verify success toast rendered
- `test_failed_state_shows_error_toast` -- Transition to failed, verify error toast rendered
- `test_pipeline_view_testid_attributes` -- Verify all data-testid attributes present

### Integration/E2E Tests
- Covered by Story 12.9 (GUI E2E Integration Tests), test scenario 9 (full pipeline flow).

## Files to Create/Modify
- `gui/src/components/pipeline/PipelineView.tsx` -- Main Pipeline view assembling left rail + state-driven main panel (create)
- `gui/src/hooks/usePipelineStateMachine.ts` -- useReducer hook for pipeline view state machine (create)
- `gui/src/routes.tsx` -- Add Pipeline routes: `/pipeline` and `/pipeline/:applicationId` (modify)
- `tests/gui/components/pipeline/PipelineView.test.tsx` -- Unit tests for layout, state machine, and SSE-driven transitions (create)
