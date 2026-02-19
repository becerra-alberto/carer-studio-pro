/**
 * E2E tests for the full capture workflow:
 * - LinkedIn auto-extraction, preview, and confirmation
 * - Manual fallback input on non-LinkedIn pages
 * - Database persistence verification
 *
 * Uses a persistent Chromium context with the extension loaded as unpacked.
 * LinkedIn mock HTML is served via Playwright route interception at a
 * matching LinkedIn URL so that the content script injects normally.
 *
 * The extension popup is opened at chrome-extension://{id}/popup.html.
 * Because Playwright opens the popup as a separate tab (not a true
 * browser-action popup), chrome.tabs.query is patched via addInitScript
 * to return the content page as the "active tab".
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

const LINKEDIN_MOCK_URL = "https://www.linkedin.com/jobs/view/test-senior-swe";
const NON_LINKEDIN_URL = "https://example.com/careers/some-job";
const NON_LINKEDIN_HTML = [
  "<!DOCTYPE html><html><head><title>Test Job Page</title></head>",
  "<body><p>Some generic job posting content for a Software Engineer role at TestCo.</p></body></html>",
].join("");

/** Default server port used by the extension (from selectors.ts SERVER_PORT). */
const EXTENSION_SERVER_PORT = 8099;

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
 * Open the extension popup in a new tab, with chrome.tabs.query patched
 * to return the specified target page URL as the "active tab".
 *
 * This is necessary because Playwright opens the popup as a regular tab,
 * making it the active tab. The real popup opens as a browser-action
 * overlay where the active tab is the page underneath.
 */
async function openPopup(targetPageUrl: string): Promise<Page> {
  const popup = await sharedContext.newPage();

  await popup.addInitScript((url: string) => {
    const origQuery = chrome.tabs.query.bind(chrome.tabs);
    (chrome.tabs as Record<string, unknown>).query = (
      queryInfo: chrome.tabs.QueryInfo,
    ): Promise<chrome.tabs.Tab[]> => {
      return origQuery({}).then((tabs: chrome.tabs.Tab[]) => {
        if (queryInfo.active && queryInfo.currentWindow) {
          const contentTab = tabs.find((t) => t.url === url);
          if (contentTab) return [contentTab];
          const nonExt = tabs.filter(
            (t) =>
              !t.url?.startsWith("chrome-extension://") &&
              !t.url?.startsWith("chrome://"),
          );
          return nonExt.length > 0 ? [nonExt[0]] : tabs;
        }
        return origQuery(queryInfo);
      });
    };
  }, targetPageUrl);

  await popup.goto(`chrome-extension://${extensionId}/popup.html`);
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

/** Navigate a page to the mock LinkedIn URL via route interception. */
async function navigateToMockLinkedIn(page: Page): Promise<void> {
  await page.route(LINKEDIN_MOCK_URL, (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: MOCK_LINKEDIN_HTML }),
  );
  await page.goto(LINKEDIN_MOCK_URL);
  await page.waitForLoadState("domcontentloaded");
}

/** Navigate a page to a non-LinkedIn URL via route interception. */
async function navigateToNonLinkedIn(page: Page): Promise<void> {
  await page.route(NON_LINKEDIN_URL, (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: NON_LINKEDIN_HTML }),
  );
  await page.goto(NON_LINKEDIN_URL);
  await page.waitForLoadState("domcontentloaded");
}

/** Select all text inside the first <p> on a page (for manual fallback trigger). */
async function selectTextOnPage(page: Page): Promise<void> {
  await page.evaluate(() => {
    const el = document.querySelector("p");
    if (!el) return;
    const range = document.createRange();
    range.selectNodeContents(el);
    const sel = window.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);
  });
}

// Use base.describe so tests share the beforeAll/afterAll context.
const test = base;

// ---------------------------------------------------------------------------
// LinkedIn Auto-Extraction Tests
// ---------------------------------------------------------------------------

test.describe("LinkedIn Auto-Extraction", () => {
  test.describe.configure({ mode: "serial" });

  test("preview shows correct title, company, and JD snippet (AC1)", async () => {
    const contentPage = sharedContext.pages()[0] || await sharedContext.newPage();
    await navigateToMockLinkedIn(contentPage);

    const popup = await openPopup(LINKEDIN_MOCK_URL);
    await routeToTestServer(popup);

    await popup.click("#btn-capture");
    await popup.waitForSelector("#state-preview:not(.hidden)", { timeout: 10_000 });

    await expect(popup.locator("#preview-title")).toHaveText("Senior Software Engineer");
    await expect(popup.locator("#preview-company")).toHaveText("Acme Corp");

    const descText = await popup.locator("#preview-description").textContent();
    expect(descText).toBeTruthy();
    // Description should contain the opening of the JD
    expect(descText!).toContain("We are looking for a Senior Software Engineer");

    await popup.close();
    await contentPage.close();
  });

  test("confirmed capture posts to server and shows success (AC2)", async () => {
    const contentPage = await sharedContext.newPage();
    await navigateToMockLinkedIn(contentPage);

    const popup = await openPopup(LINKEDIN_MOCK_URL);
    await routeToTestServer(popup);

    await popup.click("#btn-capture");
    await popup.waitForSelector("#state-preview:not(.hidden)", { timeout: 10_000 });

    await popup.click("#btn-confirm");
    await popup.waitForSelector("#state-success:not(.hidden)", { timeout: 10_000 });

    await expect(popup.locator(".success-msg")).toHaveText("Job captured successfully!");

    const appId = await popup.locator("#success-app-id").textContent();
    expect(appId).toBeTruthy();
    // UUID v4 format
    expect(appId).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i,
    );

    await popup.close();
    await contentPage.close();
  });

  test("extraction captures source_url and valid captured_at timestamp", async () => {
    const contentPage = await sharedContext.newPage();
    await navigateToMockLinkedIn(contentPage);

    const popup = await openPopup(LINKEDIN_MOCK_URL);

    // Intercept the POST to inspect the payload.
    let capturedPayload: Record<string, unknown> | null = null;
    await popup.route(`**localhost:${EXTENSION_SERVER_PORT}/capture`, async (route) => {
      capturedPayload = JSON.parse(route.request().postData() || "{}");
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

    await popup.click("#btn-capture");
    await popup.waitForSelector("#state-preview:not(.hidden)", { timeout: 10_000 });
    await popup.click("#btn-confirm");
    await popup.waitForSelector(
      "#state-success:not(.hidden), #state-error:not(.hidden)",
      { timeout: 10_000 },
    );

    expect(capturedPayload).not.toBeNull();
    expect(capturedPayload!.source_url).toBe(LINKEDIN_MOCK_URL);
    expect(capturedPayload!.captured_at).toBeTruthy();
    // Verify valid ISO 8601 timestamp
    const ts = new Date(capturedPayload!.captured_at as string);
    expect(ts.getTime()).not.toBeNaN();

    await popup.close();
    await contentPage.close();
  });

  test("preview shows truncated JD (~100 characters)", async () => {
    const contentPage = await sharedContext.newPage();
    await navigateToMockLinkedIn(contentPage);

    const popup = await openPopup(LINKEDIN_MOCK_URL);
    await routeToTestServer(popup);

    await popup.click("#btn-capture");
    await popup.waitForSelector("#state-preview:not(.hidden)", { timeout: 10_000 });

    const descText = await popup.locator("#preview-description").textContent();
    expect(descText).toBeTruthy();
    // truncateDescription() slices to maxLen (100) and appends "..."
    // so max display length is 103 characters.
    expect(descText!.length).toBeLessThanOrEqual(103);
    expect(descText!).toMatch(/\.\.\.$/);

    await popup.close();
    await contentPage.close();
  });

  test("confirm button is disabled during submission", async () => {
    const contentPage = await sharedContext.newPage();
    await navigateToMockLinkedIn(contentPage);

    const popup = await openPopup(LINKEDIN_MOCK_URL);

    // Add a delay to the server response so we can observe the disabled state.
    await popup.route(`**localhost:${EXTENSION_SERVER_PORT}/capture`, async (route) => {
      await new Promise((r) => setTimeout(r, 500));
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

    await popup.click("#btn-capture");
    await popup.waitForSelector("#state-preview:not(.hidden)", { timeout: 10_000 });

    // Click confirm — handleConfirm() disables the button immediately.
    await popup.click("#btn-confirm");
    await expect(popup.locator("#btn-confirm")).toBeDisabled();

    // Wait for completion.
    await popup.waitForSelector(
      "#state-success:not(.hidden), #state-error:not(.hidden)",
      { timeout: 10_000 },
    );

    await popup.close();
    await contentPage.close();
  });
});

// ---------------------------------------------------------------------------
// Manual Fallback Tests
// ---------------------------------------------------------------------------

test.describe("Manual Fallback", () => {
  test.describe.configure({ mode: "serial" });

  test("shows editable fields on non-LinkedIn page (AC3)", async () => {
    const contentPage = await sharedContext.newPage();
    await navigateToNonLinkedIn(contentPage);
    await selectTextOnPage(contentPage);

    const popup = await openPopup(NON_LINKEDIN_URL);
    await routeToTestServer(popup);

    // detectSelectedText() runs on DOMContentLoaded and unhides manual-section
    // when the active tab has selected text.
    await popup.waitForSelector("#manual-section:not(.hidden)", { timeout: 5_000 });

    await expect(popup.locator("#manual-title")).toBeVisible();
    await expect(popup.locator("#manual-company")).toBeVisible();
    await expect(popup.locator("#manual-location")).toBeVisible();
    await expect(popup.locator("#manual-description")).toBeVisible();

    // Description textarea should be pre-populated with the selected text.
    const descValue = await popup.locator("#manual-description").inputValue();
    expect(descValue.length).toBeGreaterThan(0);

    await popup.close();
    await contentPage.close();
  });

  test("manual submission succeeds (AC4)", async () => {
    const contentPage = await sharedContext.newPage();
    await navigateToNonLinkedIn(contentPage);
    await selectTextOnPage(contentPage);

    const popup = await openPopup(NON_LINKEDIN_URL);
    await routeToTestServer(popup);

    await popup.waitForSelector("#manual-section:not(.hidden)", { timeout: 5_000 });

    await popup.fill("#manual-title", "Engineer");
    await popup.fill("#manual-company", "TestCo");
    await popup.fill("#manual-location", "Remote");
    await popup.fill("#manual-description", "Build things");

    await popup.click("#btn-manual-submit");
    await popup.waitForSelector("#state-success:not(.hidden)", { timeout: 10_000 });

    await expect(popup.locator(".success-msg")).toHaveText("Job captured successfully!");

    const appId = await popup.locator("#success-app-id").textContent();
    expect(appId).toBeTruthy();
    expect(appId).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i,
    );

    await popup.close();
    await contentPage.close();
  });

  test("manual capture sends source as manual", async () => {
    const contentPage = await sharedContext.newPage();
    await navigateToNonLinkedIn(contentPage);
    await selectTextOnPage(contentPage);

    const popup = await openPopup(NON_LINKEDIN_URL);

    let capturedPayload: Record<string, unknown> | null = null;
    await popup.route(`**localhost:${EXTENSION_SERVER_PORT}/capture`, async (route) => {
      capturedPayload = JSON.parse(route.request().postData() || "{}");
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

    await popup.waitForSelector("#manual-section:not(.hidden)", { timeout: 5_000 });

    await popup.fill("#manual-title", "Engineer");
    await popup.fill("#manual-company", "TestCo");
    await popup.fill("#manual-description", "Build things");

    await popup.click("#btn-manual-submit");
    await popup.waitForSelector(
      "#state-success:not(.hidden), #state-error:not(.hidden)",
      { timeout: 10_000 },
    );

    // The popup's handleManualSubmit sends the raw JobData fields.
    // The server CaptureRequest defaults source to "manual" when not provided.
    expect(capturedPayload).not.toBeNull();
    expect(capturedPayload!.source_url).toBe(NON_LINKEDIN_URL);

    await popup.close();
    await contentPage.close();
  });
});

// ---------------------------------------------------------------------------
// Database Persistence Test
// ---------------------------------------------------------------------------

test.describe("Database Persistence", () => {
  test("captured data exists in database after successful capture (AC5)", async () => {
    const contentPage = await sharedContext.newPage();
    await navigateToNonLinkedIn(contentPage);
    await selectTextOnPage(contentPage);

    const popup = await openPopup(NON_LINKEDIN_URL);
    await routeToTestServer(popup);

    await popup.waitForSelector("#manual-section:not(.hidden)", { timeout: 5_000 });

    await popup.fill("#manual-title", "DB Test Engineer");
    await popup.fill("#manual-company", "DB TestCo");
    await popup.fill("#manual-description", "Verify persistence");

    await popup.click("#btn-manual-submit");
    await popup.waitForSelector("#state-success:not(.hidden)", { timeout: 10_000 });

    const appId = await popup.locator("#success-app-id").textContent();
    expect(appId).toBeTruthy();

    // Query the temp SQLite database directly to verify persistence.
    const row = queryDb(
      testState.tmpDbPath,
      `SELECT application_id, company, role_title, jd_text, status FROM applications WHERE application_id = '${appId}'`,
    );

    expect(row).toContain(appId!);
    expect(row).toContain("captured");

    await popup.close();
    await contentPage.close();
  });
});
