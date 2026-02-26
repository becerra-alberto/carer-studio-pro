---
id: "8.6"
epic: 8
title: "Run Output Serving"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["6.2"]
---

# Story 8.6 — Run Output Serving

## User Story
As a GUI user, I want to download generated PDFs and preview resume/cover letter HTML inline so that Gate C can render document previews in an iframe and offer download links without exposing raw filesystem paths.

## Technical Context

Two new endpoints for serving run outputs:

### Endpoint 1: `GET /api/v1/runs/{run_id}/outputs/{filename}`

Serves generated PDF files from the run's output directory. Security is critical: the filename must be validated against the `run_outputs` table to prevent path traversal attacks.

Implementation:
1. Query `run_outputs` for the given `run_id` to get the `delivery_directory` and known output filenames.
2. Validate that `filename` matches one of the known outputs (exact string match, no path components allowed).
3. Reject any `filename` containing `/`, `..`, or `\` with a 403.
4. Construct the full filesystem path: `{delivery_directory}/{filename}`.
5. Verify the file exists on disk. If not, return 404.
6. Return the file with `Content-Type: application/pdf` for `.pdf` files using `FileResponse`.

### Endpoint 2: `GET /api/v1/runs/{run_id}/preview/{type}`

Where `type` is `resume` or `cover_letter`. Returns rendered HTML for iframe preview in Gate C.

Implementation:
1. Query the run's outputs to find the HTML intermediate file for the given type.
2. The renderer already produces HTML as an intermediate step before PDF conversion. The HTML path is stored in `run_outputs` or can be derived from the PDF path by replacing `.pdf` with `.html`.
3. Read the HTML file from disk and return it with `Content-Type: text/html`.
4. If the run has no outputs for the given type, return 404.

Both endpoints use `_get_db_connection()` with try/finally cleanup. The `run_id` is validated against the `runs` table first — unknown run_id returns 404.

## Acceptance Criteria

### AC1: Serve PDF file
- **Given** a completed run with id="run-1" that has a `resume.pdf` in its output directory
- **When** I call `GET /api/v1/runs/run-1/outputs/resume.pdf`
- **Then** the response is 200 with `Content-Type: application/pdf` and the file contents

### AC2: Path traversal prevention
- **Given** a run with id="run-1"
- **When** I call `GET /api/v1/runs/run-1/outputs/../../etc/passwd`
- **Then** the response is 403 (or 404) — the path traversal attempt is rejected

### AC3: Filename not in known outputs
- **Given** a run with id="run-1" whose `run_outputs` only lists `resume.pdf` and `cover_letter.pdf`
- **When** I call `GET /api/v1/runs/run-1/outputs/secret.txt`
- **Then** the response is 404 because `secret.txt` is not a known output

### AC4: Nonexistent run
- **Given** no run with id="nonexistent" exists
- **When** I call `GET /api/v1/runs/nonexistent/outputs/resume.pdf`
- **Then** the response is 404

### AC5: File missing from disk
- **Given** a run with id="run-2" whose `run_outputs` lists `resume.pdf` but the file has been deleted from disk
- **When** I call `GET /api/v1/runs/run-2/outputs/resume.pdf`
- **Then** the response is 404 with an error indicating the file is not found on disk

### AC6: Preview resume HTML
- **Given** a completed run with id="run-3" that has a rendered HTML resume intermediate
- **When** I call `GET /api/v1/runs/run-3/preview/resume`
- **Then** the response is 200 with `Content-Type: text/html` and valid HTML content

### AC7: Preview cover letter HTML
- **Given** a completed run with id="run-4" that has a rendered HTML cover letter
- **When** I call `GET /api/v1/runs/run-4/preview/cover_letter`
- **Then** the response is 200 with `Content-Type: text/html` and valid HTML content

### AC8: Preview invalid type
- **Given** a completed run with id="run-5"
- **When** I call `GET /api/v1/runs/run-5/preview/invalid_type`
- **Then** the response is 422 (validation error — type must be `resume` or `cover_letter`)

### AC9: Preview not available
- **Given** a run with id="run-6" that has not yet generated HTML output
- **When** I call `GET /api/v1/runs/run-6/preview/resume`
- **Then** the response is 404 with an error indicating no preview is available

## Test Definition

### Unit Tests
- `test_serve_pdf_output` — Create mock run with PDF file on disk; verify 200 with correct Content-Type and content
- `test_path_traversal_rejected` — Request with `../` in filename; verify 403/404
- `test_backslash_traversal_rejected` — Request with `..\\` in filename; verify 403/404
- `test_filename_not_in_outputs` — Request filename not listed in `run_outputs`; verify 404
- `test_nonexistent_run` — Request outputs for unknown run_id; verify 404
- `test_file_missing_from_disk` — Known output but deleted from disk; verify 404
- `test_preview_resume_html` — Create run with HTML resume; verify 200 with text/html Content-Type
- `test_preview_cover_letter_html` — Create run with HTML cover letter; verify 200 with text/html
- `test_preview_invalid_type` — Request preview with type other than resume/cover_letter; verify 422
- `test_preview_not_available` — Run without HTML output; verify 404

### Integration/E2E Tests
- Playwright test: start server, create a run with mock output files, then verify PDF download and HTML preview endpoints. Port 18104.

## Files to Create/Modify
- `server/main.py` — Add `GET /api/v1/runs/{run_id}/outputs/{filename}` and `GET /api/v1/runs/{run_id}/preview/{type}` handlers (modify)
- `server/models.py` — Add Literal type for preview type validation if needed (modify)
