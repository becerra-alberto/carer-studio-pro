# GAS Phase 1 — Complete Direction Brief

Date: 2026-02-24
Round: 2 (building on Round 1 output)
Focus: Dashboard (complete), Sidebar (complete), empty/loading/error states, animations, interactions

---

## What to preserve from Round 1

These elements were reviewed and approved. Do NOT change them:

1. **Overall aesthetic** — clean, calm, generous whitespace, muted neutral palette. This is correct.
2. **Sidebar structure** — dark charcoal sidebar with icon+label nav, server health at bottom. Keep this.
3. **4 summary cards** at Dashboard top — Total Applications, Active Pipeline, Avg Lint Score, Atoms in DB. Keep the card layout.
4. **Needs Attention section** — 3 items with contextual action buttons. Keep this design.
5. **Pipeline view structure** — application list (left) + detail (right) with status stepper. This is ahead of schedule (Phase 2) but the structure is correct. Don't remove it, but don't flesh it out further this round.

## Decision: Nav order

**Dashboard is the first/default tab.** This is a change from the original spec. The user sees their wholistic overview first when they open the app. The nav order is:

```
Dashboard  (default/home)
Pipeline
Atoms
Quality Lab
Settings
```

## Decision: Recent Activity feed

**Keep it.** It's not in the original spec but adds value. Place it as specified below in the Dashboard layout.

---

## Part 1: Sidebar — Complete Specification

### Layout

```
+------------------+
| [logo] CSP       |  <- 32px height, system font, semibold
|                  |
| Dashboard    [1] |  <- active: subtle left border accent (2px, blue-500)
| Pipeline     [2] |     + background: slightly lighter than sidebar bg
| Atoms        [3] |
| Quality Lab  [4] |     icons: Lucide icon set (outlined, 20px)
| Settings     [5] |     label: 14px, medium weight
|                  |
| -----------      |  <- subtle separator line (1px, gray-700)
|                  |
| [dark mode toggle]  <- Phase 5, but leave space for it
|                  |
| [green dot]      |
| Server Online    |  <- 12px, muted text color
| 1h 4m uptime     |  <- 12px, muted, derived from uptime_seconds
+------------------+
Width: 240px expanded, 64px collapsed (icon-only)
Background: gray-900 (dark sidebar on light app)
```

### States

| State | Visual |
|-------|--------|
| **Expanded (default)** | 240px, icon + label + optional badge |
| **Collapsed** | 64px, icon only, tooltip on hover shows label |
| **Active item** | Left border accent (2px, blue-500), slightly lighter bg |
| **Hover item** | Background lightens subtly (gray-800) |
| **Server online** | Green dot (#22c55e), "Server Online", uptime |
| **Server offline** | Red dot (#ef4444), "Server Offline", no uptime |
| **Server checking** | Gray dot, "Checking..." (initial load / reconnecting) |

### Interactions

| Trigger | Action |
|---------|--------|
| Click nav item | Switch main view with crossfade (200ms, ease-out) |
| Cmd+1 through Cmd+5 | Switch to corresponding view |
| Click collapse toggle (top right of sidebar) | Animate width 240px <-> 64px (200ms, ease-out) |
| Window width < 900px | Auto-collapse to 64px |
| Window width >= 900px | Restore to last user preference (expanded or collapsed) |
| Hover collapsed item | Show tooltip with label (150ms delay) |

### Server Health Indicator

- Polls `GET /status` every 10 seconds
- On success: green dot, "Server Online", formatted uptime
- On failure (network error or non-200): red dot, "Server Offline"
- Transition between states: dot color morphs over 150ms
- On first load: gray dot, "Checking..." until first poll completes

---

## Part 2: Dashboard — Complete Specification

### Layout Structure

```
+----------------------------------------------------------------------+
| Dashboard                                    [Refresh] [+ Capture]   |
+----------------------------------------------------------------------+
|                                                                       |
| +-- Summary Cards (grid: 4 columns, gap-6) -------------------------+|
| | Total         | Active        | Avg Lint      | Atoms             ||
| | Applications  | Pipeline      | Score         | Database          ||
| | 13            | 5             | 0.84          | 47                ||
| | +2 this month | +4 this week  | [sparkline]   | 3 pending review  ||
| +--------------------------------------------------------------------+|
|                                                                       |
| +-- Needs Attention (full width) ------------------------------------+|
| | [icon] Stripe — Senior Backend Engineer                            ||
| |        Captured 3 days ago, no analysis          [Analyze Now]     ||
| |                                                                    ||
| | [icon] Notion — Staff Product Manager                              ||
| |        Drafted, not yet applied                  [Update Status]   ||
| |                                                                    ||
| | [icon] Linear — Senior Frontend Engineer                           ||
| |        Captured 1 day ago, no analysis           [Analyze Now]     ||
| +--------------------------------------------------------------------+|
|                                                                       |
| +-- Application Search (full width) ---------------------------------+|
| | Company: [________] Role: [________] Status: [All v] Since: [___] ||
| |                                                                    ||
| | +------+---------------------------+--------+-------+--------+    ||
| | | Co.  | Role                      | Status | Date  | Score  |    ||
| | +------+---------------------------+--------+-------+--------+    ||
| | | Stripe| Senior Backend Engineer  | captured| 2h   | —      |    ||
| | | Vercel| Staff Software Engineer  | applied | 2d   | 0.91   |    ||
| | | Anthr.| Senior ML Engineer       | interv. | 6d   | 0.87   |    ||
| | | ...   |                          |         |       |        |    ||
| | +------+---------------------------+--------+-------+--------+    ||
| +--------------------------------------------------------------------+|
|                                                                       |
| +-- Insights (2 columns) ---+-- Recent Activity --------------------+|
| |                            |                                       ||
| | [Lint Score Trend]         | [dot] New application captured        ||
| | line chart, last 10 runs   |       Stripe — 2h ago                 ||
| |                            |                                       ||
| | [Status Distribution]     | [dot] Analysis completed              ||
| | horizontal bar, by status  |       Vercel — 1d ago                 ||
| |                            |                                       ||
| | [Atom Freshness]          | [dot] Resume generated                ||
| | horizontal bar, by recency |       Figma — 2d ago                  ||
| |                            |                                       ||
| +----------------------------+---------------------------------------+|
+----------------------------------------------------------------------+
```

### Summary Cards — Detail

Each card is a `rounded-lg` container, `bg-gray-50` (light mode), `p-6`, with:

**Card 1: Total Applications**
- Primary number: `dashboard.applications_by_status` summed → large, semibold, gray-900
- Subtitle: `"+{this_month_count} this month"` → small, muted, gray-500
- Icon: briefcase (Lucide `Briefcase`), muted

**Card 2: Active Pipeline**
- Primary number: sum of `captured` + `drafted` statuses
- Subtitle: `"+{this_week_count} this week"` → small, green-600 if > 0
- Icon: activity/zap (Lucide `Activity`)

**Card 3: Avg Lint Score**
- Primary number: `dashboard.avg_lint_score` formatted as 2 decimals (e.g., "0.84")
- Color: green-600 if >= 0.80, amber-500 if >= 0.70, red-500 if < 0.70
- Sparkline: tiny line chart (Recharts `<Sparklines>` or custom SVG), last 10 data points, 48px tall, no axes
- If null (no runs): show "—" with muted text "No runs yet"

**Card 4: Atoms Database**
- Primary number: sum of `atoms_health.recency_buckets` values (total active atoms)
- Subtitle: `"{pending_count} pending review"` → amber if > 0, green if 0 ("All reviewed")
- Icon: database (Lucide `Database`)

**Card animations:**
- Numbers animate on data change: count-up from old value to new over 400ms
- On SSE update (new application captured): affected card briefly pulses border (blue-200, 300ms fade)
- `prefers-reduced-motion`: no animation, instant update

### Needs Attention — Detail

Section header: "Needs Attention" with a subtle warning icon (Lucide `AlertCircle`, amber-500) and count badge.

Each item is a row with:
- Left: small status-colored dot (captured = gray-400, drafted = blue-400)
- Company name (semibold) + job title (normal weight) on one line
- Reason text below: "Captured 3 days ago, no analysis" (muted, small)
  - Time is relative: "2h ago", "3 days ago", etc. (use `date-fns` `formatDistanceToNow`)
- Right: action button (small, outlined style)
  - For `reason: "captured with no runs"` → "Analyze Now"
  - For `reason: "drafted with no outputs"` → "Update Status"

**If empty (no items):** Show "All clear — no applications need attention" with a subtle check icon. This is a GOOD state, not an empty state.

**Interaction:** Action buttons navigate to the Pipeline view with that application selected. (In the current prototype this can be a visual click state; real navigation comes with routing.)

### Application Search — Detail

**THIS IS THE MISSING SECTION FROM ROUND 1. Must be added.**

Filter bar (top, horizontal):
- Company: text input, placeholder "Filter by company..."
- Role: text input, placeholder "Filter by role..."
- Status: select dropdown with options: "All", "Captured", "Drafted", "Applied", "Interviewing", "Rejected", "Offer"
- Since: date input (optional)
- Each filter applies client-side for the prototype (real implementation will hit `GET /applications/search`)

Results table:
- Columns: Company, Role, Status (colored badge), Date (relative), Lint Score (or "—")
- Rows are compact (40px height), hover highlights row
- Click row → navigates to Pipeline detail (visual only for now)
- Status badges are colored pills:
  - captured: gray-100 bg, gray-600 text
  - drafted: blue-50 bg, blue-600 text
  - applied: green-50 bg, green-600 text
  - interviewing: purple-50 bg, purple-600 text
  - rejected: red-50 bg, red-600 text
  - offer: amber-50 bg, amber-700 text
- Lint score: green if >= 0.80, amber if >= 0.70, red if < 0.70, "—" if null

**If no results match filters:** "No applications match your filters. Try broadening your search."

### Insights Section — Detail

Left column (60% width), two charts stacked:

**Chart 1: Lint Score Trend**
- Recharts `<LineChart>` with single line
- X-axis: last 10 runs (labeled by date or run number)
- Y-axis: lint score 0.0–1.0
- Line color: blue-500
- Threshold line at 0.70 (dashed, red-300)
- Tooltip on hover: run date + exact score
- If no data: "No lint scores yet. Generate your first resume to see trends."

**Chart 2: Status Distribution**
- Recharts `<BarChart>` horizontal
- One bar per status, colored with the status badge colors above
- Labels: status name + count
- Sorted by count descending
- If all zeros: show the bars at zero width with the empty state message inline

**Chart 3: Atom Freshness** (if space; otherwise put under Chart 2)
- Recharts `<BarChart>` horizontal
- Bars for: <6mo, 6-18mo, 18-36mo, 3+yr
- Colors: green → amber → orange → red gradient
- Source: `atoms_health.recency_buckets`
- If no atoms: "No atoms ingested yet."

### Recent Activity — Detail

Right column (40% width):

- Timeline/feed layout with vertical dotted line connecting events
- Each item: colored dot (left), event text (bold entity + action), relative time (muted)
- Event types (these map to SSE events):
  - `application.captured` → blue dot, "New application captured — {company}"
  - `analysis.completed` → green dot, "Analysis completed — {company}"
  - `run.completed` → purple dot, "Resume generated — {company}"
- Show last 10 events, most recent at top
- If no events: "No recent activity. Capture a job description to get started."

**For the prototype:** Render static mock events from the fixture data. In real implementation, these will be driven by SSE events stored in a client-side buffer.

### "+ Capture" Button (top right, next to Refresh)

Small outlined button in the Dashboard header. Opens a modal form for manual job capture. This is a Phase 4 feature but the button presence helps the empty state flow — if a user has no applications, this gives them an action without leaving the GUI.

Modal fields (for prototype, visual only):
- Company (required)
- Job Title (required)
- Location (optional)
- Description (textarea, optional)
- Source URL (optional)
- [Submit] [Cancel]

---

## Part 3: States Matrix

### Dashboard States

| State | Trigger | What to show |
|-------|---------|-------------|
| **Loading** | Initial page load, data fetching | Skeleton loaders matching card shapes (rectangular shimmer), skeleton table rows for search, skeleton chart placeholders |
| **Populated** | Data returned successfully | Full content as described above |
| **Empty** | Zero applications in DB | Summary cards show 0 with "—" for lint score. Needs Attention shows "All clear." Search shows "No applications yet." Prominent empty state: illustration (simple line drawing, NOT emoji) + "Capture your first job description" + "Open LinkedIn, click the extension icon" + [+ Capture] button |
| **Error** | Server unreachable | Summary cards show last cached values (grayed out) with a yellow "Offline — showing cached data" banner at top. If no cache, show "Unable to connect to server. Is it running?" with [Retry] button |
| **Refreshing** | User clicked Refresh or SSE event triggered update | Subtle progress bar at top of content area (2px, blue-500, indeterminate). Cards update in place with count-up animation |

### Skeleton Loaders (not spinners)

Every data section has a content-shaped skeleton:

- **Summary cards:** 4 rectangular skeletons matching card dimensions, with shimmer animation (linear gradient sweep left-to-right, 1.5s, infinite)
- **Needs Attention:** 3 row-shaped skeletons (height matching real item rows)
- **Search table:** 5 row-shaped skeletons with column-width variations
- **Charts:** Rectangular placeholder matching chart area, single subtle shimmer
- **Activity feed:** 5 small item-shaped skeletons with dot + line pattern

---

## Part 4: Animations

### Page Transitions (global)

- **View switch** (click sidebar or Cmd+1-5): Crossfade, 200ms, ease-out. The outgoing view fades to 0 while the incoming view fades from 0 to 1. No sliding. Matching Notion's calm.
- **Framer Motion:** `<AnimatePresence>` wrapping the route outlet. `initial={{ opacity: 0 }}`, `animate={{ opacity: 1 }}`, `exit={{ opacity: 0 }}`, `transition={{ duration: 0.2, ease: "easeOut" }}`.

### Microinteractions

- **Button press:** scale(0.98) on mousedown → scale(1.0) on mouseup. Spring physics: `{ type: "spring", stiffness: 400, damping: 25 }`.
- **Button hover:** subtle background color shift (50ms).
- **Status badge transition:** When status changes, color morphs over 150ms.
- **Card hover:** Subtle shadow increase (shadow-sm → shadow-md, 150ms).

### Dashboard-Specific Animations

- **Summary card numbers:** On data change, count up from old value to new. Duration: 400ms. Easing: ease-out. Use a `useAnimatedNumber` hook or Framer Motion `animate`.
- **Sparkline:** Smooth path animation when data updates (SVG path morphing, 300ms).
- **Needs Attention items:** Subtle left-border accent (3px, amber-400) that pulses once (opacity 0.5 → 1 → 0.5 over 600ms) when a new item arrives via SSE.
- **Search results appearing:** Rows fade in sequentially (stagger: 50ms per row, duration: 150ms each).
- **Chart data load:** Bars animate from 0 width to final width (400ms, ease-out). Line chart draws path progressively (800ms, ease-in-out).

### Toast Notifications

- Appear top-right of main content area
- Slide in from right + fade in (200ms, spring physics)
- Auto-dismiss after 4 seconds (fade out 200ms)
- Stack downward if multiple
- Types: success (green left border), error (red left border), info (blue left border)
- Show toast on: application captured via extension, analysis complete, server reconnected after offline

### Reduced Motion

- `@media (prefers-reduced-motion: reduce)`: all animations replaced with instant state changes. No crossfade, no count-up, no shimmer, no spring. Simple opacity: 0 → 1 instant.

---

## Part 5: Responsive Behavior

| Breakpoint | Layout change |
|-----------|--------------|
| >= 1400px | Full layout as described above |
| 1200-1399px | Insights + Activity stack vertically instead of side-by-side |
| 900-1199px | Sidebar collapses to 64px (icon-only). Summary cards go 2x2 grid |
| 768-899px | Sidebar remains collapsed. Summary cards stack 1 column. Search filters stack vertically |
| < 768px | Not supported (show "Please use a wider window" message) |

---

## Part 6: Color System

### Light Mode (implement now)

| Element | Color |
|---------|-------|
| Page background | white (`#ffffff`) |
| Sidebar background | gray-900 (`#111827`) |
| Sidebar text | gray-300 (`#d1d5db`) |
| Sidebar active item bg | gray-800 (`#1f2937`) |
| Sidebar active item text | white |
| Sidebar active left border | blue-500 (`#3b82f6`) |
| Card background | gray-50 (`#f9fafb`) |
| Card border | gray-200 (`#e5e7eb`) |
| Primary text | gray-900 (`#111827`) |
| Secondary/muted text | gray-500 (`#6b7280`) |
| Borders | gray-200 (`#e5e7eb`) |
| Focus ring | blue-500, 2px offset |
| Status: captured | gray-100 bg, gray-600 text |
| Status: drafted | blue-50 bg, blue-600 text |
| Status: applied | green-50 bg, green-600 text |
| Status: interviewing | purple-50 bg, purple-600 text |
| Status: rejected | red-50 bg, red-600 text |
| Status: offer | amber-50 bg, amber-700 text |

### Dark Mode (prepare structure, implement later)

Use Tailwind `dark:` classes throughout so dark mode is a toggle away. Don't implement the toggle yet, but structure the CSS so it works when added.

| Element | Dark color |
|---------|-----------|
| Page background | gray-950 (`#030712`) |
| Sidebar background | gray-900 (`#111827`) |
| Card background | gray-800 (`#1f2937`) |
| Primary text | gray-50 (`#f9fafb`) |
| Secondary text | gray-400 (`#9ca3af`) |
| Borders | gray-700 (`#374151`) |

---

## Part 7: Typography

- **Font:** System font stack: `-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif`
- **Dashboard title:** 24px, semibold (font-semibold)
- **Section headers:** 16px, semibold (Needs Attention, Application Search, Insights)
- **Card primary numbers:** 32px, semibold, tracking tight
- **Card labels:** 14px, medium, gray-500
- **Card subtitles:** 12px, normal, gray-500 (or colored for badges)
- **Table text:** 14px, normal
- **Table headers:** 12px, uppercase, tracking-wider, gray-500, font-medium
- **Body/description text:** 14px, normal, gray-700
- **Muted/meta text:** 12px, gray-500
- **Spacing:** minimum gap-6 (24px) between sections. gap-4 (16px) within sections. p-6 (24px) inside cards.
- **Border radius:** rounded-lg (8px) for cards, rounded-md (6px) for buttons/inputs, rounded-full for badges/dots

---

## Part 8: Keyboard Shortcuts (Phase 1)

| Shortcut | Action | Scope |
|----------|--------|-------|
| Cmd+1 | Switch to Dashboard | Global |
| Cmd+2 | Switch to Pipeline | Global |
| Cmd+3 | Switch to Atoms | Global |
| Cmd+4 | Switch to Quality Lab | Global |
| Cmd+5 | Switch to Settings | Global |
| ? | Show shortcut overlay modal | Global |
| Cmd+R (or click Refresh) | Refresh current view data | Global |

Shortcut overlay: simple modal with a list of shortcuts for the current view. Minimal styling — white card, gray-50 background, monospace font for shortcut keys, 2-column layout (key | action).

---

## Data for Prototype

Use the data from `fixtures/dashboard-populated.json` (attached separately) for the populated state. All field names, types, and values in that file match the real CSP API contracts.

For the empty state, use `fixtures/dashboard-empty.json`.

**Do not invent company names, scores, or status values.** Use exactly what's in the fixtures.

---

## What NOT to build this round

- Pipeline view interactivity (keep the visual structure from Round 1, don't add click handlers or gate content)
- Atoms view content
- Quality Lab content
- Settings content
- Dark mode toggle (prepare the CSS structure only)
- Command palette (Cmd+K) — that's Phase 4
- Real API calls — use static fixture data

---

## Acceptance Criteria

1. Dashboard renders all 5 sections: Summary Cards, Needs Attention, Application Search, Insights, Recent Activity
2. Application Search has filter inputs and a results table with status badges
3. At least one chart renders with mock data (Lint Score Trend or Status Distribution)
4. Sidebar switches views with crossfade animation
5. Sidebar collapses to icon-only on narrow viewport or toggle click
6. Server health indicator shows green "Server Online" state
7. Skeleton loaders appear briefly on initial load (simulate with a 500ms delay)
8. Empty state renders correctly when using empty fixture data
9. Summary card numbers use the count-up animation
10. All text, spacing, and colors follow the specification above
