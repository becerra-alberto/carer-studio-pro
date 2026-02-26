# CC Initial Response — Collaboration Setup

Date: 2026-02-24
Context: Response to `GUI_Collaboration_Initiative_(CC_↔_GAS)_—_Alignment_+_Integration_Plan_Request.md`

---

## 1. Collaboration Protocol (CC <> GAS via user)

### Artifact flow

| To GAS | To CC |
|--------|-------|
| Screenshots of CC-approved wireframes/specs | Screenshots of GAS output (every tab, every state) |
| Specific change requests (numbered, atomic) | Flow notes: "I asked GAS for X, it did Y" |
| Component contracts (props, states, data shapes) | "What to preserve" / "What to change" lists |
| CSP API response samples (real JSON from endpoints) | Questions about backend feasibility |

### Prompt framing rules

- **To GAS:** Always include the view name, the data contract it consumes, and the states it must handle (empty, loading, populated, error). GAS will fill visual gaps with invention if you don't constrain it.
- **To CC:** Always include what you asked GAS, what GAS did, and what you want me to evaluate. I'll assess against `gui_spec.md` alignment, implementation realism, and extractability.

### Change tracking

Use a simple changelog table per round:

```
| # | View | Requested | Implemented? | Verdict | Notes |
|---|------|-----------|-------------|---------|-------|
| 1 | Dashboard | Summary cards with status counts | Yes | Keep | Needs real data shapes |
| 2 | Dashboard | Needs Attention section | No | Pending | ... |
```

Keep in `rounds/round-{N}.md`. CC fills the verdict column.

### Source of truth

`gui_spec.md` remains canonical. GAS output is evaluated against it. Any spec changes we agree on get patched into `gui_spec.md` before the next round.

---

## 2. Integration Readiness Architecture

### Three-layer separation (enforce in every review)

| Layer | Owns | Extractable from GAS? |
|-------|------|----------------------|
| **Presentation** | Layout, colors, animations, typography | Yes — this is what GAS produces |
| **Behavioral logic** | State machines, form validation, gate flow sequencing, SSE event handling | Must be rewritten to CSP contracts |
| **Data** | API calls, response parsing, cache management | Must use CSP's real endpoints + TanStack Query |

### Practical implications

- GAS can prototype all visual structure and component hierarchy
- Any `fetch()` calls, state management, or business logic in GAS output are **throwaway**
- Don't invest in making data flow "right" in GAS — invest in well-defined CC contracts
- The extractable unit is: **component tree + CSS/Tailwind classes + layout structure**. Not the data flow.

### Integration seams CC should prepare (minimal, non-destructive)

1. **API response type definitions** — TypeScript interfaces matching every endpoint the GUI consumes. Becomes the contract GAS output must conform to.
2. **Mock data fixtures** — JSON files with realistic CSP data for every view state (empty, populated, error). GAS should render these, not invented data.
3. **Route shell** — The 5 view paths (`/pipeline`, `/atoms`, `/dashboard`, `/quality`, `/settings`) defined once.
4. **Component naming convention** — Agreed names so GAS output maps cleanly: `ApplicationCard`, `GateA`, `GateB`, `GateC`, `AtomReviewCard`, `SummaryCard`, etc.

---

## 3. CC Prep Tasks (now)

No CSP codebase changes. Files under `_gui_project/`:

| File | Purpose |
|------|---------|
| `contracts/api-types.ts` | TypeScript interfaces for all GUI-consumed endpoints |
| `contracts/view-states.md` | Every view x every state (empty/loading/populated/error) — what's shown |
| `fixtures/dashboard-populated.json` | Realistic mock data for Dashboard |
| `fixtures/dashboard-empty.json` | Empty state data |
| `rounds/round-1.md` | First round changelog |

---

## 4. Review Packet Template

```markdown
# Round {N} — {Date}

## Objective
What I asked GAS to do this round.

## Screenshots
(attached below or described)

## Preserve
- [ ] Item 1 (what's working well, don't touch)

## Change
- [ ] Item 1 — what's wrong + desired outcome

## Constraints
- Hard: (must not violate)
- Soft: (prefer but flexible)

## Open Questions
1. ...

## Acceptance Criteria
- [ ] Criterion 1

## CC Assessment (filled by CC)
### Spec Alignment: {score}/5
### Implementation Realism: {score}/5
### Extraction Readiness: {score}/5
### Issues Found:
### Recommendations:
```

---

## 5. Risk Register

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| **GAS invents UI patterns not in spec** (extra tabs, custom layouts, made-up data) | High | Medium | Every round, compare against `gui_spec.md`. Drift flagged immediately. |
| **Beautiful prototype, impossible to implement** (complex animations, non-standard interactions) | High | High | Assess every visual element for Tailwind + Framer Motion feasibility. Canvas/WebGL/custom painting gets cut. |
| **Hidden state logic baked into GAS HTML** (inline JS, hardcoded conditionals) | High | Medium | Presentation layer extractable. Logic layer rewritten. Accept this cost upfront. |
| **GAS uses non-CSP data shapes** (different field names, missing fields, invented metrics) | High | High | Feed GAS real mock fixtures from `_gui_project/fixtures/`. Don't let it invent data. |
| **Inconsistent components across rounds** (button styles change, cards redesigned between tabs) | Medium | High | Establish component inventory after Round 1. Lock shared components before iterating views. |
| **Spec drift without tracking** | Medium | High | Every accepted change patched into `gui_spec.md`. Changelog per round. |
| **Backend/API assumptions mismatch** | Medium | High | `api-types.ts` contract file is single source of truth for data shapes. |

---

## 6. Immediate Next Step Checklist

- [x] CC reads `gui_spec.md` + collaboration initiative brief
- [x] CC produces this structured response
- [ ] User shares Round 1 GAS screenshots (all tabs, all visible states)
- [ ] CC performs Round 1 assessment (spec alignment, issues, recommendations)
- [ ] Create `contracts/api-types.ts` with Dashboard endpoint types
- [ ] Create `fixtures/dashboard-populated.json` with realistic data
- [ ] Establish component inventory from GAS Round 1 output
- [ ] Identify spec deviations and classify as keep/change/discuss
