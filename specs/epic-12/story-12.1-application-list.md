---
id: "12.1"
epic: 12
title: "Application List (Left Rail)"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["11.2", "11.3", "8.1"]
---

# Story 12.1 — Application List (Left Rail)

## User Story
As a user, I want a scrollable list of my captured applications in the Pipeline view's left rail, with filtering and sorting, so that I can quickly find and select any application to view its detail or trigger generation.

## Technical Context

This is PRD Epic 7, Story 7.1. The GAS prototype at `gh-GAS-Career-Studio-Pro/` only made the Stripe application clickable -- all other rows were inert placeholders. The production implementation makes every application interactive with real data fetched from `GET /api/v1/applications/search` (Story 8.1).

### Data Source

The left rail fetches applications via TanStack Query using the `queryKeys.applications.search(params)` key factory from Story 11.4. The query hook:

```typescript
function useApplicationSearch(params: ApplicationSearchParams) {
  return useQuery({
    queryKey: queryKeys.applications.search(params),
    queryFn: () => apiFetch<ApplicationSearchResponse>('/applications/search', {
      method: 'GET',
      // params serialized as query string
    }),
    staleTime: 30_000,
  });
}
```

Response shape (`ApplicationSearchResponse` from `types/api.ts`):
```typescript
interface ApplicationSearchResult {
  application_id: string;
  company: string;
  job_title: string;
  status: ApplicationStatus;
  captured_at: string;  // ISO timestamp
  lint_score: number | null;
}

interface ApplicationSearchResponse {
  results: ApplicationSearchResult[];
  total: number;
}
```

### Component Architecture

```
ApplicationList.tsx (container)
  +-- FilterBar (shared, from Story 11.2)
  +-- ApplicationListItem.tsx (repeated per application)
       +-- StatusBadge (shared, from Story 11.2)
```

### Filter Bar Configuration

The filter bar at the top of the left rail uses the shared `FilterBar` component with these filter configs:

| Filter | Type | Field | Behavior |
|--------|------|-------|----------|
| Status | Dropdown | `status` | Select one of 6 `ApplicationStatus` values, or "All" |
| Search | Text input | `company` + `role` | Debounced (300ms) text search, maps to `company` and `role` query params |
| Date range | Date pair | `since` + `until` | ISO date bounds sent as query params |

Filter changes update the `params` state, which triggers a TanStack Query refetch via key change.

### Sort Behavior

Default sort: most recent first (`captured_at` descending). Additional sort options:
- By status (alphabetical)
- By company name (alphabetical)

Sort is applied client-side on the fetched results (the search endpoint does not support server-side sorting). The sort selector is a small dropdown next to the filter bar.

### Selection State

Clicking an `ApplicationListItem` navigates to `/pipeline/:applicationId` via React Router. The currently selected application is determined by matching `useParams().applicationId` against the list. The selected row receives a visual highlight (left blue border + lighter background, matching the sidebar active-item pattern from Story 11.3).

### List Item Layout

Each `ApplicationListItem` row displays:
- **Company name** (primary text, `font-medium`)
- **Job title** (secondary text, `text-sm text-gray-500`, truncated with ellipsis)
- **StatusBadge** (right-aligned pill)
- **Captured date** (bottom-right, `text-xs text-gray-400`, relative format: "2d ago", "1w ago")

Row height is fixed for consistent scrolling. The list scrolls independently of the main panel via `overflow-y-auto` on the left rail container.

### Empty State

When the search returns zero results:
- If no filters applied: `EmptyState` with "Capture your first job description" message and a link to extension docs
- If filters applied: `EmptyState` with "No applications match your filters" and a "Clear filters" action button

### Loading State

During initial fetch, render `SkeletonLoader` with `variant="table"` and `count={5}` to show 5 placeholder rows.

### SSE Integration

When an `application.captured` SSE event arrives, the TanStack Query cache for `['applications']` is invalidated (already wired in Story 11.4). The list automatically refetches and the new application appears at the top (most recent first).

### data-testid Attributes

| Element | data-testid |
|---------|-------------|
| List container | `application-list` |
| Individual row | `application-list-item-{application_id}` |
| Filter bar | `application-list-filter-bar` |
| Status filter dropdown | `filter-status` |
| Search input | `filter-search` |
| Sort dropdown | `application-list-sort` |
| Empty state | `application-list-empty` |

## Acceptance Criteria

### AC1: Applications render from API data
- **Given** 5 applications exist in the database
- **When** the Pipeline view loads
- **Then** all 5 applications appear in the left rail with correct company, title, status badge, and captured date

### AC2: Clicking an application navigates to its detail
- **Given** the application list is rendered
- **When** the user clicks an application row
- **Then** the URL changes to `/pipeline/{applicationId}` and the row shows the selected highlight

### AC3: Status filter reduces the list
- **Given** 5 applications with mixed statuses (3 captured, 2 drafted)
- **When** the user selects "captured" from the status dropdown
- **Then** only the 3 captured applications appear

### AC4: Text search filters by company and title
- **Given** applications including "Stripe Senior Backend Engineer"
- **When** the user types "stripe" in the search input
- **Then** only Stripe applications appear (case-insensitive)

### AC5: Default sort is most recent first
- **Given** applications captured on different dates
- **When** the list loads with no sort override
- **Then** the most recently captured application appears first

### AC6: Empty state shows when no applications exist
- **Given** an empty database
- **When** the Pipeline view loads
- **Then** the empty state with "Capture your first job description" message is displayed

### AC7: Filtered empty state shows clear action
- **Given** applications exist but none match the current filters
- **When** filters produce zero results
- **Then** the empty state shows "No applications match your filters" with a "Clear filters" button

### AC8: Loading skeleton shown during fetch
- **Given** the application list is loading
- **When** the API request is in flight
- **Then** 5 skeleton placeholder rows are shown

### AC9: SSE drives real-time list updates
- **Given** the application list is rendered
- **When** a new application is captured (SSE `application.captured` event)
- **Then** the list updates to include the new application without page refresh

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_application_list_renders_items` -- Render with mock data of 3 applications, verify 3 `ApplicationListItem` elements present with correct company names
- `test_application_list_item_displays_fields` -- Render a single item, verify company, title, status badge, and date all present
- `test_application_list_selected_highlight` -- Render with a selected applicationId matching one item, verify that item has the selected CSS class
- `test_application_list_empty_no_filters` -- Render with empty results and no active filters, verify "Capture your first job description" text
- `test_application_list_empty_with_filters` -- Render with empty results and active filters, verify "Clear filters" button present
- `test_application_list_loading_skeleton` -- Render in loading state, verify 5 skeleton rows
- `test_application_list_status_filter` -- Select a status filter, verify the query params update
- `test_application_list_search_debounce` -- Type in search, verify debounce (query does not fire on every keystroke)
- `test_application_list_sort_change` -- Change sort dropdown, verify list order changes
- `test_application_list_click_navigates` -- Click a row, verify `navigate` called with correct path
- `test_application_list_testid_attributes` -- Verify all data-testid attributes present

### Integration/E2E Tests
- Covered by Story 12.8 (Pipeline View Assembly) and Story 12.9 (GUI E2E Integration Tests), test scenarios 7-8.

## Files to Create/Modify
- `gui/src/components/pipeline/ApplicationList.tsx` -- Left rail container with filter bar, sort, and list rendering (create)
- `gui/src/components/pipeline/ApplicationListItem.tsx` -- Individual application row with company, title, status, date (create)
- `gui/src/hooks/useApplicationSearch.ts` -- TanStack Query hook wrapping GET /applications/search (create)
- `tests/gui/components/pipeline/ApplicationList.test.tsx` -- Unit tests for ApplicationList and ApplicationListItem (create)
