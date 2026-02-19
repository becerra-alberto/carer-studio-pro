---
id: "2.2"
epic: 2
title: "Implement Content Script for LinkedIn DOM Extraction"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["2.1"]
---

# Story 2.2 — Implement Content Script for LinkedIn DOM Extraction

## User Story
As a job seeker using the Chrome extension on LinkedIn, I want the extension to automatically extract job posting details from the current page so that I can capture structured job data without manual copy-pasting.

## Technical Context
The content script is injected into LinkedIn job pages and extracts structured data from the DOM using selectors imported exclusively from `extension/src/selectors.ts`. It communicates with the popup via Chrome's `runtime.onMessage` API. The extraction produces a `JobData` object containing: job title, company name, location, full JD text, source URL, and capture timestamp.

Key decisions:
- The content script listens for a `"extract-job"` message from the popup and responds with extracted data.
- All DOM queries use selectors from the centralized selectors module — no hardcoded selectors in this file.
- Extraction is graceful: if any individual field cannot be extracted, it returns `null` for that field rather than failing entirely. This allows partial captures.
- The `source_url` is taken from `window.location.href` and `captured_at` is an ISO 8601 timestamp.
- Text content is trimmed and normalized (collapse whitespace) before returning.

## Acceptance Criteria

### AC1: Message-Driven Extraction
- **Given** the content script is injected into a LinkedIn job page
- **When** the popup sends a `{ action: "extract-job" }` message
- **Then** the content script responds with a `JobData` object containing `job_title`, `company`, `location`, `description`, `source_url`, and `captured_at` fields.

### AC2: Correct Field Extraction
- **Given** a LinkedIn job posting page with all standard elements present
- **When** extraction runs
- **Then** `job_title` contains the job title text, `company` contains the company name, `location` contains the job location, `description` contains the full JD body text (trimmed, whitespace-normalized), `source_url` matches the current page URL, and `captured_at` is a valid ISO 8601 timestamp.

### AC3: Graceful Partial Extraction
- **Given** a LinkedIn page where one or more job elements are missing or have changed selectors
- **When** extraction runs
- **Then** the content script returns the `JobData` object with `null` for any fields that could not be extracted, and non-null values for fields that were successfully extracted. It does not throw or return an error for missing fields.

### AC4: Text Normalization
- **Given** extracted text contains leading/trailing whitespace, multiple consecutive spaces, or excessive newlines
- **When** the text is processed
- **Then** the returned strings are trimmed of leading/trailing whitespace and internal whitespace is collapsed to single spaces (for title, company, location) or normalized newlines (for description body).

### AC5: Extraction Validates Non-Empty Result
- **Given** the content script completes extraction
- **When** the response is constructed
- **Then** if all extractable fields are `null` (complete failure), the response includes an `error` field with the message `"Could not extract any job data from this page. Try selecting text manually."` alongside the null-filled `JobData`.

## Test Definition

### Unit Tests
- Verify that given a mock DOM with all LinkedIn selectors present, extraction returns a fully populated `JobData` with correct values.
- Verify that given a mock DOM missing the job title element, extraction returns `job_title: null` with other fields populated.
- Verify that given a mock DOM missing all job elements, extraction returns all fields as `null` plus the appropriate error message.
- Verify `source_url` is set to the current `window.location.href`.
- Verify `captured_at` is a valid ISO 8601 string within a reasonable time window.
- Verify text normalization: input `"  Senior\n\n  Engineer  "` for title yields `"Senior Engineer"`.
- Verify description normalization preserves paragraph breaks but collapses excessive whitespace.
- Verify the content script only responds to `{ action: "extract-job" }` messages and ignores other message types.

### Integration/E2E Tests (if applicable)
- Load extension on a real LinkedIn job posting page, trigger extraction from popup, and verify returned data matches visible page content.
- Load extension on a non-LinkedIn page, trigger extraction, and verify all fields return `null` with the appropriate error message.

## Files to Create/Modify
- `extension/src/content.ts` — Content script with message listener, DOM extraction logic using imported selectors, text normalization, and graceful error handling (create)
