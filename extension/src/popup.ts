/**
 * Popup script for the Job App Asset Pipeline Chrome extension.
 *
 * Orchestrates the full capture flow:
 * 1. Auto-extraction via content script message
 * 2. Preview with confirm/cancel
 * 3. Manual fallback with editable fields
 * 4. POST to local FastAPI server
 * 5. Success/error display with specific messages
 *
 * All server URLs come from getServerUrl() — port is never hardcoded.
 */

import { getServerUrl } from "./selectors.js";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface JobData {
  job_title: string | null;
  company: string | null;
  location: string | null;
  description: string | null;
  source_url: string;
  captured_at: string;
}

interface ExtractionResponse {
  data: JobData;
  error?: string;
}

interface CaptureResponse {
  application_id: string;
}

// ---------------------------------------------------------------------------
// UI State Management
// ---------------------------------------------------------------------------

type UIState = "idle" | "extracting" | "preview" | "sending" | "success" | "error";

const STATE_SECTIONS: Record<UIState, string> = {
  idle: "state-idle",
  extracting: "state-extracting",
  preview: "state-preview",
  sending: "state-sending",
  success: "state-success",
  error: "state-error",
};

let currentJobData: JobData | null = null;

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

function setDisabled(id: string, disabled: boolean): void {
  ($(id) as HTMLButtonElement).disabled = disabled;
}

function truncateDescription(desc: string | null, maxLen: number = 100): string {
  if (!desc) return "(no description)";
  if (desc.length <= maxLen) return desc;
  return desc.slice(0, maxLen) + "...";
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
  // 4xx: try to extract message from response body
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
// Extraction flow
// ---------------------------------------------------------------------------

async function handleCapture(): Promise<void> {
  setDisabled("btn-capture", true);
  showState("extracting");

  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id) {
      showError("Could not communicate with the page. Try refreshing the page and reopening the extension.");
      return;
    }

    const response = await chrome.tabs.sendMessage(tab.id, { action: "extract-job" }) as ExtractionResponse;

    if (!response || !response.data) {
      showError("Could not communicate with the page. Try refreshing the page and reopening the extension.");
      return;
    }

    const { data, error } = response;

    // Check if all fields are null (no data extracted)
    const allNull = data.job_title === null &&
                    data.company === null &&
                    data.location === null &&
                    data.description === null;

    if (allNull && error) {
      showError("No job data found on this page. Select text on the page for manual capture.");
      return;
    }

    // Show preview
    currentJobData = data;
    showPreview(data);
  } catch {
    showError("Could not communicate with the page. Try refreshing the page and reopening the extension.");
  }
}

function showPreview(data: JobData): void {
  $("preview-title").textContent = data.job_title ?? "(not found)";
  $("preview-company").textContent = data.company ?? "(not found)";
  $("preview-description").textContent = truncateDescription(data.description);
  showState("preview");
}

// ---------------------------------------------------------------------------
// Confirmation and server submission
// ---------------------------------------------------------------------------

async function handleConfirm(): Promise<void> {
  if (!currentJobData) return;

  setDisabled("btn-confirm", true);
  setDisabled("btn-cancel", true);
  showState("sending");

  const url = `${getServerUrl()}/capture`;

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(currentJobData),
    });

    if (!response.ok) {
      const msg = await getServerErrorMessage(response);
      showError(msg);
      return;
    }

    const result: CaptureResponse = await response.json();
    showSuccess(result.application_id);
  } catch (err) {
    showError(getErrorMessage(err, url));
  }
}

function handleCancel(): void {
  currentJobData = null;
  showState("idle");
  setDisabled("btn-capture", false);
}

// ---------------------------------------------------------------------------
// Manual fallback
// ---------------------------------------------------------------------------

async function detectSelectedText(): Promise<string | null> {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id) return null;

    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => window.getSelection()?.toString() ?? "",
    });

    if (results && results[0]?.result) {
      const text = results[0].result as string;
      return text.trim().length > 0 ? text.trim() : null;
    }
    return null;
  } catch {
    return null;
  }
}

async function handleManualSubmit(): Promise<void> {
  setDisabled("btn-manual-submit", true);
  showState("sending");

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const sourceUrl = tab?.url ?? "";

  const jobData: JobData = {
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
      body: JSON.stringify(jobData),
    });

    if (!response.ok) {
      const msg = await getServerErrorMessage(response);
      showError(msg);
      return;
    }

    const result: CaptureResponse = await response.json();
    showSuccess(result.application_id);
  } catch (err) {
    showError(getErrorMessage(err, url));
  }
}

// ---------------------------------------------------------------------------
// Success and error display
// ---------------------------------------------------------------------------

function showSuccess(applicationId: string): void {
  $("success-app-id").textContent = applicationId;
  showState("success");
}

function showError(message: string): void {
  $("error-message").textContent = message;
  showState("error");
}

function handleTryAgain(): void {
  currentJobData = null;
  showState("idle");
  setDisabled("btn-capture", false);
  setDisabled("btn-manual-submit", false);
}

// ---------------------------------------------------------------------------
// Initialization
// ---------------------------------------------------------------------------

document.addEventListener("DOMContentLoaded", async () => {
  // Wire up buttons
  $("btn-capture").addEventListener("click", handleCapture);
  $("btn-confirm").addEventListener("click", handleConfirm);
  $("btn-cancel").addEventListener("click", handleCancel);
  $("btn-manual-submit").addEventListener("click", handleManualSubmit);
  $("btn-try-again").addEventListener("click", handleTryAgain);

  // Check for selected text to show manual fallback
  const selectedText = await detectSelectedText();
  if (selectedText) {
    $("manual-section").classList.remove("hidden");
    ($("manual-description") as HTMLTextAreaElement).value = selectedText;
  }
});
