---
id: "11.5"
epic: 11
title: "Dashboard Summary and Status View"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["11.2", "11.3", "11.4"]
---

# Story 11.5 — Dashboard Summary and Status View

## User Story
As a user, I want the Dashboard to show a summary of my applications (total count, this week, this month, average lint score), a status breakdown, and a list of applications needing attention so that I can see my pipeline health at a glance.

## Technical Context

This is PRD Epic 6, Story 6.6 (first half). The GAS prototype's `Dashboard.tsx` at `gh-GAS-Career-Studio-Pro/src/views/Dashboard.tsx` is an 818-line monolith with 15+ `useState` hooks and hardcoded data. This story decomposes the top section into focused, independently-fetching components.

### Component Architecture

```
DashboardView.tsx
  +-- SummaryCards.tsx         (4 metric cards from GET /dashboard)
  +-- StatusBreakdown.tsx      (stacked bar from GET /dashboard)
  +-- NeedsAttention.tsx       (attention list from GET /dashboard)
```

All three components consume `GET /api/v1/dashboard` (type: `DashboardResponse` from `types/api.ts`). They share a single TanStack Query call at the `DashboardView` level and pass data down as props. This avoids 3 redundant requests to the same endpoint.

### SummaryCards Component

Renders 4 `MetricCard` components in a horizontal row:

| Card | Value Source | Icon | Notes |
|------|-------------|------|-------|
| Total Applications | Sum of all `applications_by_status` values | Briefcase | Always a number (0 when empty) |
| This Week | `this_week_count` | CalendarDays | 0 when no recent captures |
| This Month | `this_month_count` | CalendarRange | 0 when no recent captures |
| Avg Lint Score | `avg_lint_score` | BarChart3 | Display as percentage (e.g., "87%"); show "---" when `null` |

**View states from view-states.md:**
- **Loading:** 4 `SkeletonLoader` card variants with shimmer animation
- **Populated:** Numbers with subtitles. Lint score as percentage with 0 decimals.
- **Empty:** All show 0, lint shows "---"
- **Error:** Grayed cached values if available, OR "Unable to connect" message
- **Refreshing:** Thin progress bar at top; cards update with count-up animation using `CountUp` (extract from GAS prototype's `CountUp.tsx`)

### StatusBreakdown Component

A horizontal stacked bar showing the distribution of application statuses. Each segment is color-coded:

| Status | Color |
|--------|-------|
| captured | gray-400 |
| drafted | blue-400 |
| applied | indigo-500 |
| interviewing | amber-400 |
| rejected | red-400 |
| offer | green-500 |

Below the bar, show a legend with status labels and counts. The bar is proportional to the total count. When total is 0, show an empty bar with "No applications yet" text.

Width of each segment: `(count / total) * 100%`. Minimum visible width: `2%` (so a segment with 1 application out of 100 is still visible).

Framer Motion `layoutId` on segments for smooth transition when counts change.

### NeedsAttention Component

Renders `intermediate_state_applications` from the dashboard response. Each item shows:
- Company name + job title
- Status badge (using `StatusBadge` component)
- Reason text (e.g., "captured with no runs", "drafted with no outputs")
- Action button: "Generate" for captured-no-runs, "View Run" for drafted-no-outputs

**View states:**
- **Populated:** List of attention items with action buttons
- **Empty:** "All clear" with a check icon (EmptyState component)
- **Loading:** 3 skeleton rows

Action buttons are placeholders in this story — they navigate to the Pipeline view in Story 12.x (Epic 12, GUI Pipeline).

### DashboardView Component

Top-level view component rendered at `/`:

```typescript
function DashboardView() {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: queryKeys.dashboard,
    queryFn: () => apiFetch<DashboardResponse>('/dashboard'),
    staleTime: 30_000,
  });

  return (
    <div className="p-6 space-y-6">
      <h1 className="text-2xl font-bold">Dashboard</h1>
      <SummaryCards data={data} isLoading={isLoading} isError={isError} />
      <StatusBreakdown data={data} isLoading={isLoading} />
      <NeedsAttention data={data} isLoading={isLoading} />
    </div>
  );
}
```

Each child component handles its own loading/error/empty rendering based on the props. No `window.__appState`. No `useState` for data.

### data-testid Attributes

For Playwright e2e test selectors:

| Element | data-testid |
|---------|-------------|
| Dashboard view container | `dashboard-view` |
| Summary cards container | `summary-cards` |
| Individual metric card | `metric-card-{label-slug}` (e.g., `metric-card-total-applications`) |
| Status breakdown bar | `status-breakdown` |
| Status segment | `status-segment-{status}` (e.g., `status-segment-captured`) |
| Needs attention list | `needs-attention` |
| Attention item | `attention-item-{index}` |
| Attention action button | `attention-action-{index}` |

### Playwright E2E Test Ports

- FastAPI server: port 18107
- Vite dev server: port 5173 (proxied through Vite to FastAPI for API calls)
- Playwright navigates to `http://localhost:5173/`

## Acceptance Criteria

### AC1: Dashboard loads with real server data
- **Given** the FastAPI server is running with data in the database (at least 1 application)
- **When** the user navigates to `/`
- **Then** the Dashboard renders SummaryCards with actual counts, StatusBreakdown with real status distribution, and NeedsAttention with real intermediate-state applications

### AC2: SummaryCards show correct values
- **Given** the dashboard API returns `this_week_count: 3, this_month_count: 7, avg_lint_score: 0.87`
- **When** the SummaryCards render
- **Then** "This Week" shows 3, "This Month" shows 7, "Avg Lint Score" shows "87%"

### AC3: SummaryCards empty state
- **Given** an empty database (no applications)
- **When** the Dashboard loads
- **Then** all cards show 0, lint score shows "---"

### AC4: SummaryCards loading state
- **Given** the Dashboard is fetching data
- **When** the request is in flight
- **Then** 4 skeleton card loaders are visible with shimmer animation

### AC5: StatusBreakdown renders proportional bar
- **Given** `applications_by_status` has `captured: 5, drafted: 3, applied: 2, interviewing: 0, rejected: 0, offer: 0`
- **When** the StatusBreakdown renders
- **Then** the captured segment is 50% width, drafted is 30%, applied is 20%, and zero-count statuses are not rendered

### AC6: StatusBreakdown empty state
- **Given** all status counts are 0
- **When** the StatusBreakdown renders
- **Then** an empty bar with "No applications yet" text is shown

### AC7: NeedsAttention renders items with actions
- **Given** `intermediate_state_applications` contains 2 items
- **When** the NeedsAttention component renders
- **Then** 2 items are listed with company, title, status badge, reason, and action button

### AC8: NeedsAttention empty state
- **Given** `intermediate_state_applications` is an empty array
- **When** the NeedsAttention component renders
- **Then** "All clear" empty state with check icon is shown

### AC9: Dashboard error state
- **Given** the FastAPI server is not running
- **When** the Dashboard fetches data and the request fails
- **Then** an error state is rendered (grayed cached values or "Unable to connect" message)

### AC10: No window.__appState or hardcoded data
- **Given** the Dashboard source code
- **When** searching for `window.__appState` or hardcoded JSON data arrays
- **Then** zero matches are found — all data comes from `apiFetch` via TanStack Query

### AC11: data-testid attributes present
- **Given** the Dashboard is rendered with data
- **When** querying the DOM
- **Then** `data-testid="dashboard-view"`, `data-testid="summary-cards"`, `data-testid="status-breakdown"`, and `data-testid="needs-attention"` are present

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_summary_cards_populated` — Render SummaryCards with mock DashboardResponse, verify 4 cards with correct values
- `test_summary_cards_loading` — Render with `isLoading: true`, verify 4 skeleton loaders
- `test_summary_cards_empty` — Render with all zeros and null lint score, verify "0" and "---"
- `test_summary_cards_lint_percentage` — Render with `avg_lint_score: 0.87`, verify "87%" displayed
- `test_status_breakdown_proportional` — Render with known counts, verify segment widths sum to 100%
- `test_status_breakdown_empty` — Render with all zero counts, verify "No applications yet"
- `test_status_breakdown_legend` — Render with data, verify legend shows labels and counts
- `test_needs_attention_populated` — Render with 2 intermediate items, verify 2 list entries with action buttons
- `test_needs_attention_empty` — Render with empty array, verify "All clear" EmptyState
- `test_needs_attention_action_buttons` — Render items, click action button, verify callback fired
- `test_dashboard_view_fetches_data` — Mount DashboardView with mock query, verify useQuery called with correct key
- `test_dashboard_view_testids` — Mount DashboardView, verify all data-testid attributes present

### Integration/E2E Tests (Playwright)
- `test_dashboard_loads_with_data` — Start FastAPI (port 18107) with seeded data. Start Vite dev (port 5173). Navigate to `/`. Verify summary cards show non-zero values. Verify status breakdown bar has colored segments. Verify needs-attention items visible.
- `test_dashboard_empty_state` — Start FastAPI with empty database. Navigate to `/`. Verify all cards show 0, lint shows "---", status bar empty, needs attention shows "All clear".
- `test_dashboard_error_state` — Navigate to `/` without FastAPI running (or shut it down). Verify error state rendered.
- `test_dashboard_testid_selectors` — Navigate to populated dashboard. Verify `data-testid="dashboard-view"`, `data-testid="summary-cards"`, `data-testid="status-breakdown"`, `data-testid="needs-attention"` all present.

## Files to Create/Modify
- `gui/src/components/dashboard/DashboardView.tsx` — Top-level Dashboard view with TanStack Query fetch (create)
- `gui/src/components/dashboard/SummaryCards.tsx` — 4 metric cards: total, week, month, lint score (create)
- `gui/src/components/dashboard/StatusBreakdown.tsx` — Horizontal stacked status bar with legend (create)
- `gui/src/components/dashboard/NeedsAttention.tsx` — Attention items list with action buttons (create)
- `gui/src/routes.tsx` — Update Dashboard route to render DashboardView (modify)
- `tests/gui/components/dashboard/SummaryCards.test.tsx` — SummaryCards unit tests (create)
- `tests/gui/components/dashboard/StatusBreakdown.test.tsx` — StatusBreakdown unit tests (create)
- `tests/gui/components/dashboard/NeedsAttention.test.tsx` — NeedsAttention unit tests (create)
- `tests/gui/components/dashboard/DashboardView.test.tsx` — DashboardView integration test (create)
- `tests/e2e/test_gui_dashboard.py` — Playwright e2e tests for Dashboard with real server (create)
