# GAS Phase 2 — Round 4 Brief

Date: 2026-02-24
Focus: Settings intelligence layer (user request) + Pipeline Gate A interaction + Dashboard filter verification

---

## What to preserve

All existing tab layouts, colors, typography, and component designs are approved. Do NOT restructure anything. Only add to what exists.

---

## Part 1: Settings — Add Intelligence Provider Section

Add a new section to Settings, below "LLM Configuration", called **"Intelligence Provider"**.

This controls which AI model and invocation method CSP uses for all LLM calls. This is a real capability of the system — the user needs to be able to configure it from the GUI.

### Layout

```
Intelligence Provider
+----------------------------------------------------------+
| Provider                              [Claude CLI ▾]     |
| The method used to invoke the AI model.                  |
|                                                          |
| Model                                 [claude-sonnet-4-6 ▾] |
| The Claude model used for all pipeline operations.       |
|                                                          |
| Extended Thinking                     [ toggle: off ]    |
| Enable deeper reasoning for analysis and composition.    |
| Supported on Opus models only.                           |
|                                                          |
| Max Tokens                            [8192           ]  |
| Maximum tokens per LLM response.                         |
+----------------------------------------------------------+
```

### Provider dropdown options

| Value | Label | Description (shown as subtitle) |
|-------|-------|----------------------------------|
| `claude_cli` | Claude CLI (`claude -p`) | Default. Runs locally via the claude CLI subprocess. |

(Only one option for now — the dropdown exists for future extensibility. Show it as a single-option select, not disabled, so the pattern is established.)

### Model dropdown options

Show all three with their full IDs and a short description:

| Value | Label | Subtitle |
|-------|-------|----------|
| `claude-opus-4-6` | Claude Opus 4.6 | Most capable. Best for complex analysis and composition. Slower. |
| `claude-sonnet-4-6` | Claude Sonnet 4.6 | Balanced speed and quality. Recommended default. |
| `claude-haiku-4-5` | Claude Haiku 4.5 | Fastest. Best for lightweight tasks and high volume. |

Default selected: `claude-sonnet-4-6`

### Extended Thinking toggle

- Toggle (off by default in mock)
- When the selected model is NOT Opus: toggle is disabled and shows a tooltip "Extended thinking requires Opus 4.6"
- When Opus is selected: toggle becomes enabled

### Behavior

- All controls are interactive (not read-only like the Thresholds section)
- Changing the model updates the Extended Thinking toggle enabled state in real time
- Add a [Save Changes] button that appears at the bottom of the Intelligence Provider section only when any value has changed from its default
- On Save: button shows "Saving..." for 1 second, then "Saved ✓" for 1 second, then disappears
- The info banner at the top of Settings should be updated to say: "Most settings are read-only. Intelligence Provider settings can be changed and take effect on the next pipeline run."

---

## Part 2: Pipeline — Gate A Interaction (JD Analysis)

This is the first Phase 2 content: the JD Analysis review UI that appears after clicking "Analyze".

### Current state (keep)
The Stripe application shows Gate A with a lock icon, "Run analysis to unlock", and an [Analyze] button. This is correct.

### New interaction: clicking [Analyze]

1. Button changes to "Analyzing..." with a spinner. The lock icon remains.
2. After 2.5 seconds (simulated): the gate section expands to reveal the full analysis review UI (described below). The lock icon is replaced by a green checkmark. The status stepper advances: "Analyzed" circle fills in.

### Gate A — Analysis Review UI (expanded state)

Replace the lock placeholder with this full review UI:

```
JD Analysis (Gate A)                              [✓ confirmed]  [Re-analyze]
+------------------------------------------------------------------+
| Role Archetype        [Engineering          ▾]                   |
| Seniority             [Senior               ▾]                   |
+------------------------------------------------------------------+
| Must-Haves                          Nice-to-Haves                |
| [x] Python             [+ Add]      [ ] Go           [+ Add]    |
| [x] Distributed systems             [ ] Kubernetes              |
| [ ] AWS                             [ ] Terraform               |
+------------------------------------------------------------------+
| Keywords                                                          |
| [python] [distributed systems] [backend] [+]                     |
+------------------------------------------------------------------+
| Rubric Weights                              (must sum to 1.0)    |
| Keyword Coverage   [====------] 0.40                             |
| Domain Fit         [===-------] 0.30                             |
| Impact             [==--------] 0.20                             |
| Leadership         [=---------] 0.10                             |
+------------------------------------------------------------------+
| Company Context                                                   |
| [Stripe is a payments infrastructure company...]                  |
+------------------------------------------------------------------+
|                    [Confirm Analysis]    [Re-analyze]            |
+------------------------------------------------------------------+
```

### Field details

**Role Archetype dropdown:** Engineering, Product, Data, Design, Operations, Leadership, Other

**Seniority dropdown:** Junior, Mid-level, Senior, Staff, Principal, Director, VP, C-level

**Must-Haves:** Editable tag list. Each tag has:
- A checkbox (checked = verified, unchecked = unconfirmed)
- The tag text
- An X to remove
- "+ Add" button opens a small inline text input

**Nice-to-Haves:** Same pattern as Must-Haves but without checkboxes

**Keywords:** Chip/tag input. Click [+] to type and add a new keyword. Click a chip to remove it.

**Rubric Weights sliders:**
- 4 sliders, each 0.0–1.0
- The four values must sum to 1.0
- When user drags one slider, the others auto-adjust proportionally to maintain the sum
- Show the numeric value next to each slider (e.g., "0.40")
- If the sum drifts from 1.0 (edge case), show a small red warning: "Weights must sum to 1.0" and disable [Confirm Analysis]

**Company Context:** Editable textarea, 3 rows

**Mock data to pre-populate Gate A** (use this static data, don't leave fields empty):
```
role_archetype: "Engineering"
seniority: "Senior"
must_haves: ["Python", "Distributed systems", "AWS"]
  - Python: checked
  - Distributed systems: checked
  - AWS: unchecked
nice_to_haves: ["Go", "Kubernetes", "Terraform"]
keywords: ["python", "distributed systems", "backend", "api design", "cloud infrastructure"]
rubric_weights: { keyword_coverage: 0.40, domain_fit: 0.30, impact: 0.20, leadership: 0.10 }
company_context: "Stripe is a global payments infrastructure company. Strong emphasis on reliability, distributed systems, and engineering excellence."
```

### [Confirm Analysis] button behavior

1. Button shows "Confirming..." for 1 second
2. The section collapses to a summary state showing:
   ```
   JD Analysis (Gate A)   ✓ Confirmed          [Edit]
   Engineering · Senior · 3 must-haves · 5 keywords
   ```
3. Gate B section becomes active (no longer grayed out): shows "Ready to generate" with a [Generate] button

### [Re-analyze] button

Resets Gate A to the "Analyzing..." spinner state, then re-shows the populated UI after 2 seconds (simulating a fresh LLM call returning slightly different results — you can vary one field slightly).

### [Edit] button (in confirmed summary)

Re-expands the full Gate A review UI with all values intact for editing.

---

## Part 3: Atoms — Review Queue verification

Show the Review Queue sub-tab with one pending atom card. This was not visible in the previous screenshots.

### Review Queue card layout

```
+----------------------------------------------------------+
| PENDING REVIEW                           1 of 3 pending  |
| Type: achievement · Strength: 0.92                       |
|                                                          |
| "Led migration of 3 legacy systems to microservices      |
|  architecture, reducing deployment time by 60%"          |
|                                                          |
| Source: resume_v3.pdf                                    |
| Role: Acme Corp, Senior Engineer (2022–2024)             |
|                                                          |
| [Accept]  [Edit]  [Reject]  [Skip]                      |
+----------------------------------------------------------+
```

### Button behaviors

**[Accept]:** Card slides left and fades out (200ms). "1 of 3 pending" becomes "1 of 2 pending". A brief green flash before exit.

**[Reject]:** Card scales down and fades out (150ms) with a brief red tint. Counter decrements.

**[Edit]:** The atom text becomes an editable textarea inline. An [Accept Edit] button appears. Clicking [Accept Edit] accepts with the new text.

**[Skip]:** Card slides to the right briefly, then a new card slides in from the right (simulating moving to next atom). Counter stays the same.

---

## Part 4: Dashboard — Filter verification

Verify that the Application Search filters are working. If they are not yet interactive, make them work now:

- Typing in Company input filters rows in real time (case-insensitive substring)
- Typing in Role input filters rows in real time
- Status dropdown filters by exact status match; "All" shows all
- Filters combine — all active filters apply simultaneously
- No matching rows: show "No applications match your filters." in the table body

---

## Acceptance Criteria

1. Settings has a new "Intelligence Provider" section with Provider dropdown, Model dropdown, Extended Thinking toggle (disabled for non-Opus models), and Max Tokens input
2. Selecting Opus model enables the Extended Thinking toggle; selecting Sonnet/Haiku disables it
3. Changing any Intelligence Provider value reveals a [Save Changes] button
4. Save Changes shows loading → confirmed animation
5. Pipeline Gate A [Analyze] button triggers 2.5s loading state then reveals the full review UI with pre-populated mock data
6. Rubric sliders show numeric values and sum validation
7. [Confirm Analysis] collapses Gate A to summary and activates Gate B
8. [Edit] re-expands Gate A
9. Atoms Review Queue shows one card with Accept/Reject/Edit/Skip buttons that all have working animations
10. Dashboard Application Search filters rows in real time
