# Round 5 — 2026-02-25

## Objective

Pipeline Gate B (Atom Selection) full UI + Gate C (Generation Review + Lint dashboard + document previews) + Dashboard Needs Attention action flows.

## Testing Method

Live MCP browser automation. All state assertions via `evaluate_script` + `data-state` attribute reads + `window.__appState` — no screenshot-reading for AC verification. Full gate flow driven programmatically: Analyze → Confirm → Generate → Confirm Selection → Render PDFs.

## Acceptance Criteria Results

| # | Criteria | Result | Notes |
|---|----------|--------|-------|
| 1 | Gate B [Generate] triggers 2s loading then reveals ranked atom table with coverage indicator | ✅ PASS | `gateBState` transitions: `ready` → `generating` → `populated` |
| 2 | Atom table shows rank, score, type badge (correct colors), truncated text, working checkboxes | ✅ PASS | 6 visible atoms with scores 0.94–0.74, type badges, truncated text |
| 3 | Coverage indicator shows must-have ✓/✗ and updates when atoms unchecked | ✅ PASS | Python ✓ Distributed Systems ✓ AWS ✗ confirmed in a11y tree |
| 4 | [Confirm Selection] collapses Gate B to summary ("12 atoms · 3/3 must-haves"), advances stepper, activates Gate C | ✅ PASS | `gateBState = "confirmed"`, `gateCState` auto-transitions to `"generating"` then `"populated"` |
| 5 | Gate C shows LINT: PASS badge with 4 passing metric bars (KW 78%, Quant 62%, Grade 11.2, Length 1 page) | ✅ PASS | All 4 metrics present with correct values and thresholds |
| 6 | Document preview panels show resume + cover letter content with bottom fade | ✅ PASS | ALBERTO BECERRA resume + Dear Hiring Team cover letter confirmed in a11y tree |
| 7 | [Render PDFs] triggers animation then updates status badge from "captured" to "drafted" | ✅ PASS | `__appState.statusBadge = "drafted"`, `gateCState = "rendered"` |
| 8 | [Edit] on Gate B summary re-expands atom table | ✅ PASS | `data-state` on `[data-testid="gate-b"]` flips back to `"populated"` |
| 9 | Dashboard [Analyze Now] → loading → done → card fades out → toast appears | ✅ PASS | Stripe card removed, toast text confirmed, remaining count = 2 |
| 10 | Dashboard [Review Draft] / [Prepare] navigates to Pipeline with correct app selected | ✅ PASS | `location.pathname === "/pipeline"` confirmed after click |

**Score: 10/10 ACs pass.**

## Minor Issues (non-blocking)

1. **`data-testid="needs-attention-navigate"` missing** on [Review Draft] and [Prepare] buttons in Dashboard Needs Attention. Buttons work correctly but aren't queryable by testid. Fix prompt issued.

## Testing Infrastructure Notes

### GAS `fullscreenApplet=true` breaks a11y tree

When fullscreen mode is activated in GAS, `fullscreenApplet=true` is appended to the GAS URL. This collapses the app iframe's children in the a11y tree — `take_snapshot` only shows the iframe root node with no children, making all uid-based interactions impossible.

**Fix:** navigate_page back to the base GAS URL:
```
mcp__chrome-devtools__navigate_page
  type: url
  url: https://aistudio.google.com/apps/ecdb1f9a-b83f-4e30-8522-647592b37131?showPreview=true&showAssistant=true
```

Add to per-session startup: confirm `fullscreenApplet=true` is NOT in the URL before beginning.

### Dashboard skeleton loading after reset

After `?reset=true` navigation, the Dashboard fetches from `/api/v1/dashboard`. If the GAS preview is in a bad state (e.g., after a GAS error/timeout during generation), the fetch may stall in skeleton state. Fix: click "Reload the app" button in GAS chrome, then navigate to Dashboard manually.

### GAS error recovery

If GAS shows "The request timed out. Please try again" in the assistant panel, use `uid=*_* button "Reload the app"` to recover. The app code is unaffected — only the GAS assistant process timed out.

## Preserve

- [x] Gate A state machine (unchanged)
- [x] Gate B state machine: `locked` → `ready` → `generating` → `populated` → `confirmed`
- [x] Gate C state machine: `locked` → `generating` → `populated` → `rendered`
- [x] `data-testid` + `data-state` attributes on all gate containers
- [x] `window.__appState` reactive snapshot
- [x] `?reset=true` URL param reset
- [x] Status badge "captured" → "drafted" flip on Render PDFs
- [x] Status stepper advancement (Captured → Analyzed → Drafted)

## Status

Round 5: COMPLETE. All 10 ACs pass. Pending minor fix: `data-testid="needs-attention-navigate"` on Dashboard action buttons.

---

## GAS ↔ CSP Codebase Delta

Differences identified between the GAS prototype and the real CSP codebase. These will need to be resolved during extraction (Phase 4.5 / 5 integration work).

### 1. Gate state tracking — not in CSP yet

**GAS:** `gateAState`, `gateBState`, `gateCState` are local React state per application.

**CSP:** No equivalent. This belongs to Phase 4.5 Module Q (Intelligent Composition). The real backend will need a per-application pipeline state table (or derived from `application_status_history`).

**Impact:** The entire gate-based UI is frontend-only until Phase 4.5 wires it to the backend.

---

### 2. Gate B atom shape — `covers` field doesn't exist in CSP

**GAS:** Each atom has a `covers: string[]` field (e.g., `['python', 'distributed systems']`) used to compute must-have coverage.

**CSP:** `atoms` table has no `covers` field. Must-have coverage matching would need to come from the retriever (Module G) computing keyword overlap at retrieval time.

**Impact:** Must-have coverage UI (✓/✗ per must-have) requires either:
- Retriever annotating each returned atom with which JD keywords it covers, or
- A lightweight keyword-match pass in the composition layer

---

### 3. Lint score schema — dynamic keys vs hardcoded UI labels

**GAS:** 4 hardcoded metrics: Keyword Coverage (%), Quantification (%), Readability Grade (float), Resume Length (page count). UI labels are static.

**CSP:** `lint_scores: dict[str, Any]` and `lint_threshold_results: dict[str, Any]` — dynamic keys from the linter. Actual key names depend on `pipeline/linter.py` output.

**Impact:** GUI will need a mapping from CSP linter key names → display labels + threshold values. Verify actual CSP linter output keys before building the lint dashboard component.

---

### 4. Status badge vs application_status_history

**GAS:** `statusBadge` is a simple string (`"captured"` → `"drafted"`) stored in local React state, flipped by clicking Render PDFs.

**CSP:** Status is stored in `application_status_history` with full audit trail. Status updates via `POST /applications/{id}/status`. The current status is derived from the latest history record.

**Impact:** Real GUI must call `POST /applications/{id}/status` after Render PDFs completes — not just update local state. Status badge must read from the API, not local state.

---

### 5. intermediate_state_applications — reason field alignment needed

**GAS `server.ts`:** `{ application_id, company, job_title, status, reason }` where `reason` is a human-readable string like `"captured 2h ago"`.

**CSP `models.py`:** `intermediate_state_applications: list[dict[str, Any]]` — no fixed schema. The `reason` field may not exist or may have different content.

**Impact:** Dashboard Needs Attention UI currently renders `app.reason` as a subtitle. Verify what CSP's real `/api/v1/dashboard` response puts in each item. May need to format from `captured_at` timestamp client-side.

---

### 6. Intelligence Provider / Settings — Phase 4.5 (Module S), not implemented yet

**GAS:** `selectedModel` (claude-sonnet-4-6 / claude-opus-4-6 / claude-haiku-4-5), `extendedThinking` (bool), saved via [Save Changes].

**CSP:** Phase 4.5 Module S (Intelligence Provider Framework) — planned but not implemented. No API endpoint or DB table for provider configuration exists yet.

**Impact:** Settings view is presentational-only until Module S lands. No integration work needed now.

---

### 7. Atom type naming — aligned ✓

**GAS:** `'achievement'`, `'skill_evidence'`, `'project'`, `'leadership'`, `'responsibility'`, `'process_system_design'`

**CSP `atom_type.py`:** `ACHIEVEMENT`, `PROJECT`, `RESPONSIBILITY`, `LEADERSHIP`, `SKILL_EVIDENCE`, `PROCESS_SYSTEM_DESIGN` (string values match GAS exactly).

**Impact:** No mismatch. Type badge color mapping can be used as-is.

---

### 8. Gate B retrieval — hardcoded mock vs real retriever

**GAS:** 12 hardcoded atoms per application, always the same Stripe mock data regardless of selected application.

**CSP:** Real retrieval via Module G (Hybrid Retrieval) — returns ranked atoms scored against the JD. Score, type, and text will all be real data.

**Impact:** Gate B UI is extraction-ready structurally. The atom data shape (`{ score, type, text }`) matches. The `covers` field (delta #2 above) is the main gap.
