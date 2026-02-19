---
id: "6.1"
epic: 6
title: "Playwright Tests for LinkedIn Auto-Extraction, Manual Fallback, and Capture Confirmation"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: large
depends_on: ["1.2", "2.2", "2.3", "4.1", "4.3"]
---

# Story 6.1 — Playwright Tests for LinkedIn Auto-Extraction, Manual Fallback, and Capture Confirmation

## User Story
As a developer, I want Playwright e2e tests covering the full capture workflow — LinkedIn auto-extraction, manual fallback, and capture confirmation — so that I can verify the extension and server work together end-to-end and regressions in the capture flow are caught before deployment.

## Technical Context
These tests validate the complete Module A workflow: user clicks the extension, job data is extracted from the page, a preview is shown, user confirms, data is POSTed to the server, and a success message is displayed. The tests use the infrastructure from Story 4.3 (Playwright config, server lifecycle) and the mock LinkedIn HTML from Story 4.1.

Test approach:
- Tests load the mock LinkedIn HTML fixture (`tests/fixtures/linkedin_mock.html`) via a local file server or `file://` protocol, then interact with the extension popup.
- The extension is loaded as an unpacked Chromium extension from `extension/dist/`.
- The FastAPI server is already running (started by global setup) with a temp SQLite database.
- For LinkedIn auto-extraction tests: the mock HTML contains all required DOM elements matching `selectors.ts`, so auto-extraction should succeed completely.
- For manual fallback tests: a separate page without LinkedIn-matching selectors is loaded, triggering the manual input UI.
- All assertions check visible UI state (popup text, field values) and server-side state (querying the temp DB or the `/status` endpoint).

Key challenge: Playwright extension testing requires a persistent Chromium context with the extension loaded. The popup is accessed via `chrome-extension://{extensionId}/popup.html`. The extension ID is determined at runtime from the loaded extension.

## Acceptance Criteria

### AC1: LinkedIn Auto-Extraction Shows Correct Preview
- **Given** the mock LinkedIn HTML page is loaded in the browser
- **When** the user clicks the extension icon and triggers "Capture Job"
- **Then** the popup preview displays the job title ("Senior Software Engineer"), company name ("Acme Corp"), and the first ~100 characters of the JD body, all matching the fixture content

### AC2: Confirmed Capture Posts to Server and Shows Success
- **Given** the preview is displayed after auto-extraction
- **When** the user clicks the confirm/submit button
- **Then** the extension sends a POST to `/capture` with the extracted data, the server returns a 201 with an `application_id`, and the popup displays "Captured: Senior Software Engineer at Acme Corp -- ID: {uuid}" with a success indicator

### AC3: Manual Fallback Shows Editable Fields on Non-LinkedIn Page
- **Given** a page without LinkedIn DOM selectors is loaded
- **When** the user opens the extension popup
- **Then** the manual fallback UI is presented with editable input fields for company name, job title, location, and a textarea for JD body; fields may be pre-populated with partial data or empty

### AC4: Manual Fallback Submission Succeeds
- **Given** the manual fallback UI is displayed
- **When** the user fills in all required fields (company: "TestCo", title: "Engineer", JD: "Build things") and clicks submit
- **Then** the capture is POSTed to the server with `source: "manual"`, the server returns success, and the popup displays the confirmation message with an `application_id`

### AC5: Captured Data Exists in Database
- **Given** a successful capture (either auto or manual) has completed
- **When** the temp SQLite database is queried for the `applications` table
- **Then** a row exists with the captured `company`, `role_title`, `jd_text`, `source_url`, and `status = "captured"`

## Test Definition

### Unit Tests
- Not applicable — these are e2e tests.

### Integration/E2E Tests (if applicable)
- `test_linkedin_auto_extraction_preview`: Navigate to mock LinkedIn page, click Capture Job, assert popup shows correct title, company, and JD snippet.
- `test_linkedin_auto_extraction_confirm_success`: After preview, click confirm, assert success message with application_id displayed.
- `test_linkedin_extraction_captures_all_fields`: After successful capture, verify server received `source: "linkedin"`, `source_url` matches page URL, `captured_at` is a valid ISO timestamp.
- `test_manual_fallback_on_non_linkedin_page`: Navigate to a generic HTML page (no LinkedIn selectors), open extension, assert manual input fields are visible.
- `test_manual_fallback_submit_succeeds`: Fill manual fields, submit, assert success message with application_id.
- `test_manual_fallback_source_is_manual`: After manual capture, query DB or verify POST payload has `source: "manual"`.
- `test_captured_data_persisted_in_db`: After any successful capture, query the temp SQLite DB and assert the row exists with matching field values.
- `test_preview_shows_truncated_jd`: Assert the preview JD text is approximately 100 characters (not the full JD body).
- `test_capture_button_disabled_during_submission`: Click confirm, assert the button is disabled while the request is in flight (prevents double-submit).

## Files to Create/Modify
- `tests/e2e/capture.spec.ts` — Playwright e2e tests for LinkedIn auto-extraction, preview, confirmation, manual fallback input, and database persistence verification (create)
