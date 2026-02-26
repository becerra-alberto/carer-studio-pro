# GAS Phase 1 — Round 3 Brief

Date: 2026-02-24
Focus: Dashboard interactivity + other tab placeholder content

---

## What to preserve

Everything on the Dashboard is visually correct. Do NOT change any layout, colors, data, or chart design. Only add behavior on top of what exists.

---

## Part 1: Dashboard Interactions

### Application Search — live filtering

The filter inputs must actually filter the table rows in real time:

- **Company input:** as the user types, hide rows where the company name doesn't match (case-insensitive substring match)
- **Role input:** same — filter rows where job_title doesn't match
- **Status dropdown:** selecting "Applied" shows only applied rows, "All" shows all rows
- **Date input:** hide rows where `captured_at` is before the selected date
- Filters combine — if company = "Stripe" AND status = "Applied", show only rows matching both
- No submit button — filtering is instant as the user types/selects
- If no rows match: show "No applications match your filters." in the table body

### Table row click

Clicking any row in the Application Search table:
- Highlights the row with a subtle blue-50 background
- Shows a small "→ View in Pipeline" tooltip or inline link at the right edge of the row
- For now, clicking navigates to the Pipeline tab (switch the active sidebar item to Pipeline and show the Pipeline view)

### Needs Attention — action buttons

**"Analyze Now" button:**
- On click: button changes to a loading state ("Analyzing...") with a spinner replacing the button text
- After 2 seconds (simulated delay): button changes to "Done ✓" with green text, then fades out
- The row item fades out of the Needs Attention list after 1 additional second (simulating the item resolving)
- The "3" badge on the Needs Attention header decrements

**"Update Status" button:**
- On click: opens a small inline dropdown directly below the button with status options: Drafted, Applied, Interviewing, Rejected, Offer
- Clicking a status: closes the dropdown, the button changes to "Updated ✓", the row fades out of the list

### Refresh button (top right, ↻ icon)

- On click: show a 1-second loading state — skeleton shimmer replaces the summary cards, then data re-renders
- This simulates the experience of refetching data from the server
- No actual data change needed — just the visual refresh animation

### + Capture button (top right)

- On click: open a modal overlay
- Modal contains a form:
  - Company (text input, required — show red border if empty on submit)
  - Job Title (text input, required)
  - Location (text input, optional)
  - Description (textarea, optional, 4 rows)
  - Source URL (text input, optional)
- Two buttons at bottom: [Cancel] (closes modal) and [Capture] (shows a brief loading state → success message "Captured successfully" → closes modal → a new row appears at the top of the Application Search table with status "captured" and the entered company/title)
- Modal has a dark overlay behind it. Clicking the overlay closes the modal.
- Modal opens with a subtle scale-up animation (0.95 → 1.0, 150ms)

### Summary cards — hover state

Each summary card on hover:
- Subtle shadow increase (shadow-sm → shadow-md, 150ms transition)
- No other change — don't make them clickable yet

---

## Part 2: Other Tab Placeholder Content

Each of the 4 remaining tabs needs structured placeholder content — not just "Work in progress". Show the skeleton of what will be there, clearly marked as coming soon, but with enough structure that the user can understand what the tab will contain.

### Pipeline tab

Show a two-panel layout:

Left panel (application list, ~280px wide):
- Header: "Pipeline" with a search input
- 3 placeholder application cards stacked:
  ```
  [gray dot] Stripe — Senior Backend Engineer
             captured · 2h ago

  [blue dot] Notion — Staff Product Manager
             drafted · 3d ago

  [green dot] Vercel — Staff Software Engineer
              applied · 2d ago · Score: 0.91
  ```
- A subtle "More applications in Dashboard →" link at the bottom

Right panel (detail area):
- Shows the Stripe application as if selected:
  - Header: "Stripe — Senior Backend Engineer" + "captured" status badge
  - Status stepper: Captured → Analyzed → Drafted → Applied → Interviewing → Offer
    (Captured is filled/active, rest are muted)
  - Three collapsible sections below, each showing a "coming soon" state:
    - "JD Analysis (Gate A)" — shows "Run analysis to unlock" with a grayed [Analyze] button
    - "Atom Selection (Gate B)" — shows "Complete analysis first" grayed out
    - "Generation (Gate C)" — shows "Complete atom selection first" grayed out
- This is visual only — the sections don't expand yet

### Atoms tab

Show a three-tab sub-navigation within the view: [Review Queue] [Browse All] [Health]

**Review Queue sub-tab (active by default):**
- A single placeholder card:
  ```
  PENDING REVIEW
  Type: achievement

  "Led migration of 3 legacy systems to microservices architecture,
   reducing deployment time by 60%"

  Source: resume_v3.pdf · Acme Corp, Senior Engineer

  [Accept] [Edit] [Reject] [Skip]
  ```
- Below the card: "1 of 3 pending" indicator

**Browse All sub-tab:**
- Filter bar with Type, Status dropdowns and a search input
- A 5-row table with columns: Type, Text preview, Role, Score, Status
- Rows use placeholder data matching atom types from the spec (achievement, project, leadership, etc.)

**Health sub-tab:**
- 3 stats: "47 total atoms · 3 pending review · 4 zero selections"
- A small horizontal bar chart showing recency buckets (use the atoms_health data from the fixture)
- A "Rebuild Embeddings" button (visual only)

### Quality Lab tab

Show a simple structure:
- Header: "Quality Lab"
- A "Run Regression" button (outlined, not filled — visual only for now)
- An empty state below: "No regression runs yet. Click 'Run Regression' to validate your pipeline."
- Below that, a grayed-out table with headers only: Run, Date, Mode, Fixtures, Status

### Settings tab

Show a structured settings page with sections and inputs (all read-only / disabled for now):

**Server section:**
- Status: Server Online (green dot)
- Port: 8099
- DB Migrations: 16 applied

**Paths section (read-only text):**
- Database: `./data/pipeline.db`
- Inbox: `./user_docs/`
- Delivery: `./output/`

**Thresholds section (number inputs, currently disabled/grayed):**
- Keyword Coverage Threshold: 0.70
- Quantification Rate Threshold: 0.50
- Readability Max Grade: 14.0
- Max Resume Pages: 1
- Max Cover Letter Pages: 1

**LLM section (toggles, currently disabled):**
- Cache Enabled: on
- Warm Index: on
- Max Workers: 2

Add a note at the top: "Settings editing coming in a future update."

---

## Acceptance Criteria

1. Typing in the Company filter hides non-matching table rows in real time
2. Selecting a status in the dropdown filters the table
3. "Analyze Now" button shows loading → done → row fades out
4. "Update Status" button opens inline status dropdown → selecting a status resolves the row
5. Refresh button shows skeleton shimmer on cards then re-renders
6. + Capture button opens a modal with the form fields, Cancel closes it, Capture adds a row
7. Pipeline tab shows two-panel layout with application list and detail structure
8. Atoms tab shows three sub-tabs (Review Queue, Browse All, Health) with placeholder content
9. Quality Lab tab shows empty state with Run Regression button
10. Settings tab shows structured read-only settings sections
