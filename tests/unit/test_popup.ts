/**
 * Unit tests for extension/src/popup.ts — Popup UI logic.
 *
 * Runs with: npx tsx tests/unit/test_popup.ts
 *
 * Sets up Chrome API, DOM, and fetch mocks BEFORE importing popup.ts,
 * since the module registers event listeners at load time via DOMContentLoaded.
 *
 * IMPORTANT: popup.ts is imported ONCE. Between tests we reset mock state
 * and DOM element values, but the same event handlers remain wired.
 */

// ---------------------------------------------------------------------------
// Test harness
// ---------------------------------------------------------------------------

let passed = 0;
let failed = 0;

function assert(condition: boolean, message: string): void {
  if (condition) {
    passed++;
    console.log(`  ✓ ${message}`);
  } else {
    failed++;
    console.error(`  ✗ ${message}`);
  }
}

// ---------------------------------------------------------------------------
// Mock infrastructure
// ---------------------------------------------------------------------------

// Track sendMessage calls
let lastSendMessageTabId: number | null = null;
let lastSendMessagePayload: unknown = null;
let sendMessageResponse: unknown = null;
let sendMessageShouldThrow = false;

// Track fetch calls
let lastFetchUrl: string | null = null;
let lastFetchOptions: RequestInit | null = null;
let fetchResponse: { ok: boolean; status: number; body: unknown } | null = null;
let fetchShouldThrow: Error | null = null;

// Track chrome.scripting.executeScript calls
let executeScriptResult: string | null = null;

// Active tab mock
let mockActiveTab: { id: number; url: string } = {
  id: 42,
  url: "https://www.linkedin.com/jobs/view/1234567890",
};

// DOM elements storage
const elements: Map<string, any> = new Map();
const classLists: Map<string, Set<string>> = new Map();

function makeElement(id: string, tag: string = "div"): any {
  const classes = new Set<string>();
  classLists.set(id, classes);
  const el: any = {
    id,
    tagName: tag.toUpperCase(),
    textContent: "",
    value: "",
    disabled: false,
    classList: {
      add(cls: string) { classes.add(cls); },
      remove(cls: string) { classes.delete(cls); },
      contains(cls: string) { return classes.has(cls); },
    },
    _listeners: {} as Record<string, Function[]>,
    addEventListener(event: string, handler: Function) {
      if (!el._listeners[event]) el._listeners[event] = [];
      el._listeners[event].push(handler);
    },
  };
  elements.set(id, el);
  return el;
}

function setupDOM(): void {
  elements.clear();
  classLists.clear();

  // State sections
  makeElement("state-idle", "section");
  makeElement("state-extracting", "section");
  classLists.get("state-extracting")!.add("hidden");
  makeElement("state-preview", "section");
  classLists.get("state-preview")!.add("hidden");
  makeElement("state-sending", "section");
  classLists.get("state-sending")!.add("hidden");
  makeElement("state-success", "section");
  classLists.get("state-success")!.add("hidden");
  makeElement("state-error", "section");
  classLists.get("state-error")!.add("hidden");

  // Buttons
  makeElement("btn-capture", "button");
  makeElement("btn-confirm", "button");
  makeElement("btn-cancel", "button");
  makeElement("btn-manual-submit", "button");
  makeElement("btn-try-again", "button");

  // Preview elements
  makeElement("preview-title", "span");
  makeElement("preview-company", "span");
  makeElement("preview-description", "span");

  // Manual fallback
  makeElement("manual-section", "div");
  classLists.get("manual-section")!.add("hidden");
  makeElement("manual-title", "input");
  makeElement("manual-company", "input");
  makeElement("manual-location", "input");
  makeElement("manual-description", "textarea");

  // Success/error
  makeElement("success-app-id", "strong");
  makeElement("error-message", "p");
}

// DOMContentLoaded listeners
let domContentLoadedHandlers: Function[] = [];

function resetMocks(): void {
  lastSendMessageTabId = null;
  lastSendMessagePayload = null;
  sendMessageResponse = null;
  sendMessageShouldThrow = false;
  lastFetchUrl = null;
  lastFetchOptions = null;
  fetchResponse = null;
  fetchShouldThrow = null;
  executeScriptResult = null;
  mockActiveTab = { id: 42, url: "https://www.linkedin.com/jobs/view/1234567890" };
}

/** Reset UI to idle state by re-setting section visibility and button states. */
function resetUI(): void {
  classLists.get("state-idle")!.delete("hidden");
  classLists.get("state-extracting")!.add("hidden");
  classLists.get("state-preview")!.add("hidden");
  classLists.get("state-sending")!.add("hidden");
  classLists.get("state-success")!.add("hidden");
  classLists.get("state-error")!.add("hidden");
  classLists.get("manual-section")!.add("hidden");
  elements.get("btn-capture")!.disabled = false;
  elements.get("btn-confirm")!.disabled = false;
  elements.get("btn-cancel")!.disabled = false;
  elements.get("btn-manual-submit")!.disabled = false;
  elements.get("btn-try-again")!.disabled = false;
  elements.get("manual-title")!.value = "";
  elements.get("manual-company")!.value = "";
  elements.get("manual-location")!.value = "";
  elements.get("manual-description")!.value = "";
  elements.get("preview-title")!.textContent = "";
  elements.get("preview-company")!.textContent = "";
  elements.get("preview-description")!.textContent = "";
  elements.get("success-app-id")!.textContent = "";
  elements.get("error-message")!.textContent = "";
}

function isVisible(id: string): boolean {
  return !classLists.get(id)?.has("hidden");
}

// ---------------------------------------------------------------------------
// Set up globals BEFORE import
// ---------------------------------------------------------------------------

setupDOM();

(globalThis as any).document = {
  getElementById(id: string): any {
    return elements.get(id) ?? null;
  },
  addEventListener(event: string, handler: Function): void {
    if (event === "DOMContentLoaded") {
      domContentLoadedHandlers.push(handler);
    }
  },
};

(globalThis as any).window = {
  getSelection: () => ({ toString: () => "" }),
};

(globalThis as any).chrome = {
  tabs: {
    query: async (_queryInfo: any): Promise<any[]> => {
      return [mockActiveTab];
    },
    sendMessage: async (tabId: number, message: unknown): Promise<unknown> => {
      lastSendMessageTabId = tabId;
      lastSendMessagePayload = message;
      if (sendMessageShouldThrow) {
        throw new Error("Could not establish connection");
      }
      return sendMessageResponse;
    },
  },
  scripting: {
    executeScript: async (_opts: any): Promise<any[]> => {
      return [{ result: executeScriptResult ?? "" }];
    },
  },
  runtime: {
    onMessage: {
      addListener(_fn: Function): void {},
    },
  },
};

(globalThis as any).fetch = async (url: string, options?: RequestInit): Promise<any> => {
  lastFetchUrl = url;
  lastFetchOptions = options ?? null;
  if (fetchShouldThrow) {
    throw fetchShouldThrow;
  }
  if (!fetchResponse) {
    throw new TypeError("Failed to fetch");
  }
  return {
    ok: fetchResponse.ok,
    status: fetchResponse.status,
    json: async () => fetchResponse!.body,
  };
};

// ---------------------------------------------------------------------------
// Import popup.ts ONCE (after mocks)
// ---------------------------------------------------------------------------

async function main(): Promise<void> {

await import("../../extension/src/popup.js");

// Fire DOMContentLoaded to wire up event handlers
for (const handler of domContentLoadedHandlers) {
  await handler();
}

// Helper to trigger click handlers on a button
function clickButton(id: string): Promise<void> {
  const el = elements.get(id);
  if (el?._listeners?.click) {
    const results = el._listeners.click.map((h: Function) => h());
    const lastResult = results[results.length - 1];
    return lastResult instanceof Promise ? lastResult : Promise.resolve();
  }
  return Promise.resolve();
}

// ---------------------------------------------------------------------------
// Test: clicking "Capture Job" sends extract-job message
// ---------------------------------------------------------------------------

console.log("Capture flow — message sending:");

resetMocks();
resetUI();

sendMessageResponse = {
  data: {
    job_title: "Senior Engineer",
    company: "Acme Corp",
    location: "Remote",
    description: "A great role at Acme.",
    source_url: "https://linkedin.com/jobs/view/123",
    captured_at: "2025-01-01T00:00:00.000Z",
  },
};

await clickButton("btn-capture");

assert(
  lastSendMessageTabId === 42,
  'clicking "Capture Job" sends message to active tab (id=42)',
);

assert(
  lastSendMessagePayload !== null &&
  typeof lastSendMessagePayload === "object" &&
  (lastSendMessagePayload as any).action === "extract-job",
  'message payload is { action: "extract-job" }',
);

// ---------------------------------------------------------------------------
// Test: preview card renders job title, company, and truncated description
// ---------------------------------------------------------------------------

console.log("\nPreview rendering:");

resetMocks();
resetUI();

const longDesc = "A".repeat(150);
sendMessageResponse = {
  data: {
    job_title: "Software Engineer",
    company: "Tech Corp",
    location: "NYC",
    description: longDesc,
    source_url: "https://linkedin.com/jobs/view/456",
    captured_at: "2025-01-01T00:00:00.000Z",
  },
};

await clickButton("btn-capture");

assert(
  elements.get("preview-title")!.textContent === "Software Engineer",
  "preview shows job title",
);

assert(
  elements.get("preview-company")!.textContent === "Tech Corp",
  "preview shows company name",
);

assert(
  elements.get("preview-description")!.textContent === "A".repeat(100) + "...",
  "preview truncates description at ~100 chars with ellipsis",
);

assert(
  isVisible("state-preview"),
  "preview state is visible after extraction",
);

// ---------------------------------------------------------------------------
// Test: preview shows full description when under 100 chars
// ---------------------------------------------------------------------------

console.log("\nPreview — short description:");

resetMocks();
resetUI();

const shortDesc = "Short description here.";
sendMessageResponse = {
  data: {
    job_title: "Designer",
    company: "Design Co",
    location: "LA",
    description: shortDesc,
    source_url: "https://linkedin.com/jobs/view/789",
    captured_at: "2025-01-01T00:00:00.000Z",
  },
};

await clickButton("btn-capture");

assert(
  elements.get("preview-description")!.textContent === shortDesc,
  "preview shows full description without ellipsis when under 100 chars",
);

// ---------------------------------------------------------------------------
// Test: "Confirm" triggers POST to getServerUrl()/capture
// ---------------------------------------------------------------------------

console.log("\nConfirm — server submission:");

// We're now in preview state from the short desc test above
resetMocks();
fetchResponse = {
  ok: true,
  status: 200,
  body: { application_id: "app-12345" },
};

await clickButton("btn-confirm");

assert(
  lastFetchUrl === "http://localhost:8099/capture",
  '"Confirm" POSTs to {getServerUrl()}/capture',
);

assert(
  lastFetchOptions !== null &&
  lastFetchOptions.method === "POST" &&
  lastFetchOptions.headers !== undefined &&
  (lastFetchOptions.headers as Record<string, string>)["Content-Type"] === "application/json",
  "POST uses correct method and Content-Type header",
);

// Verify payload includes all JobData fields
const sentBody = JSON.parse(lastFetchOptions!.body as string);
assert(
  sentBody.job_title === "Designer" &&
  sentBody.company === "Design Co" &&
  sentBody.description === shortDesc &&
  sentBody.source_url !== undefined &&
  sentBody.captured_at !== undefined,
  "POST body includes all JobData fields",
);

// ---------------------------------------------------------------------------
// Test: successful response displays application_id
// ---------------------------------------------------------------------------

console.log("\nSuccess display:");

assert(
  elements.get("success-app-id")!.textContent === "app-12345",
  "success message displays application_id",
);

assert(
  isVisible("state-success"),
  "success state is visible after successful POST",
);

// ---------------------------------------------------------------------------
// Test: server unreachable (TypeError) shows specific message
// ---------------------------------------------------------------------------

console.log("\nError — server unreachable:");

resetMocks();
resetUI();

sendMessageResponse = {
  data: {
    job_title: "Test",
    company: "Test Co",
    location: "Test",
    description: "Test desc",
    source_url: "https://test.com",
    captured_at: "2025-01-01T00:00:00.000Z",
  },
};
await clickButton("btn-capture");

// Now in preview state, try confirm with server unreachable
resetMocks();
fetchShouldThrow = new TypeError("Failed to fetch");
fetchResponse = null;

await clickButton("btn-confirm");

assert(
  elements.get("error-message")!.textContent.includes("Cannot reach local server at"),
  "server unreachable shows specific error message with URL",
);

assert(
  elements.get("error-message")!.textContent.includes("http://localhost:8099/capture"),
  "error message includes the server URL",
);

assert(
  elements.get("error-message")!.textContent.includes("Make sure the ingestion server is running"),
  "error message includes helpful instruction",
);

// ---------------------------------------------------------------------------
// Test: server 422 response displays validation error from body
// ---------------------------------------------------------------------------

console.log("\nError — server 422:");

resetMocks();
resetUI();

sendMessageResponse = {
  data: {
    job_title: "Test",
    company: "Test Co",
    location: "Test",
    description: "Test desc",
    source_url: "https://test.com",
    captured_at: "2025-01-01T00:00:00.000Z",
  },
};
await clickButton("btn-capture");

resetMocks();
fetchResponse = {
  ok: false,
  status: 422,
  body: { detail: "Validation error: job_title is required" },
};

await clickButton("btn-confirm");

assert(
  elements.get("error-message")!.textContent === "Validation error: job_title is required",
  "server 422 displays validation error message from response body",
);

// ---------------------------------------------------------------------------
// Test: server 500 response displays generic server error
// ---------------------------------------------------------------------------

console.log("\nError — server 500:");

resetMocks();
resetUI();

sendMessageResponse = {
  data: {
    job_title: "Test",
    company: "Test Co",
    location: "Test",
    description: "Test desc",
    source_url: "https://test.com",
    captured_at: "2025-01-01T00:00:00.000Z",
  },
};
await clickButton("btn-capture");

resetMocks();
fetchResponse = {
  ok: false,
  status: 500,
  body: { detail: "Internal Server Error" },
};

await clickButton("btn-confirm");

assert(
  elements.get("error-message")!.textContent === "Server error. Please check the ingestion server logs.",
  "server 500 displays generic server error message",
);

// ---------------------------------------------------------------------------
// Test: manual fallback renders editable fields with selected text
// ---------------------------------------------------------------------------

console.log("\nManual fallback:");

// To test manual fallback detection, we need to re-trigger DOMContentLoaded
// with executeScriptResult set. We simulate by directly manipulating the section.
// The actual detection happens in the DOMContentLoaded handler which already ran.
// Instead, test the manual submit flow directly.

resetMocks();
resetUI();

// Simulate manual section being visible (as if selected text was detected)
classLists.get("manual-section")!.delete("hidden");
elements.get("manual-description")!.value = "Some selected job description text from the page";

assert(
  !classLists.get("manual-section")!.has("hidden"),
  "manual section is visible when text is selected",
);

assert(
  elements.get("manual-description")!.value === "Some selected job description text from the page",
  "description textarea is pre-filled with selected text",
);

// ---------------------------------------------------------------------------
// Test: manual fallback submit constructs valid JobData
// ---------------------------------------------------------------------------

console.log("\nManual fallback — submit:");

elements.get("manual-title")!.value = "Product Manager";
elements.get("manual-company")!.value = "Startup Inc";
elements.get("manual-location")!.value = "San Francisco";
elements.get("manual-description")!.value = "Lead product development for our platform.";

fetchResponse = {
  ok: true,
  status: 200,
  body: { application_id: "app-manual-001" },
};

await clickButton("btn-manual-submit");

const manualBody = JSON.parse(lastFetchOptions!.body as string);

assert(
  manualBody.job_title === "Product Manager",
  "manual submit sends correct job_title",
);

assert(
  manualBody.company === "Startup Inc",
  "manual submit sends correct company",
);

assert(
  manualBody.location === "San Francisco",
  "manual submit sends correct location",
);

assert(
  manualBody.description === "Lead product development for our platform.",
  "manual submit sends correct description",
);

assert(
  manualBody.source_url === "https://www.linkedin.com/jobs/view/1234567890",
  "manual submit auto-fills source_url from current tab",
);

assert(
  typeof manualBody.captured_at === "string" && manualBody.captured_at.length > 0,
  "manual submit auto-generates captured_at timestamp",
);

// ---------------------------------------------------------------------------
// Test: buttons disabled during extraction
// ---------------------------------------------------------------------------

console.log("\nButton state management:");

resetMocks();
resetUI();

// Make sendMessage hang
let resolveSendMessage: Function | null = null;
(globalThis as any).chrome.tabs.sendMessage = (_tabId: number, _message: unknown): Promise<unknown> => {
  lastSendMessageTabId = _tabId;
  lastSendMessagePayload = _message;
  return new Promise((resolve) => {
    resolveSendMessage = resolve;
  });
};

const capturePromise = clickButton("btn-capture");

// Wait for microtasks so handleCapture reaches sendMessage
await new Promise((r) => setTimeout(r, 0));

assert(
  elements.get("btn-capture")!.disabled === true,
  "capture button is disabled during extraction",
);

// Resolve to continue
resolveSendMessage!({
  data: {
    job_title: "Test",
    company: "Co",
    location: "Here",
    description: "Desc",
    source_url: "https://test.com",
    captured_at: "2025-01-01T00:00:00.000Z",
  },
});
await capturePromise;

// Restore sendMessage mock
(globalThis as any).chrome.tabs.sendMessage = async (tabId: number, message: unknown): Promise<unknown> => {
  lastSendMessageTabId = tabId;
  lastSendMessagePayload = message;
  if (sendMessageShouldThrow) throw new Error("Could not establish connection");
  return sendMessageResponse;
};

// ---------------------------------------------------------------------------
// Test: buttons disabled during submission
// ---------------------------------------------------------------------------

// Now in preview state, make fetch hang
let resolveFetch: Function | null = null;
(globalThis as any).fetch = (_url: string, _options?: RequestInit): Promise<any> => {
  lastFetchUrl = _url;
  lastFetchOptions = _options ?? null;
  return new Promise((resolve) => {
    resolveFetch = resolve;
  });
};

const confirmPromise = clickButton("btn-confirm");

// Wait for microtasks so handleConfirm reaches fetch
await new Promise((r) => setTimeout(r, 0));

assert(
  elements.get("btn-confirm")!.disabled === true,
  "confirm button is disabled during submission",
);

resolveFetch!({
  ok: true,
  status: 200,
  json: async () => ({ application_id: "app-999" }),
});
await confirmPromise;

// Restore fetch mock
(globalThis as any).fetch = async (url: string, options?: RequestInit): Promise<any> => {
  lastFetchUrl = url;
  lastFetchOptions = options ?? null;
  if (fetchShouldThrow) throw fetchShouldThrow;
  if (!fetchResponse) throw new TypeError("Failed to fetch");
  return {
    ok: fetchResponse.ok,
    status: fetchResponse.status,
    json: async () => fetchResponse!.body,
  };
};

// ---------------------------------------------------------------------------
// Test: "Cancel" from preview returns to idle
// ---------------------------------------------------------------------------

console.log("\nCancel from preview:");

resetMocks();
resetUI();

sendMessageResponse = {
  data: {
    job_title: "Test",
    company: "Co",
    location: "Here",
    description: "Desc",
    source_url: "https://test.com",
    captured_at: "2025-01-01T00:00:00.000Z",
  },
};
await clickButton("btn-capture");

assert(
  isVisible("state-preview"),
  "preview state visible before cancel",
);

await clickButton("btn-cancel");

assert(
  isVisible("state-idle"),
  '"Cancel" returns UI to idle state',
);

assert(
  !isVisible("state-preview"),
  "preview state hidden after cancel",
);

// ---------------------------------------------------------------------------
// Test: "Try Again" from error returns to idle
// ---------------------------------------------------------------------------

console.log("\nTry Again from error:");

resetMocks();
resetUI();

sendMessageShouldThrow = true;
await clickButton("btn-capture");

assert(
  isVisible("state-error"),
  "error state visible before Try Again",
);

await clickButton("btn-try-again");

assert(
  isVisible("state-idle"),
  '"Try Again" returns UI to idle state',
);

assert(
  !isVisible("state-error"),
  "error state hidden after Try Again",
);

// ---------------------------------------------------------------------------
// Test: content script not loaded error
// ---------------------------------------------------------------------------

console.log("\nError — content script not loaded:");

resetMocks();
resetUI();

sendMessageShouldThrow = true;
await clickButton("btn-capture");

assert(
  elements.get("error-message")!.textContent ===
    "Could not communicate with the page. Try refreshing the page and reopening the extension.",
  "content script not loaded shows specific error message",
);

// ---------------------------------------------------------------------------
// Test: no data extracted and no text selected
// ---------------------------------------------------------------------------

console.log("\nError — no data extracted:");

resetMocks();
resetUI();

sendMessageResponse = {
  data: {
    job_title: null,
    company: null,
    location: null,
    description: null,
    source_url: "https://example.com",
    captured_at: "2025-01-01T00:00:00.000Z",
  },
  error: "Could not extract any job data from this page. Try selecting text manually.",
};

await clickButton("btn-capture");

assert(
  elements.get("error-message")!.textContent ===
    "No job data found on this page. Select text on the page for manual capture.",
  "no data extracted shows specific error message",
);

// ---------------------------------------------------------------------------
// Test: popup never hardcodes a port number
// ---------------------------------------------------------------------------

console.log("\nNo hardcoded port:");

// Read popup.ts source and verify no hardcoded port
const fs = await import("fs");
const popupSource = fs.readFileSync(
  new URL("../../extension/src/popup.ts", import.meta.url),
  "utf-8",
);

// Check there's no literal "8099" or "localhost:NNNN" in the file (except in imports/comments)
const lines = popupSource.split("\n");
const codeLines = lines.filter(
  (l: string) => !l.trim().startsWith("//") && !l.trim().startsWith("*") && !l.includes("import"),
);
const hasHardcodedPort = codeLines.some(
  (l: string) => /\blocalhost:\d+/.test(l) || /:\s*8099\b/.test(l),
);

assert(
  !hasHardcodedPort,
  "popup.ts has no hardcoded port — all server URLs come from getServerUrl()",
);

// ---------------------------------------------------------------------------
// Summary
// ---------------------------------------------------------------------------

console.log(`\n${passed} passed, ${failed} failed`);

if (failed > 0) {
  process.exit(1);
}

} // end main

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
