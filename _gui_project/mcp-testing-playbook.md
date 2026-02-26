# MCP Browser Testing Playbook — GAS Prototype

Learned and verified in Round 4 (2026-02-25). Use this as the reference for every future testing session.

---

## Architecture to understand first

The GAS app has two nested browsing contexts:

```
Chrome tab (aistudio.google.com)
└── <iframe> (ais-dev-rbsp4hmb72dn77tdgaljuz-40783952451.us-east1.run.app)
    └── The actual Carer Pro React app lives here
```

**Critical:** `list_pages` only shows the outer GAS page — the inner iframe is invisible at the page level. But the chrome-devtools MCP can reach into it via the accessibility tree. Every element in the iframe has a uid prefix that is NOT `1_`. The outer GAS page uses `1_*`. Iframe elements use other prefixes (`4_*`, `11_*`, `12_*`, etc.) that vary per session and reload.

---

## Step 1 — Connect to the right Chrome instance

The browser must already be running and attached via `mcp-run`. Use the direct-attach path (Path B):

```bash
mcp-run sync-mcp --browser-url http://localhost:9222
```

Then tell the user to run `/mcp` in Claude Code to reconnect the live MCP connection. Verify with:

```
mcp__chrome-devtools__list_pages
```

You should see exactly one page — the GAS URL:
```
https://aistudio.google.com/apps/ecdb1f9a-b83f-4e30-8522-647592b37131?showPreview=true&...
```

If `list_pages` returns nothing or errors, the MCP connection is stale. Tell the user to run `/mcp` again. Never retry the same MCP call blindly — wait for reconnect first.

**Fullscreen mode** (eliminates GAS chrome UI from screenshots, easier to read):

After connecting, find the fullscreen button in the a11y tree and click it. Look for a button near `uid=1_8XX` in the first snapshot. Once in fullscreen, the GAS side panel disappears and the entire viewport is the Carer Pro app.

---

## Step 2 — The snapshot workflow (do this before every interaction)

**Always take a snapshot before interacting.** Snapshots give you uid values needed for all tool calls. Screenshots verify visual state but don't give you uids.

### Take a named snapshot (saves to file for grepping):

```
mcp__chrome-devtools__take_snapshot   filePath: /tmp/snap_<context>.json
```

### Find the uid you need:

```bash
# Search for a button or element by visible text
grep -n "button.*Analyze\|Analyze.*button" /tmp/snap_<context>.json

# Find all iframe elements (non-1_ prefix)
grep -n "uid=[0-9]\+_[0-9]\+" /tmp/snap_<context>.json | grep -v "uid=1_"

# Find comboboxes / selects
grep -n "combobox" /tmp/snap_<context>.json

# Find elements by label text
grep -n "Extended Thinking\|Gate A\|Confirm" /tmp/snap_<context>.json
```

### Understand uid prefix patterns:

| Prefix | Meaning |
|--------|---------|
| `1_*` | Outer GAS page (aistudio.google.com) — GAS chrome UI, instructions pane, history |
| `4_*`, `11_*`, `12_*`, `13_*`, `15_*`... | Inner iframe (Carer Pro app) — changes per session reload |

The iframe prefix number is not predictable across sessions. Always grep the fresh snapshot instead of hardcoding uids. The number after the underscore (the element ID) is stable within a session.

---

## Step 3 — Interaction patterns by element type

### Standard buttons — use `click`

```
mcp__chrome-devtools__click   uid: <uid>
```

Works reliably for React `<button>` elements. The click fires in the iframe context. Always take a screenshot after to verify the result.

### Native `<select>` dropdowns — use `evaluate_script` with uid arg

**Do NOT use `click` on a combobox to try to open its dropdown.** Native selects render OS-level popups that don't appear in screenshots or the accessibility tree. The visual dropdown will never show.

Instead, change the value programmatically:

```
mcp__chrome-devtools__evaluate_script
  function: |
    (el) => {
      const setter = Object.getOwnPropertyDescriptor(
        window.HTMLSelectElement.prototype, 'value'
      ).set;
      setter.call(el, 'claude-opus-4-6');
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return el.value;
    }
  args: [{"uid": "<combobox_uid>"}]
```

The `args: [{"uid": "..."}]` pattern passes the actual DOM element as the first argument to your function. This works across the iframe boundary — the MCP resolves the uid to the real element in the correct frame context. The returned value confirms the change took effect.

### Toggles / switches — use `click`

React toggle buttons respond to `click` correctly. If a toggle appears "disabled" in a screenshot (gray), always check the snapshot — look for `disabled` in the accessibility tree entry. A toggle can be enabled-but-off (gray, clickable) vs disabled (gray, not clickable). Only the a11y tree tells you which.

```
# A11y tree comparison:
uid=4_43 button disableable disabled    ← truly disabled, click will fail
uid=4_43 button                         ← enabled (even if gray visually), click works
```

### Text inputs / textareas — use `fill`

```
mcp__chrome-devtools__fill   uid: <uid>   value: "text to type"
```

### Keyboard events — do NOT use for iframe interactions

`press_key` sends events to the top-level page (aistudio.google.com), not the iframe. Arrow keys, Enter, Space sent via `press_key` will NOT affect focused elements inside the iframe. Use `click` or `evaluate_script` instead.

### Scrolling to bring an element into view

```
mcp__chrome-devtools__evaluate_script
  function: "(el) => { el.scrollIntoView({behavior: 'instant', block: 'center'}); return 'ok'; }"
  args: [{"uid": "<target_uid>"}]
```

Then take a screenshot to confirm the element is visible before clicking.

---

## Step 4 — Verifying results

Always verify with a screenshot after every interaction:

```
mcp__chrome-devtools__take_screenshot
```

For state changes that involve animations (loading → done, button disappear, counter update):
- Take screenshot immediately after click — you'll likely catch the intermediate state
- If the animation is too fast, the screenshot shows the end state — that's fine, verify the outcome is correct
- For counter changes (e.g., "1 of 3 pending" → "1 of 2 pending"), a single screenshot after the action is sufficient

For complex state changes (modal opened, gate expanded, section appeared), take a fresh snapshot after the screenshot to get new uids for any new elements.

---

## Step 5 — Handling large snapshots

Snapshots for the GAS page are large (~50-60KB) because they include the GAS instructions pane, history, and the full app tree. Never read them inline — always save to file and grep.

```bash
# Targeted grep patterns that work well:
grep -n "button \"Accept\|button \"Reject\|button \"Edit" /tmp/snap.json
grep -n "uid=.*combobox" /tmp/snap.json
grep -n "Confirm\|Gate.*B\|coverage" /tmp/snap.json -A 1
grep -n "uid=4_\|uid=11_\|uid=12_\|uid=13_" /tmp/snap.json | head -40
```

The app content (iframe elements) typically starts around line 900+ in the snapshot file.

---

## Step 6 — Navigating between tabs

The sidebar navigation links are in the outer GAS page (`1_*` prefix) but they work correctly because GAS's fullscreen mode passes clicks through to the iframe routing. Find them with:

```bash
grep -n "link.*Dashboard\|link.*Pipeline\|link.*Atoms\|link.*Settings" /tmp/snap.json
```

Expected pattern:
```
uid=1_8XX link "Pipeline" url="https://ais-dev-rbsp4hmb72dn77tdgaljuz-...run.app/pipeline"
```

Click the `1_*` link uid — it navigates the iframe to the correct route.

---

## Common pitfalls

| Problem | What happened | Fix |
|---------|--------------|-----|
| `press_key` does nothing | Key events go to outer GAS page, not iframe | Use `click` or `evaluate_script` with uid arg |
| `click` on combobox uid times out | Native `<select>` opens OS popup, not accessible | Use `evaluate_script` with `HTMLSelectElement.prototype.value` setter |
| Clicking option uid times out | Options inside closed native select aren't interactive | Open select first (via evaluate_script), or set value directly |
| Snapshot too large | GAS instructions pane adds ~40KB | Save to `/tmp/` file, grep for what you need |
| Can't find element | Looking for it in outer 1_* space | It's in the iframe — look for non-1_ prefixes |
| Element appears disabled visually | Visual gray ≠ technically disabled | Check a11y tree: `disabled` attr present? If not, it's enabled-but-off |
| evaluate_script runs in wrong context | No uid arg → runs in aistudio.google.com | Always pass `args: [{"uid": "..."}]` for iframe elements |
| MCP connection stale | chrome-devtools proxy pointing to old CDP port | Tell user to run `/mcp` to reconnect |
| App iframe a11y tree empty | `fullscreenApplet=true` in GAS URL collapses iframe children | `navigate_page` back to base GAS URL (without fullscreen param) |
| Dashboard stuck in skeleton | Fetch stalled after reset or GAS error | Click "Reload the app" in GAS chrome, then navigate to Dashboard |
| GAS shows "Request timed out" | GAS assistant process timed out (app code unaffected) | Click "Reload the app" button — app recovers, no code change needed |

---

## Step 5.5 — Structured assertions with data-testid

Once GAS has been updated with `data-testid` attributes (see `gas_testability_brief.md`), prefer structured assertions over screenshot-reading. These return machine-readable values instead of relying on visual interpretation.

### Query all testids present in the document

```
mcp__chrome-devtools__evaluate_script
  function: |
    (el) => {
      const doc = el.ownerDocument;
      const result = {};
      doc.querySelectorAll('[data-testid]').forEach(node => {
        result[node.dataset.testid] = node.tagName.toLowerCase();
      });
      return result;
    }
  args: [{"uid": "<any-iframe-uid>"}]
```

Returns a map of `testid → tag name`. Use to confirm attributes landed in a GAS deploy.

### Assert a specific element's presence and state

```
mcp__chrome-devtools__evaluate_script
  function: |
    (el) => {
      const doc = el.ownerDocument;
      const gate = doc.querySelector('[data-testid="gate-a"]');
      if (!gate) return { found: false };
      return {
        found: true,
        state: gate.dataset.state,
        disabled: gate.hasAttribute('disabled'),
      };
    }
  args: [{"uid": "<any-iframe-uid>"}]
```

### Wait for a data-state transition before continuing

Use `wait_for` with a CSS attribute selector instead of a fixed sleep:

```
mcp__chrome-devtools__wait_for
  uid: <any-iframe-uid>
  selector: '[data-testid="gate-a"][data-state="populated"]'
  timeout: 5000
```

This blocks until Gate A reaches the `populated` state. Combine with `click` on the Analyze button to write reliable gate-flow assertions without arbitrary sleep durations.

Example gate-flow assertion sequence:
```
1. evaluate_script → confirm gate-a data-state="locked"
2. click uid=<gate-a-analyze>
3. wait_for selector='[data-testid="gate-a"][data-state="populated"]' timeout=5000
4. evaluate_script → read window.__appState.gateAState  (should be "populated")
5. take_screenshot → visual confirmation
```

---

## Step 5.6 — Reading app state via window.__appState

Once GAS exposes `window.__appState` (Prompt 3 in `gas_testability_brief.md`), use this pattern to read all key state in one call:

```
mcp__chrome-devtools__evaluate_script
  function: "(el) => el.ownerDocument.defaultView.__appState"
  args: [{"uid": "<any-iframe-uid>"}]
```

Returns a snapshot like:
```json
{
  "selectedModel": "claude-sonnet-4-6",
  "extendedThinking": false,
  "selectedApplicationId": "app_001",
  "gateAState": "populated",
  "gateBState": "locked",
  "gateCState": "locked",
  "statusBadge": "captured",
  "pendingCount": 3
}
```

Use this instead of screenshot-reading to assert state at each AC checkpoint. `__appState` updates reactively on every state change — no extra wait needed after a `click` resolves.

**If `__appState` is undefined:** GAS hasn't deployed Prompt 3 yet, or the page hasn't finished loading. Take a screenshot first to confirm the app is rendered, then retry.

---

## Session startup checklist

### Prerequisites (once per session)

1. `mcp-run sync-mcp --browser-url http://localhost:9222`
2. User runs `/mcp` in Claude Code
3. `list_pages` → confirm GAS URL appears
4. `take_snapshot` → save to `/tmp/snap_init.json`, find fullscreen button uid → click
5. `take_screenshot` → confirm app is visible

### Per-run steps (repeat before each test run)

**Step 1 — Reset to clean state**

```
mcp__chrome-devtools__evaluate_script
  function: |
    (el) => {
      const win = el.ownerDocument.defaultView;
      win.location.href = win.location.origin + '/?reset=true';
      return 'navigating';
    }
  args: [{"uid": "<any-iframe-uid>"}]
```

Wait ~2s, then verify:

```
mcp__chrome-devtools__evaluate_script
  function: "(el) => el.ownerDocument.defaultView.__appState"
  args: [{"uid": "<any-iframe-uid>"}]
```

Expected: `gateAState: "locked"`, `gateBState: "locked"`, `gateCState: "locked"`, `pendingCount: 3`, `selectedModel: "claude-sonnet-4-6"`, `extendedThinking: false`.

**Step 2 — Navigate to the tab under test**

**Step 3 — Begin testing from the first AC**

---

## GAS app constants (this session)

```
App URL:       https://aistudio.google.com/apps/ecdb1f9a-b83f-4e30-8522-647592b37131?showPreview=true&showAssistant=true
App iframe:    https://ais-dev-rbsp4hmb72dn77tdgaljuz-40783952451.us-east1.run.app
Chrome CDP:    http://localhost:9222
```
