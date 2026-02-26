---
id: "12.3"
epic: 12
title: "Pipeline Progress Visualization"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: large
depends_on: ["11.4", "10.5"]
---

# Story 12.3 — Pipeline Progress Visualization

## User Story
As a user, I want to see a real-time visualization of the generation pipeline stages after clicking "Generate" so that I understand what the system is doing and how far along it is.

## Technical Context

This is PRD Epic 7, Story 7.3. After the "Generate" button is clicked (Story 12.2), the main panel transitions from the detail header to a pipeline progress visualization. SSE events from `GET /api/v1/events/stream` drive real-time updates.

### SSE Events for Pipeline Progress

The pipeline emits these SSE event types during generation (added in Epic 10 / backend foundation):

```typescript
// Extended SSE event types for pipeline progress
type PipelineSSEEvent =
  | { type: "run.started"; data: { run_id: string; application_id: string } }
  | { type: "run.stage_entered"; data: { run_id: string; stage: string; timestamp: string } }
  | { type: "run.stage_completed"; data: { run_id: string; stage: string; duration_ms: number; timestamp: string } }
  | { type: "run.gate_reached"; data: { run_id: string; gate_name: string } }
  | { type: "run.completed"; data: { run_id: string; application_id: string } }
  | { type: "run.failed"; data: { run_id: string; error: string } };
```

These are consumed by the `useSSE` hook (Story 11.4). The Pipeline Progress component listens for events matching the current `run_id`.

### Stage Definitions

The pipeline runs through these stages in order:

| Order | Stage Key | Display Label | Parallel? |
|-------|-----------|--------------|-----------|
| 1 | `scoring` | Scoring atoms | No |
| 2 | `enrichment` | Enriching atoms | No |
| 3 | `analysis` | Analyzing job description | No |
| 4 | `retrieval` | Retrieving relevant atoms | No |
| 5 | `gate_a` | Gate A: Analysis Review | No (HITL) |
| 6 | `gate_b` | Gate B: Atom Selection | No (HITL) |
| 7a | `compose_resume` | Composing resume | Yes (parallel) |
| 7b | `compose_cover_letter` | Composing cover letter | Yes (parallel) |
| 8 | `linting` | Linting output | No |
| 9 | `quality_gate` | Quality check | No |
| 10 | `gate_c` | Gate C: Generation Review | No (HITL) |
| 11 | `rendering` | Rendering PDFs | No |
| 12 | `delivery` | Delivering outputs | No |

Stages 7a and 7b run in parallel. The visualization shows them as two branches from a single node that merge back at stage 8.

### Component Architecture

```
PipelineProgress.tsx (container)
  +-- StageItem.tsx (repeated per stage)
  +-- ParallelStageGroup.tsx (wraps 7a + 7b)
```

### Stage States

Each `StageItem` can be in one of four states:

| State | Visual | Trigger |
|-------|--------|---------|
| `pending` | Hollow gray circle, gray label | Default for all future stages |
| `active` | Filled blue circle with pulse animation, bold label | `run.stage_entered` event |
| `completed` | Filled green circle with checkmark icon, duration badge | `run.stage_completed` event |
| `gate_waiting` | Filled amber circle with pause icon, "Waiting for review" label | `run.gate_reached` event |

### Stage Transitions

The progress state is managed via a `useReducer`:

```typescript
type StageStatus = 'pending' | 'active' | 'completed' | 'gate_waiting' | 'failed';

interface StageState {
  status: StageStatus;
  enteredAt?: string;
  duration_ms?: number;
}

type ProgressState = Record<string, StageState>;
```

The reducer processes SSE events:
- `run.stage_entered` -- Set stage to `active`, set `enteredAt`
- `run.stage_completed` -- Set stage to `completed`, set `duration_ms`
- `run.gate_reached` -- Set gate stage to `gate_waiting`
- `run.failed` -- Set current active stage to `failed`

### Parallel Stage Visualization

Stages `compose_resume` and `compose_cover_letter` are displayed as two branches:

```
   [Retrieval] ---- completed
        |
   +----+----+
   |         |
[Resume]  [Cover Letter]   <-- both can be active simultaneously
   |         |
   +----+----+
        |
   [Linting] ---- pending
```

The `ParallelStageGroup` component renders two `StageItem` children side-by-side with connecting lines. Framer Motion `layout` animation handles the branch-and-merge visual.

### Gate Transition

When a `run.gate_reached` event arrives:
1. The corresponding stage transitions to `gate_waiting` (amber)
2. The parent view (PipelineView, Story 12.8) transitions to the gate review UI (Stories 12.4-12.6)
3. The progress visualization remains visible but secondary (collapsed or sidebar position, depending on layout)

### Duration Display

Completed stages show a duration badge: `"2.3s"`, `"15.1s"`, etc. The duration comes from the `run.stage_completed` event's `duration_ms` field. Format: seconds with one decimal for durations < 60s, `"1m 23s"` for longer.

### Reconnect Reconciliation (Decision 16)

If the SSE connection drops and reconnects, the progress state may be stale. On reconnect, the component falls back to polling `GET /api/v1/runs/{run_id}/pending-gate` to determine the current pipeline position. If the run is already at a gate or completed, the state is updated accordingly.

### Framer Motion Animations

- Stage entrance: `AnimatePresence` with `initial={{ opacity: 0, y: 10 }}`, `animate={{ opacity: 1, y: 0 }}`
- Active pulse: `animate={{ scale: [1, 1.1, 1] }}` with `transition={{ repeat: Infinity, duration: 1.5 }}`
- Completion: `animate={{ scale: [1, 1.2, 1] }}` with checkmark icon fade-in
- Duration badge: `initial={{ opacity: 0, x: -10 }}`, `animate={{ opacity: 1, x: 0 }}`

### data-testid Attributes

| Element | data-testid |
|---------|-------------|
| Progress container | `pipeline-progress` |
| Stage item | `stage-{stage_key}` |
| Stage status indicator | `stage-status-{stage_key}` |
| Duration badge | `stage-duration-{stage_key}` |
| Parallel group | `parallel-stage-group` |

## Acceptance Criteria

### AC1: All stages render in correct order
- **Given** the pipeline progress component is rendered
- **When** generation has started
- **Then** all 12 stages appear in the correct order with appropriate labels

### AC2: Active stage highlighted with animation
- **Given** the pipeline is at the "scoring" stage
- **When** `run.stage_entered` with `stage: "scoring"` is received
- **Then** the scoring stage shows the blue filled circle with pulse animation

### AC3: Completed stage shows duration
- **Given** the scoring stage was active
- **When** `run.stage_completed` with `stage: "scoring"` and `duration_ms: 15200` is received
- **Then** the scoring stage shows a green checkmark and "15.2s" duration badge

### AC4: Parallel stages render as branches
- **Given** the pipeline has passed retrieval
- **When** `compose_resume` and `compose_cover_letter` stages become active
- **Then** both stages render side-by-side as a branching visual

### AC5: Gate waiting state shows amber indicator
- **Given** the pipeline is running
- **When** `run.gate_reached` with `gate_name: "gate_b"` is received
- **Then** the Gate B stage shows amber with a "Waiting for review" label

### AC6: Gate reached triggers view transition
- **Given** the progress visualization is active
- **When** `run.gate_reached` event fires
- **Then** the parent view transitions to the corresponding gate review UI

### AC7: Failed stage shows error state
- **Given** the pipeline is running
- **When** `run.failed` with `error: "Scoring failed"` is received
- **Then** the currently active stage shows a red error indicator

### AC8: SSE reconnect reconciles state
- **Given** the SSE connection drops and reconnects
- **When** the component detects reconnection
- **Then** it polls the run status to reconcile the progress state

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_progress_renders_all_stages` -- Render PipelineProgress, verify all 12 stage labels present in correct order
- `test_stage_item_pending` -- Render StageItem with `status: "pending"`, verify gray circle and label
- `test_stage_item_active` -- Render StageItem with `status: "active"`, verify blue circle present
- `test_stage_item_completed` -- Render StageItem with `status: "completed"` and `duration_ms: 5000`, verify green checkmark and "5.0s" badge
- `test_stage_item_gate_waiting` -- Render StageItem with `status: "gate_waiting"`, verify amber circle and "Waiting for review" text
- `test_stage_item_failed` -- Render StageItem with `status: "failed"`, verify red indicator
- `test_progress_reducer_stage_entered` -- Dispatch `run.stage_entered` event, verify stage status changes to `active`
- `test_progress_reducer_stage_completed` -- Dispatch `run.stage_completed` event, verify status changes to `completed` with duration
- `test_progress_reducer_gate_reached` -- Dispatch `run.gate_reached` event, verify stage status changes to `gate_waiting`
- `test_parallel_stage_group_renders_two` -- Render ParallelStageGroup, verify two StageItem children rendered side-by-side
- `test_duration_format_seconds` -- Verify `duration_ms: 2345` formats as "2.3s"
- `test_duration_format_minutes` -- Verify `duration_ms: 83000` formats as "1m 23s"
- `test_progress_testid_attributes` -- Verify all data-testid attributes present

### Integration/E2E Tests
- Covered by Story 12.9 (GUI E2E Integration Tests), test scenario 9.

## Files to Create/Modify
- `gui/src/components/pipeline/PipelineProgress.tsx` -- Main progress visualization container with stage list and SSE-driven state (create)
- `gui/src/components/pipeline/StageItem.tsx` -- Individual stage row with state-driven visuals and duration badge (create)
- `gui/src/components/pipeline/ParallelStageGroup.tsx` -- Branch-and-merge wrapper for parallel composition stages (create)
- `gui/src/hooks/usePipelineProgress.ts` -- useReducer hook managing pipeline stage state from SSE events (create)
- `tests/gui/components/pipeline/PipelineProgress.test.tsx` -- Unit tests for progress visualization and stage states (create)
