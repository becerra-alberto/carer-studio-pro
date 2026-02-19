/**
 * Content script for LinkedIn job posting DOM extraction.
 *
 * Injected into LinkedIn job pages via manifest.json content_scripts.
 * Listens for "extract-job" messages from the popup and responds with
 * a structured JobData object extracted from the current page DOM.
 *
 * All DOM selectors are imported from selectors.ts — never hardcoded here.
 */

import { JOB_TITLE, COMPANY_NAME, JOB_LOCATION, JD_BODY } from "./selectors.js";

/** Structured job data extracted from a LinkedIn job posting page. */
export interface JobData {
  job_title: string | null;
  company: string | null;
  location: string | null;
  description: string | null;
  source_url: string;
  captured_at: string;
}

/** Response sent back to the popup after extraction. */
export interface ExtractionResponse {
  data: JobData;
  error?: string;
}

/**
 * Normalize inline text: trim and collapse all whitespace to single spaces.
 * Used for job title, company name, and location.
 */
export function normalizeInlineText(raw: string): string {
  return raw.replace(/\s+/g, " ").trim();
}

/**
 * Normalize description text: trim, collapse runs of 3+ newlines to 2,
 * and collapse runs of spaces/tabs (not newlines) within lines to single space.
 */
export function normalizeDescriptionText(raw: string): string {
  return raw
    .replace(/[^\S\n]+/g, " ")       // collapse spaces/tabs (not newlines) to single space
    .replace(/\n{3,}/g, "\n\n")      // collapse 3+ newlines to double newline
    .replace(/^\s+|\s+$/g, "")        // trim leading/trailing whitespace
    .replace(/^ +| +$/gm, "");        // trim leading/trailing spaces per line
}

/**
 * Extract a text field from the DOM using the given selector.
 * Returns null if the element is not found or has no text content.
 */
function extractField(selector: string): string | null {
  const el = document.querySelector(selector);
  if (!el || !el.textContent) return null;
  const text = el.textContent;
  return text.trim().length === 0 ? null : text;
}

/**
 * Extract structured job data from the current LinkedIn page DOM.
 */
export function extractJobData(): ExtractionResponse {
  const rawTitle = extractField(JOB_TITLE);
  const rawCompany = extractField(COMPANY_NAME);
  const rawLocation = extractField(JOB_LOCATION);
  const rawDescription = extractField(JD_BODY);

  const data: JobData = {
    job_title: rawTitle !== null ? normalizeInlineText(rawTitle) : null,
    company: rawCompany !== null ? normalizeInlineText(rawCompany) : null,
    location: rawLocation !== null ? normalizeInlineText(rawLocation) : null,
    description: rawDescription !== null ? normalizeDescriptionText(rawDescription) : null,
    source_url: window.location.href,
    captured_at: new Date().toISOString(),
  };

  const allNull =
    data.job_title === null &&
    data.company === null &&
    data.location === null &&
    data.description === null;

  const response: ExtractionResponse = { data };

  if (allNull) {
    response.error =
      "Could not extract any job data from this page. Try selecting text manually.";
  }

  return response;
}

// ---------------------------------------------------------------------------
// Message listener — only responds to { action: "extract-job" }
// ---------------------------------------------------------------------------

chrome.runtime.onMessage.addListener(
  (
    message: unknown,
    _sender: chrome.runtime.MessageSender,
    sendResponse: (response: ExtractionResponse) => void,
  ): boolean | undefined => {
    if (
      typeof message === "object" &&
      message !== null &&
      (message as Record<string, unknown>).action === "extract-job"
    ) {
      const response = extractJobData();
      sendResponse(response);
    }
    // Return undefined for messages we don't handle (synchronous, no response).
    return undefined;
  },
);
