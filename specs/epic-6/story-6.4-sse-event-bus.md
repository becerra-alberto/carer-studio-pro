---
id: "6.4"
epic: 6
title: "SSE Event Bus"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: critical
estimation: large
depends_on: ["6.2"]
---

# Story 6.4 — SSE Event Bus

## User Story
As a GUI developer, I want a real-time SSE event stream from the server so that the React SPA can display live pipeline progress, capture notifications, and atom status changes without polling.

## Technical Context

Create a thread-safe SSE event bus as a module-level singleton in `server/sse.py`. Background tasks in the pipeline run in threads (not the async event loop), so the bus must bridge thread-to-async safely.

### Architecture

**Module:** `server/sse.py`

**Core components:**
1. `SSEBus` class — manages connected clients and event dispatch.
2. `publish_event(event_type: str, payload: dict)` — module-level function callable from any thread. Uses `loop.call_soon_threadsafe()` to enqueue events into the async event loop.
3. Per-client `asyncio.Queue` — each connected SSE client gets its own queue. The SSE endpoint is an async generator that yields from the client's queue. On disconnect, the queue is removed from the registry.
4. `get_bus() -> SSEBus` — module-level accessor for the singleton.

**Endpoint:** `GET /api/v1/events/stream` — mounted on the versioned router only (Decision 15: SSE is GUI-only, no compat route needed). Returns `text/event-stream` content type with `Cache-Control: no-cache` and `Connection: keep-alive` headers.

**Event taxonomy (all events follow `event: {type}\ndata: {json}\n\n` SSE format):**

| Event Type | Payload | Trigger |
|------------|---------|---------|
| `connected` | `{ "server_version": "4.6.0" }` | On SSE connection open |
| `ping` | `{ "timestamp": "ISO8601" }` | Every 30 seconds (keepalive) |
| `application.captured` | `{ "application_id": "uuid" }` | After successful `POST /capture` |
| `analysis.completed` | `{ "application_id": "uuid" }` | After analysis task finishes |
| `run.stage_entered` | `{ "run_id": "uuid", "stage": "str", "stage_index": int }` | On pipeline stage start |
| `run.stage_completed` | `{ "run_id": "uuid", "stage": "str", "duration_ms": int }` | On pipeline stage end |
| `run.gate_reached` | `{ "run_id": "uuid", "gate": "str" }` | When pipeline pauses at HITL gate |
| `run.completed` | `{ "run_id": "uuid", "application_id": "uuid", "success": bool }` | On pipeline finish |
| `atom.reviewed` | `{ "atom_id": "uuid", "status": "str" }` | After atom review action |
| `atom.scored` | `{ "atom_id": "uuid", "overall": float }` | After atom scoring |
| `atom.enriched` | `{ "atom_id": "uuid", "version": int }` | After atom enrichment |

**Delivery semantics (Decision 16):**
- Best-effort, at-most-once, no replay.
- No `id` field on events. No `Last-Event-ID` reconnect protocol.
- No event log, no ring buffer, no replay endpoint.
- 30-second ping keepalive. Client reconnects if 2+ pings missed.
- GUI reconciles missed events by invalidating TanStack Query caches on reconnect.
- SSE is never ground truth — `GET /tasks/{task_id}` polling remains authoritative.

**Scope (Decision 15):** SSE endpoint is consumed only by the React SPA. The Chrome extension is not modified. The SSE endpoint is versioned-only (`/api/v1/events/stream`), no root compat alias needed.

**Thread safety:** Background tasks (scoring, enrichment, generation) run in `ThreadPoolExecutor` threads. `publish_event()` must safely enqueue from these threads into the async loop. Pattern: `loop.call_soon_threadsafe(queue.put_nowait, event)` for each connected client queue.

**Ping mechanism:** A background asyncio task started in the lifespan handler sends a `ping` event every 30 seconds to all connected clients. The ping task is cancelled on shutdown.

**Test helper:** Create `tests/e2e/helpers/sse_client.py` with an async SSE test client that connects to the stream, collects events, and provides assertion helpers. This is reused by all subsequent SSE-related e2e tests.

**E2E test port:** Backend foundation e2e tests use port 18103 to avoid conflicting with the dev server or other test suites.

## Acceptance Criteria

### AC1: SSE endpoint streams events
- **Given** the server is running with the SSE bus initialized
- **When** a client connects to `GET /api/v1/events/stream`
- **Then** the response has `Content-Type: text/event-stream` and the first event is `connected` with a `server_version` payload

### AC2: Publish from thread reaches async consumer
- **Given** an SSE client is connected
- **When** `publish_event("application.captured", {"application_id": "abc-123"})` is called from a background thread
- **Then** the SSE client receives an event with `event: application.captured` and `data: {"application_id": "abc-123"}`

### AC3: Multiple consumers all receive events
- **Given** two SSE clients are connected
- **When** `publish_event("atom.reviewed", {"atom_id": "x", "status": "accepted"})` is called
- **Then** both clients receive the event

### AC4: Consumer disconnect cleanup
- **Given** two SSE clients are connected
- **When** client A disconnects and an event is published
- **Then** client B receives the event, and client A's queue is removed from the registry (no memory leak)

### AC5: No event IDs in emitted events
- **Given** an SSE client is connected
- **When** any event is received
- **Then** the SSE frame does NOT contain an `id:` field

### AC6: Ping keepalive every 30 seconds
- **Given** an SSE client is connected
- **When** 30 seconds elapse with no other events
- **Then** the client receives a `ping` event with `{"timestamp": "..."}` payload

### AC7: Event follows SSE format
- **Given** an SSE client is connected
- **When** any event is published
- **Then** the raw SSE frame matches `event: {type}\ndata: {json}\n\n` format

### AC8: Bus is a module-level singleton
- **Given** `server/sse.py` is imported from two different modules
- **When** both call `get_bus()`
- **Then** they receive the same `SSEBus` instance

## Test Definition

### Unit Tests
- `test_sse_bus_singleton` — `get_bus()` returns the same instance across multiple calls
- `test_publish_event_enqueues_to_all_clients` — Publishing with 2 registered queues puts the event in both
- `test_client_disconnect_removes_queue` — After removing a client, subsequent publishes do not enqueue to the removed queue
- `test_event_format_no_id_field` — Formatted SSE event string contains `event:` and `data:` lines but no `id:` line
- `test_connected_event_on_subscribe` — New client subscription immediately receives a `connected` event
- `test_publish_event_from_thread` — Event published via `call_soon_threadsafe` from a non-async thread arrives in the client queue

### Integration/E2E Tests
- `tests/e2e/test_sse_stream.py` — Connect an SSE test client to `GET /api/v1/events/stream`, verify `connected` event, trigger a `POST /capture`, verify `application.captured` event arrives. Uses port 18103.
- SSE test client helper at `tests/e2e/helpers/sse_client.py` — Async helper for connecting, collecting, and asserting SSE events in e2e tests.

## Files to Create/Modify
- `server/sse.py` — Create SSE event bus module: `SSEBus` class, `publish_event()`, `get_bus()`, SSE endpoint handler (create)
- `server/main.py` — Import and mount SSE endpoint on versioned router, start ping task in lifespan, initialize bus with event loop reference (modify)
- `tests/unit/test_sse_bus.py` — Unit tests for bus singleton, publish/subscribe, disconnect cleanup, event format (create)
- `tests/e2e/helpers/sse_client.py` — Async SSE test client helper for e2e tests (create)
