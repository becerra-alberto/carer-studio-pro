---
id: "11.4"
epic: 11
title: "SSE Hook and TanStack Query Integration"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["11.1", "6.4"]
---

# Story 11.4 — SSE Hook and TanStack Query Integration

## User Story
As a GUI developer, I want a React SSE hook that connects to the server event stream and a properly configured TanStack Query client that auto-invalidates caches on SSE events so that the Dashboard and Pipeline views update in real time without manual refresh.

## Technical Context

This is PRD Epic 6, Stories 6.4 and 6.5. Two tightly coupled pieces of client-side infrastructure that enable the GUI's real-time behavior.

### Part 1: SSE Hook (`lib/sse.ts`)

The `useSSE` hook manages the `EventSource` connection lifecycle with proper error handling.

```typescript
export function useSSE(onEvent: (event: SSEEvent) => void): void {
  useEffect(() => {
    const source = new EventSource('/api/v1/events/stream');

    source.onmessage = (e) => {
      try {
        const parsed = JSON.parse(e.data);
        onEvent(parsed);
      } catch {
        // Malformed event — log and skip
        console.warn('SSE: failed to parse event', e.data);
      }
    };

    // CRITICAL: Do NOT call source.close() on error.
    // EventSource auto-reconnects by default.
    // Calling close() kills the browser's built-in reconnect.
    // This is the critical fix from the GAS prototype's useEventStream.ts.
    source.onerror = () => {
      // Let browser handle reconnect — no action needed.
      // EventSource will fire 'error' then attempt reconnect.
    };

    return () => {
      // Only close on unmount (component teardown)
      source.close();
    };
  }, [onEvent]);
}
```

**Critical fix from GAS prototype:** The GAS prototype's `useEventStream.ts` at `gh-GAS-Career-Studio-Pro/src/hooks/useEventStream.ts` calls `eventSource.close()` inside the `onerror` handler. This kills the browser's built-in auto-reconnect, meaning a single network hiccup permanently disconnects the SSE stream. The production hook must NOT close on error. Only close on component unmount via the cleanup function.

**Reconnect backoff:** The browser's native `EventSource` reconnect uses a fixed ~3s delay by default. For more aggressive reconnection, implement a custom reconnect wrapper with exponential backoff: 1s, 2s, 4s, 8s, max 30s. If using custom reconnect, the hook must create a new `EventSource` instance rather than reusing the closed one.

**Decision 16 alignment:** SSE is best-effort, at-most-once, no replay. The hook does not track `Last-Event-ID` or request replay. On reconnect, the SSE→Query bridge (below) handles stale data by invalidating relevant query caches.

### Part 2: TanStack Query Setup (`lib/api.ts`)

Configure the `QueryClient` singleton with view-appropriate stale times and a typed fetch wrapper.

**QueryClient configuration:**

```typescript
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,        // 30s default
      retry: 2,                 // Retry twice on failure
      refetchOnWindowFocus: true, // Refetch when user returns to tab
    },
  },
});
```

**Per-query stale time overrides (applied at hook call sites):**

| Query | staleTime | Rationale |
|-------|-----------|-----------|
| Dashboard summary | 30s | Moderate refresh — SSE handles urgent updates |
| Pipeline active run | 5s | Near real-time during generation |
| Atoms list | 60s | Rarely changes between user actions |
| Settings | Infinity | Only refetch on explicit mutation |

**API fetch wrapper:**

```typescript
export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `/api/v1${path}`;
  const res = await fetch(url, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...init?.headers,
    },
  });

  if (!res.ok) {
    const body = await res.text();
    if (res.status >= 400 && res.status < 500) {
      throw new ApiError('client', res.status, body);
    }
    if (res.status >= 500) {
      throw new ApiError('server', res.status, body);
    }
  }

  // Handle 204 No Content
  if (res.status === 204) return undefined as T;

  return res.json() as Promise<T>;
}
```

**Error classification:**

```typescript
export class ApiError extends Error {
  constructor(
    public readonly kind: 'client' | 'server' | 'network',
    public readonly status: number,
    public readonly body: string,
  ) {
    super(`API ${kind} error (${status}): ${body}`);
  }
}
```

Network errors (fetch throws `TypeError`) are caught and reclassified as `ApiError('network', 0, message)` for consistent handling.

### Part 3: SSE-to-Query Bridge

The bridge connects SSE events to TanStack Query cache invalidation. It is set up in `App.tsx` using the `useSSE` hook with a callback that maps event types to query key invalidations.

```typescript
function App() {
  useSSE(useCallback((event: SSEEvent) => {
    switch (event.type) {
      case 'application.captured':
        queryClient.invalidateQueries({ queryKey: ['applications'] });
        queryClient.invalidateQueries({ queryKey: ['dashboard'] });
        break;
      case 'run.completed':
        queryClient.invalidateQueries({ queryKey: ['runs'] });
        queryClient.invalidateQueries({ queryKey: ['dashboard'] });
        break;
      case 'atom.reviewed':
        queryClient.invalidateQueries({ queryKey: ['atoms'] });
        queryClient.invalidateQueries({ queryKey: ['review-queue'] });
        break;
    }
  }, []));

  return <RouterProvider ... />;
}
```

**Invalidation strategy:** `invalidateQueries` marks matching queries as stale. If any component is currently mounted and observing the query, TanStack Query automatically refetches. If no component is observing, the cache is just marked stale for the next mount. This is the "poll is authoritative" pattern from Decision 16.

### Query Key Convention

Establish a consistent query key hierarchy for the entire GUI:

```typescript
// Query key factory
export const queryKeys = {
  dashboard: ['dashboard'] as const,
  applications: {
    all: ['applications'] as const,
    search: (params: ApplicationSearchParams) => ['applications', 'search', params] as const,
    detail: (id: string) => ['applications', id] as const,
  },
  atoms: {
    all: ['atoms'] as const,
    detail: (id: string) => ['atoms', id] as const,
    reviewQueue: ['atoms', 'review-queue'] as const,
    health: ['atoms', 'health'] as const,
  },
  runs: {
    all: ['runs'] as const,
    detail: (id: string) => ['runs', id] as const,
    gate: (runId: string) => ['runs', runId, 'gate'] as const,
  },
  status: ['status'] as const,
} as const;
```

## Acceptance Criteria

### AC1: SSE hook opens connection to server
- **Given** the `useSSE` hook is mounted in a component
- **When** the component renders
- **Then** an `EventSource` connection is opened to `/api/v1/events/stream`

### AC2: SSE hook parses events and calls onEvent
- **Given** the SSE hook is connected
- **When** the server sends an event with `data: {"type": "application.captured", "data": {"application_id": "abc"}}`
- **Then** `onEvent` is called with the parsed JSON object

### AC3: SSE hook does NOT close on error (regression test)
- **Given** the SSE hook is connected
- **When** an error event fires on the EventSource
- **Then** `source.close()` is NOT called — the connection remains open for browser auto-reconnect

### AC4: SSE hook closes on unmount
- **Given** the SSE hook is connected
- **When** the host component unmounts
- **Then** `source.close()` IS called, cleaning up the connection

### AC5: TanStack Query client configured with defaults
- **Given** the `queryClient` is created
- **When** inspecting its default options
- **Then** `staleTime` is 30000, `retry` is 2, `refetchOnWindowFocus` is true

### AC6: API fetch wrapper adds /api/v1/ prefix
- **Given** a call to `apiFetch('/dashboard')`
- **When** the fetch is executed
- **Then** the request URL is `/api/v1/dashboard`

### AC7: API fetch wrapper classifies 4xx as client error
- **Given** a call to `apiFetch('/nonexistent')`
- **When** the server returns 404
- **Then** an `ApiError` with `kind: 'client'` and `status: 404` is thrown

### AC8: API fetch wrapper classifies 5xx as server error
- **Given** a call to `apiFetch('/broken')`
- **When** the server returns 500
- **Then** an `ApiError` with `kind: 'server'` and `status: 500` is thrown

### AC9: API fetch wrapper classifies network failure as network error
- **Given** the server is unreachable
- **When** `apiFetch('/dashboard')` is called
- **Then** an `ApiError` with `kind: 'network'` and `status: 0` is thrown

### AC10: SSE application.captured event invalidates correct queries
- **Given** the SSE→Query bridge is active
- **When** an `application.captured` event arrives
- **Then** `queryClient.invalidateQueries` is called for `['applications']` and `['dashboard']` query keys

### AC11: SSE run.completed event invalidates correct queries
- **Given** the SSE→Query bridge is active
- **When** a `run.completed` event arrives
- **Then** `queryClient.invalidateQueries` is called for `['runs']` and `['dashboard']` query keys

### AC12: SSE atom.reviewed event invalidates correct queries
- **Given** the SSE→Query bridge is active
- **When** an `atom.reviewed` event arrives
- **Then** `queryClient.invalidateQueries` is called for `['atoms']` and `['atoms', 'review-queue']` query keys

### AC13: Query key factory exports all keys
- **Given** the `queryKeys` object from `lib/api.ts`
- **When** inspecting its shape
- **Then** it contains keys for `dashboard`, `applications`, `atoms`, `runs`, and `status`

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_sse_hook_opens_connection` — Mount component with `useSSE`, verify `EventSource` constructor called with correct URL
- `test_sse_hook_calls_onEvent` — Fire a message event on the mock EventSource, verify onEvent called with parsed JSON
- `test_sse_hook_does_not_close_on_error` — Fire an error event on the mock EventSource, verify `close()` NOT called (regression test for GAS bug)
- `test_sse_hook_closes_on_unmount` — Mount then unmount component, verify `close()` called exactly once in cleanup
- `test_sse_hook_ignores_malformed_events` — Fire a message event with non-JSON data, verify onEvent NOT called and no error thrown
- `test_query_client_defaults` — Import queryClient, verify staleTime, retry, refetchOnWindowFocus
- `test_api_fetch_adds_prefix` — Mock fetch, call `apiFetch('/dashboard')`, verify fetch called with `/api/v1/dashboard`
- `test_api_fetch_4xx_client_error` — Mock fetch returning 404, verify ApiError with kind 'client'
- `test_api_fetch_5xx_server_error` — Mock fetch returning 500, verify ApiError with kind 'server'
- `test_api_fetch_network_error` — Mock fetch throwing TypeError, verify ApiError with kind 'network'
- `test_api_fetch_204_no_content` — Mock fetch returning 204, verify undefined returned
- `test_sse_bridge_application_captured` — Simulate `application.captured` event through bridge, verify invalidateQueries called with `['applications']` and `['dashboard']`
- `test_sse_bridge_run_completed` — Simulate `run.completed` event, verify invalidateQueries called with `['runs']` and `['dashboard']`
- `test_sse_bridge_atom_reviewed` — Simulate `atom.reviewed` event, verify invalidateQueries called with `['atoms']` and `['atoms', 'review-queue']`
- `test_query_keys_factory` — Verify queryKeys object has all expected keys and factory functions return correct arrays

### Integration/E2E Tests
- `tests/e2e/test_gui_sse_realtime.py` (Playwright) — Start FastAPI (port 18107) + Vite dev (port 5173). Open Dashboard. `POST /api/v1/capture` a job. Verify Dashboard updates without page refresh (application count increments). Uses SSE real-time path.

## Files to Create/Modify
- `gui/src/lib/sse.ts` — SSE hook with proper error handling and no-close-on-error (create, replacing placeholder from 11.1)
- `gui/src/lib/api.ts` — TanStack Query client, apiFetch wrapper, ApiError class, queryKeys factory (create, replacing placeholder from 11.1)
- `gui/src/App.tsx` — Wire SSE→Query bridge via useSSE callback (modify)
- `gui/src/types/api.ts` — Add SSEEvent union type if not already present (modify)
- `tests/gui/lib/sse.test.ts` — SSE hook tests (create)
- `tests/gui/lib/api.test.ts` — API fetch wrapper and query client tests (create)
- `tests/gui/lib/sse-bridge.test.tsx` — SSE→Query bridge integration tests (create)
- `tests/e2e/test_gui_sse_realtime.py` — Playwright e2e test for SSE-driven Dashboard updates (create)
