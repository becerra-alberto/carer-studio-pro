---
id: "2.3"
epic: 2
title: "Implement Popup UI with Preview, Confirmation, Manual Fallback, and Error Handling"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: large
depends_on: ["2.1", "2.2"]
---

# Story 2.3 — Implement Popup UI with Preview, Confirmation, Manual Fallback, and Error Handling

## User Story
As a job seeker, I want a popup interface that previews extracted job data, lets me confirm or cancel before sending, provides a manual text-selection fallback, and shows clear error messages so that I always know what happened and can capture jobs even when auto-extraction fails.

## Technical Context
The popup is the primary user interface for the extension. It orchestrates the full capture flow: trigger extraction from the content script, preview the results, allow confirmation or cancellation, POST confirmed data to the local FastAPI server, and display the outcome. It also provides a manual fallback mode for when auto-extraction fails or the user is on a non-LinkedIn page.

Key decisions:
- The popup reads the server port from the config exported by `selectors.ts` via `getServerUrl()` — the port is never hardcoded in fetch calls.
- The popup sends `{ action: "extract-job" }` to the content script via `chrome.tabs.sendMessage`.
- Preview shows job title, company, and first ~100 characters of the JD for quick verification.
- Manual fallback is always available: if the user has selected text on the page, the popup detects it and offers editable fields (title, company, location, description) pre-filled with the selection in the description field.
- Every error state produces a specific, human-readable message. No silent failures, no generic "Something went wrong."
- On successful POST, the popup displays the `application_id` returned by the server.
- The UI has clear visual states: idle, extracting, preview, sending, success, and error.

## Acceptance Criteria

### AC1: Capture Flow — Auto-Extraction and Preview
- **Given** the popup is opened on a LinkedIn job page
- **When** the user clicks the "Capture Job" button
- **Then** the popup sends an extraction message to the content script, displays a loading state during extraction, and upon receiving the `JobData` response shows a preview card with the job title, company name, and first ~100 characters of the description followed by an ellipsis if truncated. The preview includes "Confirm" and "Cancel" buttons.

### AC2: Capture Flow — Confirmation and Server Submission
- **Given** the popup is showing a job data preview
- **When** the user clicks "Confirm"
- **Then** the popup POSTs the full `JobData` payload to `{getServerUrl()}/capture` as JSON, shows a sending/loading state during the request, and on success displays a confirmation message including the `application_id` from the server response.

### AC3: Manual Fallback with Editable Fields
- **Given** the user has selected text on any web page (LinkedIn or otherwise)
- **When** the popup is opened
- **Then** the popup detects the text selection via `chrome.scripting.executeScript`, shows a "Manual Capture" section with editable input fields for job title, company, location, and a textarea for description (pre-filled with the selected text). The user can edit all fields and submit. The source URL is auto-filled from the current tab URL and the timestamp is auto-generated.

### AC4: Specific Error Messages for Every Failure State
- **Given** a failure occurs at any stage of the capture flow
- **When** the error is displayed to the user
- **Then** each error state shows a specific message:
  - Server unreachable: `"Cannot reach local server at {url}. Make sure the ingestion server is running."`
  - Server validation error (4xx): displays the error message from the server's JSON response body.
  - Network error: `"Network error while sending data. Check your connection and try again."`
  - Content script not loaded: `"Could not communicate with the page. Try refreshing the page and reopening the extension."`
  - No data extracted and no text selected: `"No job data found on this page. Select text on the page for manual capture."`

### AC5: UI State Validation and Robustness
- **Given** the popup is in any state (idle, extracting, preview, sending, success, error)
- **When** the user interacts with it
- **Then** buttons are disabled appropriately during async operations (no double-submits), the Cancel button from preview returns to idle state, the error state includes a "Try Again" button that resets to idle, and all transitions between states are visually clear with no flickering or layout shifts.

## Test Definition

### Unit Tests
- Verify clicking "Capture Job" sends `{ action: "extract-job" }` message to the active tab's content script.
- Verify preview card renders job title, company, and truncated description (exactly ~100 chars + ellipsis) from a mock `JobData` response.
- Verify preview card shows full description without ellipsis when description is under 100 characters.
- Verify "Confirm" triggers a `POST` to `{getServerUrl()}/capture` with the correct JSON payload including all `JobData` fields.
- Verify successful server response displays the `application_id` in the success message.
- Verify server unreachable (fetch throws `TypeError`) shows the specific unreachable error message including the URL.
- Verify server 422 response displays the validation error message from the response body.
- Verify server 500 response displays `"Server error. Please check the ingestion server logs."`.
- Verify manual fallback mode renders editable fields pre-filled with selected text in the description textarea.
- Verify manual fallback submit constructs a valid `JobData` from the form fields with auto-generated `source_url` and `captured_at`.
- Verify buttons are disabled during extraction and submission to prevent double-clicks.
- Verify "Cancel" from preview state returns UI to idle state.
- Verify "Try Again" from error state returns UI to idle state.
- Verify the popup never hardcodes a port number — all server URLs come from `getServerUrl()`.

### Integration/E2E Tests (if applicable)
- Open popup on a LinkedIn job page, click Capture, verify preview appears, confirm, and verify success with `application_id` (requires running local server).
- Open popup on a non-LinkedIn page with text selected, verify manual fallback appears, fill fields, submit, and verify success.
- Open popup with local server stopped, attempt capture, and verify the specific "Cannot reach local server" error message appears.

## Files to Create/Modify
- `extension/src/popup.ts` — Popup logic: extraction orchestration, preview rendering, confirmation flow, manual fallback, server communication, error handling with specific messages (create)
- `extension/src/popup.html` — Popup HTML structure with sections for each UI state: idle, preview, manual capture, success, error (create)
- `extension/src/popup.css` — Popup styles for all UI states with clear visual transitions (create)
