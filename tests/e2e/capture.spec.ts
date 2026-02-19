/**
 * E2E tests for the multi-tab job capture workflow:
 * - Scanning multiple LinkedIn tabs and rendering a list
 * - Batch selection (select-all, individual checkboxes)
 * - Batch send with per-item results
 * - Manual fallback
 * - Database persistence verification
 *
 * Uses a persistent Chromium context with the extension loaded as unpacked.
 * LinkedIn mock HTML is served via Playwright route interception at matching
 * LinkedIn URLs so that the content script injects normally.
 *
 * The extension side panel is opened at chrome-extension://{id}/sidepanel.html.
 */

import { test as base, expect, chromium, type BrowserContext, type Page } from "@playwright/test";
import * as path from "node:path";
import * as fs from "node:fs";
import * as os from "node:os";
import { execSync } from "node:child_process";

// ---------------------------------------------------------------------------
// Paths and constants
// ---------------------------------------------------------------------------

const EXTENSION_PATH = path.resolve(__dirname, "../../extension");
const STATE_FILE = path.join(__dirname, ".test-state.json");
const MOCK_HTML_PATH = path.resolve(__dirname, "../fixtures/linkedin_mock.html");
const MOCK_LINKEDIN_HTML = fs.readFileSync(MOCK_HTML_PATH, "utf-8");

/** Default server port used by the extension (from selectors.ts SERVER_PORT). */
const EXTENSION_SERVER_PORT = 8099;

/** Generate mock LinkedIn HTML with custom job data. */
function mockLinkedInHtml(opts: { title: string; company: string; location: string; description: string }): string {
  return `<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><title>Mock LinkedIn Job</title></head>
<body>
  <div class="job-details-jobs-unified-top-card__job-title">
    <h1>${opts.title}</h1>
  </div>
  <div class="job-details-jobs-unified-top-card__company-name">
    <a href="/company/test">${opts.company}</a>
  </div>
  <div class="job-details-jobs-unified-top-card__primary-description-container">
    <span class="tvm__text">${opts.location}</span>
  </div>
  <div class="jobs-description__content">
    <div class="jobs-box__html-content">
      <p>${opts.description}</p>
    </div>
  </div>
</body>
</html>`;
}

/** LinkedIn mock URLs — each simulates a different job tab. */
const LINKEDIN_JOB_URLS = [
  "https://www.linkedin.com/jobs/view/test-job-1",
  "https://www.linkedin.com/jobs/view/test-job-2",
  "https://www.linkedin.com/jobs/view/test-job-3",
];

const LINKEDIN_JOB_DATA = [
  { title: "Senior Software Engineer", company: "Acme Corp", location: "San Francisco, CA", description: "We are looking for a Senior Software Engineer to join our growing team." },
  { title: "Product Manager", company: "Beta Inc", location: "New York, NY", description: "Lead product strategy and execution for our core platform." },
  { title: "Data Scientist", company: "Gamma Labs", location: "Remote", description: "Apply machine learning to solve complex data problems at scale." },
];

const NON_LINKEDIN_URL = "https://example.com/careers/some-job";
const NON_LINKEDIN_HTML = [
  "<!DOCTYPE html><html><head><title>Test Job Page</title></head>",
  "<body><p>Some generic job posting content for a Software Engineer role at TestCo.</p></body></html>",
].join("");

// ---------------------------------------------------------------------------
// Test state helpers
// ---------------------------------------------------------------------------

interface TestState {
  pid: number;
  tmpDbPath: string;
  port: number;
}

function readTestState(): TestState {
  return JSON.parse(fs.readFileSync(STATE_FILE, "utf-8"));
}

/** Run a SQL query against the temp SQLite database via the sqlite3 CLI. */
function queryDb(dbPath: string, sql: string): string {
  return execSync(`sqlite3 "${dbPath}" "${sql}"`, { encoding: "utf-8" }).trim();
}

// ---------------------------------------------------------------------------
// Shared persistent context (extension testing requires persistent context)
// ---------------------------------------------------------------------------

let sharedContext: BrowserContext;
let extensionId: string;
let testState: TestState;
let userDataDir: string;

base.beforeAll(async () => {
  testState = readTestState();

  userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "pw-capture-ext-"));
  sharedContext = await chromium.launchPersistentContext(userDataDir, {
    headless: false,
    args: [
      `--disable-extensions-except=${EXTENSION_PATH}`,
      `--load-extension=${EXTENSION_PATH}`,
      "--no-first-run",
      "--disable-search-engine-choice-screen",
    ],
  });

  // Discover extension ID from the MV3 service worker.
  let sw = sharedContext.serviceWorkers()[0];
  if (!sw) {
    sw = await sharedContext.waitForEvent("serviceworker", { timeout: 10_000 });
  }
  extensionId = new URL(sw.url()).hostname;
});

base.afterAll(async () => {
  await sharedContext?.close();
  if (userDataDir) {
    fs.rmSync(userDataDir, { recursive: true, force: true });
  }
});

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * Open a LinkedIn mock tab with route interception for custom job HTML.
 * The content script injects because the URL matches the manifest pattern.
 */
async function openLinkedInTab(url: string, html: string): Promise<Page> {
  const page = await sharedContext.newPage();
  await page.route(url, (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: html }),
  );
  await page.goto(url);
  await page.waitForLoadState("domcontentloaded");
  return page;
}

/**
 * Open the extension popup in a new tab.
 * No chrome.tabs.query patching needed — the popup messages the service worker.
 */
async function openPopup(): Promise<Page> {
  const popup = await sharedContext.newPage();
  await popup.goto(`chrome-extension://${extensionId}/sidepanel.html`);
  await popup.waitForLoadState("domcontentloaded");
  return popup;
}

/**
 * Route the extension popup's fetch calls from the hardcoded port (8099)
 * to the test server port, so the popup talks to the test server.
 */
async function routeToTestServer(page: Page): Promise<void> {
  await page.route(`**localhost:${EXTENSION_SERVER_PORT}/**`, async (route) => {
    const testUrl = route.request().url().replace(
      `:${EXTENSION_SERVER_PORT}`,
      `:${testState.port}`,
    );
    try {
      const response = await route.fetch({
        url: testUrl,
        method: route.request().method(),
        headers: route.request().headers(),
        postData: route.request().postData() ?? undefined,
      });
      await route.fulfill({ response });
    } catch {
      await route.abort("connectionrefused");
    }
  });
}

/** Navigate a page to a non-LinkedIn URL via route interception. */
async function navigateToNonLinkedIn(page: Page): Promise<void> {
  await page.route(NON_LINKEDIN_URL, (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: NON_LINKEDIN_HTML }),
  );
  await page.goto(NON_LINKEDIN_URL);
  await page.waitForLoadState("domcontentloaded");
}

// Use base.describe so tests share the beforeAll/afterAll context.
const test = base;

// ---------------------------------------------------------------------------
// Multi-Tab Scanning Tests
// ---------------------------------------------------------------------------

test.describe("Multi-Tab Scanning", () => {
  test.describe.configure({ mode: "serial" });

  test("popup shows list of jobs from multiple LinkedIn tabs", async () => {
    // Open two LinkedIn job tabs
    const tab1 = await openLinkedInTab(LINKEDIN_JOB_URLS[0], mockLinkedInHtml(LINKEDIN_JOB_DATA[0]));
    const tab2 = await openLinkedInTab(LINKEDIN_JOB_URLS[1], mockLinkedInHtml(LINKEDIN_JOB_DATA[1]));

    const popup = await openPopup();

    // Wait for list state to appear (scanning finishes)
    await popup.waitForSelector("#state-list:not(.hidden)", { timeout: 10_000 });

    // Should show at least 2 job items
    const items = popup.locator(".job-item");
    const count = await items.count();
    expect(count).toBeGreaterThanOrEqual(2);

    // Verify first job data is present somewhere in the list
    const listText = await popup.locator("#job-list").textContent();
    expect(listText).toContain("Senior Software Engineer");
    expect(listText).toContain("Product Manager");

    await popup.close();
    await tab2.close();
    await tab1.close();
  });

  test("empty state when no LinkedIn tabs open", async () => {
    // Close all pages except the default blank
    const pages = sharedContext.pages();
    for (const p of pages) {
      const url = p.url();
      if (url.includes("linkedin.com")) {
        await p.close();
      }
    }

    const popup = await openPopup();

    // Should show empty state
    await popup.waitForSelector("#state-empty:not(.hidden)", { timeout: 10_000 });
    await expect(popup.locator("#state-empty")).toContainText("No LinkedIn job tabs found");

    await popup.close();
  });

  test("failed extraction tabs shown as non-selectable", async () => {
    // Open a LinkedIn tab with HTML that has no job selectors (extraction will fail)
    const badHtml = "<!DOCTYPE html><html><body><p>Not a real job page</p></body></html>";
    const tab = await openLinkedInTab(LINKEDIN_JOB_URLS[0], badHtml);

    const popup = await openPopup();
    await popup.waitForSelector("#state-list:not(.hidden), #state-empty:not(.hidden)", { timeout: 10_000 });

    // If list shows, the failed item should be disabled (no checkbox)
    const listVisible = await popup.locator("#state-list").isVisible();
    if (listVisible) {
      const disabledItems = popup.locator(".job-item.disabled");
      const disabledCount = await disabledItems.count();
      expect(disabledCount).toBeGreaterThanOrEqual(1);

      // Disabled items should not have checkboxes
      const checkboxes = await disabledItems.first().locator("input[type=checkbox]").count();
      expect(checkboxes).toBe(0);
    }

    await popup.close();
    await tab.close();
  });
});

// ---------------------------------------------------------------------------
// Batch Selection Tests
// ---------------------------------------------------------------------------

test.describe("Batch Selection", () => {
  test.describe.configure({ mode: "serial" });

  test("select all checks all extractable items", async () => {
    const tab1 = await openLinkedInTab(LINKEDIN_JOB_URLS[0], mockLinkedInHtml(LINKEDIN_JOB_DATA[0]));
    const tab2 = await openLinkedInTab(LINKEDIN_JOB_URLS[1], mockLinkedInHtml(LINKEDIN_JOB_DATA[1]));

    const popup = await openPopup();
    await popup.waitForSelector("#state-list:not(.hidden)", { timeout: 10_000 });

    // Click select-all
    await popup.click("#select-all");

    // All checkboxes should be checked
    const checkboxes = popup.locator(".job-checkbox");
    const count = await checkboxes.count();
    expect(count).toBeGreaterThanOrEqual(2);
    for (let i = 0; i < count; i++) {
      await expect(checkboxes.nth(i)).toBeChecked();
    }

    // Selected count should reflect all
    await expect(popup.locator("#selected-count")).toContainText(`${count} selected`);

    await popup.close();
    await tab2.close();
    await tab1.close();
  });

  test("send button disabled when nothing selected", async () => {
    const tab1 = await openLinkedInTab(LINKEDIN_JOB_URLS[0], mockLinkedInHtml(LINKEDIN_JOB_DATA[0]));

    const popup = await openPopup();
    await popup.waitForSelector("#state-list:not(.hidden)", { timeout: 10_000 });

    // Send button should be disabled initially (nothing selected)
    await expect(popup.locator("#btn-send")).toBeDisabled();

    // Check one item, button should enable
    const checkbox = popup.locator(".job-checkbox").first();
    await checkbox.check();
    await expect(popup.locator("#btn-send")).toBeEnabled();

    // Uncheck, button should disable again
    await checkbox.uncheck();
    await expect(popup.locator("#btn-send")).toBeDisabled();

    await popup.close();
    await tab1.close();
  });
});

// ---------------------------------------------------------------------------
// Batch Send Tests
// ---------------------------------------------------------------------------

test.describe("Batch Send", () => {
  test.describe.configure({ mode: "serial" });

  test("sends selected items and shows success count", async () => {
    const tab1 = await openLinkedInTab(LINKEDIN_JOB_URLS[0], mockLinkedInHtml(LINKEDIN_JOB_DATA[0]));
    const tab2 = await openLinkedInTab(LINKEDIN_JOB_URLS[1], mockLinkedInHtml(LINKEDIN_JOB_DATA[1]));

    const popup = await openPopup();
    await routeToTestServer(popup);
    await popup.waitForSelector("#state-list:not(.hidden)", { timeout: 10_000 });

    // Select all and send
    await popup.click("#select-all");
    await popup.click("#btn-send");

    // Wait for results state
    await popup.waitForSelector("#state-results:not(.hidden)", { timeout: 15_000 });

    // Should show success summary
    const summaryText = await popup.locator("#results-summary").textContent();
    expect(summaryText).toContain("captured successfully");

    // Should have success badges
    const successBadges = popup.locator(".result-badge.success");
    const successCount = await successBadges.count();
    expect(successCount).toBeGreaterThanOrEqual(2);

    await popup.close();
    await tab2.close();
    await tab1.close();
  });

  test("partial failure shows per-item results", async () => {
    const tab1 = await openLinkedInTab(LINKEDIN_JOB_URLS[0], mockLinkedInHtml(LINKEDIN_JOB_DATA[0]));
    const tab2 = await openLinkedInTab(LINKEDIN_JOB_URLS[1], mockLinkedInHtml(LINKEDIN_JOB_DATA[1]));

    const popup = await openPopup();
    await popup.waitForSelector("#state-list:not(.hidden)", { timeout: 10_000 });

    // Route: first request succeeds, second fails
    let requestCount = 0;
    await popup.route(`**localhost:${EXTENSION_SERVER_PORT}/capture`, async (route) => {
      requestCount++;
      if (requestCount === 1) {
        // First succeeds
        const testUrl = route.request().url().replace(
          `:${EXTENSION_SERVER_PORT}`,
          `:${testState.port}`,
        );
        try {
          const response = await route.fetch({
            url: testUrl,
            method: route.request().method(),
            headers: route.request().headers(),
            postData: route.request().postData() ?? undefined,
          });
          await route.fulfill({ response });
        } catch {
          await route.abort("connectionrefused");
        }
      } else {
        // Second fails
        await route.abort("connectionrefused");
      }
    });

    await popup.click("#select-all");
    await popup.click("#btn-send");

    await popup.waitForSelector("#state-results:not(.hidden)", { timeout: 15_000 });

    // Should have mixed results
    const successBadges = await popup.locator(".result-badge.success").count();
    const failBadges = await popup.locator(".result-badge.failure").count();
    expect(successBadges).toBeGreaterThanOrEqual(1);
    expect(failBadges).toBeGreaterThanOrEqual(1);

    await popup.close();
    await tab2.close();
    await tab1.close();
  });
});

// ---------------------------------------------------------------------------
// Manual Fallback Tests
// ---------------------------------------------------------------------------

test.describe("Manual Fallback", () => {
  test.describe.configure({ mode: "serial" });

  test("manual capture form available and functional", async () => {
    const popup = await openPopup();
    await routeToTestServer(popup);

    // Wait for initial state to settle
    await popup.waitForSelector(
      "#state-list:not(.hidden), #state-empty:not(.hidden)",
      { timeout: 10_000 },
    );

    // Click manual toggle
    await popup.click("#manual-toggle");
    await expect(popup.locator("#manual-section")).toBeVisible();

    // Fill in manual form
    await popup.fill("#manual-title", "Manual Engineer");
    await popup.fill("#manual-company", "ManualCo");
    await popup.fill("#manual-location", "Remote");
    await popup.fill("#manual-description", "Testing manual capture flow");

    await popup.click("#btn-manual-submit");
    await popup.waitForSelector("#state-results:not(.hidden)", { timeout: 10_000 });

    // Should show success
    const summaryText = await popup.locator("#results-summary").textContent();
    expect(summaryText).toContain("captured successfully");

    await popup.close();
  });
});

// ---------------------------------------------------------------------------
// Database Persistence Tests
// ---------------------------------------------------------------------------

test.describe("Database Persistence", () => {
  test("batch captured data exists in database", async () => {
    const tab1 = await openLinkedInTab(LINKEDIN_JOB_URLS[0], mockLinkedInHtml(LINKEDIN_JOB_DATA[0]));

    const popup = await openPopup();
    await routeToTestServer(popup);
    await popup.waitForSelector("#state-list:not(.hidden)", { timeout: 10_000 });

    // Select the job and send
    const checkbox = popup.locator(".job-checkbox").first();
    await checkbox.check();
    await popup.click("#btn-send");

    await popup.waitForSelector("#state-results:not(.hidden)", { timeout: 15_000 });

    // Check summary shows success
    const summaryText = await popup.locator("#results-summary").textContent();
    expect(summaryText).toContain("captured successfully");

    // Query the database for the captured record
    const count = queryDb(
      testState.tmpDbPath,
      "SELECT COUNT(*) FROM applications WHERE company = 'Acme Corp'",
    );
    expect(parseInt(count, 10)).toBeGreaterThanOrEqual(1);

    await popup.close();
    await tab1.close();
  });
});
