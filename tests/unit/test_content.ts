/**
 * Unit tests for extension/src/content.ts — LinkedIn DOM extraction.
 *
 * Runs with: npx tsx tests/unit/test_content.ts
 *
 * Sets up DOM and Chrome API mocks BEFORE importing content.ts,
 * since the module registers a chrome.runtime.onMessage listener at load time.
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
// DOM mock infrastructure — must be set up BEFORE importing content.ts
// ---------------------------------------------------------------------------

interface MockElement {
  textContent: string | null;
}

const mockElements: Map<string, MockElement> = new Map();

function setMockDOM(elements: Record<string, string | null>): void {
  mockElements.clear();
  for (const [selector, text] of Object.entries(elements)) {
    mockElements.set(selector, { textContent: text });
  }
}

function clearMockDOM(): void {
  mockElements.clear();
}

const fakeLocation = "https://www.linkedin.com/jobs/view/1234567890";

(globalThis as any).document = {
  querySelector(selector: string): MockElement | null {
    return mockElements.get(selector) ?? null;
  },
  querySelectorAll(_selector: string): ArrayLike<MockElement> {
    // Job insight buttons are not modeled in the mock DOM; return empty list
    return [];
  },
  // Fallback extractor mocks — title-based and body-text-based paths
  title: "",
  body: { innerText: "" },
  createTreeWalker(_root: unknown, _whatToShow: number): { nextNode(): null } {
    // Fallback description walker: no elements — extractDescriptionFromPage returns null
    return { nextNode() { return null; } };
  },
};

// NodeFilter constant required by createTreeWalker calls in content.ts
(globalThis as any).NodeFilter = { SHOW_ELEMENT: 1 };

(globalThis as any).window = {
  location: { href: fakeLocation },
};

let registeredListener: Function | null = null;
(globalThis as any).chrome = {
  runtime: {
    onMessage: {
      addListener(fn: Function): void {
        registeredListener = fn;
      },
    },
  },
};

// ---------------------------------------------------------------------------
// NOW import content.ts (after mocks are in place)
// ---------------------------------------------------------------------------

async function main(): Promise<void> {

const {
  normalizeInlineText,
  normalizeDescriptionText,
  extractJobData,
} = await import("../../extension/src/content.js");

const {
  JOB_TITLE,
  COMPANY_NAME,
  JOB_LOCATION,
  JD_BODY,
} = await import("../../extension/src/selectors.js");

// ---------------------------------------------------------------------------
// Text normalization tests
// ---------------------------------------------------------------------------

console.log("Text normalization (inline):");

assert(
  normalizeInlineText("  Senior\n\n  Engineer  ") === "Senior Engineer",
  'normalizeInlineText collapses whitespace: "  Senior\\n\\n  Engineer  " → "Senior Engineer"',
);

assert(
  normalizeInlineText("  hello   world  ") === "hello world",
  "normalizeInlineText collapses multiple spaces",
);

assert(
  normalizeInlineText("clean") === "clean",
  "normalizeInlineText leaves clean text unchanged",
);

assert(
  normalizeInlineText("   ") === "",
  "normalizeInlineText trims whitespace-only to empty string",
);

console.log("\nText normalization (description):");

assert(
  normalizeDescriptionText("  Line one.\n\nLine two.  ") === "Line one.\n\nLine two.",
  "normalizeDescriptionText preserves paragraph breaks",
);

assert(
  normalizeDescriptionText("A\n\n\n\n\nB") === "A\n\nB",
  "normalizeDescriptionText collapses 3+ newlines to double newline",
);

assert(
  normalizeDescriptionText("foo   bar\n  baz   qux") === "foo bar\nbaz qux",
  "normalizeDescriptionText collapses inline spaces but keeps single newlines",
);

// ---------------------------------------------------------------------------
// Extraction: all fields present
// ---------------------------------------------------------------------------

console.log("\nExtraction — all fields present:");

setMockDOM({
  [JOB_TITLE]: "  Senior Software Engineer  ",
  [COMPANY_NAME]: " Acme Corp ",
  [JOB_LOCATION]: "  San Francisco, CA  ",
  [JD_BODY]: "  We are looking for a great engineer.\n\n\n\nRequirements:\n- TypeScript  ",
});

const fullResult = extractJobData();

assert(
  fullResult.data.job_title === "Senior Software Engineer",
  "job_title extracted and normalized",
);

assert(
  fullResult.data.company === "Acme Corp",
  "company extracted and normalized",
);

assert(
  fullResult.data.location === "San Francisco, CA",
  "location extracted and normalized",
);

assert(
  fullResult.data.description === "We are looking for a great engineer.\n\nRequirements:\n- TypeScript",
  "description extracted and normalized with paragraph breaks preserved",
);

assert(
  fullResult.data.source_url === fakeLocation,
  "source_url matches window.location.href",
);

// Validate captured_at is a valid ISO 8601 string close to now
const capturedDate = new Date(fullResult.data.captured_at);
const now = Date.now();
assert(
  !isNaN(capturedDate.getTime()) && Math.abs(now - capturedDate.getTime()) < 5000,
  "captured_at is a valid ISO 8601 timestamp within 5 seconds of now",
);

assert(
  fullResult.error === undefined,
  "no error field when extraction succeeds",
);

// ---------------------------------------------------------------------------
// Extraction: missing job title
// ---------------------------------------------------------------------------

console.log("\nExtraction — missing job title:");

setMockDOM({
  [COMPANY_NAME]: "Acme Corp",
  [JOB_LOCATION]: "Remote",
  [JD_BODY]: "Great opportunity.",
});

const missingTitleResult = extractJobData();

assert(
  missingTitleResult.data.job_title === null,
  "job_title is null when element missing",
);

assert(
  missingTitleResult.data.company === "Acme Corp",
  "company still extracted when title missing",
);

assert(
  missingTitleResult.data.location === "Remote",
  "location still extracted when title missing",
);

assert(
  missingTitleResult.data.description === "Great opportunity.",
  "description still extracted when title missing",
);

assert(
  missingTitleResult.error === undefined,
  "no error when partial extraction succeeds",
);

// ---------------------------------------------------------------------------
// Extraction: all fields missing (complete failure)
// ---------------------------------------------------------------------------

console.log("\nExtraction — all fields missing:");

clearMockDOM();

const emptyResult = extractJobData();

assert(
  emptyResult.data.job_title === null,
  "job_title is null",
);

assert(
  emptyResult.data.company === null,
  "company is null",
);

assert(
  emptyResult.data.location === null,
  "location is null",
);

assert(
  emptyResult.data.description === null,
  "description is null",
);

assert(
  emptyResult.data.source_url === fakeLocation,
  "source_url still set even on complete failure",
);

assert(
  emptyResult.error === "Could not extract any job data from this page. Try selecting text manually.",
  "error message present when all fields are null",
);

// ---------------------------------------------------------------------------
// Extraction: elements with empty/whitespace-only text
// ---------------------------------------------------------------------------

console.log("\nExtraction — whitespace-only text content:");

setMockDOM({
  [JOB_TITLE]: "   ",
  [COMPANY_NAME]: "\n\t",
  [JOB_LOCATION]: "",
  [JD_BODY]: "Valid description.",
});

const whitespaceResult = extractJobData();

assert(
  whitespaceResult.data.job_title === null,
  "whitespace-only title yields null",
);

assert(
  whitespaceResult.data.company === null,
  "whitespace-only company yields null",
);

assert(
  whitespaceResult.data.location === null,
  "empty location yields null",
);

assert(
  whitespaceResult.data.description === "Valid description.",
  "valid description still extracted",
);

assert(
  whitespaceResult.error === undefined,
  "no error when at least one field is non-null",
);

// ---------------------------------------------------------------------------
// Message listener: only responds to { action: "extract-job" }
// ---------------------------------------------------------------------------

console.log("\nMessage listener:");

assert(
  registeredListener !== null,
  "chrome.runtime.onMessage listener was registered",
);

// Test: correct message triggers extraction
// The handler is async (calls extractWithRetry().then(sendResponse)), so we
// must await a microtask tick before checking the response.
let responseReceived: any = null;
setMockDOM({
  [JOB_TITLE]: "Test Job",
  [COMPANY_NAME]: "Test Co",
  [JOB_LOCATION]: "Test City",
  [JD_BODY]: "Test description.",
});

await new Promise<void>((resolve) => {
  registeredListener!(
    { action: "extract-job" },
    {},
    (response: any) => { responseReceived = response; resolve(); },
  );
});

assert(
  responseReceived !== null && responseReceived.data.job_title === "Test Job",
  'listener responds to { action: "extract-job" } with extracted data',
);

// Test: wrong action is ignored
let wrongActionResponse: any = "not-called";
registeredListener!(
  { action: "other-action" },
  {},
  (response: any) => { wrongActionResponse = response; },
);

assert(
  wrongActionResponse === "not-called",
  'listener ignores messages with action !== "extract-job"',
);

// Test: non-object message is ignored
let nonObjectResponse: any = "not-called";
registeredListener!(
  "just a string",
  {},
  (response: any) => { nonObjectResponse = response; },
);

assert(
  nonObjectResponse === "not-called",
  "listener ignores non-object messages",
);

// Test: null message is ignored
let nullResponse: any = "not-called";
registeredListener!(
  null,
  {},
  (response: any) => { nullResponse = response; },
);

assert(
  nullResponse === "not-called",
  "listener ignores null messages",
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
