/**
 * Centralized LinkedIn DOM selectors and server configuration.
 *
 * All LinkedIn DOM selectors live here — they must never be hardcoded
 * elsewhere in the codebase. When LinkedIn changes its DOM, update
 * only this file.
 *
 * Validated against live LinkedIn DOM: 2026-02-21
 *
 * NOTE: These BEM selectors only apply to the two-panel search layout
 * (/jobs/search/?currentJobId=XXX). The direct job URL layout (/jobs/view/XXX/)
 * uses obfuscated CSS classes — see content.ts fallback extractors for that path.
 */

// ---------------------------------------------------------------------------
// LinkedIn Job Posting DOM Selectors
// ---------------------------------------------------------------------------

/** CSS selector for the job title element on a LinkedIn job posting page. */
export const JOB_TITLE: string =
  ".job-details-jobs-unified-top-card__job-title h1";

/** Fallback selectors for job title, tried in order if primary fails. */
export const JOB_TITLE_FALLBACKS: string[] = [
  ".job-details-jobs-unified-top-card__job-title",
  ".jobs-unified-top-card__job-title",
  "h1.t-24",
  ".jobs-unified-top-card h1",
];

/** CSS selector for the company name element. */
export const COMPANY_NAME: string =
  ".job-details-jobs-unified-top-card__company-name a";

/** Fallback selectors for company name. */
export const COMPANY_NAME_FALLBACKS: string[] = [
  ".job-details-jobs-unified-top-card__company-name",
  ".jobs-unified-top-card__company-name",
];

/** CSS selector for the job location element. */
export const JOB_LOCATION: string =
  ".job-details-jobs-unified-top-card__primary-description-container .tvm__text";

/** CSS selector for the full job description body. */
export const JD_BODY: string = ".jobs-description__content .jobs-box__html-content";

/** Fallback selectors for job description. */
export const JD_BODY_FALLBACKS: string[] = [
  ".jobs-description__content",
  ".jobs-description-content__text",
  ".show-more-less-html__markup",
];

/**
 * CSS selector for the primary description container (location + posted date + applicants).
 * Used as fallback for metadata extraction.
 */
export const PRIMARY_DESCRIPTION_CONTAINER: string =
  ".job-details-jobs-unified-top-card__primary-description-container";

/**
 * CSS selector for the job detail container that holds work arrangement and employment
 * type buttons. Scoped to the job detail panel to avoid picking up sidebar filter buttons.
 */
export const JOB_INSIGHT_CONTAINER: string =
  ".job-details-fit-level-preferences";

/**
 * Known work arrangement values that appear as button text
 * in the job insight section of the top card.
 */
export const WORK_ARRANGEMENTS = ["Remote", "On-site", "Hybrid"] as const;
export type WorkArrangement = typeof WORK_ARRANGEMENTS[number];

/**
 * Known employment type values that appear as button text
 * in the job insight section of the top card.
 */
export const EMPLOYMENT_TYPES = [
  "Full-time", "Part-time", "Contract", "Temporary",
  "Internship", "Volunteer", "Other",
] as const;
export type EmploymentType = typeof EMPLOYMENT_TYPES[number];

/**
 * Known seniority level values.
 */
export const SENIORITY_LEVELS = [
  "Internship", "Entry level", "Associate", "Mid-Senior level",
  "Director", "Executive",
] as const;
export type SeniorityLevel = typeof SENIORITY_LEVELS[number];

// ---------------------------------------------------------------------------
// Server Configuration
// ---------------------------------------------------------------------------

/** Default port for the local FastAPI server. */
export const SERVER_PORT: number = 8099;

/**
 * Construct the base URL for the local server.
 *
 * @param port - Override the default server port. Defaults to {@link SERVER_PORT}.
 * @returns Base URL string, e.g. `"http://localhost:8099"`.
 */
export function getServerUrl(port: number = SERVER_PORT): string {
  return `http://localhost:${port}`;
}
