/**
 * MV3 Service Worker for the Job App Asset Pipeline extension.
 *
 * Listens for "scan-tabs" messages from the popup, discovers all open
 * LinkedIn job tabs, messages each tab's content script to extract job data,
 * and returns aggregated results.
 */

import type { TabJobResult, ScanTabsResponse } from "./types.js";
import type { WorkArrangement, EmploymentType, SeniorityLevel } from "./selectors.js";

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });

interface ExtractionResponse {
  data: {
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
  };
  error?: string;
}

function makeFailedResult(tabId: number, tabUrl: string, status: TabJobResult["status"], error: string): TabJobResult {
  return {
    tabId,
    tabUrl,
    status,
    job_title: null,
    company: null,
    location: null,
    description: null,
    source_url: tabUrl,
    captured_at: new Date().toISOString(),
    linkedin_job_id: null,
    work_arrangement: null,
    employment_type: null,
    seniority_level: null,
    error,
  };
}

async function extractFromTab(tab: chrome.tabs.Tab): Promise<TabJobResult> {
  const tabId = tab.id!;
  const tabUrl = tab.url ?? "";

  try {
    const response = await chrome.tabs.sendMessage(tabId, { action: "extract-job" }) as ExtractionResponse;

    if (!response || !response.data) {
      return makeFailedResult(tabId, tabUrl, "extraction-failed", "No response from content script.");
    }

    const { data } = response;

    const allNull =
      data.job_title === null &&
      data.company === null &&
      data.location === null &&
      data.description === null;

    if (allNull) {
      return makeFailedResult(tabId, tabUrl, "extraction-failed", "Could not extract any job data. Refresh the tab and try again.");
    }

    return {
      tabId,
      tabUrl,
      status: "ok",
      job_title: data.job_title,
      company: data.company,
      location: data.location,
      description: data.description,
      source_url: data.source_url,
      captured_at: data.captured_at,
      linkedin_job_id: data.linkedin_job_id,
      work_arrangement: data.work_arrangement,
      employment_type: data.employment_type,
      seniority_level: data.seniority_level,
    };
  } catch {
    return makeFailedResult(tabId, tabUrl, "content-script-missing", "Content script not loaded. Refresh the page.");
  }
}

chrome.runtime.onMessage.addListener(
  (
    message: unknown,
    _sender: chrome.runtime.MessageSender,
    sendResponse: (response: ScanTabsResponse) => void,
  ): boolean | undefined => {
    if (
      typeof message === "object" &&
      message !== null &&
      (message as Record<string, unknown>).action === "scan-tabs"
    ) {
      // Must return true to indicate async sendResponse
      (async () => {
        const tabs = await chrome.tabs.query({
          url: [
            "https://www.linkedin.com/jobs/*",
            "https://linkedin.com/jobs/*",
          ],
        });

        const results = await Promise.all(
          tabs.filter((t) => t.id !== undefined).map(extractFromTab),
        );

        sendResponse({ results });
      })();
      return true;
    }
    return undefined;
  },
);
