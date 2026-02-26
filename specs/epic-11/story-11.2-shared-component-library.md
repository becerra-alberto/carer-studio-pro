---
id: "11.2"
epic: 11
title: "Shared Component Library"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: large
depends_on: ["11.1"]
---

# Story 11.2 — Shared Component Library

## User Story
As a GUI developer, I want a set of reusable, well-tested shared components extracted from the GAS prototype's visual language so that all views render consistently and development of Dashboard, Pipeline, and Atoms views is not blocked on duplicated UI work.

## Technical Context

This is PRD Epic 6, Story 6.2. The GAS prototype at `gh-GAS-Career-Studio-Pro/` contains the visual specification — Tailwind classes, color palette, border radius, shadows, spacing, Framer Motion animation configs, and typography scale. These are extracted into a proper component library; all behavioral logic (state management, data fetching, event handling) is written from scratch.

### Component Inventory

| Component | File | Purpose | Key Props |
|-----------|------|---------|-----------|
| `StatusBadge` | `StatusBadge.tsx` | Colored pill for application/atom/run status | `status: ApplicationStatus \| AtomReviewStatus \| string`, `size?: "sm" \| "md"` |
| `MetricCard` | `MetricCard.tsx` | Dashboard summary card with label, value, trend | `label: string`, `value: string \| number`, `trend?: { direction: "up" \| "down" \| "flat", label: string }`, `icon?: ReactNode` |
| `DataTable` | `DataTable.tsx` | Sortable, filterable table with pagination | `columns: Column[]`, `data: T[]`, `onSort?: (column, direction) => void`, `pagination?: PaginationProps` |
| `FilterBar` | `FilterBar.tsx` | Horizontal filter controls | `filters: FilterConfig[]`, `onChange: (filters) => void` |
| `SkeletonLoader` | `SkeletonLoader.tsx` | Content placeholder during loading with shimmer | `variant: "card" \| "table" \| "text" \| "chart"`, `count?: number` |
| `Toast` | `Toast.tsx` | Non-blocking notification (bottom-right) | `message: string`, `type: "success" \| "error" \| "info" \| "warning"`, `duration?: number` |
| `Modal` | `Modal.tsx` | Dialog overlay with backdrop | `open: boolean`, `onClose: () => void`, `title: string`, `children: ReactNode` |
| `EmptyState` | `EmptyState.tsx` | Illustrated empty state with optional action | `icon?: ReactNode`, `title: string`, `description?: string`, `action?: { label: string, onClick: () => void }` |
| `ErrorState` | `ErrorState.tsx` | Error display with retry button | `error: Error \| string`, `onRetry?: () => void` |
| `ScoreBar` | `ScoreBar.tsx` | Horizontal score visualization (0-5 scale) | `value: number`, `max?: number`, `label?: string` |
| `TypeBadge` | `TypeBadge.tsx` | Atom type with icon and color | `atomType: AtomType` |

### Toast System Architecture

The Toast component requires a context provider and imperative API:

```typescript
// ToastProvider wraps the app in App.tsx
// useToast() hook returns { toast: (msg, type, duration?) => void }
// Toast container renders in bottom-right, stacked with Framer Motion AnimatePresence
// Auto-dismiss after duration (default 5000ms)
// Manual dismiss on click
```

The Toast container is rendered in the application shell (Story 11.3) and consumed via the `useToast()` hook throughout the app.

### DataTable Column Definition

```typescript
interface Column<T> {
  key: string;
  header: string;
  sortable?: boolean;
  render?: (value: any, row: T) => ReactNode;
  width?: string;
}

interface PaginationProps {
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
}
```

The DataTable supports `data-testid` attributes on rows (`data-testid="table-row-{index}"`) and cells (`data-testid="cell-{column.key}-{index}"`) for Playwright selectors.

### Tailwind Extraction from GAS Prototype

Extract the following from `gh-GAS-Career-Studio-Pro/src/`:

- **Color palette:** The exact Tailwind color classes used across Dashboard, Pipeline, Atoms views (blues for primary, greens for success, ambers for warning, reds for error, grays for neutral)
- **Border radius:** `rounded-lg`, `rounded-xl`, `rounded-2xl` patterns
- **Shadows:** `shadow-sm`, `shadow-md`, card shadow patterns
- **Spacing:** Card padding (`p-4`, `p-6`), gap values (`gap-4`, `gap-6`)
- **Typography:** Font sizes (`text-sm`, `text-base`, `text-lg`, `text-2xl`), weights (`font-medium`, `font-semibold`, `font-bold`)
- **Framer Motion transitions:** `spring` configs for card entrance, `tween` for shimmer, `AnimatePresence` for list transitions

These values are encoded in component implementations, not in a separate theme file. Tailwind v4 uses CSS-first configuration; extend only when the GAS palette uses custom colors not in the default palette.

### View State Support

Every component must handle all applicable states from `_gui_project/contracts/view-states.md`:

| Component | States |
|-----------|--------|
| `MetricCard` | Populated (number + subtitle), Loading (SkeletonLoader card variant), Error (grayed or "---") |
| `DataTable` | Populated (data rows), Loading (SkeletonLoader table variant), Empty (EmptyState embedded), Error (ErrorState embedded) |
| `SkeletonLoader` | N/A (is the loading state itself) |
| `Toast` | success, error, info, warning variants |
| `EmptyState` | N/A (is the empty state itself) |
| `ErrorState` | N/A (is the error state itself) |

### Testing Strategy

All components are tested with Vitest + React Testing Library. Tests live in `tests/gui/components/` mirroring the component structure. Each test file covers:

1. Default render — component mounts without errors
2. All prop variants — each variant renders the expected visual treatment
3. Interactive states — click handlers fire, hover states (where applicable)
4. Accessibility basics — roles, labels, focusability for interactive elements
5. `data-testid` attributes present — for Playwright selector reliability

## Acceptance Criteria

### AC1: All 11 components render without errors
- **Given** each component is imported with valid required props
- **When** rendered in a test environment
- **Then** no console errors, no React warnings, component mounts successfully

### AC2: StatusBadge renders all application statuses
- **Given** a `StatusBadge` component
- **When** rendered with each `ApplicationStatus` value (`captured`, `drafted`, `applied`, `interviewing`, `rejected`, `offer`)
- **Then** each renders with the correct color and label text

### AC3: MetricCard shows loading skeleton
- **Given** a `MetricCard` component
- **When** rendered with a `loading` prop (or wrapped in a Suspense-like pattern)
- **Then** the skeleton shimmer animation is visible instead of the value

### AC4: DataTable sorts on column click
- **Given** a `DataTable` with `sortable: true` on a column
- **When** the column header is clicked
- **Then** `onSort` is called with the column key and sort direction

### AC5: DataTable paginates
- **Given** a `DataTable` with pagination props (`page: 1, pageSize: 10, total: 25`)
- **When** the next-page button is clicked
- **Then** `onPageChange(2)` is called

### AC6: Toast auto-dismisses
- **Given** a Toast rendered with `duration: 3000`
- **When** 3000ms elapse
- **Then** the toast is removed from the DOM

### AC7: Modal closes on backdrop click
- **Given** a Modal rendered with `open: true`
- **When** the backdrop (outside the modal content) is clicked
- **Then** `onClose` is called

### AC8: EmptyState renders action button
- **Given** an `EmptyState` with an `action` prop
- **When** the action button is clicked
- **Then** `action.onClick` is called

### AC9: ErrorState renders retry button
- **Given** an `ErrorState` with an `onRetry` prop
- **When** the retry button is clicked
- **Then** `onRetry` is called

### AC10: ScoreBar visualizes value proportionally
- **Given** a `ScoreBar` with `value: 3, max: 5`
- **When** rendered
- **Then** the filled portion is 60% of the bar width

### AC11: TypeBadge renders all atom types
- **Given** a `TypeBadge` component
- **When** rendered with each `AtomType` value (`achievement`, `project`, `responsibility`, `leadership`, `skill_evidence`, `process_system_design`)
- **Then** each renders with a distinct color and label

### AC12: All components have data-testid attributes
- **Given** any shared component
- **When** rendered
- **Then** the root element has a `data-testid` attribute matching the component name (e.g., `data-testid="status-badge"`, `data-testid="metric-card"`)

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_status_badge_renders_all_statuses` — Render with each ApplicationStatus, verify text and distinct className
- `test_status_badge_sizes` — Render with `size="sm"` and `size="md"`, verify different dimensions
- `test_metric_card_populated` — Render with value and label, verify text present
- `test_metric_card_trend_up` — Render with trend up, verify trend indicator
- `test_metric_card_trend_down` — Render with trend down, verify trend indicator
- `test_data_table_renders_rows` — Render with 5 rows, verify 5 table rows present
- `test_data_table_sort_click` — Click sortable header, verify onSort called
- `test_data_table_pagination` — Render with pagination, click next, verify onPageChange
- `test_data_table_empty_state` — Render with empty data array, verify EmptyState shown
- `test_data_table_testid_attributes` — Verify data-testid on rows and cells
- `test_filter_bar_onChange` — Toggle a filter, verify onChange called with updated filter state
- `test_skeleton_loader_variants` — Render each variant (card, table, text, chart), verify distinct structure
- `test_toast_auto_dismiss` — Render with duration, advance timers, verify removal
- `test_toast_manual_dismiss` — Click toast, verify removal
- `test_toast_types` — Render each type (success, error, info, warning), verify distinct styling
- `test_modal_open_close` — Render open, click backdrop, verify onClose called
- `test_modal_escape_key` — Press Escape while modal is open, verify onClose called
- `test_empty_state_with_action` — Render with action, click button, verify onClick
- `test_empty_state_without_action` — Render without action, verify no button
- `test_error_state_with_retry` — Render with onRetry, click retry, verify called
- `test_error_state_displays_message` — Render with error string, verify message displayed
- `test_score_bar_proportional` — Render with value 3/5, verify 60% fill
- `test_score_bar_zero` — Render with value 0, verify empty bar
- `test_score_bar_max` — Render with value 5/5, verify full bar
- `test_type_badge_all_types` — Render each AtomType, verify distinct label and color

### Integration/E2E Tests
- Covered by Story 11.5 and 11.6 (Dashboard e2e tests exercise shared components with real data)

## Files to Create/Modify
- `gui/src/components/shared/StatusBadge.tsx` — Application/atom/run status pill (create)
- `gui/src/components/shared/MetricCard.tsx` — Dashboard summary card (create)
- `gui/src/components/shared/DataTable.tsx` — Sortable, filterable, paginated table (create)
- `gui/src/components/shared/FilterBar.tsx` — Horizontal filter controls (create)
- `gui/src/components/shared/SkeletonLoader.tsx` — Shimmer placeholder (create)
- `gui/src/components/shared/Toast.tsx` — Toast notification component + ToastProvider + useToast hook (create)
- `gui/src/components/shared/Modal.tsx` — Dialog overlay (create)
- `gui/src/components/shared/EmptyState.tsx` — Empty state with action (create)
- `gui/src/components/shared/ErrorState.tsx` — Error display with retry (create)
- `gui/src/components/shared/ScoreBar.tsx` — Horizontal score visualization (create)
- `gui/src/components/shared/TypeBadge.tsx` — Atom type badge with icon and color (create)
- `gui/src/components/shared/index.ts` — Barrel export for all shared components (create)
- `gui/vitest.config.ts` — Vitest configuration for component tests (create)
- `gui/src/test-utils.tsx` — Custom render with providers (QueryClient, ToastProvider, Router) for tests (create)
- `tests/gui/components/StatusBadge.test.tsx` — StatusBadge tests (create)
- `tests/gui/components/MetricCard.test.tsx` — MetricCard tests (create)
- `tests/gui/components/DataTable.test.tsx` — DataTable tests (create)
- `tests/gui/components/FilterBar.test.tsx` — FilterBar tests (create)
- `tests/gui/components/SkeletonLoader.test.tsx` — SkeletonLoader tests (create)
- `tests/gui/components/Toast.test.tsx` — Toast tests (create)
- `tests/gui/components/Modal.test.tsx` — Modal tests (create)
- `tests/gui/components/EmptyState.test.tsx` — EmptyState tests (create)
- `tests/gui/components/ErrorState.test.tsx` — ErrorState tests (create)
- `tests/gui/components/ScoreBar.test.tsx` — ScoreBar tests (create)
- `tests/gui/components/TypeBadge.test.tsx` — TypeBadge tests (create)
- `gui/src/App.tsx` — Wrap with ToastProvider (modify)
