# Career Studio Pro — GUI Specification & Architecture Plan

## Context

Career Studio Pro is a local-first, macOS-only job application asset pipeline with 22 CLI commands, a Chrome extension side panel, a FastAPI server (21 endpoints), and a 16+ table SQLite database. Through 4 completed phases it has grown from a document ingestion tool into a career operating system — but every interaction still happens in a terminal or a narrow browser side panel.

This document specifies the GUI layer: a React SPA served by the existing FastAPI server, designed for the power user who built the system and wants faster, richer access to every pipeline stage. The aesthetic targets Notion/Craft's content-first calm and Apple's sidebar-detail familiarity.

**What this document covers:**
1. The ideal software development team to build it (Section I)
2. A 5-phase GUI implementation plan from foundation to polish (Section II)
3. Technical limitations in the current architecture that must be addressed (Section III)

---

# Section I — Team Roles

> Rationale: Even as a solo builder, defining these roles creates clear "hats" — disciplines you switch between. When you eventually bring in collaborators, the boundaries are already drawn.

## Role 1: Product Designer / UX Lead

**Title:** Senior Product Designer (Principal-level IC)

**Why this role exists on this project:** The system has 22 CLI commands, 3 HITL review gates, an application state machine with 6 states, an atom lifecycle with 6 review statuses + retirement, a 6-type atom taxonomy, 11 pipeline stages, and 16+ env vars. The design challenge is NOT "make it pretty" — it is "make 50+ data dimensions navigable without overwhelming a single user." The wrong information architecture turns this into a cockpit. The right one makes it feel like a notebook.

**Core responsibilities:**
- Design the information architecture that maps 22 CLI commands into a coherent tab/view structure without losing any capability
- Specify the 3 HITL gate flows as visual review experiences that feel FASTER than the terminal, not slower — this is the hardest design problem in the project
- Define the data density per view — lint scores, keyword coverage %, atom rankings, timing breakdowns, rubric weights all compete for attention; the designer decides what earns pixel real estate in which context
- Create the animation language: what motion means (slide = drill down, fade = state change, scale = emphasis), with easing curves and durations that match the Notion/Craft calm
- Design all empty, loading, error, and edge states as first-class work — the LLM can fail, the server can be offline, the atom database can be empty, coverage gaps exist

**Specific deliverables:**
- Figma component library with every component in every state (empty, loading, populated, error, success, disabled)
- Interaction specification for the HITL gates — these are prototyped with real data before any other view is touched
- Animation spec: easing curves, durations, semantic meaning per motion type
- Information density audit per view — what data is always visible, what's in an expandable drawer, what's behind a click

**What makes them senior vs. competent:**
- They know when to show LESS. The system exposes prompt versions, SHA-256 hashes, SimHash distances, timing breakdowns. A senior designer puts prompt versions in a collapsible "Debug" section, not the header bar.
- They design for the unhappy path first. LLM failures, empty review queues, zero-selection atoms, near-threshold lint scores. These aren't afterthoughts — they're where the UX lives or dies.
- They prototype Gate A, Gate B, and Gate C before touching the dashboard. The HITL gates are where the user spends cognitive energy. Everything else is navigation.

---

## Role 2: Frontend Engineer / UI Architect

**Title:** Senior Frontend Engineer (Staff-level)

**Why this role exists on this project:** This isn't a CRUD app with forms. It's a data-rich workspace with real-time pipeline progress, drag-and-drop atom reordering, inline editable analysis fields, split-pane document previews, and animated state transitions. The frontend engineer must build a component system that handles 200+ atom rows with smooth scrolling, live coverage indicators that update as atoms are added/removed, and pipeline stage visualization during 2-5 minute generation runs — all in a browser tab.

**Core responsibilities:**
- Architect the React SPA: routing, state management (Zustand or Jotai for simplicity), data fetching (TanStack Query for server state caching/revalidation), and the component library
- Build the 3 HITL gate UIs — Gate A (inline-editable analysis fields, slider controls for rubric weights), Gate B (ranked atom table with drag-and-drop, live coverage indicator), Gate C (split-pane lint dashboard + HTML document preview)
- Implement the real-time pipeline progress visualization — 11 stages with timing, parallel sub-stages (resume + cover letter composition), and LLM call status
- Own the animation system — spring physics for panel transitions, orchestrated sequences for pipeline progress, microinteractions for confirmations and state changes. Framer Motion is the tool here.
- Build the keyboard shortcut system — Cmd+K command palette, tab navigation, HITL gate shortcuts (a/e/r/c/s matching the CLI muscle memory)

**Specific deliverables:**
- React SPA with 5 primary views + settings, served via FastAPI's `StaticFiles` mount
- Component library: data tables (virtualized for 200+ rows), score visualizations, state machine stepper, atom cards, lint report displays, tag inputs, slider controls
- Animation system: page transitions, panel slides, coverage indicator updates, pipeline stage progression, toast notifications
- Keyboard shortcut layer with visual overlay (press `?` to see all shortcuts)
- Dark/light mode respecting `prefers-color-scheme`

**Key skills specific to this project:**
- Virtualized list rendering (react-window or TanStack Virtual) — the atom browser and application list can have hundreds of items
- Drag-and-drop implementation (@dnd-kit) — Gate B requires drag-to-reorder with visual insertion markers
- Server-Sent Events consumption — the real-time pipeline progress depends on SSE from FastAPI
- HTML iframe rendering — Gate C previews the generated resume/cover letter as rendered HTML

**What makes them senior:**
- They refuse to reimplement what exists. The linter (`pipeline/linter.py`) produces structured output. The renderer produces HTML. A senior engineer consumes these outputs, not duplicates the logic in TypeScript.
- They design the state model before writing components. The pipeline run has 11 stages with HITL interrupts and failure at any point. Getting the state machine right is THE architecture decision.
- They know that the browser tab form factor means no native file dialogs, no system tray, no menu bar — and they design around it (toast notifications instead of system notifications, "Copy Path" instead of "Open in Finder", bookmark-able URLs for key views).

---

## Role 3: Backend / Systems Engineer

**Title:** Senior Backend Engineer (Local-First Systems)

**Why this role exists on this project:** The FastAPI server was designed to serve a Chrome extension making sequential POSTs. A React SPA is a fundamentally different client: it needs paginated lists, real-time progress streaming, new CRUD endpoints for atoms and applications, and the generation pipeline must become async with checkpoint-resume instead of blocking on stdin. The backend engineer transforms the server from "extension helper" to "GUI backend" while preserving every existing contract.

**Core responsibilities:**
- Add the ~15 missing API endpoints the GUI needs (atom CRUD, application detail, generation trigger, review queue, feedback, PDF serving, settings)
- Implement Server-Sent Events (SSE) for real-time pipeline progress and dashboard updates — replacing the current polling-only pattern
- Refactor the HITL gates from blocking stdin to async checkpoint-resume: pipeline pauses at a gate, serializes state, exposes approval endpoints, resumes on approval
- Add proper pagination to all list endpoints (applications, atoms, runs, regressions)
- Ensure the "fail closed" contract survives optimistic UI updates and client-side caching
- Serve the React SPA's static files via FastAPI's `StaticFiles` mount

**Specific deliverables:**
- New endpoints: `GET /applications/{id}`, `GET /atoms` (paginated + filtered), `GET /atoms/{id}`, `POST /atoms/{id}/review`, `GET /atoms/review-queue`, `POST /generate` (async), `GET /runs/{id}/pending-gate`, `POST /runs/{id}/approve-gate`, `GET /runs/{id}/outputs/*.pdf`, `GET /events/stream` (SSE), `GET /settings`, `PATCH /settings`
- Pipeline checkpoint-resume system: run reaches a gate -> serializes gate state to DB -> returns `awaiting_gate_X` status -> GUI renders review UI -> user approves -> pipeline resumes
- SSE event stream emitting typed events: `application.captured`, `analysis.completed`, `run.stage_entered`, `run.stage_completed`, `run.gate_reached`, `run.completed`, `atom.reviewed`
- CORS update to allow `http://localhost:*` origins alongside `chrome-extension://`
- Connection pooling or `run_in_executor` wrapping for all SQLite calls to prevent event loop blocking

**What makes them senior:**
- They protect the architectural invariants. When the frontend wants `DELETE /atoms/{id}`, they point to the retirement pattern and explain why hard deletion breaks the provenance chain (`atom_sources` -> `run_selections` -> `runs`).
- They design the SSE stream to degrade to polling. If the SSE connection drops, `GET /tasks/{task_id}` still works. Streaming is an enhancement, not a requirement.
- They understand that `claude -p` subprocess calls take 5-30 seconds and refuse to make the real-time UX dependent on them. Stage-enter events fire immediately; stage-complete events fire when the subprocess returns. The gap between them is where the frontend shows progress animations, not spinners.

---

## Role 4: AI/ML Engineer

**Title:** Senior AI/ML Engineer (Applied Retrieval + Prompt Engineering)

**Why this role exists on this project:** The GUI introduces AI-first UX patterns that don't exist in the CLI: auto-analysis on capture, atom gap suggestions during Gate B, edit pattern learning, lint fix proposals, and eventually (Phase 5) form intelligence and question bank matching. The AI engineer extends the existing `claude -p` invocation pattern to power contextual intelligence throughout the interface.

**Core responsibilities:**
- Build auto-analyze-on-capture: when a new application arrives (detected via SSE), automatically trigger analysis in the background so Gate A is pre-populated when the user opens the Pipeline view
- Design the atom gap suggestion system: at Gate B, when a must-have is uncovered, use embedding similarity to suggest existing atoms that partially match and propose new atom text
- Implement edit pattern tracking: log when users modify analysis fields at Gate A (change rubric weights, add/remove must-haves), detect recurring patterns ("you always lower keyword_coverage weight for Senior roles"), and offer to adjust defaults
- Create the lint fix suggestion engine: when the linter flags issues (repetition, over-length bullets, low quantification), propose specific text changes that can be applied with one click
- Maintain the embedding index and hybrid retriever as the atom database grows

**Specific deliverables:**
- Auto-analysis background trigger (hooks into SSE `application.captured` event)
- Atom gap suggestion module: takes uncovered must-haves + current atom embeddings -> returns ranked suggestions with explanation
- Edit pattern tracker: persists user edits to `user_edit_patterns` table, surfaces patterns as smart defaults
- Lint fix suggestion prompts in `/prompts/` (versioned, following existing pattern)
- Regression fixtures for all new LLM-dependent features

**What makes them senior:**
- They make the auto-analysis invisible when it works and graceful when it fails. The user opens an application and the analysis is already there — no loading state, no "analyzing..." message. If the background analysis failed, the "Analyze" button appears as if nothing happened.
- They design atom gap suggestions to be transparent. When the system suggests an atom for an uncovered must-have, it shows WHY (which words matched, which embedding dimensions activated). Opaque recommendations erode trust.
- They know that lint fix suggestions are judgment-sensitive — the user is about to submit these words to an employer. The prompts are conservative: word substitutions and tightening, not creative rewriting.

---

## Role 5: QA Engineer

**Title:** Senior QA Engineer (Desktop + Browser Automation)

**Why this role exists on this project:** The system has 3 HITL gates, an 11-stage pipeline, 21+ API endpoints, a Chrome extension, and now a React SPA — all sharing one SQLite file. The combinatorial surface is enormous. The QA engineer ensures that the "fail closed" contract holds when the GUI introduces new paths: what happens when the user closes the browser tab mid-pipeline? When they approve Gate B and the server crashes before Gate C? When two browser tabs hit the same endpoint?

**Core responsibilities:**
- Extend the existing Playwright test infrastructure to cover the React SPA
- Build visual regression testing for the premium UI — screenshot comparison across light/dark mode, all screen sizes, all states
- Test the HITL gate flows exhaustively: confirm, edit, abort, edit-then-confirm, confirm-with-lint-override, abort-at-each-gate, close-tab-mid-gate, resume-after-crash
- Negative test suite: server offline, LLM timeout (300s), invalid JSON from LLM, database locked, stale SSE connection, concurrent requests from extension + GUI
- Performance benchmarks: pipeline end-to-end timing (must stay under 5 minutes per CLAUDE.md), atom browser scrolling with 200+ atoms, SSE event latency

**Specific deliverables:**
- GUI Playwright test suite with page objects for each view
- Visual regression baselines for all views x all states x light/dark mode
- Negative test matrix covering every failure mode the GUI can encounter
- Performance benchmark suite running in CI
- Test database fixtures that exercise edge cases (empty DB, 500+ atoms, 50+ applications, mixed success/failure runs)

**What makes them senior:**
- They test the HITL gates as the most critical experience. They write tests that exercise every path including the recovery paths (what happens when the pipeline is `awaiting_gate_b` and the server restarts? Does the GUI correctly detect the pending gate and show the review UI?).
- They own the "two clients" problem explicitly. The Chrome extension and the GUI both POST to `/capture` and read from `/dashboard`. They test concurrent access patterns and document the expected behavior.

---

## Role Combination for Solo/Small Team

| Person | Primary Hat | Secondary Hat |
|--------|------------|---------------|
| Person 1 | Product Designer | Visual regression review, interaction specs |
| Person 2 | Frontend Engineer | GUI tests, keyboard shortcut design |
| Person 3 | Backend + AI/ML Engineer | Pipeline tests, SSE, auto-analysis, gap suggestions |
| QA | Distributed | Person 2 owns GUI tests, Person 3 owns API tests, Person 1 reviews visual regressions |

**Cannot be combined:** Designer + Frontend Engineer. The moment the designer is also the implementer, they design what they can build, not what should be built. The animation language and information density decisions require dedicated design thinking.

**Can be combined:** Backend + AI/ML. The AI work is applied retrieval and prompt engineering using the existing `claude -p` pattern — no new ML infrastructure. The same person who adds API endpoints also writes the auto-analysis trigger and lint fix prompts.

---

# Section II — 5-Phase GUI Implementation Plan

## Information Architecture Overview

The 22 CLI commands, 3 HITL gates, and all data entities map into 5 primary views:

```
+------------------------------------------------------------------+
|  SIDEBAR (always visible)                   MAIN CONTENT AREA    |
|  +------------------+  +--------------------------------------+  |
|  | [logo] Carer Pro |  |                                      |  |
|  |                  |  |                                      |  |
|  | PIPELINE    (1)  |  |  (selected view renders here)        |  |
|  | ATOMS       (2)  |  |                                      |  |
|  | DASHBOARD   (3)  |  |                                      |  |
|  | QUALITY     (4)  |  |                                      |  |
|  |                  |  |                                      |  |
|  | ----------       |  |                                      |  |
|  | SETTINGS    (5)  |  |                                      |  |
|  |                  |  |                                      |  |
|  | server: [green]  |  |                                      |  |
|  +------------------+  +--------------------------------------+  |
+------------------------------------------------------------------+
```

| View | Replaces CLI Commands | Primary Entity |
|------|----------------------|----------------|
| **Pipeline** | `analyze-jd`, `generate-assets`, `list-runs`, `show-run`, `diff-runs` | Applications + Runs |
| **Atoms** | `review-atoms`, `atom-health`, `add-atom`, `edit-atom`, `retire-atom`, `build-embeddings` | Atoms |
| **Dashboard** | `status`, `insights`, `search` | Analytics + Search |
| **Quality** | `run-regressions`, `show-regression-report`, `diff-regression-reports`, `pin-prompts` | Regression Runs |
| **Settings** | `start-server` config, env vars | Configuration |

The `ingest-artifacts` command stays CLI-only — it's a batch operation (process N documents) that doesn't benefit from a GUI. The GUI shows the RESULTS of ingestion (new atoms appearing in the review queue).

### View-Level Information Hierarchy

**Pipeline View (sidebar + detail):**
```
LEFT: Application list (compact cards)        RIGHT: Selected application detail
+----------------------------------+  +----------------------------------------+
| [search/filter bar]              |  | Acme Corp — Senior Engineer             |
|                                  |  | captured 2h ago  Status: [captured v]   |
| +----- Acme Corp ---- captured --|  |                                         |
| |  Senior Engineer    2h ago     |  | [captured]-->[analyzed]-->[drafted]-->...|
| |  Score: 0.82  LinkedIn         |  |    ^^^                                   |
| +--------------------------------|  |                                         |
|                                  |  | === JD Analysis (Gate A) ============== |
| +----- TechCo --- interviewing --|  | Role: Backend   Seniority: Senior       |
| |  Staff PM          3d ago      |  | Must-Haves:     Nice-to-Haves:          |
| |  Score: 0.91  LinkedIn         |  |  [x] Python 5y   [ ] Go                 |
| +--------------------------------|  |  [x] Distrib.    [ ] K8s                |
|                                  |  |  [ ] AWS                                |
| ...more applications...          |  | Keywords: [python] [distributed] [+]    |
|                                  |  | Rubric:  KW ====-- 0.40  [slider]      |
|                                  |  |          Dom ===--- 0.30  [slider]      |
|                                  |  | [Confirm Analysis]  [Re-analyze]        |
|                                  |  |                                         |
|                                  |  | === Atom Selection (Gate B) =========== |
|                                  |  | 12 selected of 47 candidates            |
|                                  |  | Coverage: 2/3 must-haves  ======-- 67% |
|                                  |  |                                         |
|                                  |  | #1  0.89  achievement  "Led distrib..." |
|                                  |  | #2  0.84  project      "Built ML pi..." |
|                                  |  | #3  0.79  leadership   "Managed 8-p..." |
|                                  |  | [+ Add from pool]                       |
|                                  |  | [Confirm Selection]  [Reset]            |
|                                  |  |                                         |
|                                  |  | === Generation (Gate C) =============== |
|                                  |  | Lint: PASS  KW:78% Quant:62% Grade:11  |
|                                  |  | +-- Resume ----+-- Cover Letter ------+ |
|                                  |  | | [HTML preview]| [HTML preview]       | |
|                                  |  | +--------------+-----------------------+ |
|                                  |  | [Render PDFs]  [Preview Full Page]      |
+----------------------------------+  +----------------------------------------+
```

**Atoms View (tabs within view):**
```
+----------------------------------------------------------------+
| ATOMS                                                           |
| [Review Queue (5)]  [Browse All]  [Health]                      |
+----------------------------------------------------------------+
| Review Queue tab:                                               |
| +-----------------------------------------------------------+  |
| | PENDING: "Led migration of 3 legacy systems to..."        |  |
| | Type: achievement  Strength: 0.82  Source: resume_v3.pdf   |  |
| |                                                            |  |
| | Source quote: "Led the migration of three legacy monoli..." |  |
| | Role: Acme Corp, Senior Engineer (2022-2024)               |  |
| |                                                            |  |
| | [Accept (a)]  [Edit (e)]  [Reject (r)]  [Skip (s)]        |  |
| +-----------------------------------------------------------+  |
|                                                                 |
| Browse All tab:                                                 |
| Type v  Status v  Role v  Search: [___________]                |
| +------+------+-----------+--------+---------+------+--------+ |
| | Type | Text | Role      | Score  | Used in | Age  | Status | |
| +------+------+-----------+--------+---------+------+--------+ |
| | ach  | Led..| Acme, SE  | 0.82   | 4 runs  | 3mo  | active | |
| | proj | Buil.| TechCo,PM | 0.91   | 7 runs  | 1mo  | active | |
| | ...  |      |           |        |         |      |        | |
+----------------------------------------------------------------+
```

**Dashboard View:**
```
+----------------------------------------------------------------+
| DASHBOARD                                                       |
+----------------------------------------------------------------+
| +-- Status --------+ +-- This Week ---+ +-- Avg Lint --------+ |
| |  captured: 3     | |  Applications: | |  Score: 0.84       | |
| |  drafted:  2     | |  ====- 4       | |  trend sparkline   | |
| |  applied:  5     | |                | |                    | |
| |  interview: 1    | |  Last: 2h ago  | |  KW: 78% Q: 62%   | |
| +------------------+ +----------------+ +--------------------+ |
|                                                                 |
| +-- Needs Attention -----------------------------------------+ |
| |  Acme Corp, Senior Engineer — captured 3 days, no analysis | |
| |  TechCo, Staff PM — drafted, not yet applied               | |
| +------------------------------------------------------------+ |
|                                                                 |
| +-- Search ---------------------------------------------------+|
| | Company: [___] Role: [___] Status: [v] Since: [___]        | |
| | Results: ...                                                 ||
| +-------------------------------------------------------------+|
+----------------------------------------------------------------+
```

---

## Phase 1: Foundation — Shell, Routing, Server Lifecycle, Dashboard

**Goal:** A working React SPA served by FastAPI with navigation, real-time server health, and a fully functional Dashboard view. The user can open `localhost:8099` and see their application search landscape.

**Rationale:** Dashboard is the lowest-risk, highest-reward first view. It consumes existing endpoints (`GET /dashboard`, `GET /applications/search`) with minimal new API work. It proves the architecture (FastAPI serving React, SSE for live updates) without touching the HITL gates.

### Phase 1 Deliverables

**1.1 React SPA scaffold**
- Vite + React 18 + TypeScript in `/gui/` directory
- TailwindCSS with a custom theme matching Notion/Craft aesthetic: system font stack, generous whitespace (spacing-6 minimum between sections), muted neutral palette, subtle borders (`border-gray-200`), rounded-lg corners
- Build output to `/gui/dist/`, served by FastAPI via `StaticFiles` mount at `/`
- API calls to `http://localhost:8099/api/v1/*` (new prefix — see Section III)
- File: `/gui/vite.config.ts`, `/gui/tailwind.config.ts`, `/gui/src/main.tsx`

**1.2 Sidebar navigation**
- Persistent left sidebar (240px, collapsible to icon-only 64px)
- 5 navigation items: Pipeline, Atoms, Dashboard, Quality, Settings
- Server health indicator at bottom (green/red dot + "connected"/"offline" text, polls `GET /status` every 10s)
- Active view highlighted with subtle left border accent
- Cmd+1/2/3/4/5 shortcuts for view switching
- File: `/gui/src/components/Sidebar.tsx`

**1.3 Dashboard view — full implementation**
- **Summary cards** (top row): applications by status, this week/month count, average lint score with sparkline trend, last application timestamp as relative time ("2h ago")
- **Needs Attention** section: intermediate-state applications with one-click "Resume" (navigates to Pipeline view for that application)
- **Application search** panel: company, role, status, date range filters; results as a compact table with inline status badges
- **Insights** panel (below search): lint score trend chart (Recharts line chart), atom usage frequency (bar chart), archetype distribution (horizontal bar)
- Consumes: `GET /dashboard`, `GET /applications/search`, `GET /atoms/health` (for atom freshness in insights)
- File: `/gui/src/views/Dashboard.tsx`

**1.4 SSE infrastructure**
- FastAPI SSE endpoint: `GET /api/v1/events/stream` using `StreamingResponse` with `text/event-stream` content type
- Emits typed events: `application.captured`, `analysis.completed`, `run.completed`
- React hook: `useEventStream()` that auto-reconnects on disconnect, parses typed events, and feeds into TanStack Query cache invalidation
- When `application.captured` fires, Dashboard auto-refreshes
- File: `/gui/src/hooks/useEventStream.ts`, `/server/sse.py`

**1.5 Server-side changes**
- Add `/api/v1/` prefix to all existing endpoints (maintain old paths as aliases for extension backward compatibility)
- Update CORS to allow `http://localhost:*` origins
- Mount React static files: `app.mount("/", StaticFiles(directory="gui/dist", html=True))`
- Add `GET /api/v1/events/stream` SSE endpoint
- File: `/server/main.py` (CORS + static mount + route prefix), `/server/sse.py` (new)

**1.6 Build integration**
- `npm run build` in `/gui/` produces `/gui/dist/`
- `start-server` CLI command serves the built SPA automatically
- Dev mode: `npm run dev` in `/gui/` runs Vite dev server with proxy to FastAPI on 8099
- File: `/gui/package.json`, `pyproject.toml` (add build step)

### Phase 1 Backend Prereqs (from Section III)
- CORS fix (Blocker 1.1)
- API versioning with `/api/v1/` prefix (Architecture Decision 4.5)
- `run_in_executor` wrapping for SQLite calls (Architecture Decision 4.3)

### Phase 1 Verification
- Open `localhost:8099` — React SPA loads with sidebar navigation
- Dashboard shows real data from the existing SQLite database
- Capture a job via the Chrome extension — Dashboard updates within 2 seconds via SSE
- Application search returns results with filters working
- Sidebar server indicator shows green when server is running

---

## Phase 2: Pipeline View — Application Detail + HITL Gates

**Goal:** The core generation workflow works end-to-end through the GUI. A user can select an application, review/edit the analysis (Gate A), review/reorder atom selection (Gate B), review lint + preview documents (Gate C), and trigger PDF rendering — all without touching the terminal.

**Rationale:** This is the highest-value, highest-complexity view. It replaces the most painful CLI interactions (HITL gates via stdin) with rich visual review. Shipping this transforms the daily workflow.

### Phase 2 Deliverables

**2.1 Application list (Pipeline left rail)**
- Compact cards: company, role, status badge (color-coded per state machine), captured date (relative), lint score (if exists)
- Filter bar: status dropdown, text search across company+role
- Sorted by: most recent first, with "needs attention" items pinned to top
- Click selects application, loads detail in right panel
- New applications from extension appear in real-time (SSE `application.captured`)
- File: `/gui/src/views/Pipeline.tsx`, `/gui/src/components/ApplicationCard.tsx`

**2.2 Application detail header**
- Company name, job title, metadata tags (location, work arrangement, employment type, seniority)
- Status badge as dropdown — click to transition with optional note (calls `POST /api/v1/applications/{id}/status`)
- Visual pipeline stepper: `captured -> analyzed -> drafted -> applied -> interviewing -> offer/rejected`
  - Current stage highlighted with accent color
  - Completed stages show checkmark
  - Future stages are muted
  - Hover on completed stage shows timestamp
- "View JD" expandable section showing the full job description text
- Source URL as clickable link (opens LinkedIn in new tab)

**2.3 Gate A — JD Analysis Review**
- Appears as an expandable section within the application detail
- States: `not_analyzed` (shows "Analyze" button), `analyzing` (shows progress), `draft` (shows review UI), `confirmed` (shows summary with "Edit" button)
- **Review UI:**
  - Role archetype: dropdown select (engineering, product, data, design, operations, leadership, other)
  - Seniority level: dropdown select (junior through exec)
  - Must-haves: editable tag list with add/remove. Each tag has a checkbox for "verified" marking
  - Nice-to-haves: editable tag list
  - Keywords: tag input with autocomplete from existing atom tags
  - Rubric weights: 4 sliders (keyword_coverage, domain_fit, impact, leadership) that sum to 1.0 — adjusting one auto-redistributes others
  - Company context: editable text area
  - Role summary: editable text area
- **Actions:** `[Confirm]` (saves + sets status=confirmed), `[Re-analyze]` (re-runs LLM, overwrites draft)
- **AI enhancement:** When user edits must-haves or keywords, a subtle "Suggestions" drawer can show related terms from the JD text that weren't included
- Consumes: `GET /api/v1/analysis/{id}`, `POST /api/v1/analyze`, new `PATCH /api/v1/analysis/{id}` endpoint

**2.4 Gate B — Atom Selection Review**
- Appears below Gate A (only when analysis is confirmed)
- **Trigger:** "Generate" button starts the pipeline as a background task -> server runs retrieval -> pipeline pauses at Gate B -> GUI receives `run.gate_reached` SSE event -> renders selection review
- **Review UI:**
  - Header: "12 selected of 47 candidates" with coverage indicator: `2/3 must-haves covered ======-- 67%`
  - Ranked table: position, rank_score, atom_type (as colored badge), text preview (truncated), keywords_covered (as tags)
  - Click row to expand: full atom text, source provenance (artifact name + verbatim quote), role info, selection count history
  - Drag-and-drop rows to manually reorder
  - "Remove" button per row (with animated exit)
  - Coverage checklist sidebar: must-haves as checkbox list, checked items green, uncovered items red with "Find Atom" action
  - "Find Atom" opens a search panel over the full candidate pool (47 atoms) — click to add
  - "Create Atom" for uncovered must-haves: opens inline atom creation form pre-populated with must-have text as context
- **Actions:** `[Confirm Selection]` (approves gate, pipeline continues), `[Reset to Default]` (reverts to algorithm's selection), `[Abort]`
- **New endpoints needed:** `POST /api/v1/runs/{id}/generate` (triggers pipeline), `GET /api/v1/runs/{id}/pending-gate`, `POST /api/v1/runs/{id}/approve-gate`

**2.5 Gate C — Generation Review**
- Appears after Gate B is approved and composition + linting complete
- **Layout:** top section for lint dashboard, bottom section for document preview (split pane: resume left, cover letter right)
- **Lint dashboard:**
  - Overall: PASS/FAIL badge with color
  - Metric bars: keyword_coverage (threshold 0.70), quantification_rate (0.50), readability grade (max 14.0), length estimate
  - Each bar shows actual value vs threshold, color-coded (green=pass, yellow=near-threshold, red=fail)
  - Failures listed with specific messages
  - Warnings listed with fix suggestions (each with `[Apply Fix]` button)
- **Document preview:**
  - Rendered HTML in iframes (consumes new `GET /api/v1/runs/{id}/outputs/resume-preview` and `/cover-letter-preview`)
  - Toggle between resume and cover letter on smaller screens
  - "Full Page Preview" button opens in new browser tab
- **Actions:** `[Render PDFs & Deliver]` (triggers render stage), `[Regenerate]` (re-runs composition with same selection), `[Abort]`
- Post-render: success toast with delivery path, "Copy Path" button, and "Open Run Summary" link

**2.6 Run history**
- Expandable section at the bottom of application detail
- Timeline of all runs: timestamp, status badge, lint score, atom count
- Click to expand: selected atoms, lint report, output paths
- "Compare" action: select two runs -> side-by-side diff view (lint score deltas, atom selection changes)
- Consumes: `GET /api/v1/runs?application_id=X`, `GET /api/v1/runs/{id}`

**2.7 Pipeline progress visualization**
- When a generation run is in progress, a horizontal progress bar appears below the stepper
- Shows current stage name and elapsed time
- Stages: Validate -> Retrieve -> [Gate B] -> Compose Resume / Compose Cover Letter -> Lint -> [Gate C] -> Render -> Deliver
- Parallel stages (resume + cover letter) shown as a split bar
- SSE events: `run.stage_entered`, `run.stage_completed` with `stage_name` and `elapsed_ms`
- Consumes: new SSE events from refactored `generate.py`

### Phase 2 Backend Prereqs (from Section III)
- HITL gate checkpoint-resume system (Blocker 1.3)
- Generation pipeline as async background task (Blocker 1.2)
- Application detail endpoint (Blocker 1.4)
- SSE pipeline progress events (Friction 2.1)
- Analysis edit endpoint (new: `PATCH /api/v1/analysis/{id}`)
- PDF/HTML preview endpoints (Friction 2.8)

### Phase 2 Verification
- Select an application -> Gate A shows analysis (or "Analyze" button if not yet analyzed)
- Edit rubric weights with sliders -> values persist on confirm
- Click "Generate" -> pipeline starts -> progress bar shows stages in real-time
- Gate B appears with ranked atoms -> drag to reorder -> coverage indicator updates live
- Confirm selection -> composition runs -> Gate C appears with lint scores + document preview
- Render PDFs -> success toast with path -> files exist at expected location
- Abort at any gate -> run status shows "aborted" in history

---

## Phase 3: Atoms View — Review Queue, Browser, Health

**Goal:** Complete atom lifecycle management in the GUI. The user never needs `review-atoms`, `edit-atom`, `retire-atom`, or `atom-health` CLI commands again.

**Rationale:** The atom database is the foundation. Everything the pipeline produces depends on atom quality. Making atom management visual and fast directly improves output quality.

### Phase 3 Deliverables

**3.1 Review Queue sub-view**
- Shows pending + near_duplicate atoms in a card-based layout
- Each card: atom type badge, canonical text, strength score, source artifact name, verbatim quote, associated role
- **Actions per card:**
  - `Accept (a)` — sets review_status=accepted, card animates out, next card slides in
  - `Edit (e)` — inline text editor opens, edit + accept in one flow
  - `Reject (r)` — card animates out with red flash
  - `Confidential (c)` — marks confidential, card exits
  - `Merge (m)` — shows suggested merge target side-by-side, user picks canonical
  - `Skip (s)` — card moves to end of queue
- Keyboard shortcuts match CLI muscle memory: a/e/r/c/m/s
- Queue progress indicator: "3 of 17 reviewed"
- Near-duplicate atoms show a "Similar to..." link that expands the merge target inline
- Consumes: new `GET /api/v1/atoms/review-queue`, `POST /api/v1/atoms/{id}/review`

**3.2 Atom Browser sub-view**
- Virtualized table (react-window) handling 200+ atoms with smooth scrolling
- Columns: type (colored badge), text preview (expandable), role, strength score, selection count (how many runs used this atom), age, review status, retirement status
- Filter bar: type dropdown, status dropdown, role dropdown, text search
- Sort by any column
- Click row to expand inline: full text, source provenance, all runs that selected it, embedding status
- Inline actions: edit text, add/remove tags, retire, unretire
- Bulk actions: select multiple -> bulk retire, bulk re-review
- Consumes: new `GET /api/v1/atoms` (paginated, filtered)

**3.3 Atom Health sub-view**
- **Recency buckets:** horizontal bar chart showing atoms by age (<6mo, 6-18mo, 18-36mo, 3+yr)
- **Coverage gaps:** list of roles with no accepted atoms (with "Add Atom" action)
- **Dead weight:** atoms with 0 selections across all runs (with "Retire" action)
- **Unquantified:** atoms with no measurable outcomes (opportunity to enrich)
- **Embedding status:** current/stale/missing counts with "Rebuild Embeddings" button and progress indicator
- **Pending count** with link to Review Queue
- Consumes: `GET /api/v1/atoms/health`, `POST /api/v1/embeddings/build` (already exists)

**3.4 Add Atom form**
- Accessible from Health view ("Add Atom" for coverage gaps), from Gate B ("Create Atom" for uncovered must-haves), and from the Atoms view header
- Fields: atom type (dropdown with descriptions), canonical text (textarea), role (dropdown of existing roles + "New Role" option), tags (tag input), context (optional textarea)
- Created with `review_status=pending` -> appears in Review Queue
- Consumes: `POST /api/v1/atoms`

### Phase 3 Backend Prereqs (from Section III)
- Atom list endpoint with pagination and filters (Blocker 1.5)
- Atom detail endpoint (Blocker 1.5)
- Atom review actions endpoint (Friction 2.2)
- Atom edit/update endpoint (Friction 2.5)
- Undo support: unretire + unreject (Enhancement 3.5)

### Phase 3 Verification
- Open Atoms -> Review Queue -> accept/reject atoms with keyboard shortcuts -> queue count decreases
- Browse All -> filter by type "achievement" -> sort by selection count -> expand a row -> see source provenance
- Health view -> see recency chart -> click "Retire" on a dead-weight atom -> atom disappears from Browse All active filter
- Add Atom from Health coverage gap -> new atom appears in Review Queue
- Rebuild Embeddings -> progress bar -> completes -> stale/missing counts drop to 0

---

## Phase 4: Quality View, Settings, AI Enhancements

**Goal:** Regression testing UI, configuration management, and the AI-first features that make the system learn from the user.

**Rationale:** With the core workflow (Pipeline + Atoms) solid, Phase 4 adds the meta-layer: quality assurance, configuration, and intelligence that improves over time.

### Phase 4 Deliverables

**4.1 Quality view — Regression testing**
- **Run list:** table of regression runs with timestamp, mode (mock/live), fixture count, pass/fail counts, overall status badge
- **"Run Regression" button:** triggers `POST /api/v1/regressions/run` with mock/live toggle
- **Report detail:** click a run -> per-fixture breakdown showing analysis status, selection status, lint status with pass/warn/fail badges
- **Diff view:** select two runs -> side-by-side comparison with direction indicators (improved, regressed, unchanged)
- **Prompt version tracking:** current prompt files with version hashes, compared against a pinned "known good" set
- Consumes: existing `POST /regressions/run`, `GET /regressions/runs`, `GET /regressions/runs/{id}`, `GET /regressions/diff`

**4.2 Settings view**
- **Server section:** health status, uptime, migration count, port display
- **Paths section:** DB path, inbox path, delivery base path (read-only display with "Copy" buttons — no file picker in browser)
- **Thresholds section:** keyword coverage threshold, quantification rate threshold, readability max grade, max resume pages, max cover letter pages, max bullet words — all as labeled inputs with current value and default
- **LLM section:** cache enabled/disabled toggle, warm index toggle, max workers input
- **Extension section:** detected extension status, extension ID, server port
- All changes via new `PATCH /api/v1/settings` -> persisted to `user_settings` table -> applied on next pipeline run
- Consumes: new `GET /api/v1/settings`, `PATCH /api/v1/settings`

**4.3 AI Enhancement: Auto-analyze on capture**
- When SSE emits `application.captured`, the GUI triggers `POST /api/v1/analyze` in the background automatically
- When analysis completes (`analysis.completed` SSE event), the Pipeline view's application card updates to show "Ready for review" instead of "Needs analysis"
- Net effect: by the time the user clicks on a newly captured application, Gate A is already populated. The "Analyze" button becomes "Re-analyze" — the default flow is review, not trigger.

**4.4 AI Enhancement: Edit pattern tracking**
- When the user edits Gate A fields (changes rubric weights, adds/removes must-haves, adjusts seniority), log the edit with before/after values to a new `user_edit_log` table
- After 5+ edits with a detectable pattern (e.g., "always lowers keyword_coverage for Senior roles"), surface a suggestion in Settings: "Based on your edits, would you like to set the default keyword_coverage weight for Senior roles to 0.30?"
- Implementation: simple pattern detection in Python (group edits by field + seniority_level, compute median adjustment), not LLM-based
- New table: `user_edit_log(edit_id, application_id, gate, field, old_value, new_value, edited_at)`

**4.5 AI Enhancement: Multi-draft comparison**
- In the Pipeline view's run history, when multiple runs exist for the same application, add a "Compare Drafts" button
- Opens a split-pane view: left run's resume text vs right run's resume text
- Highlights differences (text diff with green/red highlighting)
- Shows lint score delta per metric
- Shows atom selection diff: which atoms were added/removed between runs
- Helps the user understand how different atom selections affected the output

**4.6 Manual capture form**
- In the Pipeline view, a "+" button in the application list header opens a capture form
- Fields: company (required), job title (required), location, description (textarea), source URL
- Submits to `POST /api/v1/capture` — same as the extension
- Useful for non-LinkedIn postings (Indeed, Glassdoor, company career pages, email forwards)

**4.7 Command palette (Cmd+K)**
- Opens a search overlay (like Notion's Cmd+K or Raycast)
- Search across: applications (by company/role), atoms (by text), runs (by ID), and actions ("analyze", "generate", "review atoms", "settings")
- Arrow keys to navigate, Enter to select
- Most recently accessed items appear first
- File: `/gui/src/components/CommandPalette.tsx`

### Phase 4 Backend Prereqs
- Settings CRUD endpoints (Enhancement 3.4)
- `user_settings` table migration
- `user_edit_log` table migration
- Pattern detection query

### Phase 4 Verification
- Open Quality -> Run Regression (mock) -> progress bar -> results appear -> expand fixture detail
- Select two regression runs -> Diff view shows improved/regressed metrics
- Change a threshold in Settings -> run generation -> linter uses new threshold
- Capture a job via extension -> switch to browser tab -> within 5 seconds, application shows "Ready for review" (auto-analyze completed)
- Edit rubric weights on 5+ applications -> suggestion appears in Settings
- Generate twice for same application -> Compare Drafts shows text diff

---

## Phase 5: Polish, Animations, and Per-View UX Finishing

**Goal:** Production-quality visual experience with smooth animations, dark mode, accessibility, performance optimization, and the micro-interactions that make the tool feel crafted.

**Rationale:** This phase is what separates "functional" from "delightful." The animation language, loading states, keyboard flows, and visual consistency are what make a power user want to live in the tool.

### Phase 5 Deliverables

**5.1 Animation system (global)**
- **Page transitions:** sidebar view switches use a subtle crossfade (200ms, ease-out) — no sliding, matching Notion's calm transitions
- **Panel drill-downs:** application list -> detail uses a slide-in-right (250ms, spring-based via Framer Motion)
- **State changes:** status badge transitions use a color morph (150ms), score updates use a number roll-up animation
- **HITL gate transitions:** Gate A confirmed -> Gate B section expands with a smooth height animation (300ms, ease-out)
- **Microinteractions:** button press has a subtle scale(0.98) -> scale(1.0) spring, checkbox has a checkmark draw animation, toast notifications slide in from top-right with spring physics
- **Pipeline progress:** stage bar fills with a linear animation matching real elapsed time; stage completion has a brief pulse effect
- **Atom review:** accepted atoms exit with a slide-left + fade (200ms); rejected atoms exit with a scale-down + fade (150ms) with brief red tint

**5.2 Loading states**
- Every data-dependent section has a skeleton loader matching its content shape (not a generic spinner)
- Dashboard cards: rectangular skeleton with shimmer
- Application list: card-shaped skeletons
- Atom table: row-shaped skeletons
- Gate sections: structured skeleton matching the real layout
- SSE connection indicator: if disconnected for >3s, show a subtle yellow banner "Reconnecting..." that resolves silently

**5.3 Dark mode**
- Respects `prefers-color-scheme` system setting
- Manual toggle in sidebar footer
- Tailwind dark: classes throughout
- Color palette:
  - Light: white background, gray-50 sidebar, gray-100 cards, gray-900 text
  - Dark: gray-950 background, gray-900 sidebar, gray-800 cards, gray-50 text
- Accent color (status badges, active states) uses the same hue in both modes but adjusted for contrast
- Charts (Recharts) have dual-mode color schemes
- HTML preview iframes inject a `<style>` override for dark mode

**5.4 Keyboard shortcut system**
- Global shortcuts:
  - `Cmd+K` — command palette
  - `Cmd+1/2/3/4/5` — view switching
  - `?` — shortcut overlay
  - `Cmd+N` — new manual capture
- Pipeline view:
  - `Cmd+Enter` — confirm current gate
  - `Escape` — abort/cancel
  - `Cmd+G` — trigger generation
  - `Cmd+P` — preview document
- Atoms view (review queue):
  - `a` — accept, `e` — edit, `r` — reject, `c` — confidential, `m` — merge, `s` — skip
  - Arrow keys — navigate queue
- Shortcut overlay: press `?` to show a modal listing all shortcuts for the current view

**5.5 Per-view polish**

**Dashboard:**
- Summary card numbers animate on data change (count-up from old value to new)
- Sparkline charts use smooth path animation on data update
- "Needs Attention" items have a subtle left-border accent that pulses once on SSE update
- Status distribution uses subtle color fills (not bold bars) — Notion-like restraint

**Pipeline:**
- Pipeline stepper uses a connected dot+line design (Apple-native feel)
- Completed stages: filled dot + solid line
- Current stage: pulsing dot + dashed line ahead
- Gate sections expand/collapse with content-aware height animations (not jarring jumps)
- Rubric weight sliders show real-time sum validation (turns red if sum != 1.0, auto-adjusts others)
- Atom selection drag-and-drop has a ghost preview at cursor + insertion line indicator
- Coverage checklist items transition from red to green with a smooth color morph as atoms covering them are added

**Atoms:**
- Review queue has a satisfying card-flip transition between atoms
- Merge view shows two atoms side-by-side with a visual "combine" affordance (converging arrows)
- Health recency chart uses animated bar fills on initial load
- Embedding rebuild shows a determinate progress bar with atom count

**Quality:**
- Regression diff uses green/red cell highlighting with smooth fade-in
- Status badges (pass/warn/fail) animate on data arrival
- Prompt version mismatches pulse gently to draw attention

**5.6 Empty states (per view)**
- Each view has a thoughtful empty state — not just "No data":
  - Dashboard (no applications): "Capture your first job description -> Open LinkedIn, click the extension icon"
  - Pipeline (no applications): same as dashboard
  - Atoms (no atoms): "Ingest your career documents -> run `ingest-artifacts --full` in your terminal"
  - Atoms review queue (empty): "All caught up. No atoms pending review." with a checkmark
  - Quality (no regression runs): "Run your first regression -> click 'Run Regression' above"
- Empty states use muted illustrations (simple line drawings, not emoji) matching the Notion/Craft calm aesthetic

**5.7 Responsive layout**
- Sidebar collapses to icons at < 900px window width
- Pipeline view stacks list above detail at < 1200px
- Gate C document preview shows tabs instead of split-pane at < 1400px
- Minimum supported width: 768px (browser tab assumption)

**5.8 Accessibility**
- All interactive elements have visible focus rings (blue outline, 2px offset)
- Color is never the sole indicator (status badges have text labels, chart bars have value labels)
- All images/icons have aria-labels
- Gate confirmation actions have aria-live announcements
- Tab order follows visual layout
- Respects `prefers-reduced-motion` — all animations disabled, instant state changes

**5.9 Performance optimization**
- Atom browser: virtualized rendering (TanStack Virtual), only renders visible rows
- Dashboard charts: lazy-loaded (code-split), only rendered when visible (Intersection Observer)
- SSE: single connection shared across all views (not per-view connections)
- TanStack Query: staleTime=30s for dashboard data, staleTime=5s for pipeline data (more dynamic), staleTime=60s for quality data (rarely changes)
- Bundle splitting: each view is a lazy-loaded route
- Target: First Meaningful Paint < 500ms, Time to Interactive < 1s

### Phase 5 Verification
- Toggle dark mode -> all views render correctly, charts readable, no contrast issues
- Resize browser window from 1600px -> 768px -> all layouts adapt without breaking
- Press `?` -> shortcut overlay shows all shortcuts for current view
- Navigate entirely via keyboard: Cmd+1 -> Pipeline, arrow keys -> select application, Cmd+Enter -> confirm gate
- Open with empty database -> all empty states render with helpful guidance
- Atom browser with 200+ atoms -> smooth scrolling, no frame drops
- SSE disconnect (kill server briefly) -> "Reconnecting..." banner -> server restart -> banner resolves -> data refreshes

---

# Section III — Technical Limitations & Required Changes

## Blockers (Must fix before GUI can work)

### B1. CORS blocks non-extension origins
**File:** `server/main.py` (lines 157-162)
**Issue:** `allow_origin_regex=r"^chrome-extension://.*$"` rejects requests from `http://localhost`.
**Fix:** Change to `allow_origin_regex=r"^(chrome-extension://.*|http://localhost(:\d+)?)$"`
**Effort:** 1 line change. Phase 1 prereq.

### B2. No HTTP endpoint for generation pipeline
**File:** `pipeline/generate.py`, `pipeline/cli.py` (line 323)
**Issue:** `run_generation_pipeline()` is only callable via CLI. No `POST /generate` endpoint exists.
**Fix:** Create `POST /api/v1/applications/{id}/generate` that wraps the pipeline as a background task with SSE progress events. Requires HITL gate refactoring (B3).
**Effort:** Medium. Phase 2 prereq.

### B3. HITL gates block on stdin
**Files:** `pipeline/hitl.py` (lines 69-91, 323-349), `pipeline/generate.py` (lines 230-281), `pipeline/review.py` (lines 240-354)
**Issue:** All 3 gates + atom review use `readline()` on `sys.stdin`. Pipeline cannot run asynchronously.
**Fix:** Checkpoint-resume pattern: gate reached -> serialize state to DB (`runs.status = 'awaiting_gate_b'`) -> return -> GUI renders review UI -> user approves via `POST /runs/{id}/approve-gate` -> pipeline resumes. The existing `skip_hitl` parameter proves the stages are separable.
**Effort:** Large — this is the biggest refactoring. Phase 2 prereq.

### B4. No endpoint for individual application detail
**File:** `server/main.py`
**Issue:** No `GET /applications/{id}`. Search endpoint returns only summary fields (no description, source_url, metadata).
**Fix:** Add `GET /api/v1/applications/{id}` returning full record + analysis + runs + status history.
**Effort:** Small. Phase 2 prereq.

### B5. No endpoints for atom listing or detail
**File:** `server/main.py`
**Issue:** Only `POST /atoms` (create), `PATCH /atoms/{id}/retire`, and `GET /atoms/health` exist. No list, no detail, no review actions.
**Fix:** Add `GET /api/v1/atoms` (paginated, filtered), `GET /api/v1/atoms/{id}`, `POST /api/v1/atoms/{id}/review`, `GET /api/v1/atoms/review-queue`.
**Effort:** Medium. Phase 3 prereq.

## Friction Points (Degrade UX if not addressed)

### F1. No real-time progress for long operations
**Issue:** Background tasks use polling (`GET /tasks/{id}`). Generation pipeline reports nothing for 2-5 minutes.
**Fix:** SSE endpoint (`GET /api/v1/events/stream`) emitting typed events. Pipeline stages emit `run.stage_entered` / `run.stage_completed`. The existing `timing_breakdown` dict already tracks stages — emit events at boundaries.
**Effort:** Medium. Phase 1 (infrastructure) + Phase 2 (pipeline events).

### F2. Atom review has no HTTP API
**Issue:** Review actions (accept/reject/edit/merge) only exist in `pipeline/review.py` terminal loop.
**Fix:** The action functions (`action_accept`, `action_reject`, etc.) are well-factored and take `conn + atom_id`. Wrap each in an endpoint.
**Effort:** Small. Phase 3 prereq.

### F3. No pagination on list endpoints
**Issue:** `GET /runs` has `limit` but no `offset`. `GET /applications/search` same. `GET /regressions/runs` has none.
**Fix:** Add `offset` + `limit` to all list endpoints. Return `total_count` in response.
**Effort:** Small per endpoint. Phase 1-3 as each view ships.

### F4. No application edit or delete
**Issue:** No way to fix a typo in company name, remove a test capture, or re-analyze after editing.
**Fix:** Add `PATCH /api/v1/applications/{id}` for metadata edits. `POST /analyze` should accept `force: true` to overwrite. Consider soft-delete over hard delete.
**Effort:** Small. Phase 2.

### F5. No feedback endpoints
**Issue:** `application_feedback` table exists (migration 014) but has zero API endpoints.
**Fix:** Add `POST /api/v1/applications/{id}/feedback`, `GET /api/v1/applications/{id}/feedback`.
**Effort:** Small. Phase 2 or 4.

### F6. `POST /analyze` blocks during LLM call
**Issue:** Synchronous `claude -p` call with 300s timeout blocks the HTTP request.
**Fix:** Use background task pattern (like `/embeddings/build`). Return `task_id`, client polls or subscribes to SSE.
**Effort:** Small (pattern already exists). Phase 2 prereq.

### F7. PDF delivery is filesystem-only
**Issue:** `run_outputs` stores absolute paths. No HTTP endpoint to serve or preview files.
**Fix:** Add `GET /api/v1/runs/{id}/outputs/{filename}` using `FileResponse`. Add `GET /api/v1/runs/{id}/preview/{type}` returning rendered HTML for iframe embedding.
**Effort:** Small. Phase 2 prereq.

## Enhancement Opportunities (Dramatically improve UX)

### E1. Live dashboard updates via SSE
**Issue:** Dashboard is a static snapshot requiring manual refresh.
**Fix:** SSE events (`application.captured`, `run.completed`, etc.) trigger TanStack Query cache invalidation -> Dashboard auto-refreshes specific sections.
**Impact:** Transforms the dashboard from "a report you check" to "a live command center."

### E2. Pipeline timing visualization
**Issue:** `timing_breakdown` data exists in `runs` table but isn't surfaced visually.
**Fix:** Use SSE during runs + stored timing data after completion to show a horizontal stage-duration bar chart.
**Impact:** User understands where time is spent, can identify slow stages (e.g., "composition always takes 40s — is the prompt too long?").

### E3. Settings UI replacing environment variables
**Issue:** 16+ env vars with no GUI. Changing a lint threshold requires editing `.zshrc` and restarting.
**Fix:** `user_settings` table + `GET/PATCH /settings` endpoints. Env vars remain as override mechanism.
**Impact:** Settings become discoverable and instant. Users find and tune thresholds they didn't know existed.

### E4. Undo for atom operations
**Issue:** Atom retirement and rejection are one-way. Accidental clicks in a GUI are common.
**Fix:** Add unretire + unreject endpoints. The data model already supports reversal (columns accept NULL/accepted states).
**Impact:** Users click confidently. The "Edit -> Undo" mental model works.

### E5. Template preview without full pipeline run
**Issue:** Previewing resume layout requires running the entire generation pipeline.
**Fix:** `GET /api/v1/templates/preview` that populates HTML template with sample or run data.
**Impact:** Template CSS tweaking becomes instant-feedback instead of 3-minute round-trips.

## Architecture Decisions (Fundamental choices to revisit)

### A1. No API versioning
**Issue:** All endpoints at root path. No `/api/v1/` prefix.
**Fix:** Add `/api/v1/` prefix to all endpoints. Maintain old paths as aliases for extension backward compatibility during transition.
**Rationale:** Once a GUI ships, the API contract becomes harder to change. Versioning prevents breaking changes from cascading.

### A2. SQLite calls block the async event loop
**Issue:** FastAPI uses `async def` handlers but all DB calls are synchronous `sqlite3`.
**Fix:** Wrap all DB calls in `asyncio.to_thread()` (Python 3.9+) or `run_in_executor`.
**Rationale:** Under concurrent GUI requests, a slow query blocks everything. This is a single-user tool, but the GUI makes multiple simultaneous requests (dashboard + SSE + application detail).

### A3. JSON stored as TEXT columns
**Issue:** `must_haves`, `keywords`, `rubric`, `tags`, etc. are all JSON-serialized TEXT. Filtering by content requires loading into Python.
**Fix:** For the GUI's most common queries, use SQLite's `json_each()` function. Example: "applications where 'Python' is in keywords" -> `WHERE EXISTS (SELECT 1 FROM json_each(keywords) WHERE value = 'Python')`. No schema change needed.
**Rationale:** Normalizing into junction tables is correct but expensive to retrofit. `json_each()` is sufficient for a single-user tool.

### A4. No connection pooling
**Issue:** Every endpoint creates a new `sqlite3.connect()` and closes it.
**Fix:** Use a module-level connection pool or a single connection with `check_same_thread=False` in WAL mode. SQLite in WAL mode supports concurrent reads safely.
**Rationale:** More important for preventing "database is locked" during concurrent operations (GUI browsing atoms while embeddings build in background).

### A5. `claude -p` subprocess cannot be cancelled
**Issue:** `subprocess.run()` blocks until completion or 300s timeout. No way to cancel mid-call.
**Fix:** Switch to `subprocess.Popen`, store handles keyed by task_id, implement `POST /tasks/{id}/cancel` calling `process.terminate()`.
**Rationale:** A GUI user who clicks "Abort" during composition expects it to actually stop, not continue burning tokens for 5 minutes.

---

# Appendix: New Endpoints Summary

| Endpoint | Method | Phase | Purpose |
|----------|--------|-------|---------|
| `/api/v1/events/stream` | GET (SSE) | 1 | Real-time event stream |
| `/api/v1/settings` | GET, PATCH | 4 | Configuration management |
| `/api/v1/applications/{id}` | GET | 2 | Full application detail |
| `/api/v1/applications/{id}` | PATCH | 2 | Edit application metadata |
| `/api/v1/applications/{id}/feedback` | GET, POST | 4 | Application feedback CRUD |
| `/api/v1/applications/{id}/generate` | POST | 2 | Trigger async generation |
| `/api/v1/analysis/{id}` | PATCH | 2 | Edit analysis fields |
| `/api/v1/atoms` | GET | 3 | Paginated atom listing |
| `/api/v1/atoms/{id}` | GET | 3 | Atom detail with provenance |
| `/api/v1/atoms/{id}` | PATCH | 3 | Edit atom fields |
| `/api/v1/atoms/{id}/review` | POST | 3 | Review actions (accept/reject/merge) |
| `/api/v1/atoms/{id}/unretire` | PATCH | 3 | Undo retirement |
| `/api/v1/atoms/review-queue` | GET | 3 | Pending atoms for review |
| `/api/v1/runs/{id}/pending-gate` | GET | 2 | Current gate state |
| `/api/v1/runs/{id}/approve-gate` | POST | 2 | Approve HITL gate |
| `/api/v1/runs/{id}/outputs/{file}` | GET | 2 | Serve PDF/HTML files |
| `/api/v1/runs/{id}/preview/{type}` | GET | 2 | HTML preview for iframe |
| `/api/v1/tasks/{id}/cancel` | POST | 2 | Cancel running LLM subprocess |
| `/api/v1/templates/preview` | GET | 4 | Template preview without pipeline |

**Total: 19 new endpoints across 4 phases.**

---

# Appendix: New Database Migrations

| Migration | Phase | Tables/Changes |
|-----------|-------|----------------|
| 015_user_settings.sql | 4 | `user_settings(key TEXT PK, value TEXT, updated_at TEXT)` |
| 016_user_edit_log.sql | 4 | `user_edit_log(edit_id TEXT PK, application_id TEXT FK, gate TEXT, field TEXT, old_value TEXT, new_value TEXT, edited_at TEXT)` |
| 017_run_gate_state.sql | 2 | `run_gate_state(run_id TEXT FK, gate_name TEXT, state_json TEXT, reached_at TEXT, resolved_at TEXT, resolution TEXT)` — stores HITL gate checkpoint state |

**Total: 3 new migrations.**

---

# Appendix: Technology Stack

| Layer | Technology | Rationale |
|-------|-----------|-----------|
| Frontend framework | React 18 + TypeScript | Existing TS competence from extension. Largest ecosystem for data-rich UIs. |
| Build tool | Vite | Fast HMR, native TS support, clean config. |
| Styling | TailwindCSS | Utility-first matches the "design in code" workflow. Easy to achieve Notion/Craft whitespace and typographic precision. |
| Component primitives | Radix UI | Accessible, unstyled headless components (dialog, dropdown, tabs, slider, toast, popover). Style with Tailwind. |
| State management | Zustand | Lightweight, no boilerplate. For client-only state (sidebar collapse, dark mode, command palette open). |
| Server state | TanStack Query | Caching, background refetching, optimistic updates, SSE cache invalidation. Handles all data from the API. |
| Animation | Framer Motion | Spring physics, layout animations, exit animations, orchestrated sequences. The standard for React animation. |
| Charts | Recharts | React-native charting. Simple API, composable, supports animations. Good enough for dashboard sparklines and bar charts. |
| Drag and drop | @dnd-kit | Lightweight, accessible, keyboard-supported. For Gate B atom reordering. |
| Virtualization | TanStack Virtual | For atom browser table (200+ rows). Lightweight, framework-agnostic core. |
| Text diff | diff-match-patch | For multi-draft comparison view. Google's battle-tested library. |
| Icons | Lucide React | Clean, consistent, Notion-like icon set. |
| Keyboard shortcuts | react-hotkeys-hook | Lightweight, composable, supports scoped shortcuts per view. |
