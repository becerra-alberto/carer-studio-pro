# Phase 4.6 PRD: GUI Foundation, Backend Integration & Provenance Chain

## What This Phase Is About

By the end of Phase 4.5, the pipeline is intelligent. Atoms are scored across five
dimensions, enriched by a career-coaching voice, validated by an adversarial reviewer,
composed through quality-aware v2 prompts, and gated by a deep quality evaluator that
can repair weak bullets. The intelligence layer works.

But it works in isolation.

Scoring and enrichment must be triggered manually via separate API calls before
generation. The composer still calls `llm.invoke()` directly, bypassing the provider
framework that every other stage uses. The quality gate evaluates bullets without
seeing the enriched text they were composed from. Repaired bullets lose their atom
provenance. And the entire pipeline still blocks on `readline()` for human-in-the-loop
gates — a pattern that works in a terminal but is impossible to drive from a browser.

Meanwhile, the GUI prototype has been through five rounds of CC/GAS collaboration. It
has proven visual language — Tailwind classes, color system, Framer Motion animations,
layout structures — but zero real data binding. Every API call is a `setTimeout` with
hardcoded JSON. State lives in `window.__appState`. The Pipeline view is an 882-line
monolith with 20+ useState hooks. It looks right and does nothing.

Phase 4.6 bridges both gaps in one coordinated push:

1. **Wire Phase 4.5 modules into the generation flow.** "Generate" becomes a single
   button that auto-triggers scoring, enrichment, and composition in sequence — no
   manual pre-steps.

2. **Transform HITL gates from stdin to REST.** The pipeline pauses at a gate,
   serializes its state to the database, and exposes approval endpoints. The GUI
   renders the review UI. The user approves. The pipeline resumes. This is the single
   largest backend refactoring in the project.

3. **Fix the provenance chain.** Every bullet in the final output must be traceable
   back through enriched text, raw atom, verbatim quote, source segment, and original
   document — with no broken links. This is table stakes for a GUI that shows "where
   did this come from?"

4. **Build the production GUI.** A React SPA served by FastAPI, consuming real data
   through TanStack Query and real-time events through SSE. The GAS prototype is the
   visual specification; the behavioral logic is rewritten from scratch.

The measure of success is not any single piece. It is the moment when a user clicks
"Generate" in a browser tab and watches the pipeline flow through analysis review,
atom selection, composition, quality gating, and PDF delivery — with every bullet
traceable to a source document and every gate interactive in the browser.

---

## Architecture Decisions (Locked)

Sixteen architectural decisions were locked via adversarial interview before
implementation. The full decision log with constraints lives in
`_adversary/codex/03_decisions.md`. Key decisions that shape this PRD:

| # | Decision | Impact |
|---|----------|--------|
| 1 | Provider/model overrides on `/atoms/enrich` and `/atoms/score` are **binding** | New `provider_name`/`model_name` columns on `atom_scores` and `enriched_atoms`; auto-orchestration forwards model preferences |
| 3 | **Strict type stability** — all response fields normalized at the query layer | All score fields explicitly cast to `float \| None` before Pydantic; contract tests assert JSON types |
| 9 | **Versioned capture payload** — `schema_version` field on `POST /capture` | Server rejects incompatible versions explicitly |
| 11 | **Auditability required** — all mutation paths record actor + timestamp | New audit columns on atom review; gate approvals record actor; enrichment/scoring record `triggered_by` |
| 12 | **Durable background tasks** — stale `running` tasks marked `failed` on server restart | Startup recovery scan in lifespan handler |
| 13 | **`generate` owns all run DB writes** — deliverer is filesystem-only | Deliverer refactored to return `DeliveryResult` struct; all DB commits in `generate.py` Stage 11 |
| 14 | **`dealbreakers` is optional metadata** — advisory, not blocking | Gate A surfaces when present; no schema enforcement |
| 16 | **SSE is best-effort, at-most-once, no replay** — polling is authoritative | No event IDs; GUI reconciles on reconnect via query invalidation |

Decisions not listed here (2, 4–8, 10, 15) are already aligned with the PRD's defaults.
Full details: `_adversary/codex/03_decisions.md`.

---

## The Problem This Phase Solves

### Problem 1: Phase 4.5 modules are islands

The scoring, enrichment, composition, and quality gate modules each work in isolation.
But nobody orchestrated them into a flow. To generate a resume with enriched atoms
today, you must:

1. `POST /atoms/score` — wait for background task
2. `POST /atoms/enrich` — wait for background task
3. Run `generate` CLI — which calls the composer, which auto-detects enrichments

Step 3 finds the enrichments because the composer queries the `enriched_atoms` table.
But steps 1 and 2 are entirely manual. There is no "generate with intelligence" button.
A GUI Pipeline view that shows a "Generate" button must orchestrate all three steps
automatically — checking what's missing, triggering what's needed, and proceeding only
when the atoms are ready.

Additionally, the composer is the only stage that still uses the legacy `llm.invoke()`
path instead of the provider framework. This means you cannot route composition to a
different model via the Settings UI — every other stage supports this, but the most
user-visible one does not.

### Problem 2: HITL gates require a terminal

The generation pipeline has three human-in-the-loop gates:

- **Gate A:** Analysis review — confirm or edit the JD analysis before retrieval
- **Gate B:** Atom selection review — approve or modify the retrieved atom set
- **Gate C:** Generation review — inspect lint results, quality scores, and previews

All three currently block on `inp.readline()`. The pipeline function takes an `inp`
parameter (defaulting to `sys.stdin`) and waits for keystrokes. This is fundamentally
incompatible with a web UI.

The refactoring required is not trivial. The pipeline holds in-memory state at each
gate — scored atom lists, lint results, composed JSON, quality evaluations. This state
must be serialized to the database so the pipeline can pause, the server can respond to
a GET request with the gate state, and the pipeline can resume when a POST approval
arrives.

The `skip_hitl=True` parameter proves the stages are already separable — the pipeline
can skip every gate and run end-to-end. What's missing is the middle path: pause at
each gate, persist state, wait for external approval.

### Problem 3: The provenance chain has broken links

The pipeline tracks provenance from source file through artifact, segment, atom, and
composition — but the chain has gaps that become visible the moment you try to render
"where did this bullet come from?" in a GUI:

1. **LLM-generated evidence references are never verified.** The atomizer produces
   `quote`, `start_offset`, and `end_offset` fields that claim to point to the source
   segment. These are never checked against the actual segment text. An LLM
   hallucinating a quote breaks the chain silently.

2. **Enrichment version is not recorded in run selections.** When an atom is selected
   for a run, we record `atom_id` but not which version of the enriched text was used.
   Enriching an atom again produces a new version — but old runs cannot be reproduced
   because the selection doesn't say "I used enrichment v2."

3. **Quality repair severs provenance.** When the quality gate repairs a weak bullet,
   it substitutes new text via `_substitute_repaired_bullets()`. The new text may have
   been rewritten significantly. But the `atom_ids` array on that bullet is left
   unchanged — pointing to atoms whose text no longer matches the output. The GUI
   would show a "sourced from" link that leads to text the bullet doesn't resemble.

### Problem 4: The server was built for an extension, not a SPA

The FastAPI server was designed to accept `POST /capture` from a Chrome extension and
serve a handful of dashboard/search endpoints. A React SPA is a fundamentally different
client:

- **No CORS for localhost.** The CORS middleware only allows `chrome-extension://`
  origins. A SPA at `http://localhost:5173` (Vite dev) or `http://localhost:8099`
  (production, same-origin) needs explicit origin allowance during development.

- **No API prefix.** All 27 endpoints sit at the root path. The GUI convention is
  `/api/v1/` — necessary for clean routing when the SPA is served at `/`.

- **No static file serving.** The SPA's `index.html`, JS bundles, and assets need to
  be served by FastAPI in production. No `StaticFiles` mount exists.

- **No SSE.** The GUI spec calls for real-time events (application captured, pipeline
  stage entered, run completed). The server emits nothing.

- **19 missing endpoints.** Application detail, atom list/detail/review, paginated
  search, PDF serving, gate state/approval, async generation trigger — none exist.

### Problem 5: The GAS prototype is a visual spec, not production code

The GAS prototype demonstrates the right UI through five rounds of iteration. But its
behavioral layer is entirely fake:

- `window.__appState` is a global mutable `any` used across all views
- All data is hardcoded JSON inside components
- API calls are `setTimeout(() => setData(FAKE_DATA), 800)`
- Pipeline.tsx is 882 lines with 20+ `useState` hooks
- Dashboard.tsx is 818 lines with 15+ `useState` hooks
- No shared component library — badges, tables, loaders duplicated 3-4x
- SSE hook calls `close()` on error, killing browser auto-reconnect
- No TanStack Query, no Zustand, no virtualization, no @dnd-kit

The extraction strategy is clear: copy the Tailwind classes, color system, and Framer
Motion configs. Rewrite everything else. The prototype is a mood board with pixel
precision — valuable, but not shippable.

---

## Architectural Principle: Checkpoint-Resume Pipeline

This phase transforms the generation pipeline from a synchronous blocking flow into a
checkpoint-resume state machine. The key insight: the pipeline already has three
natural pause points (gates A, B, C). Today it pauses by blocking on stdin. After this
phase, it pauses by serializing state to the `run_gate_state` table and returning.

```
[Trigger] → [Analysis Check] → [Retrieval] → [Gate B: Serialize + Pause]
                                                        ↓
                                              [User approves via REST]
                                                        ↓
                                              [Compose] → [Lint] → [Quality Gate]
                                                        → [Gate C: Serialize + Pause]
                                                                    ↓
                                                          [User approves via REST]
                                                                    ↓
                                                          [Render] → [Deliver] → [Done]
```

Each gate serialization captures the full state needed to resume:
- **Gate B state:** Scored/ranked atom list, analysis dict, JD text, coverage metrics
- **Gate C state:** Composed resume/cover letter JSON, lint result, quality gate result
  (with repair diffs if applicable), atom selection, PDF preview HTML

The `skip_hitl=True` flag continues to work: the pipeline runs end-to-end without
pausing. The CLI can pass `inp=sys.stdin` as before — the `readline()` path is
preserved alongside the REST path. Both are just different resolution strategies for
the same gate.

---

## Architectural Principle: Auto-Orchestrated Intelligence

When the GUI's "Generate" button fires, the pipeline must be smart enough to prepare
its own inputs:

1. **Check scores.** Query `atom_scores` for all accepted atoms. If any lack scores at
   the current `scorer_version`, batch-score them first.
2. **Check enrichments.** Query `enriched_atoms` for all accepted atoms. If any lack
   enrichments at the current `enrichment_version`, batch-enrich them first (enrichment
   uses scores as input, so scoring must complete first).
3. **Proceed to generation.** All atoms now have scores and enrichments. The composer
   auto-detects enrichments via `_build_enriched_atoms_payload()` and uses v2 prompts.

This adds 30-90 seconds on the first run (scoring + enrichment for the full atom set)
but is cached for subsequent runs against different jobs. The SSE stream reports
progress through each sub-stage so the GUI can show "Scoring atoms... (12/47)" →
"Enriching atoms... (8/47)" → "Retrieving..." → normal pipeline flow.

---

## Architectural Principle: Full Provenance Chain

After this phase, every bullet in a generated resume has a complete, verified chain:

```
Final Bullet Text
  ↓ (if repaired: original_text + repair_reason + repaired: true)
  ↓ atom_ids[]
Atom (raw text_canonical)
  ↓ atom_sources.quote, start_offset, end_offset (VERIFIED against segment text)
Segment (text content)
  ↓ artifact_id, start_offset, end_offset
Artifact (full document text)
  ↓ source_path, file_hash
Source File (PDF/DOCX/MD on disk)
```

The GUI renders this as an expandable provenance popover: click any bullet → see which
atoms sourced it → expand an atom → see the verbatim quote highlighted in the source
segment → link to the original document. For repaired bullets, the popover also shows
the before/after diff and the repair reason.

---

## Implementation Sequence

This phase is organized as 7 epics with strict ordering constraints:

### Beat 1: Backend Foundation (Epic 1)
CORS, API prefix, SSE infrastructure, static file serving. Everything else depends on
this. The GUI cannot connect to the server without it.

### Beat 2: Missing Endpoints + Provenance Fixes (Epics 4, 5 — parallel)
The endpoints the GUI needs to display data, and the provenance fixes that ensure the
data is trustworthy. These are independent of each other and can be built in parallel.

### Beat 3: Auto-Orchestration + Composer Wiring (Epic 3)
Wire Phase 4.5 modules into the generation flow. Score→enrich→generate as a single
trigger. Route composer through provider framework. Pass enrichments to quality gate.

### Beat 4: HITL Checkpoint-Resume (Epic 2)
The largest backend refactoring. Depends on Beat 1 (SSE for progress events) and
Beat 3 (auto-orchestration precedes Gate B). Must be complete before the Pipeline GUI
view can function.

### Beat 5: GUI Phase 1 — Dashboard + Shell (Epic 6)
First real GUI code. Depends on Beat 1 (server foundation) and Beat 2 (endpoints for
dashboard data). Does NOT depend on Beats 3-4 — the Dashboard shows summary data, not
the pipeline flow.

### Beat 6: GUI Phase 2 — Pipeline + HITL Gates (Epic 7)
The core generation workflow in the browser. Depends on ALL prior beats: server
foundation, endpoints, auto-orchestration, checkpoint-resume, and the GUI shell.

---

## Epic 1: Backend Foundation

### The Core Idea

The FastAPI server needs four infrastructure upgrades before any GUI code can connect:
CORS for localhost origins, an `/api/v1/` prefix for clean routing, static file serving
for the SPA, and an SSE event bus for real-time updates. These are unglamorous but
blocking — nothing else works without them.

### Story 1.1: CORS Expansion

Today the CORS middleware at `server/main.py:166-171` only allows `chrome-extension://`
origins:

```python
allow_origin_regex=r"^chrome-extension://.*$"
```

The SPA needs:
- `http://localhost:5173` during Vite development
- Same-origin requests in production (SPA served from the same FastAPI server)

Update the regex to `r"^(chrome-extension://.*|http://localhost(:\d+)?)$"`. This allows
any localhost port while keeping the extension allowance. No wildcard `*` — we never
want to allow arbitrary origins.

### Story 1.2: API Version Prefix

Add a `/api/v1/` prefix to all endpoints. The existing root paths must remain as
aliases for backward compatibility with the Chrome extension (which calls `POST
/capture`, `GET /status`, etc. without a prefix).

Implementation: create an `APIRouter` with `prefix="/api/v1"`, mount all endpoint
functions on it, and include the router in the app. Then create a second router with no
prefix that mounts the same functions. Both routers serve the same handlers.

The extension never needs to change. The GUI uses `/api/v1/` exclusively.

### Story 1.3: Static File Serving

Mount the React SPA's build output via `StaticFiles`:

```python
app.mount("/", StaticFiles(directory="gui/dist", html=True), name="gui")
```

The `html=True` parameter enables SPA routing: any path not matching an API endpoint or
static file returns `index.html`, letting React Router handle client-side routes.

The mount must come AFTER all API route registrations (FastAPI checks routes in
registration order). The `/api/v1/` prefix ensures no collision.

During development, the SPA runs on Vite's dev server (port 5173) with a proxy to
the FastAPI server. The static mount is only used in production.

Create the `gui/` directory at the repo root for the SPA source code. The build output
goes to `gui/dist/` (gitignored). If `gui/dist/` doesn't exist at startup, skip the
static mount and log a warning — the server still works for extension and API clients.

### Story 1.4: SSE Event Bus

Create a thread-safe SSE event bus. Background tasks (which run in threads, not the
async event loop) must be able to publish events that active SSE connections receive.

**Event taxonomy:**

| Event Type | Payload | Trigger |
|------------|---------|---------|
| `connected` | `{ server_version: string }` | On SSE connection open |
| `ping` | `{ timestamp: string }` | Every 30 seconds (keepalive) |
| `application.captured` | `{ application_id: string }` | After successful capture |
| `analysis.completed` | `{ application_id: string }` | After analysis finishes |
| `run.stage_entered` | `{ run_id: string, stage: string, stage_index: number }` | On pipeline stage start |
| `run.stage_completed` | `{ run_id: string, stage: string, duration_ms: number }` | On pipeline stage end |
| `run.gate_reached` | `{ run_id: string, gate: string }` | When pipeline pauses at HITL gate |
| `run.completed` | `{ run_id: string, application_id: string, success: boolean }` | On pipeline finish |
| `atom.reviewed` | `{ atom_id: string, status: string }` | After atom review action |
| `atom.scored` | `{ atom_id: string, overall: number }` | After atom scoring |
| `atom.enriched` | `{ atom_id: string, version: number }` | After atom enrichment |

**Endpoint:** `GET /api/v1/events/stream`

**Implementation:** Use an `asyncio.Queue` per connected client. A publish function
(callable from any thread via `loop.call_soon_threadsafe`) enqueues events to all
active client queues. The SSE endpoint is an async generator that yields from the
client's queue. On disconnect, the client's queue is removed from the registry.

The bus is a module-level singleton in `server/sse.py`. Pipeline code imports
`publish_event(event_type, payload)` and calls it at each stage boundary.

**Delivery semantics (Decision 16):**
- **Best-effort, at-most-once, no replay.** Events are fire-and-forget.
- No `id` field on events — no `Last-Event-ID` reconnect protocol.
- No event log, no ring buffer, no replay endpoint.
- The 30-second ping is the keepalive — if the client misses 2+ pings, it reconnects.
- On reconnect, the GUI invalidates TanStack Query caches to reconcile missed events
  against authoritative REST endpoints. SSE is never the ground truth for any state.
- Polling via `GET /tasks/{task_id}` remains the authoritative async contract for all
  clients (extension, CLI). Both SSE and polling must agree on state — every background
  task that publishes an SSE event must also update `background_tasks.status`.

**Scope (Decision 15):** SSE is consumed only by the React SPA. The Chrome extension
continues with its existing request/response model — no SSE changes to extension code.

### Story 1.5: Stale Task Recovery on Startup

On server startup, scan `background_tasks` for rows stuck at `running` status with
`started_at` older than a configurable threshold. Mark them `failed` with
`error = "Server restarted during execution"`.

This ensures that a server restart during a scoring, enrichment, or generation task
doesn't leave ghost `running` rows that confuse the GUI's task polling.

**Implementation:** Add to the `lifespan` async context manager in `server/main.py`:

```python
async def lifespan(app):
    # Apply migrations
    # ...
    # Recovery: mark stale running tasks as failed
    stale_threshold = int(os.environ.get("CAREER_TASK_STALE_THRESHOLD_SECONDS", "300"))
    mark_stale_tasks_failed(conn, stale_threshold)
    yield
```

The `mark_stale_tasks_failed()` function updates all `background_tasks` rows where
`status = 'running'` and `started_at` is older than `now - threshold`. It logs each
recovered task at WARNING level.

For the generation pipeline specifically, checkpoint-resume (Epic 2) provides deeper
recovery: the `run_gate_state` table preserves gate state across restarts, and the
run can be inspected/resumed via `GET /runs/{id}/pending-gate` after restart.

---

## Epic 2: HITL Checkpoint-Resume & Async Generation

### The Core Idea

The generation pipeline currently runs as a synchronous function that blocks on
`inp.readline()` at each HITL gate. This works for CLI usage but is incompatible with a
web UI where the pipeline runs in a background thread and the user interacts via REST
endpoints.

The refactoring splits the pipeline into resumable segments separated by gate
checkpoints. At each gate, the pipeline serializes its full state to the database,
publishes an SSE event, and returns. The server exposes endpoints to read the pending
gate state and submit an approval. On approval, the pipeline resumes from the
serialized checkpoint.

### Story 2.1: Gate State Table

New migration `017_run_gate_state.sql`:

```sql
CREATE TABLE run_gate_state (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    gate_name TEXT NOT NULL CHECK (gate_name IN ('gate_a', 'gate_b', 'gate_c')),
    serialized_state TEXT NOT NULL,  -- JSON blob
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'modified')),
    user_modifications TEXT,  -- JSON blob of user edits (null if approved as-is)
    actor TEXT,  -- who resolved: 'user', 'system', 'auto_orchestration'
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    resolved_at TEXT,
    UNIQUE(run_id, gate_name)
);
```

**Serialized state per gate:**

**Gate A** (analysis review):
```json
{
  "application_id": "uuid",
  "analysis": { "role_level": "...", "key_requirements": [...], ... },
  "rubric_weights": { "keyword": 0.3, "quantification": 0.2, ... }
}
```

**Gate B** (atom selection):
```json
{
  "application_id": "uuid",
  "analysis": { ... },
  "ranked_atoms": [
    {
      "atom_id": "uuid",
      "text_canonical": "...",
      "atom_type": "...",
      "retrieval_score": 0.85,
      "enrichment_version": 2,
      "enriched_text": "...",
      "scores": { "technical_depth": 4.2, ... },
      "covers": ["Python", "distributed systems"]
    }
  ],
  "coverage_summary": {
    "must_have_covered": ["Python", "AWS"],
    "must_have_uncovered": ["Kubernetes"],
    "nice_to_have_covered": ["React"]
  },
  "recommended_count": 12
}
```

**Gate C** (generation review):
```json
{
  "application_id": "uuid",
  "run_id": "uuid",
  "resume_json": { ... },
  "cover_letter_json": { ... },
  "lint_result": { ... },
  "quality_result": {
    "bullet_scores": [...],
    "failing_ratio": 0.15,
    "passed": true,
    "repairs": [
      {
        "location": "experience.0.bullets.2",
        "original_text": "...",
        "repaired_text": "...",
        "repair_reason": "...",
        "repaired": true
      }
    ]
  },
  "selected_atom_ids": ["uuid", ...],
  "preview_html": { "resume": "<html>...", "cover_letter": "<html>..." }
}
```

### Story 2.2: Async Generation Trigger

New endpoint: `POST /api/v1/applications/{id}/generate`

**Request body:**
```json
{
  "skip_hitl": false,
  "skip_quality_gate": false,
  "force_rescore": false,
  "force_reenrich": false
}
```

**Response (immediate):**
```json
{
  "run_id": "uuid",
  "task_id": "uuid",
  "status": "running"
}
```

The endpoint creates a background task that runs the full pipeline. When `skip_hitl` is
false (default for GUI), the pipeline pauses at each gate by writing to `run_gate_state`
and publishing an SSE `run.gate_reached` event.

When `skip_hitl` is true (CLI backward compat), the pipeline runs straight through as
it does today.

### Story 2.3: Gate Query and Approval Endpoints

**Read pending gate:**
`GET /api/v1/runs/{run_id}/pending-gate`

Response: the `serialized_state` JSON for the current pending gate, plus `gate_name`
and `created_at`. Returns 404 if no pending gate exists (run is either complete or
still processing).

**Approve gate:**
`POST /api/v1/runs/{run_id}/approve-gate`

Request body:
```json
{
  "gate_name": "gate_b",
  "action": "approve",
  "actor": "user",
  "modifications": null
}
```

The `actor` field records who resolved the gate. Values are a closed enum: `"user"`,
`"system"`, `"auto_orchestration"`. The GUI always sends `"user"`.

Where `action` is one of `approve`, `reject`, or `modify`. If `modify`, the
`modifications` field contains the user's edits:
- Gate A: edited analysis fields, adjusted rubric weights
- Gate B: reordered atom list, added/removed atoms, edited coverage overrides
- Gate C: accepted with notes, or rejected (triggers re-generation)

On approval, the endpoint updates `run_gate_state.status` and `resolved_at`, then
signals the background pipeline to resume. The signal mechanism: a
`threading.Event` per run, stored in a module-level dict. The pipeline's gate function
calls `event.wait()` after serializing. The approval endpoint calls `event.set()`.

On rejection at Gate C, the run is marked as `rejected` and a new run must be
triggered separately.

### Story 2.4: Pipeline Refactoring

Refactor `pipeline/generate.py` to support both resolution strategies:

1. **CLI path (existing):** `inp.readline()` — unchanged behavior
2. **REST path (new):** serialize state → `event.wait()` → read modifications →
   resume

The switch is controlled by a new `gate_mode` parameter:
- `gate_mode="stdin"` (default) — existing readline behavior
- `gate_mode="rest"` — checkpoint-resume behavior
- `gate_mode="skip"` — auto-approve, equivalent to `skip_hitl=True`

The `skip_hitl` parameter is preserved as syntactic sugar: `skip_hitl=True` sets
`gate_mode="skip"`.

Each gate function (display_atom_selection, display_generation_review, etc.) gains a
branch:

```python
if gate_mode == "rest":
    state = serialize_gate_state(...)
    write_gate_state(conn, run_id, gate_name, state)
    publish_event("run.gate_reached", {"run_id": run_id, "gate": gate_name})
    gate_event.wait()  # blocks until REST approval
    row = read_gate_state(conn, run_id, gate_name)
    if row["status"] == "rejected":
        raise GateRejectedError(gate_name)
    modifications = json.loads(row["user_modifications"]) if row["user_modifications"] else None
    return apply_modifications(original_state, modifications)
elif gate_mode == "stdin":
    # existing readline logic
elif gate_mode == "skip":
    # existing skip_hitl logic
```

### Story 2.5: Gate A — Analysis Review via REST

Gate A currently lives outside `generate.py` — the analysis is confirmed interactively
before generation starts. For REST mode:

1. The async generate trigger first checks if the analysis is confirmed.
2. If not confirmed, it serializes the analysis as Gate A state, pauses, and waits for
   approval.
3. On approval (possibly with edits), it writes the confirmed analysis and proceeds.

This means the generate endpoint handles the full flow: analysis check → score/enrich
→ retrieve → Gate B → compose → lint → quality → Gate C → render → deliver.

Gate A's serialized state includes `dealbreakers` when the analysis contains them
(Decision 14). Dealbreakers are optional metadata — if present, Gate A surfaces them
in a "Potential Concerns" section. They are advisory only and do not block generation.

### Story 2.6: Deliverer Refactoring — Filesystem Only

Refactor `pipeline/deliverer.py` so it performs only filesystem operations (copy PDFs
to destination directory). All database writes — `run_outputs` INSERT statements and
`runs` status UPDATE — move to `pipeline/generate.py` Stage 11.

The deliverer returns a `DeliveryResult` dataclass:

```python
@dataclass
class DeliveryResult:
    resume_path: str | None
    cover_letter_path: str | None
    delivery_dir: str
    delivered_at: str  # ISO timestamp
    files: list[dict]  # [{filename, size_bytes, sha256}]
```

`generate.py` Stage 11 receives the `DeliveryResult` and commits all DB writes
(`run_outputs` rows + `runs.status = 'success'`) in a single transaction. This
eliminates the split-ownership risk where an error between deliverer's DB commit and
generate's final update could leave the run in an inconsistent state.

The ordering guarantee: filesystem delivery precedes DB commit. If delivery succeeds
but the DB commit fails, PDFs exist on disk but the run shows no outputs — recoverable
by re-triggering. The reverse (DB committed but files missing) is impossible.

---

## Epic 3: Auto Score-Enrich-Generate Orchestration

### The Core Idea

Wire Phase 4.5 intelligence modules into the generation flow so "Generate" is a single
action that produces the best possible output without manual pre-steps.

### Story 3.1: Pre-Generation Intelligence Check

Before retrieval, the pipeline checks whether atoms are ready:

1. Query all accepted atoms (`review_status = 'accepted'`).
2. For each, check `atom_scores` for a row at the current `scorer_version`.
3. Atoms missing scores → batch-score them (using provider framework).
4. After scoring, check `enriched_atoms` for a row at the current
   `enrichment_version`.
5. Atoms missing enrichments → batch-enrich them (enrichment uses scores as context).
6. Publish SSE progress events throughout: `run.stage_entered` with
   `stage: "scoring"` and `stage: "enrichment"`.

This inserts two new stages at the beginning of the pipeline (after analysis
confirmation, before retrieval):
- **Stage 0a:** Auto-score missing atoms
- **Stage 0b:** Auto-enrich missing atoms

These stages are skipped (no-op) when all atoms already have current scores and
enrichments — which is the common case after the first generation run.

**Model preference forwarding (Decision 1):** If the generate request includes
`scoring_model` or `enrichment_model` overrides, the auto-orchestration forwards them
to the scoring/enrichment batch calls. Otherwise, the registry defaults apply.

**Audit trail (Decision 11):** Auto-triggered scoring and enrichment records
`triggered_by = "auto_orchestration"` in the `atom_scores` and `enriched_atoms` rows.
Manually triggered scoring/enrichment via `POST /atoms/score` or `POST /atoms/enrich`
records `triggered_by = "user"`.

### Story 3.2: Wire Composer Through Provider Framework

Replace the direct `llm.invoke()` calls in `pipeline/composer.py` with provider
framework routing:

```python
# Before (current):
from .llm import invoke
raw_result = invoke(prompt_file, invoke_vars, claude_cli=claude_cli, ...)

# After:
from .intelligence.registry import get_registry
from .intelligence.protocol import IntelligenceStage
provider = get_registry().get_provider(IntelligenceStage.COMPOSITION)
prompt = load_and_interpolate(prompt_file, invoke_vars)
raw_result = provider.invoke(prompt, output_schema=schema)
```

The `claude_cli` parameter in `compose_resume()` and `compose_cover_letter()` is
replaced by the provider lookup. The `CAREER_COMPOSITION_PROVIDER` and
`CAREER_COMPOSITION_MODEL` env vars (already defined in `intelligence/config.py`)
now actually control which model composes the output.

Remove or deprecate the dead helper functions `_load_enrichments()` and
`_build_enriched_atoms_json()` that are defined but never called.

### Story 3.3: Pass Enrichments to Quality Gate

In `pipeline/generate.py`, the quality gate call at Stage 7b currently passes
`enriched_atoms=None`:

```python
quality_result = evaluate_quality(
    resume_dict, cl_dict, analysis_dict,
    enriched_atoms=None,  # FIX THIS
)
```

Fix: before calling `evaluate_quality()`, query the `enriched_atoms` table for the
atoms used in this run (from `run_selections`). Build the enrichment payload and pass
it:

```python
enriched = load_enrichments_for_run(conn, run_id)
quality_result = evaluate_quality(
    resume_dict, cl_dict, analysis_dict,
    enriched_atoms=enriched,
)
```

This allows the quality evaluator prompt to cross-reference enriched text against
composed bullets — catching cases where composition lost the enrichment's precision or
introduced claims not present in the enriched version.

### Story 3.4: Record Enrichment Version in Selections

New migration `018_selection_enrichment_version.sql`:

```sql
ALTER TABLE run_selections ADD COLUMN enrichment_version INTEGER;
```

When recording run selections (after Gate B approval), look up the current enrichment
version for each selected atom and store it alongside the provider/model that produced
the enrichment. This enables:
- Reproducing a run exactly (using the same enrichment text from the same model)
- Auditing which enrichment version and model a bullet was composed from
- The GUI showing "enriched v2" badges on selections

---

## Epic 4: Provenance Chain Fixes

### The Core Idea

Three targeted fixes that close the provenance gaps identified in the audit. After
these fixes, the chain from bullet → atom → segment → artifact → source file has no
broken links.

### Story 4.1: Validate LLM-Generated Evidence References

Add a post-atomization validation step that checks every `atom_sources` row:

```python
def validate_atom_source(source_row, segment_text):
    expected = segment_text[source_row["start_offset"]:source_row["end_offset"]]
    actual = source_row["quote"]
    if expected != actual:
        flag_provenance_mismatch(source_row["id"], expected, actual)
```

This runs after each atomization batch. Mismatches are flagged in a new column on
`atom_sources`:

New migration `019_provenance_validation.sql`:

```sql
ALTER TABLE atom_sources ADD COLUMN provenance_verified INTEGER DEFAULT 0;
-- 0 = not checked, 1 = verified match, -1 = mismatch
ALTER TABLE atom_sources ADD COLUMN provenance_note TEXT;
-- human-readable note on mismatch (e.g., "quote differs at position 42")
```

Mismatched sources are not deleted — the atom is still usable. But the GUI shows a
warning icon on atoms with unverified provenance, and the provenance popover displays
the expected vs. actual quote.

### Story 4.2: Quality Repair Provenance

When `_substitute_repaired_bullets()` in `generate.py` replaces bullet text after
quality repair, it must annotate the repaired bullets:

Before (current behavior):
```python
bullet["text"] = repaired_text  # overwrites, no trace
```

After:
```python
bullet["repaired"] = True
bullet["original_text"] = bullet["text"]
bullet["repair_reason"] = repair_result["reason"]
bullet["text"] = repaired_text
# atom_ids left as-is — they reference the atoms that sourced the ORIGINAL text
```

The GUI renders repaired bullets with a visual indicator (badge or icon) and an
expandable before/after diff. The user can revert a repair by clicking "Use Original"
— which restores `original_text` as `text` and removes the `repaired` flag.

Important: the `atom_ids` on a repaired bullet still point to the atoms that sourced
the original text. This is correct — the atoms are the provenance for the content, not
the phrasing. The repair is a phrasing transformation, not a content change. The
provenance popover shows: "Sourced from [atom] → Original: [original_text] → Repaired:
[text] — Reason: [reason]".

### Story 4.3: Lint Metric Label Mapping

The linter produces result keys like `keyword_coverage`, `quantification_rate`,
`repetition_score`, etc. These are machine-readable but not user-facing. Create a
label mapping for the GUI:

```python
# pipeline/lint_labels.py
LINT_METRIC_LABELS = {
    "keyword_coverage": "Keyword Coverage",
    "quantification_rate": "Quantification Rate",
    "repetition_score": "Repetition Score",
    "bullet_length_score": "Bullet Length",
    "section_completeness": "Section Completeness",
    "readability_grade": "Readability Grade",
    "page_count_score": "Page Count",
    "overall": "Overall Score",
}
```

Expose via a new endpoint `GET /api/v1/lint/labels` that returns this mapping. The GUI
uses it to render the lint dashboard with human-readable column headers without
hardcoding label strings in TypeScript.

---

## Epic 5: Missing API Endpoints

### The Core Idea

The GUI needs 19 endpoints that don't exist yet. This epic adds them, organized by the
view that consumes them.

### Story 5.1: Application Detail

`GET /api/v1/applications/{id}`

Returns the full application record plus its analysis, runs, status history, and
feedback:

```json
{
  "application_id": "uuid",
  "company": "Stripe",
  "job_title": "Senior Backend Engineer",
  "source_url": "https://...",
  "status": "drafted",
  "captured_at": "2026-02-20T...",
  "description": "...",
  "location": "San Francisco, CA",
  "work_arrangement": "hybrid",
  "employment_type": "full-time",
  "seniority_level": "senior",
  "analysis": { ... } | null,
  "runs": [
    {
      "run_id": "uuid",
      "status": "completed",
      "created_at": "...",
      "lint_score": 0.82,
      "quality_passed": true,
      "has_outputs": true
    }
  ],
  "status_history": [
    { "from_status": "captured", "to_status": "drafted", "changed_at": "...", "actor": "system", "notes": null }
  ],
  "feedback": [
    { "id": "uuid", "feedback_type": "rejection", "content": "...", "created_at": "..." }
  ]
}
```

### Story 5.2: Atom List (Paginated + Filtered)

`GET /api/v1/atoms`

Query parameters:
- `type`: filter by atom_type enum
- `review_status`: filter by review_status
- `role_id`: filter by role association
- `q`: full-text search on `text_canonical`
- `has_scores`: boolean — filter to atoms with/without scores
- `has_enrichment`: boolean — filter to atoms with/without enrichment
- `min_score`: float — filter to atoms with overall score >= value
- `limit`: 1-200, default 50
- `offset`: integer, default 0

Response:
```json
{
  "results": [
    {
      "atom_id": "uuid",
      "text_canonical": "...",
      "atom_type": "achievement",
      "review_status": "accepted",
      "created_at": "...",
      "overall_score": 4.2,
      "has_enrichment": true,
      "enrichment_verdict": "passed",
      "selection_count": 3
    }
  ],
  "total": 147,
  "limit": 50,
  "offset": 0
}
```

### Story 5.3: Atom Detail with Provenance Chain

`GET /api/v1/atoms/{id}`

Returns the full atom with its complete provenance chain, scores, enrichments, and
selection history:

```json
{
  "atom_id": "uuid",
  "text_canonical": "...",
  "atom_type": "achievement",
  "review_status": "accepted",
  "created_at": "...",
  "sources": [
    {
      "segment_id": "uuid",
      "quote": "...",
      "start_offset": 120,
      "end_offset": 245,
      "provenance_verified": 1,
      "segment_text": "...",
      "artifact_id": "uuid",
      "source_path": "user_docs/resume_2024.pdf",
      "artifact_name": "resume_2024.pdf"
    }
  ],
  "scores": {
    "scorer_version": 1,
    "scored_at": "...",
    "provider_name": "claude_subprocess",
    "model_name": "haiku",
    "triggered_by": "auto_orchestration",
    "technical_depth": 4.0,
    "commercial_relevance": 3.5,
    "seniority_signal": 4.2,
    "evidence_quality": 3.8,
    "clarity": 4.5,
    "overall": 4.0,
    "gap_labels": ["no_metrics"]
  },
  "enrichment": {
    "enrichment_version": 2,
    "enriched_text": "...",
    "quality_score": 4.1,
    "review_verdict": "passed",
    "violations": [],
    "provider_name": "claude_subprocess",
    "model_name": "sonnet",
    "triggered_by": "user",
    "enriched_at": "..."
  },
  "selection_history": [
    {
      "run_id": "uuid",
      "application_company": "Stripe",
      "application_title": "Senior Backend Engineer",
      "selected_at": "...",
      "enrichment_version": 2
    }
  ]
}
```

### Story 5.4: Atom Review Actions

`POST /api/v1/atoms/{id}/review`

Request body:
```json
{
  "action": "accept",
  "actor": "user",
  "edited_text": null,
  "notes": null
}
```

Where `action` is one of: `accept`, `reject`, `edit`, `mark_confidential`.
The `actor` field records who performed the review (Decision 11). Values: `"user"`,
`"system"`.

For `edit`, `edited_text` is required — the atom's `text_canonical` is updated and the
old text is preserved in the notes.

For `mark_confidential`, the atom's review_status is set to `confidential` — it is
excluded from all future retrievals and compositions.

Every review action is recorded in the `atom_review_history` table (see migration 020)
with: `atom_id`, `action`, `actor`, `previous_status`, `new_status`, `edited_text`,
`notes`, `reviewed_at`. This audit trail enables the GUI to show "Review History" on
the atom detail page and supports undo/audit workflows.

### Story 5.5: Atom Review Queue

`GET /api/v1/atoms/review-queue`

Returns atoms needing review, ordered by priority:

```json
{
  "pending": [
    { "atom_id": "uuid", "text_canonical": "...", "atom_type": "...", "created_at": "..." }
  ],
  "near_duplicate": [
    {
      "atom_id": "uuid",
      "text_canonical": "...",
      "duplicate_of": "uuid",
      "similarity": 0.92
    }
  ],
  "total_pending": 5,
  "total_near_duplicate": 2
}
```

### Story 5.6: Run Output Serving

`GET /api/v1/runs/{run_id}/outputs/{filename}`

Serves generated PDF files from the run's output directory. The filename is validated
against the run's known outputs (from `run_outputs` table) to prevent path traversal.

Content-Type: `application/pdf` for `.pdf` files.

`GET /api/v1/runs/{run_id}/preview/{type}`

Where `type` is `resume` or `cover_letter`. Returns the rendered HTML for iframe
preview in Gate C. The HTML is generated by the renderer (already produces HTML as an
intermediate step before PDF conversion).

### Story 5.7: Analysis Edit

`PATCH /api/v1/analysis/{application_id}`

Request body: partial analysis fields to update. Used by Gate A when the user edits
the JD analysis before confirming.

```json
{
  "role_level": "senior",
  "key_requirements": ["Python", "distributed systems", "AWS"],
  "rubric_weights": { "keyword": 0.35, "quantification": 0.15 }
}
```

### Story 5.8: Pagination on Existing List Endpoints

Add `offset` and `limit` query parameters to:
- `GET /api/v1/applications/search` (currently has `limit` but no `offset`)
- `GET /api/v1/runs` (currently returns all)
- `GET /api/v1/regressions/runs` (currently returns all)

All paginated responses include `total`, `limit`, and `offset` fields.

### Story 5.9: CaptureRequest Field Compatibility + Schema Versioning

The extension sends `source_url`. The GUI contract type says `source_url`. But some GAS
prototype code sends `url`. Accept both field names in `POST /api/v1/capture`:

```python
class CaptureRequest(BaseModel):
    schema_version: int = Field(default=1)
    source_url: str = Field(min_length=1)
    url: str | None = Field(default=None, exclude=True)

    @model_validator(mode="before")
    @classmethod
    def normalize_and_validate(cls, data):
        if isinstance(data, dict):
            # Schema version check (Decision 9)
            sv = data.get("schema_version", 1)
            if sv != 1:
                raise ValueError(
                    f"schema_version {sv} not supported, expected 1"
                )
            # Field normalization
            if "url" in data and "source_url" not in data:
                data["source_url"] = data.pop("url")
        return data
```

The `schema_version` field defaults to `1` for backward compatibility (existing
extension code that doesn't send it). Version bumps only on breaking changes (removed
or renamed required fields), not on additive changes. The canonical field going forward
is `source_url` — the `url` alias is a v1 compatibility patch.

### Story 5.10: Strict Type Normalization

All API response fields must be explicitly normalized at the query layer before
hitting Pydantic models (Decision 3). No reliance on Pydantic coercion for type
correctness.

For every endpoint that returns numeric scores:
- `lint_score`: `float(row["lint_score"]) if row["lint_score"] is not None else None`
- `overall_score`, `quality_score`, `retrieval_score`: same pattern
- All five score dimensions: same pattern

Add contract tests that assert `isinstance(value, float)` for all score fields in
response JSON — not just truthiness. This applies to all existing endpoints and every
new endpoint in this epic.

---

## Epic 6: GUI Phase 1 — Dashboard + Shell

### The Core Idea

The first production GUI code: a React SPA served by FastAPI that shows the Dashboard
view with real data. The shell (sidebar, routing, shared components) is built here.
Everything the GAS prototype got right visually is extracted; everything it got wrong
behaviorally is rewritten.

### Story 6.1: Project Scaffolding

Create `gui/` at the repo root:

```
gui/
  package.json
  tsconfig.json
  vite.config.ts
  tailwind.config.ts
  postcss.config.js
  index.html
  src/
    main.tsx
    App.tsx
    routes.tsx
    styles/
      globals.css
    lib/
      api.ts          -- TanStack Query client + fetch wrapper
      sse.ts          -- SSE hook with auto-reconnect
      stores/         -- Zustand stores
    components/
      shared/         -- Reusable component library
      layout/         -- Shell, Sidebar, etc.
      dashboard/      -- Dashboard view components
    types/
      api.ts          -- Response types (from contracts/api-types.ts)
```

**Tech stack:**
- Vite 6 + React 19 + TypeScript 5
- TailwindCSS 4 + tailwind-merge + clsx
- TanStack Query v5 (server state)
- Zustand v5 (client state — sidebar open, selected filters, etc.)
- Framer Motion v11 (animations)
- React Router v7 (routing)

**Dev server proxy:** Vite config proxies `/api/` to `http://localhost:8099` during
development.

### Story 6.2: Shared Component Library

Extract from the GAS prototype's visual language and build as proper components:

| Component | Purpose | Props |
|-----------|---------|-------|
| `StatusBadge` | Colored pill for application/atom/run status | `status`, `size` |
| `MetricCard` | Dashboard summary card with label, value, trend | `label`, `value`, `trend`, `icon` |
| `DataTable` | Sortable, filterable table with pagination | `columns`, `data`, `onSort`, `pagination` |
| `FilterBar` | Horizontal filter controls (search, dropdowns, toggles) | `filters`, `onChange` |
| `SkeletonLoader` | Content placeholder during loading | `variant` (card, table, text) |
| `Toast` | Non-blocking notification | `message`, `type`, `duration` |
| `Modal` | Dialog overlay | `open`, `onClose`, `title`, `children` |
| `EmptyState` | Illustrated empty state with action button | `icon`, `title`, `description`, `action` |
| `ErrorState` | Error display with retry | `error`, `onRetry` |
| `ScoreBar` | Horizontal score visualization (0-5 scale) | `value`, `max`, `label` |
| `TypeBadge` | Atom type with icon and color | `atomType` |

Each component supports all states from `contracts/view-states.md`.

**Tailwind extraction from GAS prototype:**
- Color palette: copy the exact Tailwind color classes used by GAS (blues, greens,
  ambers, grays)
- Border radius, shadows, spacing: copy the exact utility classes
- Animation presets: extract Framer Motion `transition` configs
- Typography scale: copy font sizes and weights

### Story 6.3: Application Shell

The persistent layout wrapping all views:

- **Sidebar** (left): navigation links for Dashboard, Pipeline, Atoms, Quality Lab,
  Settings. Server health indicator (green/amber/red dot) based on `GET /api/v1/status`
  polled every 30s. Collapsible to icon-only mode. Keyboard shortcuts: Cmd+1 through
  Cmd+5 for direct navigation.
- **Main content area** (right): renders the active route's view.
- **Toast container** (bottom-right): for SSE-driven notifications.

Sidebar collapse state persisted in Zustand (survives navigation, not page refresh —
localStorage persistence added later in Phase 5 polish).

### Story 6.4: SSE Hook

A React hook that manages the SSE connection with proper lifecycle:

```typescript
function useSSE(onEvent: (event: SSEEvent) => void) {
  // Opens EventSource to /api/v1/events/stream
  // On message: parse JSON, call onEvent
  // On error: DO NOT call close() — let browser auto-reconnect
  // On unmount: close connection
  // Reconnect backoff: 1s, 2s, 4s, 8s, max 30s
}
```

Critical fix from GAS prototype: the GAS SSE hook calls `close()` on error, which
kills the browser's built-in auto-reconnect. The production hook must NOT close on
error — `EventSource` auto-reconnects by default. Only close on component unmount.

SSE events update TanStack Query caches via `queryClient.invalidateQueries()`:
- `application.captured` → invalidate `applications`, `dashboard`
- `run.completed` → invalidate `runs`, `dashboard`
- `atom.reviewed` → invalidate `atoms`, `review-queue`

### Story 6.5: TanStack Query Setup

Configure query client with view-appropriate stale times:

```typescript
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,      // 30s default
      retry: 2,
      refetchOnWindowFocus: true,
    },
  },
});
```

Per-query overrides:
- Dashboard: `staleTime: 30_000` (30s)
- Pipeline active run: `staleTime: 5_000` (5s during generation)
- Atoms list: `staleTime: 60_000` (1min — rarely changes)
- Settings: `staleTime: Infinity` (only refetch on mutation)

API fetch wrapper in `lib/api.ts` handles:
- Base URL prefix (`/api/v1/`)
- JSON parsing
- Error typing (4xx → user error, 5xx → server error, network → offline)

### Story 6.6: Dashboard View

Decompose the GAS prototype's 818-line Dashboard.tsx into focused components:

| Component | Data Source | Content |
|-----------|------------|---------|
| `SummaryCards` | `GET /dashboard` | 4 cards: Total Apps, This Week, This Month, Avg Lint Score |
| `StatusBreakdown` | `GET /dashboard` | Horizontal stacked bar of application statuses |
| `NeedsAttention` | `GET /dashboard` | List of `intermediate_state_applications` with action buttons |
| `RecentActivity` | SSE events | Live feed of recent events (application captured, run completed, etc.) |
| `QuickSearch` | `GET /applications/search` | Inline search bar with type-ahead results |
| `InsightsCharts` | `GET /dashboard` + `GET /atoms/health` | Atom type distribution, recency buckets, coverage gaps |

Each component independently fetches its data via TanStack Query and renders its own
loading/error/empty states. No shared `window.__appState`. No global `useState` chain.

The Dashboard auto-refreshes via SSE event invalidation — not by refetching everything
on a timer. When an `application.captured` event arrives, only the affected queries
(dashboard summary, recent activity) are invalidated.

---

## Epic 7: GUI Phase 2 — Pipeline + HITL Gates

### The Core Idea

The Pipeline view is where the user spends most of their cognitive energy. It shows the
application list, drives the generation flow, and presents the three HITL gates for
interactive review. This is the hardest frontend work in the project — it consumes
every backend capability built in Epics 1-5.

### Story 7.1: Application List (Left Rail)

A scrollable list of applications in the left panel, fetched from
`GET /api/v1/applications/search`:

- Each row shows: company name, job title, status badge, captured date
- Click selects an application, loading its detail in the main panel
- Filter bar at top: status dropdown, text search, date range
- Sort: most recent first (default), or by status, company name

Unlike the GAS prototype (which only made Stripe clickable), every application is
interactive and loads real data.

### Story 7.2: Application Detail Header

When an application is selected, the main panel shows:
- Company + title + location + arrangement
- Status stepper showing the lifecycle: Captured → Drafted → Applied → Interviewing → Offer/Rejected
- Status dropdown to manually advance status (creates `application_status_history` entry)
- Link to source URL
- "Generate" button (primary CTA) — triggers `POST /api/v1/applications/{id}/generate`

### Story 7.3: Pipeline Progress Visualization

After "Generate" is clicked, the main panel shows a pipeline progress view:

- Vertical stage list showing all pipeline stages
- Current stage highlighted with animation
- Completed stages show duration and green checkmark
- SSE events drive real-time updates via `run.stage_entered` and `run.stage_completed`
- Parallel stages (resume + cover letter composition) shown as branching sub-stages

When a gate is reached (`run.gate_reached` SSE event), the progress view transitions
to the gate's review UI.

### Story 7.4: Gate A — Analysis Review

When Gate A is reached, fetch the gate state from `GET /api/v1/runs/{run_id}/pending-gate`
and render:

- Analysis summary: role level, key requirements, nice-to-haves
- "Potential Concerns" section (visible only when `dealbreakers` is non-empty in the
  analysis) — advisory amber callout, does not block generation (Decision 14)
- Inline editable fields for each analysis section
- Rubric weight sliders (keyword coverage, quantification, etc.)
- "Confirm & Continue" button → `POST /api/v1/runs/{run_id}/approve-gate`
- "Re-Analyze" button → rejects and re-triggers analysis

### Story 7.5: Gate B — Atom Selection Review

The most complex gate UI. When Gate B is reached:

- **Atom selection table:** ranked list of retrieved atoms with columns:
  - Rank (drag handle for reorder)
  - Text preview (truncated, expandable)
  - Type badge (achievement, skill_evidence, etc.)
  - Overall score (color-coded: green ≥4, amber 3-4, red <3)
  - Enrichment status (badge: "enriched v2" or "raw")
  - Coverage tags: which JD keywords this atom covers (computed from retriever overlap)
  - Checkbox for include/exclude

- **Coverage indicator:** horizontal bar showing what percentage of must-have keywords
  are covered by selected atoms. Updates live as atoms are toggled on/off.

- **Provenance popover:** click any atom row to expand and see:
  - Raw atom text
  - Enriched text (if available)
  - Score breakdown (5 dimensions)
  - Source document name + verbatim quote
  - Provenance verification status (checkmark or warning)

- **Actions:**
  - "Confirm Selection" → approve gate with current atom set
  - "Add Atom" → search/filter unselected atoms to add
  - Drag-to-reorder for priority (optional — can defer to Phase 5 polish)

The `covers` field on atoms requires computation. At retrieval time, the retriever
annotates each atom with which JD keywords it covers based on keyword overlap between
the atom text and the analysis's `key_requirements`. This annotation is included in the
Gate B serialized state.

### Story 7.6: Gate C — Generation Review

When Gate C is reached:

- **Split pane layout:** left panel = lint dashboard + quality results, right panel =
  document preview (HTML iframe)

- **Lint dashboard:** dynamic grid of lint metrics, using labels from
  `GET /api/v1/lint/labels`. Each metric shows name, score (0-1), and pass/fail status.
  Overall lint score prominently displayed.

- **Quality gate results:**
  - Overall pass/fail with failing ratio
  - Per-bullet scores with expandable detail
  - Repaired bullets highlighted with badge + expandable before/after diff
  - "Use Original" button on each repaired bullet to revert the repair

- **Document preview:** rendered HTML for resume and cover letter in switchable tabs.
  Loaded from `GET /api/v1/runs/{run_id}/preview/resume` and `.../cover_letter`.

- **Actions:**
  - "Approve & Render PDFs" → approve gate, pipeline continues to PDF rendering
  - "Reject & Re-Generate" → rejects gate, user must trigger new generation
  - "Download PDF" (appears after render completes) → links to
    `GET /api/v1/runs/{run_id}/outputs/{filename}`

### Story 7.7: Run History

Below the active pipeline, show a collapsible "Run History" section:

- List of past runs for this application, from `runs` in the application detail response
- Each row: run date, lint score, quality pass/fail, output status
- "Compare Drafts" button: side-by-side HTML preview of two selected runs

---

## Cross-Module Connections

**Epic 1 → Everything:** CORS, API prefix, SSE, and static serving are dependencies for
every GUI feature and every new endpoint. Nothing works without them.

**Epic 2 → Epic 7:** The HITL checkpoint-resume system is consumed exclusively by the
Pipeline GUI view (Epic 7). The gate serialization format defines the data contract
between backend pipeline code and frontend gate UIs.

**Epic 3 → Epic 2:** Auto-orchestration (score→enrich) runs before retrieval, which
means it runs before Gate B. The pipeline must complete scoring and enrichment before
serializing Gate B's atom selection state — otherwise the gate state would lack scores
and enrichment data.

**Epic 3 → Epic 4:** Recording enrichment versions in `run_selections` (Story 3.4)
closes the provenance gap that Story 4.1 (validation) and Story 4.2 (repair
provenance) address from other angles.

**Epic 4 → Epic 7:** Provenance validation status (Story 4.1) and repair annotations
(Story 4.2) are rendered in the Gate B provenance popover and Gate C quality results.
Lint labels (Story 4.3) are consumed by the Gate C lint dashboard.

**Epic 5 → Epic 6:** The Dashboard view (Story 6.6) consumes the existing `/dashboard`
endpoint plus the new `/atoms/health` endpoint data. Application detail (Story 5.1) is
consumed by the Pipeline view's application header.

**Epic 5 → Epic 7:** Every Pipeline gate UI consumes one or more new endpoints:
application detail (5.1), atom list (5.2), atom detail (5.3), atom review (5.4),
run output serving (5.6), analysis edit (5.7).

**Epic 6 → Epic 7:** The shared component library (Story 6.2), SSE hook (Story 6.4),
TanStack Query setup (Story 6.5), and application shell (Story 6.3) are all consumed
by the Pipeline view.

**Phase 4.5 → Epic 3:** The provider framework (Module S), scoring (Module P),
enrichment (Module P), quality gate (Module R), and composer v2 prompts (Module Q) are
all wired into the generation flow by Epic 3.

---

## What Success Looks Like

You open `http://localhost:8099` in a browser. The Dashboard loads instantly — four
summary cards, a status breakdown bar, and a "Needs Attention" list showing two
applications that were captured but never generated. The green dot in the sidebar
confirms the server is healthy.

You click "Pipeline" in the sidebar (or press Cmd+2). The left rail shows your
applications. You click the Stripe Senior Backend Engineer posting. The detail header
shows it was captured two days ago, status: "captured." You click "Generate."

The pipeline progress visualization appears. "Scoring atoms..." — 12 atoms missing
scores get batch-scored in 15 seconds. "Enriching atoms..." — those same 12 get
enriched in 20 seconds. "Retrieving..." — the hybrid retriever runs. Then Gate B
appears.

You see a table of 18 atoms ranked by relevance. Each shows a score badge, type badge,
and the JD keywords it covers. The coverage bar shows 85% of must-haves covered. You
uncheck two weak atoms and check one from the "Add Atom" search. Coverage jumps to 90%.
You click an atom row and the provenance popover shows the verbatim quote from your
2024 resume PDF, highlighted in context. The green checkmark confirms the quote matches
the source text exactly. You click "Confirm Selection."

The pipeline resumes. "Composing resume..." and "Composing cover letter..." run in
parallel — you see both sub-stages animated. Then "Linting..." and "Quality check..."
The progress view transitions to Gate C.

The left panel shows the lint dashboard: keyword coverage 92%, quantification rate 75%,
readability grade 11.2. Two bullets were repaired by the quality gate — each shows a
purple "Repaired" badge. You expand one and see the before/after diff: the original was
vague ("Worked on backend systems"), the repair is specific ("Architected the order
processing pipeline handling 50K daily transactions"). The repair reason says "Added
scope and metric from enriched atom context." You click "Use Original" on the other
repair because you prefer the original phrasing.

The right panel shows the rendered resume HTML. It looks professional. You switch to
the cover letter tab. Also strong. You click "Approve & Render PDFs."

The pipeline finishes in 3 seconds — render + deliver. A toast notification says "PDFs
delivered to output directory." You click "Download PDF" and the resume opens.

Back on the Dashboard, the "Needs Attention" list now shows one fewer item. The status
breakdown bar has shifted — one more application in "drafted" status. The Recent
Activity feed shows: "Run completed for Stripe Senior Backend Engineer — lint score
0.89, quality: passed."

All of this happened in a browser tab, with real data, in under three minutes.

---

## Database Migrations

**Migration policy (Decision 6):** `_migrations` is immutable. Applied migration
filenames are permanent historical artifacts. Never rename or remove. Fix bugs with
new numbered migrations.

**Schema baseline (Decision 4):** Fresh-migration truth. `db/migrations/` is the
authoritative schema. Migrations are written without defensive `IF NOT EXISTS` hedging.

### 017_run_gate_state.sql

```sql
-- HITL checkpoint-resume gate state for async pipeline
CREATE TABLE run_gate_state (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    gate_name TEXT NOT NULL CHECK (gate_name IN ('gate_a', 'gate_b', 'gate_c')),
    serialized_state TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'modified')),
    user_modifications TEXT,
    actor TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    resolved_at TEXT,
    UNIQUE(run_id, gate_name)
);
```

### 018_selection_enrichment_version.sql

```sql
-- Record which enrichment version was used for each atom selection
ALTER TABLE run_selections ADD COLUMN enrichment_version INTEGER;
```

### 019_provenance_validation.sql

```sql
-- Track provenance verification status for atom source references
ALTER TABLE atom_sources ADD COLUMN provenance_verified INTEGER DEFAULT 0;
-- 0 = not checked, 1 = verified match, -1 = mismatch
ALTER TABLE atom_sources ADD COLUMN provenance_note TEXT;
```

### 020_provider_tracking_and_audit.sql

```sql
-- Decision 1: Record which provider/model produced each score and enrichment
ALTER TABLE atom_scores ADD COLUMN provider_name TEXT;
ALTER TABLE atom_scores ADD COLUMN model_name TEXT;
ALTER TABLE atom_scores ADD COLUMN triggered_by TEXT
    CHECK (triggered_by IN ('user', 'system', 'auto_orchestration'));

ALTER TABLE enriched_atoms ADD COLUMN provider_name TEXT;
ALTER TABLE enriched_atoms ADD COLUMN model_name TEXT;
ALTER TABLE enriched_atoms ADD COLUMN triggered_by TEXT
    CHECK (triggered_by IN ('user', 'system', 'auto_orchestration'));

-- Decision 11: Atom review audit trail
CREATE TABLE atom_review_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    atom_id TEXT NOT NULL REFERENCES atoms(atom_id),
    action TEXT NOT NULL CHECK (action IN ('accept', 'reject', 'edit', 'mark_confidential', 'unretire')),
    actor TEXT NOT NULL CHECK (actor IN ('user', 'system')),
    previous_status TEXT,
    new_status TEXT NOT NULL,
    edited_text TEXT,
    notes TEXT,
    reviewed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX idx_atom_review_history_atom_id ON atom_review_history(atom_id);
```

---

## FastAPI Server — Phase 4.6 Additions

### New Endpoints

| Method | Path | Purpose | Epic |
|--------|------|---------|------|
| GET | `/api/v1/events/stream` | SSE event stream | 1 |
| POST | `/api/v1/applications/{id}/generate` | Async generation trigger | 2 |
| GET | `/api/v1/runs/{run_id}/pending-gate` | Read pending gate state | 2 |
| POST | `/api/v1/runs/{run_id}/approve-gate` | Approve/reject/modify gate | 2 |
| GET | `/api/v1/applications/{id}` | Full application detail | 5 |
| GET | `/api/v1/atoms` | Paginated atom list | 5 |
| GET | `/api/v1/atoms/{id}` | Atom detail with provenance | 5 |
| POST | `/api/v1/atoms/{id}/review` | Atom review actions | 5 |
| GET | `/api/v1/atoms/review-queue` | Pending + near-duplicate atoms | 5 |
| GET | `/api/v1/runs/{run_id}/outputs/{filename}` | Serve PDF files | 5 |
| GET | `/api/v1/runs/{run_id}/preview/{type}` | HTML preview for iframe | 5 |
| PATCH | `/api/v1/analysis/{application_id}` | Edit analysis fields | 5 |
| GET | `/api/v1/lint/labels` | Lint metric label mapping | 4 |

### Modified Endpoints

| Method | Path | Change | Epic |
|--------|------|--------|------|
| ALL | `/*` | Add `/api/v1/` prefix; keep root as alias | 1 |
| POST | `/capture` | Accept both `url` and `source_url`; add `schema_version` field | 5 |
| GET | `/applications/search` | Add `offset` parameter | 5 |
| GET | `/runs` | Add `offset` and `limit` parameters | 5 |
| GET | `/regressions/runs` | Add `offset` and `limit` parameters | 5 |
| POST | `/atoms/enrich` | Plumb `provider`/`model` overrides to execution (binding) | 1, 3 |
| POST | `/atoms/score` | Plumb `provider`/`model` overrides to execution (binding) | 1, 3 |

### Infrastructure Changes

| Change | Detail | Epic |
|--------|--------|------|
| CORS | Allow `http://localhost(:\d+)?` alongside `chrome-extension://` | 1 |
| Static files | Mount `gui/dist/` at `/` with `html=True` for SPA routing | 1 |
| SSE bus | Thread-safe event bus in `server/sse.py`; best-effort, no replay | 1 |
| Stale task recovery | Mark stale `running` tasks `failed` on server startup | 1 |
| Deliverer refactor | `deliverer.py` returns `DeliveryResult`; all DB writes in `generate.py` | 2 |

---

## Automated Testing Requirements

### pytest (unit)

**Epic 1:**
- SSE bus: publish from thread, verify async consumer receives event
- SSE bus: multiple consumers, verify all receive
- SSE bus: consumer disconnect cleanup
- SSE bus: no event IDs in emitted events (Decision 16)
- CORS regex: verify localhost origins accepted, random origins rejected
- CORS regex: verify `chrome-extension://` still accepted
- API prefix router: verify endpoints accessible at both `/` and `/api/v1/`
- Stale task recovery: create `running` task with old `started_at` → restart → verify marked `failed`
- Stale task recovery: create `running` task with recent `started_at` → restart → verify still `running`

**Epic 2:**
- Gate state serialization: serialize Gate B state → deserialize → verify all fields
- Gate state serialization: serialize Gate C state with repairs → verify repair annotations
- Gate state serialization: serialize Gate A state with dealbreakers → verify included when non-null, absent when null
- Gate approval flow: write pending → approve → verify status, resolved_at, and actor recorded
- Gate rejection: write pending → reject → verify GateRejectedError raised
- Gate modification: write pending → modify with atom changes → verify modifications applied
- Pipeline resume: mock gate wait → set event → verify pipeline continues
- Deliverer returns DeliveryResult: mock filesystem delivery → verify no DB writes in deliverer
- Generate Stage 11: verify run_outputs and runs.status committed in single transaction

**Epic 3:**
- Auto-score trigger: create atoms without scores → run orchestration → verify scores exist
- Auto-score records provider/model/triggered_by: verify columns populated in atom_scores
- Auto-enrich trigger: create atoms with scores but no enrichments → verify enrichments created
- Auto-enrich records provider/model/triggered_by: verify columns populated in enriched_atoms
- Model override forwarding: pass `scoring_model="opus"` to generate → verify atom_scores.model_name = "opus"
- Skip when current: create atoms with current scores/enrichments → verify no LLM calls
- Composer provider routing: mock provider registry → verify composer calls provider.invoke()
- Quality gate enrichment pass-through: verify enriched_atoms parameter is not None

**Epic 4:**
- Provenance validation: create atom_source with correct offsets → verify provenance_verified=1
- Provenance mismatch: create atom_source with wrong quote → verify provenance_verified=-1
- Repair annotation: mock quality repair → verify repaired=true, original_text, repair_reason
- Lint labels: verify all linter output keys have entries in LINT_METRIC_LABELS

**Epic 5:**
- Application detail: create application with analysis + runs → verify full response shape
- Atom list pagination: create 60 atoms → request with limit=20, offset=20 → verify 20 results
- Atom list filters: create atoms of different types → filter by type → verify correct subset
- Atom detail provenance chain: create full chain → verify sources, scores, enrichment in response
- Atom detail includes provider/model in scores and enrichment (Decision 1)
- Atom review: create pending atom → accept → verify review_status updated
- Atom review audit trail: accept atom → verify atom_review_history row with actor, action, timestamps
- CaptureRequest: send with `url` field → verify accepted and stored as source_url
- CaptureRequest: send with `schema_version: 2` → verify 422 with clear error message (Decision 9)
- CaptureRequest: send without `schema_version` → verify defaults to 1 and succeeds
- Run output serving: create mock PDF → request → verify Content-Type and content
- Analysis edit: create analysis → patch fields → verify updated
- Type normalization: verify all score fields in responses are `float` not `str` (Decision 3)

### Playwright (e2e)

**Epic 6:**
- Dashboard loads with real data: start server, navigate to `/`, verify summary cards rendered
- Dashboard empty state: empty database, navigate to `/`, verify empty state UI
- Sidebar navigation: click each tab → verify correct view renders
- Sidebar health indicator: server running → green dot visible
- SSE real-time update: capture application via API → verify Dashboard updates without refresh
- Keyboard shortcuts: press Cmd+2 → verify Pipeline view loads

**Epic 7:**
- Application list: create 3 applications → verify all appear in left rail
- Application selection: click application → verify detail header renders
- Generate trigger: click Generate → verify progress visualization appears
- Gate B render: mock gate state → verify atom table renders with scores and types
- Gate B approval: click Confirm → verify pipeline resumes (check run status)
- Gate C render: mock gate state → verify lint dashboard and preview render
- Gate C repair display: mock repaired bullet → verify badge and diff display
- PDF download: complete run → verify download link works

### Integration Tests

- Full pipeline via REST: create application → generate (skip_hitl) → verify run completed
  with scores, enrichments, and quality gate
- Gate B round-trip: trigger generate → poll pending-gate → approve → verify pipeline
  resumes and completes
- Provenance end-to-end: ingest document → atomize → score → enrich → generate → query
  atom detail → verify chain from bullet to source file has no null links

---

## Acceptance Criteria

### Epic 1: Backend Foundation
- [ ] `curl http://localhost:8099/api/v1/status` returns `{"status": "ok", ...}`
- [ ] `curl http://localhost:8099/status` returns the same (backward compat)
- [ ] CORS preflight from `http://localhost:5173` returns `Access-Control-Allow-Origin`
- [ ] CORS preflight from `chrome-extension://...` still accepted
- [ ] CORS preflight from `https://evil.com` is rejected
- [ ] SSE connection to `/api/v1/events/stream` receives `connected` event within 1s
- [ ] SSE connection receives `ping` events every 30s
- [ ] SSE events have no `id` field (best-effort, no replay — Decision 16)
- [ ] `gui/dist/index.html` (when present) is served at `http://localhost:8099/`
- [ ] All 27 existing endpoints work at both root and `/api/v1/` paths
- [ ] Server restart marks stale `running` background tasks as `failed` (Decision 12)
- [ ] `POST /atoms/score` with `model: "opus"` uses opus for scoring and records it (Decision 1)
- [ ] `POST /atoms/enrich` with `model: "sonnet"` uses sonnet and records it (Decision 1)

### Epic 2: HITL Checkpoint-Resume
- [ ] `POST /api/v1/applications/{id}/generate` returns run_id immediately
- [ ] Pipeline pauses at Gate B: `GET /runs/{run_id}/pending-gate` returns gate_b state
- [ ] Gate B approval resumes pipeline: `POST /runs/{run_id}/approve-gate` → run continues
- [ ] Gate B rejection stops pipeline: run status becomes `rejected`
- [ ] Gate approval records `actor` and `resolved_at` in `run_gate_state` (Decision 11)
- [ ] Gate A state includes `dealbreakers` when analysis contains them (Decision 14)
- [ ] Gate C state includes lint result, quality result, and preview HTML
- [ ] CLI with `skip_hitl=True` still works unchanged
- [ ] CLI with `inp=sys.stdin` still works unchanged
- [ ] `deliverer.py` performs zero DB writes — returns `DeliveryResult` only (Decision 13)
- [ ] `generate.py` Stage 11 commits `run_outputs` + `runs.status` in single transaction

### Epic 3: Auto-Orchestration
- [ ] "Generate" with unscored atoms auto-triggers scoring before retrieval
- [ ] "Generate" with unenriched atoms auto-triggers enrichment after scoring
- [ ] "Generate" with already-scored/enriched atoms skips both (no extra LLM calls)
- [ ] Auto-triggered scoring records `triggered_by = "auto_orchestration"` and `provider_name`/`model_name` (Decisions 1, 11)
- [ ] Auto-triggered enrichment records `triggered_by = "auto_orchestration"` and `provider_name`/`model_name` (Decisions 1, 11)
- [ ] Composer calls provider framework instead of `llm.invoke()`
- [ ] `CAREER_COMPOSITION_MODEL` env var changes which model composes output
- [ ] Quality gate receives non-None `enriched_atoms` parameter
- [ ] `enrichment_version` is recorded in `run_selections` for every selected atom

### Epic 4: Provenance Chain
- [ ] After atomization, `atom_sources.provenance_verified` is 1 for correct quotes
- [ ] After atomization, `atom_sources.provenance_verified` is -1 for LLM-hallucinated quotes
- [ ] Repaired bullets in `resume_json` have `repaired: true`, `original_text`, `repair_reason`
- [ ] `GET /api/v1/lint/labels` returns a label for every key the linter produces
- [ ] Full provenance query: bullet → atom_ids → atom_sources → segment → artifact → source_path has no null links for any completed run

### Epic 5: Missing Endpoints
- [ ] `GET /api/v1/applications/{id}` returns analysis, runs, status history, feedback
- [ ] `GET /api/v1/atoms?type=achievement&limit=20&offset=0` returns paginated, filtered list
- [ ] `GET /api/v1/atoms/{id}` returns provenance chain, scores (with `provider_name`/`model_name`), enrichment (with `provider_name`/`model_name`), selection history
- [ ] `POST /api/v1/atoms/{id}/review` with `action=accept` updates review_status AND creates `atom_review_history` row with `actor` (Decision 11)
- [ ] `GET /api/v1/atoms/review-queue` returns pending and near_duplicate atoms
- [ ] `GET /api/v1/runs/{id}/outputs/resume.pdf` returns PDF with correct Content-Type
- [ ] `POST /capture` with `url` field (no `source_url`) succeeds
- [ ] `POST /capture` with `schema_version: 2` returns 422 with clear version error (Decision 9)
- [ ] `POST /capture` without `schema_version` defaults to 1 and succeeds
- [ ] All list endpoints support `offset` pagination
- [ ] All score fields in all responses are JSON `number` type, never `string` (Decision 3)

### Epic 6: GUI Dashboard + Shell
- [ ] `http://localhost:8099/` loads the React SPA
- [ ] Dashboard shows real data from `GET /api/v1/dashboard`
- [ ] Sidebar navigation works for all 5 views
- [ ] SSE events trigger query invalidation (no full-page refetch)
- [ ] Loading/empty/error states render correctly for each Dashboard component
- [ ] No `window.__appState` anywhere in production code
- [ ] No hardcoded data in any component

### Epic 7: GUI Pipeline + Gates
- [ ] Clicking an application loads its detail with real data
- [ ] "Generate" button triggers async generation and shows progress
- [ ] Gate B renders atom table with scores, types, coverage
- [ ] Gate B approval resumes pipeline via REST
- [ ] Gate C renders lint dashboard with labeled metrics
- [ ] Gate C shows repaired bullets with diff + revert button
- [ ] Gate C preview shows rendered HTML in iframe
- [ ] PDF download works after run completion

---

## Out of Scope

The following are explicitly excluded from Phase 4.6 and deferred to Phase 5 or later:

- **Dark mode** — requires full color system audit, deferred to Phase 5 polish
- **Keyboard overlay** (press `?` to see shortcuts) — Phase 5 polish
- **Cmd+K command palette** — Phase 5 polish
- **Drag-and-drop atom reorder in Gate B** — Phase 5 polish (@dnd-kit integration)
- **Virtualized lists** (react-window/TanStack Virtual) — Phase 5, when atom count exceeds 200
- **Atom merge** — combining two atoms into one; Phase 5
- **Responsive breakpoints below 900px** — desktop-only for now
- **Accessibility audit** (ARIA roles, keyboard navigation, screen reader) — Phase 5 polish
- **Settings CRUD** (`GET/PATCH /settings`) — Phase 5
- **Atom unretire** (`POST /atoms/{id}/unretire`) — Phase 5
- **Application feedback endpoints** — Phase 5 (Module O)
- **Form filler, ATS adapters, outreach assist** — Phase 5 (Modules L, M, N)
- **Performance profiling and bundle optimization** — after core features stable
- **PWA / offline support** — not planned
- **Multi-user / auth** — not planned (local-first, single user)
