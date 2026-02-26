# GAS Phase 2 — Round 5 Brief

Date: 2026-02-25
Focus: Pipeline Gate B (Atom Selection) + Gate C (Generation Review + Lint) + Dashboard Needs Attention action flows

---

## What to preserve

All existing tab layouts, colors, typography, component designs, and Round 4 interactions are approved. Do NOT restructure anything. Only add to what exists.

---

## Part 1: Pipeline — Gate B (Atom Selection)

Gate B is already visible after Gate A is confirmed, showing "Ready to generate" with a [Generate] button. Now implement the full interaction.

### Step 1: Clicking [Generate]

1. Button changes to "Retrieving atoms..." with a spinner. Gate B header gets a blue "Running" badge.
2. After 2 seconds: the gate expands to show the full atom selection review UI below the header.
3. The status stepper does NOT advance yet — it advances after [Confirm Selection].

### Step 2: Gate B — Atom Selection UI (expanded state)

```
Atom Selection (Gate B)                                    [Running → Ready]
+------------------------------------------------------------------+
| 12 selected  of  47 candidates                                    |
| Must-have coverage:  Python ✓  Distributed Systems ✓  AWS ✗      |
| ==============================----------------------  67% (2/3)   |
+------------------------------------------------------------------+
| #   Score  Type           Text preview                           |
+------------------------------------------------------------------+
| ☑  1  0.94  achievement   "Led migration of 3 legacy systems..."  |
| ☑  2  0.91  skill         "Designed high-availability APIs..."    |
| ☑  3  0.87  achievement   "Reduced infrastructure costs 35%..."   |
| ☑  4  0.82  project       "Built real-time data pipeline..."      |
| ☑  5  0.79  leadership    "Mentored 4 junior engineers..."        |
| ☑  6  0.74  responsibility "Owned backend architecture..."        |
|    ·  ·  ·  (6 more below)                                       |
+------------------------------------------------------------------+
|                     [Confirm Selection]  [Reset]                 |
+------------------------------------------------------------------+
```

### Coverage indicator behavior
- Shows each must-have from Gate A with ✓ (atom in selection covers it) or ✗ (not covered)
- Progress bar: filled portion = covered must-haves / total must-haves
- Color: green if all covered, amber if partial, red if none

### Atom table details

| Field | Value |
|-------|-------|
| Column 1 | Checkbox (checked = included in selection) |
| Column 2 | Rank number |
| Column 3 | Score (2 decimal places) |
| Column 4 | Type badge (colored pill — use distinct colors per type) |
| Column 5 | Truncated atom text (max 60 chars, ellipsis) |

**Type badge colors:**
- achievement → blue
- skill_evidence → purple
- project → teal
- leadership → amber
- responsibility → gray
- process_system_design → green

**Checkboxes are interactive:** unchecking an atom removes it from the "12 selected" count and may update coverage indicator if it was covering a must-have.

### Mock data for Gate B (Stripe — Senior Backend Engineer)

Pre-populate with these 6 visible atoms (12 total, show "6 more below" hint):

```
1. score: 0.94, type: achievement
   text: "Led migration of 3 legacy systems to microservices architecture, reducing deployment time by 60%"
   covers: python, distributed systems

2. score: 0.91, type: skill_evidence
   text: "Designed and maintained high-availability APIs serving 10M+ requests/day using Python and FastAPI"
   covers: python, backend

3. score: 0.87, type: achievement
   text: "Reduced infrastructure costs by 35% through distributed caching and queue-based architecture"
   covers: distributed systems

4. score: 0.82, type: project
   text: "Built real-time event pipeline processing 50GB/day with 99.9% uptime on AWS ECS + Kinesis"
   covers: distributed systems, aws

5. score: 0.79, type: leadership
   text: "Mentored 4 junior engineers across 3 teams, improving sprint velocity by 25% over two quarters"
   covers: leadership

6. score: 0.74, type: responsibility
   text: "Owned backend architecture decisions for core payments product serving 3 geographic regions"
   covers: distributed systems, backend
```

### [Confirm Selection] behavior

1. Button shows "Confirming..." for 1 second
2. Gate B collapses to a summary:
   ```
   Atom Selection (Gate B)  ✓ Confirmed                    [Edit]
   12 atoms selected · 3/3 must-haves covered
   ```
3. Gate C section activates (no longer grayed out): shows a "Generating..." spinner for 2 seconds, then reveals the lint dashboard + document preview
4. Status stepper advances: "Drafted" circle fills in

### [Reset] button

Restores all 12 atoms to checked state, resetting any user deselections. Does not go back to the "Ready to generate" state.

---

## Part 2: Pipeline — Gate C (Generation Review)

Gate C activates automatically after Gate B is confirmed (2s simulated generation). Implement the full review UI.

### Gate C — Review UI

```
Generation (Gate C)                                        [Re-generate]
+------------------------------------------------------------------+
| LINT: PASS                                                        |
|                                                                   |
| Keyword Coverage    ============================------  78%  ✓   |
|                                                  threshold: 70%  |
| Quantification      ========================----------  62%  ✓   |
|                                                  threshold: 50%  |
| Readability Grade   ===================================---  11.2 ✓|
|                                                  max grade: 14.0 |
| Resume Length       ██████████████████████████████████  1 page ✓ |
|                                                  max: 1 page     |
+------------------------------------------------------------------+
| +-- Resume -------------------------+-- Cover Letter -----------+ |
| |                                   |                           | |
| | [Document preview — see below]    | [Document preview]        | |
| |                                   |                           | |
| | [Download PDF]                    | [Download PDF]            | |
| +-----------------------------------+---------------------------+ |
+------------------------------------------------------------------+
|                              [Render PDFs]                        |
+------------------------------------------------------------------+
```

### Lint dashboard details

- **PASS/FAIL badge**: large, at the top. Green for PASS, red for FAIL.
- **Metric bars**: horizontal bar per metric, filled to the percentage value.
  - Bar color: green if passing threshold, amber if within 10% of threshold, red if failing.
  - Show percentage and threshold label.
- Use the mock values above — all 4 pass their thresholds.

### Document preview panels

Each preview panel shows a styled card that looks like a printed document. Use white background, subtle drop shadow, letter-size proportions. Fill with realistic-looking text content (not lorem ipsum — use actual career document structure):

**Resume preview content:**
```
ALBERTO BECERRA
Senior Software Engineer
Distributed Systems · Backend · Platform

EXPERIENCE
Acme Corp                                     2022–2024
Senior Engineer
• Led migration of 3 legacy systems to microservices architecture,
  reducing deployment time by 60%
• Designed high-availability APIs serving 10M+ requests/day
• Reduced infrastructure costs 35% via distributed caching

[remaining content fades out with a gradient at the bottom]
```

**Cover letter preview content:**
```
Dear Hiring Team,

I'm excited to apply for the Senior Backend Engineer role at Stripe.
My experience building distributed systems at scale — including
migrating 3 legacy monoliths to microservices and maintaining APIs
at 10M+ req/day — aligns directly with your infrastructure challenges.

[remaining content fades out with a gradient at the bottom]
```

The preview should feel like a real document peek, not a placeholder box. The bottom fades to white with a gradient (mask-image fade) to indicate there's more content below.

### [Download PDF] buttons

- Show as secondary buttons below each panel
- On click: show a brief "Preparing..." label (0.5s) then "Downloaded ✓"
- No actual file download needed in the mock

### [Render PDFs] button

- Primary blue button at the bottom of Gate C
- On click: shows "Rendering..." with a spinner (1.5s simulated), then "Rendered ✓"
- After render: the status badge in the page header (currently "captured") changes to "drafted"
- Status stepper: "Drafted" step is already filled from Gate B. After render, no additional stepper change — status badge update is sufficient.

### [Re-generate] button

- In the Gate C header (like [Re-analyze] in Gate A)
- On click: collapses Gate C back to "Generating..." spinner state, re-runs the 2s simulation, then re-shows lint + preview

---

## Part 3: Dashboard — Needs Attention action flows

The "Needs Attention" section shows cards for applications that are in intermediate states and need user action. Make the action buttons functional.

### Current Needs Attention items (from fixture data)

3 items are shown:
1. **Stripe — Senior Backend Engineer** (status: captured, 2h ago) — action: [Analyze Now]
2. **Anthropic — Staff Engineer** (status: drafted, 5d ago) — action: [Review Draft]
3. **Figma — Design Engineer** (status: interviewing, 3d ago) — action: [Prepare]

### [Analyze Now] button behavior (item #1)

1. Button changes to "Analyzing..." with a spinner
2. After 2.5s: button shows "Done ✓" briefly (0.5s)
3. The card row fades out and slides up (height collapses) — removed from Needs Attention
4. A small toast notification appears in the top-right: "Stripe analysis complete — view in Pipeline"
5. The "3 items" header count changes to "2 items"

### [Review Draft] button behavior (item #2)

1. On click: navigates to the Pipeline tab with the Anthropic application selected
2. The Pipeline view shows the Anthropic app in the left panel as selected
3. (No loading state needed — just navigate)

### [Prepare] button behavior (item #3)

Same as [Review Draft] — navigates to Pipeline with Figma selected.

### Toast notification design

```
+------------------------------------------+
| ✓  Stripe analysis complete               |
|    View in Pipeline →                     |
+------------------------------------------+
```
- Slides in from top-right (300ms spring)
- Auto-dismisses after 4 seconds
- Can be dismissed early with × button
- Text link "View in Pipeline →" navigates to Pipeline with the relevant app selected

---

## Acceptance Criteria

1. Pipeline Gate B [Generate] button triggers 2s loading state then reveals ranked atom table with coverage indicator
2. Atom table shows rank, score, type badge (correct colors), truncated text, and working checkboxes
3. Coverage indicator shows must-have status (✓/✗) and updates when atoms are unchecked
4. [Confirm Selection] collapses Gate B to summary ("12 atoms · 3/3 must-haves"), advances stepper to "Drafted", activates Gate C
5. Gate C shows PASS lint badge with 4 passing metric bars (KW 78%, Quant 62%, Grade 11.2, Length 1 page)
6. Document preview panels show resume + cover letter content with bottom fade effect
7. [Render PDFs] triggers loading animation then updates status badge from "captured" to "drafted"
8. [Edit] on Gate B summary re-expands the atom table
9. Dashboard [Analyze Now] triggers loading → done → card fades out → toast appears
10. Dashboard [Review Draft] / [Prepare] navigates to Pipeline with the correct application selected
