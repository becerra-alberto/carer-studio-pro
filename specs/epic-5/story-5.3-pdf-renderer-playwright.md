---
id: "5.3"
epic: 5
title: "PDF Renderer via Playwright"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: medium
depends_on: ["5.2"]
batch: 4
---

# Story 5.3 — PDF Renderer via Playwright

## User Story
As a pipeline operator, I want composed HTML documents to be rendered into print-quality PDF files using headless Chromium via Playwright so that the final deliverables are professional, deterministic, single-file PDFs with no interactive elements.

## Technical Context
PDF rendering is the final transformation step before file delivery. It converts the fully populated HTML documents (from `populate_template()` in Story 5.2) into PDF files using Playwright's Chromium PDF generation.

The renderer extends `pipeline/renderer.py` (created in Story 5.2) with three new functions:

1. **`render_pdf(html_content, output_path, settings)`** -- Core rendering function. Launches a headless Chromium browser via `playwright.sync_api`, creates a page, sets the HTML content via `page.set_content()`, and generates a PDF via `page.pdf()`. Browser is launched once and reused within a single pipeline run for efficiency. Parameters:
   - `format`: "Letter" (US Letter: 8.5 x 11 inches)
   - `margin`: `{"top": "0.75in", "right": "0.75in", "bottom": "0.75in", "left": "0.75in"}` (configurable via Settings)
   - `display_header_footer`: `False` (no Chromium-added headers/footers)
   - `print_background`: `True` (preserves any CSS background styling)
   - Returns the absolute path to the generated PDF file.

2. **`render_resume_pdf(resume_json, settings)`** -- Convenience wrapper. Calls `populate_template("resume_v1.html", resume_json)` then `render_pdf()`. Returns `(html_path, pdf_path)` tuple -- both the intermediate HTML and final PDF are saved for auditability.

3. **`render_cover_letter_pdf(cover_letter_json, settings)`** -- Convenience wrapper. Same pattern as resume. Returns `(html_path, pdf_path)` tuple.

**Browser lifecycle:** The renderer provides a context manager `pdf_renderer_context()` that launches Chromium once, yields a render function bound to that browser instance, and closes the browser on exit. This avoids launching/closing Chromium for each PDF (two launches per run instead of one is wasteful). The `generate_assets` CLI command uses this context manager to render both PDFs within a single browser session.

**Playwright as a dependency:** Playwright is already a dev dependency for e2e tests (Playwright for Node.js via `npm`). For PDF rendering, the Python `playwright` package is added as a core dependency (not dev-only) since PDF generation is a production feature. The `playwright install chromium` command must be run post-install to download the browser binary. This is documented but not automated.

**Error handling:**
- If Playwright/Chromium is not installed, `render_pdf()` raises `RendererError` with a clear message instructing the user to run `playwright install chromium`.
- If the HTML content is empty or None, `render_pdf()` raises `RendererError`.
- If `page.pdf()` fails (e.g., out of disk space), the exception is caught, logged, and re-raised as `RendererError`.

**Configurable margins:** The `Settings` dataclass is extended with `render_margin_top`, `render_margin_right`, `render_margin_bottom`, `render_margin_left` fields (all defaulting to `"0.75in"`). These are passed to `page.pdf(margin=...)`.

**Key files:**
- `pipeline/renderer.py` -- Extended with `render_pdf()`, `render_resume_pdf()`, `render_cover_letter_pdf()`, `pdf_renderer_context()`, `RendererError`
- `pipeline/config.py` -- Extended with margin configuration fields
- `pyproject.toml` -- `playwright` added to core dependencies

## Acceptance Criteria

### AC1: render_pdf Produces a Valid PDF File
- **Given** a valid HTML string containing a populated resume
- **When** `render_pdf(html_content, output_path, settings)` is called
- **Then** a file exists at `output_path`, its first bytes are `%PDF` (PDF magic bytes), and the file size is > 0

### AC2: PDF Uses US Letter Format
- **Given** a rendered PDF from `render_pdf()`
- **When** the PDF metadata is inspected
- **Then** the page dimensions correspond to US Letter (612 x 792 points, or 8.5 x 11 inches)

### AC3: PDF Has No Chromium Headers or Footers
- **Given** a rendered PDF
- **When** the content is visually inspected or parsed
- **Then** no Chromium-default header (URL) or footer (page number, date) text appears outside the content area

### AC4: Configurable Margins Are Applied
- **Given** Settings with `render_margin_top="1in"` and all others at `"0.75in"`
- **When** `render_pdf()` is called with those settings
- **Then** the `page.pdf()` call receives `margin={"top": "1in", "right": "0.75in", "bottom": "0.75in", "left": "0.75in"}`

### AC5: render_resume_pdf Returns Both HTML and PDF Paths
- **Given** a valid resume JSON dict and Settings
- **When** `render_resume_pdf(resume_json, settings)` is called
- **Then** it returns a tuple `(html_path, pdf_path)` where both files exist on disk, the HTML file contains the populated template, and the PDF file has valid `%PDF` magic bytes

### AC6: render_cover_letter_pdf Returns Both HTML and PDF Paths
- **Given** a valid cover letter JSON dict and Settings
- **When** `render_cover_letter_pdf(cover_letter_json, settings)` is called
- **Then** it returns a tuple `(html_path, pdf_path)` where both files exist on disk and both are non-empty

### AC7: Missing Playwright Raises RendererError
- **Given** the `playwright` package is not importable (mocked via `unittest.mock.patch`)
- **When** `render_pdf()` is called
- **Then** a `RendererError` is raised with a message containing "playwright install chromium"

### AC8: Empty HTML Raises RendererError
- **Given** an empty string or `None` as `html_content`
- **When** `render_pdf(html_content, output_path, settings)` is called
- **Then** a `RendererError` is raised with a message about empty HTML content

### AC9: Browser Reuse via Context Manager
- **Given** the `pdf_renderer_context()` context manager is entered
- **When** two PDFs are rendered within the same context
- **Then** only one Chromium browser process is launched (verified by mocking `chromium.launch` and asserting it was called exactly once)

### AC10: Playwright Added as Core Dependency
- **Given** the file `pyproject.toml`
- **When** its `[project] dependencies` list is inspected
- **Then** it includes `"playwright>=1.40.0"` (or similar version constraint)

## Test Definition

### Unit Tests

- `test_render_pdf_creates_file` -- Call `render_pdf()` with a simple HTML string and a temp output path. Assert file exists and starts with `%PDF`. (Requires Playwright installed; use `pytest.importorskip("playwright")` to skip gracefully if not available.)
- `test_render_pdf_us_letter_dimensions` -- Render a PDF, read it back with a minimal PDF parser (or check raw bytes for `/MediaBox` containing Letter dimensions). If no PDF parser available, assert file size is reasonable (> 1KB for a non-trivial document).
- `test_render_pdf_no_header_footer` -- Render a PDF with known content. Extract text (or rely on `display_header_footer=False` being passed correctly by mocking `page.pdf` and asserting kwargs).
- `test_render_pdf_custom_margins` -- Create Settings with custom margins, mock `page.pdf`, call `render_pdf()`. Assert `page.pdf` was called with `margin={"top": "1in", "right": "0.5in", "bottom": "0.5in", "left": "0.5in"}`.
- `test_render_pdf_empty_html_raises` -- Call `render_pdf("", path, settings)`. Assert `RendererError` raised.
- `test_render_pdf_none_html_raises` -- Call `render_pdf(None, path, settings)`. Assert `RendererError` raised.
- `test_render_pdf_missing_playwright_raises` -- Patch `playwright.sync_api` import to raise `ImportError`. Call `render_pdf()`. Assert `RendererError` with install instructions.
- `test_render_resume_pdf_returns_paths` -- Mock the Playwright browser. Call `render_resume_pdf()` with fixture JSON. Assert returns (html_path, pdf_path) tuple, both paths are Path objects or strings.
- `test_render_cover_letter_pdf_returns_paths` -- Same pattern for cover letter.
- `test_pdf_renderer_context_single_launch` -- Enter `pdf_renderer_context()`, render 2 PDFs. Mock `chromium.launch`, assert called once.
- `test_pdf_renderer_context_closes_browser` -- Enter and exit the context manager. Assert `browser.close()` was called.
- `test_render_resume_pdf_saves_html` -- Call `render_resume_pdf()`. Assert the HTML file exists and contains the populated content (e.g., the candidate's name).
- `test_settings_margin_defaults` -- Construct default `Settings()`. Assert `render_margin_top == "0.75in"` for all four margins.

## Files to Create/Modify
- `pipeline/renderer.py` -- Add `render_pdf()`, `render_resume_pdf()`, `render_cover_letter_pdf()`, `pdf_renderer_context()` context manager, `RendererError` exception class (modify)
- `pipeline/config.py` -- Add `render_margin_top`, `render_margin_right`, `render_margin_bottom`, `render_margin_left` fields to Settings (modify)
- `pyproject.toml` -- Add `playwright>=1.40.0` to core `[project] dependencies` (modify)
- `tests/unit/test_renderer.py` -- Unit tests for PDF rendering, error handling, browser lifecycle, and margin configuration (create)
