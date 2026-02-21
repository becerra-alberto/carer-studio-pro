/**
 * Shared message protocol types for popup <-> service worker <-> content script.
 */

import type { WorkArrangement, EmploymentType, SeniorityLevel } from "./selectors.js";

/** Result of extracting job data from a single LinkedIn tab. */
export interface TabJobResult {
  tabId: number;
  tabUrl: string;
  status: "ok" | "extraction-failed" | "content-script-missing" | "tab-error";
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
  error?: string;
}

/** Response from the service worker after scanning all LinkedIn tabs. */
export interface ScanTabsResponse {
  results: TabJobResult[];
}
