# GAS Prototype — Role & Refactoring Guide

## What This Is

`gh-GAS-Career-Studio-Pro/` is a **visual prototype** of the Career Studio Pro GUI, built iteratively through five rounds of Claude Code / Google AI Studio collaboration. It lives at:

- Local path: `gh-GAS-Career-Studio-Pro/` (inside this repo, moved from `../gh-career-studio-pro/`)
- GitHub: `git@github.com:becerra-alberto/Career-Studio-Pro.git` (branch: `main`)
- AI Studio app: `https://ai.studio/apps/ecdb1f9a-b83f-4e30-8522-647592b37131`

**Its role:** It is the **visual specification** for the production GUI to be built in Phase 4.6. Every pixel decision — layout, color, typography, motion, interaction patterns, empty/loading/error states — has already been iterated here. The production `gui/` SPA does not start from scratch; it extracts this prototype's proven visual language and replaces the mock layer with real data binding.

---

## Tech Stack

| Layer | Tool |
|-------|------|
| Framework | React + TypeScript |
| Build | Vite |
| Routing | React Router v6 |
| Styling | Tailwind CSS |
| Animation | motion/react (Framer Motion) |
| Charts | Recharts |
| Icons | Lucide React |
| Date formatting | date-fns |
| CSS utilities | clsx + tailwind-merge |
| Dev server | Express + Vite middleware (port 3000) |

---

## Views & What Each Demonstrates

### `/` — Dashboard

**File:** `src/views/Dashboard.tsx` (818 lines)

What it proves:
- **4-column KPI row**: Total Applications (CountUp), Active Pipeline, Avg Lint Score (with sparkline via Recharts), Atoms Database count + pending indicator
- **Needs Attention** section: contextual actions per status — "Analyze Now" (captured), "Review Draft" → navigate to Pipeline (drafted), "Prepare" (interviewing), "Update Status" dropdown (applied/other). Items animate out on resolution.
- **Application Search**: 4-filter bar (company, role, status, date). Real-time client-side filtering. Table rows navigate to Pipeline on click. Score column color-codes by threshold (≥0.8 emerald, ≥0.7 amber, else red).
- **Insights panel**: Lint Score Trend line chart + Status Distribution horizontal bar chart (Recharts)
- **Recent Activity**: timeline sidebar (mock data)
- **Empty state overlay**: full-screen overlay when no applications captured
- **Capture modal**: inline form with validation, loading/success states
- **Toast notification**: spring-animated, dismissable, links to Pipeline

Interaction patterns fully spec'd: skeleton loaders, refresh button with spinner, `?empty=true` URL flag for empty state testing, `?reset=true` to reset all state.

---

### `/pipeline` — Pipeline

**File:** `src/views/Pipeline.tsx` (~882 lines)

What it proves: A **3-gate checkpoint flow** that is the central interaction model of the app.

| Gate | Name | State Machine |
|------|------|---------------|
| A | JD Analysis | `locked → analyzing → review → confirming → confirmed` |
| B | Atom Selection + Generation | `locked → ready → generating → populated → confirming → confirmed` |
| C | PDF Rendering | `locked → generating → populated → rendering → rendered` |

- **Gate A (Analysis Review)**: JD metadata display (company, role, location, seniority, archetype, remote), keyword tags with expandable overflow, rubric weight sliders for each analysis dimension. User can edit inline before confirming.
- **Gate B (Atom Selection)**: sorted atom list with score badges, type chips (`achievement`, `skill_evidence`, `project`, `leadership`), keyword coverage indicators, per-atom checkboxes. Generates resume + cover letter in parallel. Populated view shows preview of generated content.
- **Gate C (Rendering)**: PDF generation progress, download/copy actions on completion.

Application selector at top (application ID + status badge changes reactively). `window.__appState.gateAState/gateBState/gateCState` track gate states for cross-component access. The `?reset=true` URL param resets the full pipeline to initial state — critical for demo/testing.

---

### `/atoms` — Atoms

**File:** `src/views/Atoms.tsx` (300 lines)

Three tabs:

- **Review Queue**: Swipe-style review card with animated enter/exit. Accept (slides left, green), Reject (scales down, red), Skip (slides right), Edit (inline textarea). Pending counter. Queue-empty success state.
- **Browse All**: Filterable table (search + type + status dropdowns). Type, text preview, role, score, status columns.
- **Health**: 3 KPI cards (total atoms, pending review, zero selections) + Atom Freshness horizontal bar chart with age-band color coding (`<6mo` green → `3+yr` red) + Rebuild Embeddings button.

`window.__appState.pendingCount` syncs the pending count to Sidebar badge.

---

### `/quality` — Quality Lab

**File:** `src/views/QualityLab.tsx` (51 lines)

Shell for the regression harness view. Currently an empty state with "Run Regression" button and placeholder table columns (Run, Date, Mode, Fixtures, Status). This view is not yet designed beyond the shell — Phase 4.6 can define it more concretely during production build.

---

### `/settings` — Settings

**File:** `src/views/Settings.tsx` (279 lines)

What it proves:
- **Server section**: status indicator (green dot), port, migrations applied — read-only.
- **Paths section**: Database path, Inbox, Delivery — read-only monospace display.
- **Thresholds section**: keyword coverage, quantification rate, readability grade, page limits — visually present, disabled/read-only (opacity-60).
- **LLM Configuration**: cache enabled toggle, warm index toggle, max workers — read-only.
- **Intelligence Provider** (only interactive section): Provider dropdown (`Claude CLI`), Model selector (Opus 4.6 / Sonnet 4.6 / Haiku 4.5), Extended Thinking toggle (only enabled when Opus selected), Max Tokens input. Animated Save button appears only on changes.

`window.__appState.selectedModel` and `.extendedThinking` update reactively for cross-view access.

---

## Infrastructure

### Fixture Server (`server.ts`)

Express + Vite dev server on **port 3000**. Serves two data modes toggled via `?empty=true` URL param:

| Endpoint | Maps to real API |
|----------|-----------------|
| `GET /api/v1/status` | `GET /status` |
| `GET /api/v1/dashboard` | `GET /dashboard` |
| `GET /api/v1/applications/search` | `GET /applications/search` |
| `GET /api/v1/atoms/health` | `GET /atoms/health` |
| `GET /api/v1/events/stream` | SSE endpoint (Phase 4.6) |

All responses are fixture JSON, not live data. The SSE endpoint sends `connected` on open and `ping` every 15s — no real events.

### `useEventStream` hook (`src/hooks/useEventStream.ts`)

Connects to `/api/v1/events/stream` via `EventSource`. Listens for `application.captured`, `analysis.completed`, `run.completed`, `connected`, `ping`. Dashboard re-fetches all data on any `lastEvent` change. **Known issue**: calls `eventSource.close()` on error instead of reconnecting — must be fixed in production.

### `window.__appState`

Global mutable snapshot for cross-component state communication (workaround for GAS's lack of a state manager). Production replaces this with Zustand or TanStack Query.

### Keyboard Shortcuts (in Sidebar)

`Cmd+1–5` navigate to Dashboard / Pipeline / Atoms / Quality / Settings.

---

## API Contract Alignment

The fixture server endpoints mirror the real FastAPI server's v1 API. Response shapes are defined in `src/types.ts`:

- `DashboardData` — applications by status, counts, avg lint score, intermediate-state items
- `SearchResponse` / `SearchResult` — application list with lint scores
- `AtomsHealth` — recency buckets, pending/unquantified/zero-selection/retired counts, coverage gaps
- `ServerStatus` — status, db_connected, migrations_applied, uptime_seconds

**Known field mismatch**: prototype sends `url` in capture form; real API uses `source_url`. Phase 4.6 fixes this by accepting both field names.

---

## What the Prototype Gets Right (Extract These)

| Asset | Where | What to Preserve |
|-------|-------|-----------------|
| Tailwind color palette | All views | Exact class names for blues, greens, ambers, grays |
| Framer Motion configs | All views | Stagger variants, spring configs, AnimatePresence patterns |
| Gate state machine UX | Pipeline.tsx | The 3-gate flow, lock/unlock sequence, confirming state |
| Atom review card | Atoms.tsx | Directional exit animations per action |
| Sidebar design | Sidebar.tsx | Collapsed/expanded toggle, server status dot, active nav indicator |
| KPI card layout | Dashboard.tsx | CountUp, sparkline-in-card, conditional color thresholds |
| Needs Attention section | Dashboard.tsx | Per-status contextual actions, animate-out on resolve |
| Toast design | Dashboard.tsx | Spring animation, action link, auto-dismiss |
| Settings layout | Settings.tsx | Conditional Save button (appears only on change), disabled sections pattern |

---

## Known Gaps (Must Fix in Production)

| Gap | Location | Fix Required |
|-----|----------|-------------|
| SSE error closes connection | `useEventStream.ts:14` | Exponential backoff reconnection |
| `url` vs `source_url` field | `Dashboard.tsx:128` | Accept both in `POST /capture` |
| 818-line Dashboard monolith | `Dashboard.tsx` | Decompose into focused components |
| Pipeline.tsx is ~882 lines, 20+ useState | `Pipeline.tsx` | Proper state machine (XState or useReducer) |
| `window.__appState` global | `App.tsx`, multiple views | Replace with Zustand store |
| Only Stripe row is clickable | `Dashboard.tsx:527` | All rows should navigate to Pipeline with app selected |
| Provider dropdown only has "Claude CLI" | `Settings.tsx:185` | Extend when Phase 4.5 module S adds providers |
| Quality Lab is placeholder | `QualityLab.tsx` | Design regression run history during Phase 4.6 |
| No virtualization on tables | `Dashboard.tsx`, `Atoms.tsx` | Add TanStack Virtual for 200+ row scenarios |
| Mock Recent Activity | `Dashboard.tsx:641` | Wire to real event log from SSE or DB |
| Lint Trend data is hardcoded | `Dashboard.tsx:171` | Wire to real run history endpoint |

---

## How This Becomes Production

Phase 4.6 (Epic 5 + 6) creates `gui/` at the repo root:

```
gui/
  src/
    components/    # Extract visual language from prototype
    views/         # Rewrite with real data binding
    hooks/         # Fix useEventStream, add TanStack Query
    store/         # Zustand store (replaces window.__appState)
    types/         # Extend src/types.ts
  dist/            # Built output (gitignored)
```

FastAPI serves `gui/dist/` at `/` via `StaticFiles(directory="gui/dist", html=True)`. The fixture server (`gh-GAS-Career-Studio-Pro/server.ts`) is retired — it was only ever for rapid iteration in AI Studio.

**The refactoring principle:** Extract everything visual from the prototype; rewrite all data/state logic from scratch. The prototype is a mood board with pixel-perfect specs, not a code base to fork.

---

## Running the Prototype

```bash
cd gh-GAS-Career-Studio-Pro
npm install
npm run dev   # starts at http://localhost:3000
```

Test empty state: `http://localhost:3000/?empty=true`
Reset pipeline state: `http://localhost:3000/?reset=true`
