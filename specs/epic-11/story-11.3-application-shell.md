---
id: "11.3"
epic: 11
title: "Application Shell"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["11.1", "11.2"]
---

# Story 11.3 — Application Shell

## User Story
As a user, I want a persistent sidebar with navigation, a server health indicator, and a main content area so that I can switch between views and always know whether the backend is online.

## Technical Context

This is PRD Epic 6, Story 6.3. The application shell is the persistent layout wrapping all views — a sidebar on the left and the main content area on the right. It is rendered by React Router's layout route and never unmounts during navigation.

### Shell Layout

```
+----------+----------------------------------+
|          |                                  |
| Sidebar  |        Main Content              |
| (240px)  |        (flex-1)                  |
|          |                                  |
|  [Nav]   |   <Outlet /> from React Router   |
|  [Nav]   |                                  |
|  [Nav]   |                                  |
|  [Nav]   |                                  |
|  [Nav]   |                                  |
|          |                                  |
|  [Health]|                                  |
+----------+----------------------------------+
|            Toast Container (bottom-right)    |
+----------------------------------------------+
```

### Sidebar Component (`Sidebar.tsx`)

**Navigation items (5 total):**

| Icon | Label | Path | Shortcut |
|------|-------|------|----------|
| LayoutDashboard | Dashboard | `/` | Cmd+1 |
| GitBranch | Pipeline | `/pipeline` | Cmd+2 |
| Atom | Atoms | `/atoms` | Cmd+3 |
| FlaskConical | Quality Lab | `/quality-lab` | Cmd+4 |
| Settings | Settings | `/settings` | Cmd+5 |

Icons sourced from `lucide-react` (already a dependency of the GAS prototype; add to `gui/package.json`).

**Active state:** The current route's nav item has a left blue border (`border-l-2 border-blue-500`) and lighter background (`bg-slate-50` or `bg-slate-800` depending on theme).

**Collapse behavior:**
- Default: expanded (240px width), showing icon + label
- Collapsed: 64px width, icon only, with hover tooltip showing the label
- Toggle: collapse/expand button at the top of the sidebar (chevron icon)
- Collapse state stored in Zustand (`useUIStore`) — survives client-side navigation but not page refresh (localStorage persistence deferred to Phase 5)

**Server health indicator (bottom of sidebar):**
- Polls `GET /api/v1/status` every 30 seconds via TanStack Query with `refetchInterval: 30_000`
- Three states from `_gui_project/contracts/view-states.md`:
  - **Online:** Green dot + "Server Online" + uptime display
  - **Offline:** Red dot + "Server Offline"
  - **Checking:** Gray dot + "Checking..." (first load / reconnecting)
- On first mount, the indicator starts in "Checking" state, transitions to "Online" or "Offline" after the first poll resolves

### Shell Component (`Shell.tsx`)

```typescript
function Shell() {
  return (
    <div className="flex h-screen">
      <Sidebar />
      <main className="flex-1 overflow-auto bg-gray-50">
        <Outlet />
      </main>
      <ToastContainer />
    </div>
  );
}
```

The Shell is the layout route in React Router. All 5 view routes are nested children.

### Zustand UI Store (`stores/ui.ts`)

```typescript
interface UIState {
  sidebarCollapsed: boolean;
  toggleSidebar: () => void;
  setSidebarCollapsed: (collapsed: boolean) => void;
}
```

Minimal Zustand store for client-only UI state. No server interaction. No persistence.

### Keyboard Shortcuts

Register Cmd+1 through Cmd+5 as global keyboard shortcuts using a `useEffect` in the Shell component:

```typescript
useEffect(() => {
  const handler = (e: KeyboardEvent) => {
    if (e.metaKey && e.key >= '1' && e.key <= '5') {
      e.preventDefault();
      const paths = ['/', '/pipeline', '/atoms', '/quality-lab', '/settings'];
      navigate(paths[parseInt(e.key) - 1]);
    }
  };
  window.addEventListener('keydown', handler);
  return () => window.removeEventListener('keydown', handler);
}, [navigate]);
```

Shortcuts only fire when `metaKey` is held (Cmd on macOS). They are disabled when a text input or textarea has focus (to prevent navigation while typing).

### View State Matrix (from view-states.md)

| State | Trigger | Sidebar Visual |
|-------|---------|---------------|
| Expanded | Default / user toggle | 240px, icon + label |
| Collapsed | Toggle click | 64px, icon only, hover tooltip |
| Active item | Current route | Left blue border + lighter bg |
| Hover item | Mouse hover | Subtle bg lighten |
| Server online | `GET /status` succeeds | Green dot, "Server Online", uptime |
| Server offline | `GET /status` fails | Red dot, "Server Offline" |
| Server checking | First load / reconnecting | Gray dot, "Checking..." |

## Acceptance Criteria

### AC1: Sidebar renders 5 navigation items
- **Given** the Shell component is mounted
- **When** the sidebar is visible
- **Then** all 5 nav items (Dashboard, Pipeline, Atoms, Quality Lab, Settings) are rendered with icons and labels

### AC2: Active route is highlighted
- **Given** the current URL is `/pipeline`
- **When** the sidebar renders
- **Then** the Pipeline nav item has the active state styling (left blue border + lighter background)

### AC3: Sidebar collapses and expands
- **Given** the sidebar is in expanded state (240px)
- **When** the collapse toggle button is clicked
- **Then** the sidebar shrinks to 64px, showing only icons, and the Zustand `sidebarCollapsed` state is `true`

### AC4: Collapsed sidebar shows tooltips
- **Given** the sidebar is collapsed
- **When** hovering over a nav icon
- **Then** a tooltip displays the nav item label (e.g., "Dashboard")

### AC5: Server health indicator shows green when online
- **Given** the FastAPI server is running and `GET /api/v1/status` returns `{ "status": "ok" }`
- **When** the health indicator polls
- **Then** a green dot and "Server Online" text are displayed with the uptime

### AC6: Server health indicator shows red when offline
- **Given** the FastAPI server is not running and `GET /api/v1/status` fails
- **When** the health indicator polls
- **Then** a red dot and "Server Offline" text are displayed

### AC7: Server health indicator shows gray on first load
- **Given** the Shell has just mounted and no poll has completed yet
- **When** the sidebar renders
- **Then** a gray dot and "Checking..." text are displayed

### AC8: Keyboard shortcut Cmd+1 navigates to Dashboard
- **Given** the Shell is mounted and no text input has focus
- **When** the user presses Cmd+1
- **Then** the router navigates to `/` and the Dashboard view is rendered

### AC9: Keyboard shortcuts Cmd+2 through Cmd+5 navigate correctly
- **Given** the Shell is mounted and no text input has focus
- **When** the user presses Cmd+2, Cmd+3, Cmd+4, or Cmd+5
- **Then** the router navigates to `/pipeline`, `/atoms`, `/quality-lab`, or `/settings` respectively

### AC10: Keyboard shortcuts disabled in text inputs
- **Given** a text input or textarea has focus
- **When** the user presses Cmd+1
- **Then** no navigation occurs (the shortcut is suppressed)

### AC11: Main content area renders active route
- **Given** the Shell layout is rendered
- **When** the route is `/pipeline`
- **Then** the Pipeline view placeholder is rendered in the main content area (right of sidebar)

### AC12: Toast container is present
- **Given** the Shell is rendered
- **When** inspecting the DOM
- **Then** a toast container element exists in the bottom-right for notifications

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_sidebar_renders_five_nav_items` — Mount Shell, query for 5 nav link elements by data-testid
- `test_sidebar_active_item` — Mount Shell with route `/pipeline`, verify Pipeline nav has active className
- `test_sidebar_collapse_toggle` — Click collapse button, verify sidebar width changes and Zustand state updates
- `test_sidebar_tooltip_on_collapsed_hover` — Collapse sidebar, hover nav icon, verify tooltip text appears
- `test_health_indicator_checking_state` — Mount with pending query, verify gray dot and "Checking..." text
- `test_health_indicator_online_state` — Mock successful `/status` response, verify green dot and "Server Online"
- `test_health_indicator_offline_state` — Mock failed `/status` request, verify red dot and "Server Offline"
- `test_keyboard_shortcut_navigation` — Simulate Cmd+1 keydown, verify `navigate('/')` called
- `test_keyboard_shortcut_all_routes` — Simulate Cmd+1 through Cmd+5, verify correct paths
- `test_keyboard_shortcut_suppressed_in_input` — Focus a text input, simulate Cmd+1, verify no navigation
- `test_main_content_renders_outlet` — Mount Shell with child route, verify child component rendered in main area
- `test_toast_container_present` — Mount Shell, query for toast container element

### Integration/E2E Tests
- Covered by Story 11.5 (Dashboard e2e tests navigate via sidebar and verify shell behavior)

## Files to Create/Modify
- `gui/src/components/layout/Shell.tsx` — Layout wrapper with sidebar + main content + toast container (create)
- `gui/src/components/layout/Sidebar.tsx` — Navigation sidebar with health indicator (create)
- `gui/src/lib/stores/ui.ts` — Zustand store for sidebar collapse state (create)
- `gui/src/routes.tsx` — Update to use Shell as layout route wrapping all views (modify)
- `gui/package.json` — Add `lucide-react` dependency (modify)
- `tests/gui/components/Shell.test.tsx` — Shell layout tests (create)
- `tests/gui/components/Sidebar.test.tsx` — Sidebar navigation, health indicator, collapse tests (create)
