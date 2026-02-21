/**
 * Side panel script for the Job App Asset Pipeline Chrome extension.
 *
 * Multi-tab flow:
 * 1. On open, sends "scan-tabs" to service worker
 * 2. Displays list of discovered LinkedIn job tabs with checkboxes
 * 3. User selects items and clicks "Send Selected"
 * 4. Sequential POSTs to /capture with per-item progress
 * 5. Results summary with per-item success/failure
 *
 * Manual fallback always available via toggle link at bottom.
 *
 * All server URLs come from getServerUrl() — port is never hardcoded.
 */

import { getServerUrl } from "./selectors.js";
import type { TabJobResult, ScanTabsResponse } from "./types.js";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface CaptureResponse {
  application_id: string;
}

interface SendResult {
  tabId: number;
  label: string;
  success: boolean;
  applicationId?: string;
  error?: string;
}

// ---------------------------------------------------------------------------
// UI State Management
// ---------------------------------------------------------------------------

type UIState = "scanning" | "list" | "empty" | "sending" | "results" | "error";

const STATE_SECTIONS: Record<UIState, string> = {
  scanning: "state-scanning",
  list: "state-list",
  empty: "state-empty",
  sending: "state-sending",
  results: "state-results",
  error: "state-error",
};

let scanResults: TabJobResult[] = [];

function showState(state: UIState): void {
  for (const [key, id] of Object.entries(STATE_SECTIONS)) {
    const el = document.getElementById(id);
    if (el) {
      if (key === state) {
        el.classList.remove("hidden");
      } else {
        el.classList.add("hidden");
      }
    }
  }
}

// ---------------------------------------------------------------------------
// DOM helpers
// ---------------------------------------------------------------------------

function $(id: string): HTMLElement {
  return document.getElementById(id)!;
}

// ---------------------------------------------------------------------------
// Server health check
// ---------------------------------------------------------------------------

async function checkServerHealth(): Promise<boolean> {
  try {
    const response = await fetch(`${getServerUrl()}/status`, { signal: AbortSignal.timeout(3000) });
    return response.ok;
  } catch {
    return false;
  }
}

function updateServerStatus(connected: boolean): void {
  const indicator = $("server-status");
  indicator.className = `server-indicator ${connected ? "connected" : "disconnected"}`;
  indicator.title = connected ? "Server connected" : "Server offline — start with: start_server";
}

// ---------------------------------------------------------------------------
// Error messages
// ---------------------------------------------------------------------------

function getErrorMessage(err: unknown, url: string): string {
  if (err instanceof TypeError) {
    return `Cannot reach local server at ${url}. Make sure the ingestion server is running.`;
  }
  return "Network error while sending data. Check your connection and try again.";
}

async function getServerErrorMessage(response: Response): Promise<string> {
  if (response.status >= 500) {
    return "Server error. Please check the ingestion server logs.";
  }
  try {
    const body = await response.json();
    if (body.detail) {
      if (typeof body.detail === "string") return body.detail;
      return JSON.stringify(body.detail);
    }
    if (body.message) return body.message;
    return JSON.stringify(body);
  } catch {
    return `Server returned status ${response.status}.`;
  }
}

// ---------------------------------------------------------------------------
// Scan and render list
// ---------------------------------------------------------------------------

async function scanTabs(): Promise<void> {
  showState("scanning");

  // Check server health in parallel with tab scan
  const healthCheck = checkServerHealth();

  try {
    const response = await chrome.runtime.sendMessage({ action: "scan-tabs" }) as ScanTabsResponse;

    const serverOk = await healthCheck;
    updateServerStatus(serverOk);

    if (!response || !response.results || response.results.length === 0) {
      showState("empty");
      return;
    }

    scanResults = response.results;
    renderJobList(scanResults);
    showState("list");
  } catch {
    const serverOk = await healthCheck;
    updateServerStatus(serverOk);
    $("error-message").textContent = "Failed to scan tabs. Try closing and reopening the extension.";
    showState("error");
  }
}

function renderJobList(results: TabJobResult[]): void {
  const list = $("job-list") as HTMLUListElement;
  list.innerHTML = "";

  for (const result of results) {
    const li = document.createElement("li");
    li.classList.add("job-item");
    li.dataset.tabId = String(result.tabId);

    if (result.status === "ok") {
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.classList.add("job-checkbox");
      checkbox.dataset.tabId = String(result.tabId);
      checkbox.addEventListener("change", updateSelectionState);
      li.appendChild(checkbox);

      const info = document.createElement("div");
      info.classList.add("job-item-info");

      const title = document.createElement("div");
      title.classList.add("job-item-title");
      title.textContent = result.job_title ?? "(no title)";
      info.appendChild(title);

      const company = document.createElement("div");
      company.classList.add("job-item-company");
      company.textContent = result.company ?? "(no company)";
      info.appendChild(company);

      // Show metadata tags (location, work arrangement, employment type)
      const meta = document.createElement("div");
      meta.classList.add("job-item-meta");
      const tags: string[] = [];
      if (result.location) tags.push(result.location);
      if (result.work_arrangement) tags.push(result.work_arrangement);
      if (result.employment_type) tags.push(result.employment_type);
      if (tags.length > 0) {
        for (const tag of tags) {
          const span = document.createElement("span");
          span.classList.add("meta-tag");
          span.textContent = tag;
          meta.appendChild(span);
        }
      }
      info.appendChild(meta);

      li.appendChild(info);
    } else {
      li.classList.add("disabled");

      const spacer = document.createElement("div");
      spacer.style.width = "16px";
      spacer.style.flexShrink = "0";
      li.appendChild(spacer);

      const info = document.createElement("div");
      info.classList.add("job-item-info");

      const title = document.createElement("div");
      title.classList.add("job-item-title");
      title.textContent = "(extraction failed)";
      info.appendChild(title);

      const error = document.createElement("div");
      error.classList.add("job-item-error");
      error.textContent = result.error ?? "Unknown error";
      info.appendChild(error);

      li.appendChild(info);
    }

    list.appendChild(li);
  }

  updateSelectionState();
}

function getCheckboxes(): HTMLInputElement[] {
  return Array.from(document.querySelectorAll<HTMLInputElement>(".job-checkbox"));
}

function getSelectedResults(): TabJobResult[] {
  const checkedTabIds = new Set(
    getCheckboxes()
      .filter((cb) => cb.checked)
      .map((cb) => Number(cb.dataset.tabId)),
  );
  return scanResults.filter((r) => checkedTabIds.has(r.tabId));
}

function updateSelectionState(): void {
  const checkboxes = getCheckboxes();
  const checkedCount = checkboxes.filter((cb) => cb.checked).length;
  const totalCount = checkboxes.length;

  const selectAll = $("select-all") as HTMLInputElement;
  selectAll.checked = totalCount > 0 && checkedCount === totalCount;
  selectAll.indeterminate = checkedCount > 0 && checkedCount < totalCount;

  $("selected-count").textContent = `${checkedCount} selected`;
  ($("btn-send") as HTMLButtonElement).disabled = checkedCount === 0;
}

function handleSelectAll(): void {
  const selectAll = $("select-all") as HTMLInputElement;
  const checkboxes = getCheckboxes();
  for (const cb of checkboxes) {
    cb.checked = selectAll.checked;
  }
  updateSelectionState();
}

// ---------------------------------------------------------------------------
// Batch send
// ---------------------------------------------------------------------------

async function handleSend(): Promise<void> {
  const selected = getSelectedResults();
  if (selected.length === 0) return;

  showState("sending");

  const results: SendResult[] = [];
  const url = `${getServerUrl()}/capture`;

  for (let i = 0; i < selected.length; i++) {
    const item = selected[i];
    const label = item.job_title ?? item.company ?? "Unknown job";
    $("send-progress").textContent = `Sending ${i + 1} of ${selected.length}...`;

    try {
      const payload = {
        job_title: item.job_title,
        company: item.company,
        location: item.location,
        description: item.description,
        source_url: item.source_url,
        captured_at: item.captured_at,
        linkedin_job_id: item.linkedin_job_id,
        work_arrangement: item.work_arrangement,
        employment_type: item.employment_type,
        seniority_level: item.seniority_level,
      };

      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (!response.ok) {
        const msg = await getServerErrorMessage(response);
        results.push({ tabId: item.tabId, label, success: false, error: msg });
      } else {
        const body: CaptureResponse = await response.json();
        results.push({ tabId: item.tabId, label, success: true, applicationId: body.application_id });
      }
    } catch (err) {
      results.push({ tabId: item.tabId, label, success: false, error: getErrorMessage(err, url) });
    }
  }

  renderResults(results);
}

function renderResults(results: SendResult[]): void {
  const successCount = results.filter((r) => r.success).length;
  const failCount = results.length - successCount;

  const summary = $("results-summary");
  if (failCount === 0) {
    summary.textContent = `All ${successCount} job(s) captured successfully.`;
    summary.className = "success-msg";
  } else if (successCount === 0) {
    summary.textContent = `All ${failCount} job(s) failed to capture.`;
    summary.className = "error-msg";
  } else {
    summary.textContent = `${successCount} succeeded, ${failCount} failed.`;
    summary.className = "";
  }

  const list = $("results-list") as HTMLUListElement;
  list.innerHTML = "";

  for (const result of results) {
    const li = document.createElement("li");
    li.classList.add("result-item");

    const badge = document.createElement("span");
    badge.classList.add("result-badge", result.success ? "success" : "failure");
    badge.textContent = result.success ? "OK" : "FAIL";
    li.appendChild(badge);

    const text = document.createElement("span");
    text.classList.add("result-item-text");
    text.textContent = result.success
      ? result.label
      : `${result.label} — ${result.error}`;
    li.appendChild(text);

    list.appendChild(li);
  }

  showState("results");
}

// ---------------------------------------------------------------------------
// Manual fallback
// ---------------------------------------------------------------------------

async function handleManualSubmit(): Promise<void> {
  ($("btn-manual-submit") as HTMLButtonElement).disabled = true;
  showState("sending");
  $("send-progress").textContent = "Sending...";

  // Get the active tab's URL for source_url
  let sourceUrl = "manual";
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab?.url) sourceUrl = tab.url;
  } catch {
    // Fall back to "manual" if tabs API fails
  }

  const payload = {
    job_title: (($("manual-title") as HTMLInputElement).value || "").trim() || null,
    company: (($("manual-company") as HTMLInputElement).value || "").trim() || null,
    location: (($("manual-location") as HTMLInputElement).value || "").trim() || null,
    description: (($("manual-description") as HTMLTextAreaElement).value || "").trim() || null,
    source_url: sourceUrl,
    captured_at: new Date().toISOString(),
  };

  const url = `${getServerUrl()}/capture`;

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      const msg = await getServerErrorMessage(response);
      $("error-message").textContent = msg;
      showState("error");
      return;
    }

    const body: CaptureResponse = await response.json();
    renderResults([{
      tabId: -1,
      label: payload.job_title ?? "Manual capture",
      success: true,
      applicationId: body.application_id,
    }]);
  } catch (err) {
    $("error-message").textContent = getErrorMessage(err, url);
    showState("error");
  }
}

// ---------------------------------------------------------------------------
// Initialization
// ---------------------------------------------------------------------------

document.addEventListener("DOMContentLoaded", () => {
  // Wire up buttons
  $("select-all").addEventListener("change", handleSelectAll);
  $("btn-send").addEventListener("click", handleSend);
  $("btn-done").addEventListener("click", () => scanTabs());
  $("btn-retry").addEventListener("click", () => scanTabs());
  $("btn-manual-submit").addEventListener("click", handleManualSubmit);

  // Rescan button
  const rescanBtn = document.getElementById("btn-rescan");
  if (rescanBtn) {
    rescanBtn.addEventListener("click", () => scanTabs());
  }

  // Manual fallback toggle
  $("manual-toggle").addEventListener("click", (e) => {
    e.preventDefault();
    const section = $("manual-section");
    section.classList.toggle("hidden");
  });

  // Start scanning
  scanTabs();
});
