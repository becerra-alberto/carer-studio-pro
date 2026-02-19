/**
 * Centralized LinkedIn DOM selectors and server configuration.
 *
 * All LinkedIn DOM selectors live here — they must never be hardcoded
 * elsewhere in the codebase. When LinkedIn changes its DOM, update
 * only this file.
 */

// ---------------------------------------------------------------------------
// LinkedIn Job Posting DOM Selectors
// ---------------------------------------------------------------------------

/** CSS selector for the job title element on a LinkedIn job posting page. */
export const JOB_TITLE: string =
  ".job-details-jobs-unified-top-card__job-title h1";

/** CSS selector for the company name element. */
export const COMPANY_NAME: string =
  ".job-details-jobs-unified-top-card__company-name a";

/** CSS selector for the job location element. */
export const JOB_LOCATION: string =
  ".job-details-jobs-unified-top-card__primary-description-container .tvm__text";

/** CSS selector for the full job description body. */
export const JD_BODY: string = ".jobs-description__content .jobs-box__html-content";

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
