---
id: "5.4"
epic: 5
title: "File Deliverer with Versioned Paths"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: medium
depends_on: ["5.3", "3.3"]
batch: 5
---

# Story 5.4 — File Deliverer with Versioned Paths

## User Story
As a pipeline operator, I want rendered PDFs and all run artifacts to be delivered to a deterministic, human-browsable Finder directory structure so that I can easily locate outputs by company, role, and date, with automatic versioning on re-runs.

## Technical Context
The deliverer is the final step of the generation pipeline. After rendering produces PDF and HTML files, the deliverer copies all artifacts to the canonical delivery path and updates the database run record.

**Delivery path convention:**

```
~/Documents/JobApps/{Company}/{Role}/{YYYY-MM-DD}/
```

Both `{Company}` and `{Role}` are slugified: lowercased, spaces replaced with underscores, special characters (anything not alphanumeric or underscore) stripped. For example, "O'Brien & Associates" becomes `obrien_associates`, "Senior Data Engineer (Remote)" becomes `senior_data_engineer_remote`.

**Versioning on re-run:** If the target directory already exists (same company + role + same calendar day), the deliverer appends `_v2`, `_v3`, etc. to the date directory. It scans for existing versioned directories and picks the next available version number. The base (first run of the day) has no version suffix.

**Files written per delivery (6 total):**

1. `resume.pdf` -- Final rendered resume PDF
2. `cover_letter.pdf` -- Final rendered cover letter PDF
3. `resume.json` -- The composed resume JSON (Module E output), for auditability
4. `cover_letter.json` -- The composed cover letter JSON, for auditability
5. `lint_report.json` -- The linter output (`LintResult` serialized to JSON)
6. `run_summary.md` -- Human-readable Markdown summarizing the run: atoms used (IDs + previews), keywords covered, must-haves coverage status, lint scores, prompt versions, model versions, run_id, template versions, and the delivery directory path

**Database updates on successful delivery:**

- `run_outputs` row created/updated with: `resume_json`, `cover_letter_json`, `lint_report_json`, `resume_pdf_path`, `cover_letter_pdf_path`, `delivery_directory`.
- `runs.status` updated to `"success"`.
- `runs.ended_at` set to current UTC timestamp.

**Error handling:**

- If the delivery directory cannot be created (permissions, disk full), raise `DeliveryError` with the path and OS error.
- If any file write fails, raise `DeliveryError`. No partial deliveries -- if any file fails, the already-written files in that directory are cleaned up (best effort) and the run status is NOT set to success.
- The delivery base path (`~/Documents/JobApps/`) is configurable via Settings (`CARER_DELIVERY_BASE_PATH`, field `delivery_base_path` already defined in Story 1.3). This allows tests to redirect delivery to a temp directory.

**Key files:**
- `pipeline/deliverer.py` -- New module with `deliver()`, `_slugify()`, `_next_versioned_path()`, `_write_run_summary()`, `DeliveryError`
- `pipeline/config.py` -- Extended with `delivery_base_path` field

## Acceptance Criteria

### AC1: Correct Directory Structure Created
- **Given** a completed run for company "Acme Corp" and role "Senior Engineer" on 2025-03-15
- **When** `deliver()` is called
- **Then** the directory `{delivery_base}/acme_corp/senior_engineer/2025-03-15/` is created

### AC2: Company and Role Are Slugified
- **Given** company name "O'Brien & Associates" and role "Data Engineer (Remote)"
- **When** `deliver()` is called
- **Then** the path components are `obrien_associates/data_engineer_remote/`

### AC3: Re-Run Same Day Creates Versioned Directory
- **Given** the directory `{base}/acme_corp/senior_engineer/2025-03-15/` already exists
- **When** `deliver()` is called for the same company/role/date
- **Then** a new directory `{base}/acme_corp/senior_engineer/2025-03-15_v2/` is created

### AC4: Third Run Same Day Creates v3
- **Given** both `2025-03-15/` and `2025-03-15_v2/` exist
- **When** `deliver()` is called again
- **Then** `2025-03-15_v3/` is created

### AC5: All Six Files Are Written
- **Given** a successful delivery
- **When** the delivery directory is listed
- **Then** it contains exactly: `resume.pdf`, `cover_letter.pdf`, `resume.json`, `cover_letter.json`, `lint_report.json`, `run_summary.md`

### AC6: run_summary.md Contains Required Fields
- **Given** a delivery with run_id "abc-123", 8 atoms selected, 7/10 keywords covered, lint score keyword_coverage=0.85
- **When** `run_summary.md` is read
- **Then** it contains: the run_id, atom IDs with text previews, keyword coverage percentage, must-haves coverage status (covered/uncovered items), lint scores, prompt versions, model versions, template versions, and the delivery directory path

### AC7: run_outputs Database Row Updated
- **Given** a successful delivery
- **When** the `run_outputs` table is queried for this run_id
- **Then** it contains the correct `resume_pdf_path`, `cover_letter_pdf_path`, `delivery_directory`, and non-null JSON text fields for resume, cover letter, and lint report

### AC8: runs.status Set to Success
- **Given** a successful delivery
- **When** the `runs` table is queried for this run_id
- **Then** `status = 'success'` and `ended_at` is not null

### AC9: Delivery Path Configurable via Settings
- **Given** environment variable `CARER_DELIVERY_BASE_PATH` set to `/tmp/test_delivery`
- **When** `deliver()` is called
- **Then** files are written under `/tmp/test_delivery/{company}/{role}/{date}/` instead of the default `~/Documents/JobApps/`

### AC10: Failed File Write Does Not Set Status to Success
- **Given** a mock that causes the `cover_letter.pdf` write to raise `OSError`
- **When** `deliver()` is called
- **Then** `DeliveryError` is raised, `runs.status` is NOT `"success"`, and the partially created delivery directory is cleaned up (best effort)

### AC11: CLI Prints Delivery Path on Success
- **Given** a successful delivery
- **When** the `deliver()` function returns
- **Then** it returns the absolute delivery directory path as a string, which the CLI prints to stdout

## Test Definition

### Unit Tests

- `test_slugify_basic` -- Assert `_slugify("Acme Corp")` == `"acme_corp"`.
- `test_slugify_special_chars` -- Assert `_slugify("O'Brien & Associates")` == `"obrien_associates"`.
- `test_slugify_parentheses` -- Assert `_slugify("Senior Engineer (Remote)")` == `"senior_engineer_remote"`.
- `test_slugify_multiple_spaces` -- Assert `_slugify("  Acme   Corp  ")` == `"acme_corp"`.
- `test_slugify_already_clean` -- Assert `_slugify("acme_corp")` == `"acme_corp"`.
- `test_slugify_numbers_preserved` -- Assert `_slugify("Level 5 Engineer")` == `"level_5_engineer"`.
- `test_next_versioned_path_first_run` -- No existing directory. Assert returns `{base}/2025-03-15` (no suffix).
- `test_next_versioned_path_second_run` -- Base date directory exists. Assert returns `{base}/2025-03-15_v2`.
- `test_next_versioned_path_third_run` -- Both base and `_v2` exist. Assert returns `{base}/2025-03-15_v3`.
- `test_deliver_creates_directory_structure` -- Call `deliver()` with fixture data into a temp base path. Assert the full path `{base}/{company_slug}/{role_slug}/{date}/` exists.
- `test_deliver_writes_all_six_files` -- After delivery, assert all 6 files exist in the directory.
- `test_deliver_resume_pdf_content` -- Assert `resume.pdf` in delivery dir has the same bytes as the source PDF.
- `test_deliver_resume_json_content` -- Assert `resume.json` in delivery dir deserializes to the original resume dict.
- `test_deliver_cover_letter_json_content` -- Same for cover letter JSON.
- `test_deliver_lint_report_json_content` -- Assert `lint_report.json` deserializes to the lint result dict.
- `test_deliver_run_summary_contains_run_id` -- Assert `run_summary.md` contains the run_id string.
- `test_deliver_run_summary_contains_atoms` -- Assert `run_summary.md` contains atom IDs from the selection.
- `test_deliver_run_summary_contains_keyword_coverage` -- Assert `run_summary.md` contains the keyword coverage percentage.
- `test_deliver_run_summary_contains_must_haves` -- Assert `run_summary.md` lists must-haves with covered/uncovered status.
- `test_deliver_updates_run_outputs_table` -- After delivery, query `run_outputs` for the run_id. Assert all fields populated.
- `test_deliver_sets_run_status_success` -- After delivery, query `runs` for the run_id. Assert `status='success'` and `ended_at IS NOT NULL`.
- `test_deliver_versioned_directory_on_rerun` -- Create the base date directory, call `deliver()`. Assert output goes to `_v2` directory.
- `test_deliver_configurable_base_path` -- Set `CARER_DELIVERY_BASE_PATH` env var to temp dir. Assert delivery uses that path.
- `test_deliver_failed_write_raises_delivery_error` -- Mock file write to raise `OSError`. Assert `DeliveryError` raised.
- `test_deliver_failed_write_no_success_status` -- After a failed delivery, assert `runs.status != 'success'`.
- `test_deliver_returns_directory_path` -- Assert `deliver()` return value is the absolute delivery directory path string.

## Files to Create/Modify
- `pipeline/deliverer.py` -- New module with `deliver()`, `_slugify()`, `_next_versioned_path()`, `_write_run_summary()`, `DeliveryError` exception (create)
- `pipeline/config.py` -- Uses `delivery_base_path` field already defined by Story 1.3 (default `"~/Documents/JobApps"`, env var `CARER_DELIVERY_BASE_PATH`). No modification needed (no change)
- `tests/unit/test_deliverer.py` -- Unit tests for slugification, versioned paths, delivery, DB updates, error handling (create)
