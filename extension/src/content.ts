/**
 * Content script for LinkedIn job posting DOM extraction.
 *
 * Injected into LinkedIn job pages via manifest.json content_scripts.
 * Listens for "extract-job" messages from the popup and responds with
 * a structured JobData object extracted from the current page DOM.
 *
 * All DOM selectors are imported from selectors.ts — never hardcoded here.
 */

import {
  JOB_TITLE, JOB_TITLE_FALLBACKS,
  COMPANY_NAME, COMPANY_NAME_FALLBACKS,
  JOB_LOCATION,
  JD_BODY, JD_BODY_FALLBACKS,
  JOB_INSIGHT_CONTAINER,
  WORK_ARRANGEMENTS, EMPLOYMENT_TYPES, SENIORITY_LEVELS,
  type WorkArrangement, type EmploymentType, type SeniorityLevel,
} from "./selectors.js";

/** Structured job data extracted from a LinkedIn job posting page. */
export interface JobData {
  job_title: string | null;
  company: string | null;
  location: string | null;
  description: string | null;
  source_url: string;
  captured_at: string;
  linkedin_job_id: string | null;
  work_arrangement: WorkArrangement | null;
  employment_type: EmploymentType | null;
  seniority_level: SeniorityLevel | null;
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
 * Try primary selector, then each fallback in order.
 * Returns the first non-null result.
 */
function extractFieldWithFallbacks(primary: string, fallbacks: string[]): string | null {
  const result = extractField(primary);
  if (result !== null) return result;
  for (const fb of fallbacks) {
    const fbResult = extractField(fb);
    if (fbResult !== null) return fbResult;
  }
  return null;
}

/**
 * Extract LinkedIn job ID from the current URL.
 * Handles both search pages (?currentJobId=XXX) and direct job pages (/jobs/view/XXX/).
 */
function extractLinkedInJobId(): string | null {
  const url = window.location.href;
  const searchMatch = url.match(/currentJobId=(\d+)/);
  if (searchMatch) return searchMatch[1];
  const viewMatch = url.match(/\/jobs\/view\/(\d+)/);
  if (viewMatch) return viewMatch[1];
  return null;
}

/**
 * Extract job insight metadata from top card buttons.
 * LinkedIn renders work arrangement, employment type, and seniority as buttons.
 */
function extractJobInsights(): {
  work_arrangement: WorkArrangement | null;
  employment_type: EmploymentType | null;
  seniority_level: SeniorityLevel | null;
} {
  let work_arrangement: WorkArrangement | null = null;
  let employment_type: EmploymentType | null = null;
  let seniority_level: SeniorityLevel | null = null;

  // Scope button scanning to job insight container to avoid picking up
  // sidebar filter buttons. Falls back to all buttons if container not found.
  const insightContainer = document.querySelector(JOB_INSIGHT_CONTAINER);
  const buttons = insightContainer
    ? insightContainer.querySelectorAll("button")
    : document.querySelectorAll(".job-details-jobs-unified-top-card button");

  for (const button of buttons) {
    const text = button.textContent?.trim() ?? "";
    if (!text || text.length > 50) continue;

    if (!work_arrangement && (WORK_ARRANGEMENTS as readonly string[]).includes(text)) {
      work_arrangement = text as WorkArrangement;
    }
    if (!employment_type && (EMPLOYMENT_TYPES as readonly string[]).includes(text)) {
      employment_type = text as EmploymentType;
    }
    if (!seniority_level && (SENIORITY_LEVELS as readonly string[]).includes(text)) {
      seniority_level = text as SeniorityLevel;
    }
  }

  return { work_arrangement, employment_type, seniority_level };
}

/**
 * Clean the source URL by removing tracking parameters.
 * Keeps the essential job URL structure.
 */
function cleanSourceUrl(): string {
  const url = new URL(window.location.href);
  // Keep only meaningful params
  const keepers = ["currentJobId", "keywords", "location", "geoId"];
  const cleaned = new URL(url.pathname, url.origin);
  for (const key of keepers) {
    const val = url.searchParams.get(key);
    if (val) cleaned.searchParams.set(key, val);
  }
  return cleaned.toString();
}

/**
 * Extract structured job data from the current LinkedIn page DOM.
 */
export function extractJobData(): ExtractionResponse {
  const rawTitle = extractFieldWithFallbacks(JOB_TITLE, JOB_TITLE_FALLBACKS);
  const rawCompany = extractFieldWithFallbacks(COMPANY_NAME, COMPANY_NAME_FALLBACKS);
  const rawLocation = extractField(JOB_LOCATION);
  const rawDescription = extractFieldWithFallbacks(JD_BODY, JD_BODY_FALLBACKS);

  const insights = extractJobInsights();

  const data: JobData = {
    job_title: rawTitle !== null ? normalizeInlineText(rawTitle) : null,
    company: rawCompany !== null ? normalizeInlineText(rawCompany) : null,
    location: rawLocation !== null ? normalizeInlineText(rawLocation) : null,
    description: rawDescription !== null ? normalizeDescriptionText(rawDescription) : null,
    source_url: cleanSourceUrl(),
    captured_at: new Date().toISOString(),
    linkedin_job_id: extractLinkedInJobId(),
    work_arrangement: insights.work_arrangement,
    employment_type: insights.employment_type,
    seniority_level: insights.seniority_level,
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
