# GAS Testability Brief

Send these prompts to GAS **one at a time**, in order. After each prompt:
1. View the changed source file in the GAS code panel → confirm attribute exists in code
2. Run the verify snippet (below each prompt) via `evaluate_script`
3. Only proceed to the next prompt after verification passes

---

## Prompt 1 — data-testid attributes

> Add data-testid attributes to the following interactive elements. Do not change any visual styling, logic, or behavior — only add the attribute to existing elements.
>
> Pipeline view:
> - Gate A section container:          data-testid="gate-a"
> - Gate A [Analyze] button:           data-testid="gate-a-analyze"
> - Gate A [Confirm Analysis] button:  data-testid="gate-a-confirm"
> - Gate A [Re-analyze] button:        data-testid="gate-a-reanalyze"
> - Gate A [Edit] button (summary):    data-testid="gate-a-edit"
> - Gate B section container:          data-testid="gate-b"
> - Gate B [Generate] button:          data-testid="gate-b-generate"
> - Gate B [Confirm Selection] button: data-testid="gate-b-confirm"
> - Gate B [Reset] button:             data-testid="gate-b-reset"
> - Gate C section container:          data-testid="gate-c"
> - Gate C [Render PDFs] button:       data-testid="gate-c-render"
>
> Settings view:
> - Model `<select>`:                  data-testid="model-select"
> - Extended Thinking toggle:          data-testid="extended-thinking-toggle"
> - [Save Changes] button:             data-testid="settings-save"
>
> Atoms > Review Queue:
> - Review Queue card container:       data-testid="review-queue-card"
> - [Accept] button:                   data-testid="atom-accept"
> - [Reject] button:                   data-testid="atom-reject"
> - [Edit] button:                     data-testid="atom-edit"
> - [Skip] button:                     data-testid="atom-skip"
> - Pending counter text:              data-testid="pending-counter"
>
> Dashboard:
> - [Analyze Now] button(s):           data-testid="needs-attention-analyze"
> - [Review Draft] / [Prepare] buttons: data-testid="needs-attention-navigate"

### Verify after Prompt 1

Navigate to the Pipeline view, then run:

```js
// Pass any known iframe element uid (pick any non-1_ uid from a snapshot)
(el) => {
  const doc = el.ownerDocument;
  const result = {};
  doc.querySelectorAll('[data-testid]').forEach(node => {
    result[node.dataset.testid] = node.tagName.toLowerCase();
  });
  return result;
}
```

Expected: an object like `{ "gate-a": "section", "gate-a-analyze": "button", ... }`.
If the object is empty or missing most keys, GAS didn't apply the changes — re-send the prompt.

---

## Prompt 2 — data-state on gate containers

> Add a data-state attribute to each gate section container in the Pipeline view. The value should reflect the current state of that section and update in real time as the user interacts.
>
> Gate A (data-testid="gate-a") possible states:
> - "locked"     — before Analyze is clicked (shows lock icon + Analyze button)
> - "analyzing"  — during the 2.5s loading simulation
> - "populated"  — full review UI is shown (role/seniority/must-haves/sliders)
> - "confirmed"  — collapsed to summary with Edit button
>
> Gate B (data-testid="gate-b") possible states:
> - "locked"     — before Gate A is confirmed
> - "ready"      — Gate A confirmed, Generate button visible
> - "generating" — during the 2s loading simulation
> - "populated"  — ranked atom table is shown
> - "confirmed"  — collapsed to summary
>
> Gate C (data-testid="gate-c") possible states:
> - "locked"     — before Gate B is confirmed
> - "generating" — composition simulation running
> - "populated"  — lint + preview shown
> - "rendered"   — after Render PDFs completes
>
> Example (React):
> ```jsx
> <section data-testid="gate-a" data-state={gateAState}>
> ```

### Verify after Prompt 2

Navigate to the Pipeline view (fresh load), then run:

```js
(el) => {
  const doc = el.ownerDocument;
  return {
    gateA: doc.querySelector('[data-testid="gate-a"]')?.dataset.state,
    gateB: doc.querySelector('[data-testid="gate-b"]')?.dataset.state,
    gateC: doc.querySelector('[data-testid="gate-c"]')?.dataset.state,
  };
}
```

Expected on fresh load: `{ gateA: "locked", gateB: "locked", gateC: "locked" }`.

Then click [Analyze] and re-run: `gateA` should briefly show `"analyzing"`, then `"populated"`.

---

## Prompt 3 — window.__appState

> Expose a read-only snapshot of the relevant app state on `window.__appState`. Update it whenever state changes. This is for automated testing only — it has no visual effect.
>
> Add this to a top-level component (e.g., App.tsx or the Pipeline view component):
>
> ```js
> useEffect(() => {
>   window.__appState = {
>     // Settings
>     selectedModel: model,           // e.g. "claude-opus-4-6"
>     extendedThinking: extThinking,  // boolean
>
>     // Pipeline
>     selectedApplicationId: selectedApp?.id,
>     gateAState: gateAState,         // "locked" | "analyzing" | "populated" | "confirmed"
>     gateBState: gateBState,
>     gateCState: gateCState,
>     statusBadge: applicationStatus, // "captured" | "drafted" etc.
>
>     // Atoms
>     pendingCount: pendingAtoms.length,
>   };
> }, [model, extThinking, selectedApp, gateAState, gateBState, gateCState, applicationStatus, pendingAtoms]);
> ```

### Verify after Prompt 3

```js
(el) => el.ownerDocument.defaultView.__appState
```

Expected: an object like:
```json
{
  "selectedModel": "claude-sonnet-4-6",
  "extendedThinking": false,
  "gateAState": "locked",
  "gateBState": "locked",
  "gateCState": "locked",
  "pendingCount": 3
}
```

Then click [Analyze] on Gate A and re-run — `gateAState` should update to `"populated"`.
If `__appState` is still `undefined`, GAS didn't apply the change.

---

## Prompt 4 — ?reset URL parameter

> Add support for a `?reset=true` URL parameter that resets all mock/simulated state back to initial values. This is for automated testing — it lets test runs start from a clean state without manually refreshing and re-navigating.
>
> When `?reset=true` is in the URL:
> - Gate A returns to "locked" state (Analyze button, lock icon)
> - Gate B returns to "locked" state
> - Gate C returns to "locked" state
> - Settings returns to defaults (model: claude-sonnet-4-6, extThinking: off)
> - Atoms Review Queue resets to 3 pending items
> - Dashboard Needs Attention resets to 3 items
> - Status badge returns to "captured"
>
> Implementation hint: read the param in App.tsx or a top-level useEffect, dispatch a "RESET_ALL" action or call individual reset functions.
>
> The reset should happen once on mount when the param is present, then the URL can be changed to remove the param to allow normal navigation.

### Verify after Prompt 4

```js
// In evaluate_script — navigate to reset URL then read state
(el) => {
  const win = el.ownerDocument.defaultView;
  win.location.href = win.location.href.split('?')[0] + '?reset=true';
  return 'navigating';
}
```

After the page settles (~1s), read state:

```js
(el) => el.ownerDocument.defaultView.__appState
```

Expected: `gateAState: "locked"`, `pendingCount: 3`, `selectedModel: "claude-sonnet-4-6"`.

---

## Workflow summary

```
Send Prompt 1 → verify testids map populated → ✓
Send Prompt 2 → verify data-state="locked" on all gates at load → ✓
Send Prompt 3 → verify window.__appState populated → ✓
Send Prompt 4 → verify ?reset=true restores initial state → ✓
```

Once all four are verified, update `mcp-testing-playbook.md` startup checklist to include `?reset=true` navigation as step 1.
