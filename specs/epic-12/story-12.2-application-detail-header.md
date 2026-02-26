---
id: "12.2"
epic: 12
title: "Application Detail Header"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["12.1", "8.1", "10.5"]
---

# Story 12.2 — Application Detail Header

## User Story
As a user, I want to see the full detail of a selected application -- company, title, location, status lifecycle, and a "Generate" button -- so that I can review the application and trigger tailored resume/cover letter generation.

## Technical Context

This is PRD Epic 7, Story 7.2. When an application is selected in the left rail (Story 12.1), the main panel renders the detail header. Data comes from `GET /api/v1/applications/{id}` (Story 8.1).

### Data Source

```typescript
function useApplicationDetail(id: string) {
  return useQuery({
    queryKey: queryKeys.applications.detail(id),
    queryFn: () => apiFetch<ApplicationDetailResponse>(`/applications/${id}`),
    staleTime: 30_000,
  });
}
```

The `ApplicationDetailResponse` from Story 8.1 includes:
- `application_id`, `company`, `job_title`, `location`, `work_arrangement`, `source_url`, `status`, `captured_at`
- `analysis` -- JD analysis summary (if analyzed)
- `runs` -- list of past generation runs
- `status_history` -- status transition records
- `feedback` -- recruiter/interviewer feedback

### Component Architecture

```
ApplicationDetailHeader.tsx (container)
  +-- StatusStepper.tsx (lifecycle visualization)
  +-- StatusDropdown (inline, for manual status advancement)
  +-- GenerateButton (primary CTA)
```

### Status Stepper

A horizontal stepper showing the application lifecycle stages:

```
Captured --> Drafted --> Applied --> Interviewing --> Offer / Rejected
```

Implementation:
- Each stage is a circle + label in a horizontal flex row
- Completed stages: filled circle (green) + solid connector line
- Current stage: filled circle (blue) + pulsing ring animation (Framer Motion)
- Future stages: hollow circle (gray) + dashed connector line
- "Rejected" is a terminal branch that renders in red when active, replacing all stages after the rejection point

The stepper derives its state from the `status` field on the application. The stages are ordered: `captured` (0) < `drafted` (1) < `applied` (2) < `interviewing` (3) < `offer` (4). `rejected` is a special terminal state that can occur at any point.

### Status Dropdown

A small dropdown next to the stepper allowing manual status advancement. When the user selects a new status:

1. Confirmation modal: "Advance status to {newStatus}?"
2. On confirm: `POST /api/v1/applications/{id}/status` with `{ status: newStatus, actor: "user", notes: "" }`
3. On success: invalidate `queryKeys.applications.detail(id)` and `queryKeys.dashboard`
4. Toast notification: "Status updated to {newStatus}"

The dropdown only shows forward transitions (cannot go backward). For example, a "drafted" application shows: Applied, Interviewing, Offer, Rejected.

### Generate Button

The primary CTA "Generate" button triggers `POST /api/v1/applications/{id}/generate` (Story 10.5):
- Button is primary blue, prominent, right-aligned in the header
- Disabled states:
  - During an active run (button shows "Generating..." with spinner)
  - If no analysis exists yet (button shows "Analyze First" -- this state is handled by the pipeline flow; the button actually triggers analysis as the first stage of generation)
- On click: triggers the async generation endpoint, transitions the main panel to the Pipeline Progress Visualization (Story 12.3)

### Header Layout

```
+------------------------------------------------------------------+
| [Company Name]                              [Generate] button     |
| [Job Title]                                                       |
| [Location] . [Work Arrangement] . [Source URL link]               |
+------------------------------------------------------------------+
| [Status Stepper: Captured -> Drafted -> Applied -> ...]           |
| [Status Dropdown: "Advance to..."]                                |
+------------------------------------------------------------------+
```

The header uses Tailwind extracted from the GAS prototype:
- Card container: `bg-white rounded-xl shadow-sm border border-gray-100 p-6`
- Company name: `text-2xl font-bold text-gray-900`
- Job title: `text-lg text-gray-600`
- Metadata row: `text-sm text-gray-500` with dot separators
- Source URL: `text-blue-600 hover:underline` truncated with ellipsis

### Loading State

While `useApplicationDetail` is fetching, render a skeleton: two lines of text skeleton (company + title), a rectangular skeleton for the stepper, and a disabled button skeleton.

### data-testid Attributes

| Element | data-testid |
|---------|-------------|
| Header container | `application-detail-header` |
| Company name | `detail-company` |
| Job title | `detail-job-title` |
| Location | `detail-location` |
| Source URL link | `detail-source-url` |
| Status stepper | `status-stepper` |
| Stepper stage | `stepper-stage-{status}` |
| Status dropdown | `status-dropdown` |
| Generate button | `generate-button` |

## Acceptance Criteria

### AC1: Detail header renders all application fields
- **Given** an application with company "Stripe", title "Senior Backend Engineer", location "San Francisco, CA", arrangement "Remote"
- **When** the application is selected
- **Then** the header displays all four fields correctly

### AC2: Status stepper shows correct progress
- **Given** an application with status "drafted"
- **When** the detail header renders
- **Then** the stepper shows "Captured" as completed (green), "Drafted" as current (blue), and remaining stages as future (gray)

### AC3: Status stepper handles rejected state
- **Given** an application with status "rejected"
- **When** the detail header renders
- **Then** the stepper shows "Rejected" as a red terminal state

### AC4: Status dropdown advances status via API
- **Given** an application with status "drafted"
- **When** the user selects "Applied" from the status dropdown and confirms
- **Then** `POST /api/v1/applications/{id}/status` is called with `status: "applied"` and `actor: "user"`, and the stepper updates

### AC5: Generate button triggers generation
- **Given** an application in the detail view
- **When** the user clicks the "Generate" button
- **Then** `POST /api/v1/applications/{id}/generate` is called and the view transitions to the pipeline progress visualization

### AC6: Generate button disabled during active run
- **Given** an application with an active generation run
- **When** the detail header renders
- **Then** the Generate button shows "Generating..." with a spinner and is disabled

### AC7: Source URL renders as clickable link
- **Given** an application with `source_url: "https://stripe.com/jobs/123"`
- **When** the detail header renders
- **Then** the source URL is a clickable link that opens in a new tab

### AC8: Loading skeleton shown during fetch
- **Given** the application detail is loading
- **When** the fetch is in flight
- **Then** a skeleton placeholder is shown for the header area

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_detail_header_renders_fields` -- Render with mock application data, verify company, title, location, arrangement all present
- `test_detail_header_source_url_link` -- Render with source_url, verify anchor tag with `target="_blank"` and correct href
- `test_status_stepper_captured` -- Render stepper with status "captured", verify only first stage is active
- `test_status_stepper_drafted` -- Render stepper with status "drafted", verify first two stages completed/active
- `test_status_stepper_rejected` -- Render stepper with status "rejected", verify red terminal state rendered
- `test_status_stepper_offer` -- Render stepper with status "offer", verify all stages completed up to offer
- `test_status_dropdown_shows_forward_only` -- Render dropdown for "drafted" status, verify only "Applied", "Interviewing", "Offer", "Rejected" options shown
- `test_status_dropdown_triggers_api` -- Select a new status, confirm modal, verify POST called with correct body
- `test_generate_button_click` -- Click Generate, verify POST /applications/{id}/generate called
- `test_generate_button_disabled_during_run` -- Render with active run, verify button is disabled with "Generating..." text
- `test_detail_header_loading_skeleton` -- Render in loading state, verify skeleton elements present
- `test_detail_header_testid_attributes` -- Verify all data-testid attributes present

### Integration/E2E Tests
- Covered by Story 12.8 (Pipeline View Assembly) and Story 12.9 (GUI E2E Integration Tests), test scenario 8.

## Files to Create/Modify
- `gui/src/components/pipeline/ApplicationDetailHeader.tsx` -- Main detail header component with company, title, metadata, generate button (create)
- `gui/src/components/pipeline/StatusStepper.tsx` -- Horizontal lifecycle stepper with animated states (create)
- `gui/src/hooks/useApplicationDetail.ts` -- TanStack Query hook wrapping GET /applications/{id} (create)
- `gui/src/hooks/useGenerateTrigger.ts` -- TanStack Query mutation hook for POST /applications/{id}/generate (create)
- `gui/src/hooks/useStatusAdvance.ts` -- TanStack Query mutation hook for POST /applications/{id}/status (create)
- `tests/gui/components/pipeline/ApplicationDetailHeader.test.tsx` -- Unit tests for header and stepper (create)
