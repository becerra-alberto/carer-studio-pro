---
id: "11.6"
epic: 11
title: "Dashboard Attention and Activity View"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: medium
estimation: medium
depends_on: ["11.2", "11.3", "11.4"]
---

# Story 11.6 — Dashboard Attention and Activity View

## User Story
As a user, I want the Dashboard to show a live activity feed of recent events, a quick search bar for finding past applications, and insight charts about my atom health so that I have a complete operational picture without navigating away from the home screen.

## Technical Context

This is PRD Epic 6, Story 6.6 (second half). These components fill the bottom section of the Dashboard, below the summary cards, status breakdown, and needs attention list from Story 11.5.

### Component Architecture

```
DashboardView.tsx (from Story 11.5 — modified to include bottom section)
  +-- SummaryCards.tsx            (Story 11.5)
  +-- StatusBreakdown.tsx         (Story 11.5)
  +-- NeedsAttention.tsx          (Story 11.5)
  +-- <div className="grid grid-cols-2 gap-6">  (new bottom section)
      +-- RecentActivity.tsx      (this story — left column)
      +-- <div className="space-y-6">  (right column)
          +-- QuickSearch.tsx     (this story)
          +-- InsightsCharts.tsx  (this story)
```

### RecentActivity Component

A live event feed driven by SSE events. This is **not** fetched from an API endpoint — it is populated entirely by SSE events received while the Dashboard is mounted.

**Data model:**

```typescript
interface ActivityItem {
  id: string;           // Generated client-side (crypto.randomUUID)
  type: string;         // SSE event type (e.g., "application.captured")
  description: string;  // Human-readable text derived from event
  timestamp: Date;      // Client-side timestamp of when event was received
  data: Record<string, unknown>; // Raw SSE event payload
}
```

**Event type to description mapping:**

| SSE Event Type | Description Template |
|---------------|---------------------|
| `application.captured` | "Application captured" |
| `analysis.completed` | "Analysis completed" |
| `run.completed` | "Run completed" |
| `run.stage_entered` | "Pipeline: {stage}" |
| `run.gate_reached` | "Gate reached: {gate}" |
| `atom.reviewed` | "Atom reviewed: {status}" |
| `atom.scored` | "Atom scored: {overall}" |
| `atom.enriched` | "Atom enriched (v{version})" |

**Rendering:**
- Maximum 20 items displayed (most recent first)
- New items prepend with a Framer Motion `AnimatePresence` fade-in animation
- Each item shows: colored dot for event category, description text, relative timestamp ("2m ago", "just now")
- Dot colors: green for success events (completed, captured), blue for progress (stage_entered), amber for gates (gate_reached), gray for info (reviewed, scored, enriched)

**State management:** Activity items are stored in a local `useState` array inside the component. They are NOT persisted — refreshing the page clears the feed. This aligns with Decision 16 (SSE is best-effort, no replay).

**SSE consumption:** The component registers a secondary SSE listener via the `useSSE` hook from Story 11.4. On each event, it prepends a new `ActivityItem` to the local array (capped at 20 items). This is separate from the SSE→Query bridge in `App.tsx` — the bridge invalidates queries, while `RecentActivity` captures events for display.

**View states:**
- **Populated:** Event feed with items
- **Empty:** "No recent activity" message (fresh page load before any events)
- **Error:** N/A (SSE disconnection doesn't error the component — just stops new items)
- **Refreshing:** New items prepend with animation

### QuickSearch Component

An inline search bar with type-ahead results, using `GET /api/v1/applications/search`.

**Behavior:**
- Text input with search icon and placeholder "Search applications..."
- Debounced: waits 300ms after last keystroke before fetching
- Minimum 2 characters before search fires
- Results rendered as a dropdown below the input (positioned absolutely)
- Each result shows: company name, job title, status badge, captured date
- Clicking a result navigates to `/pipeline?app={application_id}` (Pipeline view with app pre-selected)
- Clicking outside the dropdown or pressing Escape closes it
- Empty results: "No applications matching '{query}'"

**TanStack Query integration:**

```typescript
const { data } = useQuery({
  queryKey: queryKeys.applications.search({ company: query, role: query }),
  queryFn: () => apiFetch<ApplicationSearchResponse>(
    `/applications/search?company=${encodeURIComponent(query)}&limit=5`
  ),
  enabled: query.length >= 2,
  staleTime: 10_000, // 10s — search results can be slightly stale
});
```

Note: The current `GET /applications/search` endpoint accepts `company` and `role` as separate parameters. QuickSearch sends the user's query as the `company` parameter for simplicity. A future enhancement could add a unified `q` parameter on the server.

**View states:**
- **Idle:** Empty search input with placeholder
- **Typing:** Input has text but debounce hasn't fired yet (no results shown)
- **Loading:** Spinner indicator in the input
- **Results:** Dropdown with up to 5 results
- **No results:** "No applications matching..." message
- **Error:** "Search unavailable" message (API error)

### InsightsCharts Component

Visualization of atom health data from `GET /api/v1/atoms/health` and type distribution from `GET /api/v1/dashboard`.

**Three chart sections:**

1. **Atom Type Distribution** — Horizontal bar chart showing count per atom type.
   - Source: derive from dashboard response or a future dedicated endpoint
   - For Phase 1: render from `GET /atoms/health` data — show `pending_count`, `retired_count`, `unquantified_count`, `zero_selection_count` as bars
   - Color-coded by status: pending (amber), retired (gray), unquantified (red), zero-selection (orange)

2. **Recency Buckets** — Horizontal bar chart of atom age distribution.
   - Source: `AtomHealthResponse.recency_buckets`
   - Buckets: `<6mo`, `6-18mo`, `18-36mo`, `3+yr`
   - Color gradient: green (recent) to red (stale)

3. **Coverage Gaps** — List of roles with no atoms.
   - Source: `AtomHealthResponse.coverage_gaps`
   - Each gap: company name + title
   - If no gaps: "No coverage gaps" with green check

**TanStack Query:**

```typescript
const { data: healthData } = useQuery({
  queryKey: queryKeys.atoms.health,
  queryFn: () => apiFetch<AtomHealthResponse>('/atoms/health'),
  staleTime: 60_000, // 1 minute — atom health rarely changes
});
```

**Chart implementation:** Use plain Tailwind-styled `<div>` bars with proportional widths (no charting library). This keeps the bundle small and matches the GAS prototype's approach. Each bar has a label, count, and width proportional to the maximum value in the dataset.

**View states:**
- **Loading:** Chart-shaped skeleton loaders (3 groups)
- **Populated:** Charts with data
- **Empty:** "No data yet" per chart (when database has no atoms)
- **Error:** Hidden (matching view-states.md — insights are hidden on error)

### DashboardView Modification

Extend the `DashboardView` from Story 11.5 to include the bottom section:

```typescript
function DashboardView() {
  // ... existing query from 11.5

  return (
    <div className="p-6 space-y-6" data-testid="dashboard-view">
      <h1 className="text-2xl font-bold">Dashboard</h1>
      <SummaryCards data={data} isLoading={isLoading} isError={isError} />
      <StatusBreakdown data={data} isLoading={isLoading} />
      <NeedsAttention data={data} isLoading={isLoading} />
      {/* Bottom section — this story */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <RecentActivity />
        <div className="space-y-6">
          <QuickSearch />
          <InsightsCharts />
        </div>
      </div>
    </div>
  );
}
```

### data-testid Attributes

| Element | data-testid |
|---------|-------------|
| Recent activity container | `recent-activity` |
| Activity item | `activity-item-{index}` |
| Quick search input | `quick-search-input` |
| Quick search results dropdown | `quick-search-results` |
| Quick search result item | `quick-search-result-{index}` |
| Insights charts container | `insights-charts` |
| Recency buckets chart | `recency-buckets-chart` |
| Coverage gaps list | `coverage-gaps-list` |

### Playwright E2E Test Ports

- FastAPI server: port 18107
- Vite dev server: port 5173

## Acceptance Criteria

### AC1: RecentActivity shows SSE events in real time
- **Given** the Dashboard is open and SSE is connected
- **When** a `POST /api/v1/capture` creates a new application
- **Then** a "Application captured" entry appears in the RecentActivity feed without page refresh

### AC2: RecentActivity prepends new items with animation
- **Given** the activity feed has 3 items
- **When** a new SSE event arrives
- **Then** the new item appears at the top of the list with a fade-in animation

### AC3: RecentActivity caps at 20 items
- **Given** the activity feed has 20 items
- **When** a new SSE event arrives
- **Then** the oldest item is removed and the new item is prepended, maintaining 20 items max

### AC4: RecentActivity empty state
- **Given** the Dashboard has just loaded (no SSE events received yet)
- **When** the RecentActivity component renders
- **Then** "No recent activity" message is displayed

### AC5: QuickSearch returns results on input
- **Given** the search input is focused
- **When** the user types "Stripe" (3+ characters, after 300ms debounce)
- **Then** a dropdown appears with matching applications from `GET /applications/search`

### AC6: QuickSearch minimum characters
- **Given** the search input is focused
- **When** the user types "S" (1 character only)
- **Then** no search request is fired and no dropdown appears

### AC7: QuickSearch result click navigates to Pipeline
- **Given** search results are displayed
- **When** the user clicks a result
- **Then** the router navigates to `/pipeline?app={application_id}`

### AC8: QuickSearch no results state
- **Given** the user searches for "Nonexistent Corp"
- **When** the API returns an empty results array
- **Then** "No applications matching 'Nonexistent Corp'" is displayed in the dropdown

### AC9: QuickSearch dismissal
- **Given** search results are displayed
- **When** the user clicks outside the dropdown or presses Escape
- **Then** the dropdown closes

### AC10: InsightsCharts recency buckets render
- **Given** `GET /atoms/health` returns recency buckets with values
- **When** the InsightsCharts component renders
- **Then** a bar chart shows 4 buckets (`<6mo`, `6-18mo`, `18-36mo`, `3+yr`) with proportional bar widths

### AC11: InsightsCharts coverage gaps render
- **Given** `GET /atoms/health` returns 2 coverage gaps
- **When** the InsightsCharts component renders
- **Then** 2 gap items are listed with company name and title

### AC12: InsightsCharts coverage gaps empty
- **Given** `GET /atoms/health` returns empty `coverage_gaps`
- **When** the InsightsCharts component renders
- **Then** "No coverage gaps" with a green check is shown

### AC13: InsightsCharts empty state
- **Given** the database has no atoms (health endpoint returns zeros)
- **When** the InsightsCharts component renders
- **Then** "No data yet" placeholder is shown for each chart section

### AC14: Dashboard auto-refreshes via SSE — not timer
- **Given** the Dashboard is open
- **When** an `application.captured` SSE event arrives
- **Then** only the dashboard summary and recent activity queries are invalidated (NOT a full page refetch), verified by checking that only `['dashboard']` and `['applications']` queries are refetched

### AC15: data-testid attributes present
- **Given** the Dashboard is rendered with data
- **When** querying the DOM
- **Then** `data-testid="recent-activity"`, `data-testid="quick-search-input"`, and `data-testid="insights-charts"` are all present

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_recent_activity_renders_events` — Push 3 mock SSE events, verify 3 ActivityItem entries rendered
- `test_recent_activity_prepends_newest` — Push 2 events, verify most recent is first in list
- `test_recent_activity_caps_at_20` — Push 25 events, verify only 20 items in DOM
- `test_recent_activity_empty_state` — Mount with no events, verify "No recent activity" text
- `test_recent_activity_event_descriptions` — Push each event type, verify correct description text
- `test_quick_search_debounce` — Type rapidly, verify fetch called only once after 300ms pause
- `test_quick_search_min_chars` — Type 1 character, verify no fetch
- `test_quick_search_renders_results` — Mock API response with 3 results, verify 3 items in dropdown
- `test_quick_search_no_results` — Mock empty API response, verify "No applications matching" message
- `test_quick_search_click_navigates` — Click a result, verify `navigate` called with correct path
- `test_quick_search_escape_closes` — Open dropdown, press Escape, verify dropdown hidden
- `test_quick_search_outside_click_closes` — Open dropdown, click outside, verify dropdown hidden
- `test_insights_recency_buckets` — Mock health data, verify 4 bars rendered with correct labels
- `test_insights_recency_proportional` — Mock health data with known values, verify bar widths proportional to max
- `test_insights_coverage_gaps_populated` — Mock health data with 2 gaps, verify 2 gap items
- `test_insights_coverage_gaps_empty` — Mock health data with no gaps, verify "No coverage gaps"
- `test_insights_empty_state` — Mock health data with all zeros, verify "No data yet" placeholders
- `test_dashboard_bottom_section_testids` — Mount DashboardView, verify bottom section data-testid attributes

### Integration/E2E Tests (Playwright)
- `test_dashboard_sse_realtime_activity` — Start FastAPI (port 18107) + Vite (port 5173). Open Dashboard. POST `/api/v1/capture` to create an application. Verify RecentActivity shows "Application captured" without page refresh.
- `test_dashboard_quick_search` — Start servers. Seed 3 applications. Type company name in QuickSearch. Verify matching results appear in dropdown.
- `test_dashboard_quick_search_navigation` — Search for an application. Click a result. Verify URL changes to `/pipeline?app={id}`.
- `test_dashboard_insights_with_data` — Start server with seeded atoms. Navigate to `/`. Verify recency bucket bars and coverage gaps are rendered.
- `test_dashboard_insights_empty` — Start server with empty database. Navigate to `/`. Verify "No data yet" placeholders.

## Files to Create/Modify
- `gui/src/components/dashboard/RecentActivity.tsx` — Live SSE event feed (create)
- `gui/src/components/dashboard/QuickSearch.tsx` — Search bar with type-ahead results (create)
- `gui/src/components/dashboard/InsightsCharts.tsx` — Atom health visualizations: recency, coverage gaps (create)
- `gui/src/components/dashboard/DashboardView.tsx` — Add bottom section grid with RecentActivity, QuickSearch, InsightsCharts (modify)
- `tests/gui/components/dashboard/RecentActivity.test.tsx` — RecentActivity unit tests (create)
- `tests/gui/components/dashboard/QuickSearch.test.tsx` — QuickSearch unit tests (create)
- `tests/gui/components/dashboard/InsightsCharts.test.tsx` — InsightsCharts unit tests (create)
- `tests/e2e/test_gui_dashboard_bottom.py` — Playwright e2e tests for activity, search, insights (create)
