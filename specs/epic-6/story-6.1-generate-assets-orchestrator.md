---
id: "6.1"
epic: 6
title: "generate_assets Pipeline Orchestrator"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: large
depends_on: ["2.1", "3.1", "3.3", "3.4", "4.1", "4.2", "4.4", "5.1", "5.3", "5.4", "5.5"]
batch: 6
---

# Story 6.1 --- generate_assets Pipeline Orchestrator

## User Story
As a job seeker, I want a single function that orchestrates the full generation pipeline --- from a confirmed JD analysis through PDF delivery --- so that running `generate_assets` produces two tailored, linted, rendered PDF documents with a complete audit trail in one sequential flow.

## Technical Context

### Module: `pipeline/generate.py`

Create `pipeline/generate.py` with the primary entry point `run_generation_pipeline()`. This function orchestrates Modules C through F in strict sequential order. Each stage's output is the next stage's input. The pipeline is transactional at the run level: if any stage fails, the run record is updated to `status=failed` with a detailed `failure_reason` and no partial outputs are persisted to the delivery directory.

### Function Signature

```python
def run_generation_pipeline(
    conn: sqlite3.Connection,
    application_id: str,
    *,
    skip_hitl: bool = False,
    claude_cli: str | None = None,
) -> dict[str, Any]:
```

Returns a dict with: `run_id`, `status`, `delivery_directory` (or None on failure), `timing_breakdown`, `prompt_versions`, `model_versions`, `template_versions`.

### Pipeline Stages (Sequential)

1. **Validate confirmed analysis**: Query `application_analysis` for the given `application_id`. Raise `ValueError` if not found or `status != 'confirmed'`. In `--skip-hitl` mode, if analysis exists with `status = 'draft'`, auto-confirm it (update to `confirmed`).

2. **Create run record**: Insert a new row into the `runs` table with `status = 'in_progress'`, `started_at = now()`, `pipeline_version` from `git rev-parse HEAD` (or `"dev"` if not in a git repo), and empty JSON for `template_versions`, `prompt_versions`, `model_versions`, `hitl_overrides`, `timing_breakdown`.

3. **Retrieve and rank atoms**: Call the retriever module (`pipeline/retriever.py`) to score and rank all eligible atoms against the confirmed analysis. Returns ranked atom list and coverage checklist.

4. **HITL Gate B (atom selection)**: If `skip_hitl=False`, display the ranked atoms and coverage checklist. User can confirm, swap, add, remove, or abort. If `skip_hitl=True`, auto-confirm the top-N selection (top 12 for resume, top 5 for cover letter from the same ranked list). Write confirmed selection to `run_selection` table with `rank_score`, `rank_position`, `reason_codes`, `keywords_covered` per atom.

5. **Compose resume**: Call `pipeline/composer.py` with the confirmed selection and analysis. Invoke `claude -p` with the resume composition prompt. Schema-validate and citation-audit the result. If validation fails, trigger single-pass repair via repair prompt. If repair also fails, update run to `status=failed` and halt. Record `prompt_versions` and `model_versions` for this invocation.

6. **Compose cover letter**: Same pattern as resume composition but using the cover letter prompt, top 5 atoms from the ranked list, and cover letter JSON schema. Independent repair loop.

7. **Lint**: Call `pipeline/linter.py` on both composition outputs. Lint is fully deterministic (no LLM). Produces a lint report with pass/fail, scores, failures, warnings, and fix suggestions.

8. **HITL Gate C (generation review)**: If `skip_hitl=False`, display lint results, coverage stats, and offer preview/render/abort. If lint failed after repair exhaustion, user may override (logged in `hitl_overrides`). If `skip_hitl=True`, auto-proceed to render. If lint hard-fails in skip-hitl mode and repair also fails, the run halts as `status=failed`.

9. **Render PDFs**: Call `pipeline/renderer.py` to produce HTML from templates and convert to PDF via headless Chromium. Record `template_versions`.

10. **Deliver files**: Call `pipeline/deliverer.py` to write all 6 files (resume.pdf, cover_letter.pdf, resume.json, cover_letter.json, lint_report.json, run_summary.md) to the slugified delivery directory (`~/Documents/JobApps/<Company>/<Role>/<YYYY-MM-DD>/`). Handle versioned directories (`_v2`, `_v3`) on same-day re-runs.

11. **Finalize run**: Update `runs` to `status=success`, set `ended_at`, write `timing_breakdown` (per-stage durations), `prompt_versions`, `model_versions`, `template_versions`. Insert `run_outputs` with all paths and JSON content.

### Timing Breakdown

Each stage is timed with `time.monotonic()`. The `timing_breakdown` JSON records:

```json
{
  "retrieval_ms": 123,
  "composition_resume_ms": 4500,
  "composition_cover_letter_ms": 3200,
  "lint_ms": 45,
  "render_ms": 890,
  "delivery_ms": 12,
  "total_ms": 8770
}
```

### Version Tracking

- `prompt_versions`: JSON dict mapping prompt name to file hash (e.g. `{"resume_composer_v1.md": "abc123", "cover_letter_composer_v1.md": "def456"}`).
- `model_versions`: JSON dict mapping invocation purpose to model identifier (e.g. `{"resume_composition": "claude", "cover_letter_composition": "claude"}`).
- `template_versions`: JSON dict mapping template name to file hash (e.g. `{"resume_v1.html": "ghi789", "cover_letter_v1.html": "jkl012"}`).

### Failure Handling

On any exception during pipeline execution:
1. Update `runs.status = 'failed'`.
2. Set `runs.failure_reason` to a structured string: `"stage={stage_name} error={error_class}: {message}"`.
3. Set `runs.ended_at`.
4. Commit the run update (the failed run record must persist for auditability).
5. Re-raise the exception so the CLI can surface it.

On user abort at any HITL gate:
1. Update `runs.status = 'aborted'`.
2. Set `runs.ended_at`.
3. Return without raising.

### Transaction Safety

The function uses the caller-provided connection. Each stage commits atomically:
- Run creation is committed immediately (so the run_id is visible to queries even if the pipeline crashes).
- `run_selection` is committed after HITL Gate B confirmation.
- `run_outputs` and final run status are committed together at the end.
- On failure, the run record update (to `failed`) is committed in a `finally` block.

## Acceptance Criteria

### AC1: Full Pipeline Produces Successful Run
- **Given** a populated atom database with 10+ accepted atoms and a confirmed `application_analysis`
- **When** `run_generation_pipeline()` is called with `skip_hitl=True` and all LLM calls return valid mock responses
- **Then** a `runs` record exists with `status = 'success'`, `ended_at` is set, `timing_breakdown` contains all stage keys, `prompt_versions` and `model_versions` are non-empty, and `run_outputs` contains all 6 file paths

### AC2: Unconfirmed Analysis Rejected (Non-HITL Mode)
- **Given** an `application_analysis` with `status = 'draft'`
- **When** `run_generation_pipeline()` is called with `skip_hitl=False`
- **Then** a `ValueError` is raised and no `runs` record is created

### AC3: Draft Analysis Auto-Confirmed in Skip-HITL Mode
- **Given** an `application_analysis` with `status = 'draft'`
- **When** `run_generation_pipeline()` is called with `skip_hitl=True`
- **Then** the analysis is updated to `status = 'confirmed'` and the pipeline proceeds normally

### AC4: Run Selection Persisted Correctly
- **Given** the retriever returns 12 ranked atoms
- **When** the pipeline reaches HITL Gate B and auto-confirms (skip-hitl mode)
- **Then** 12 rows exist in `run_selection` for this `run_id`, each with `rank_score`, `rank_position`, `reason_codes`, and `keywords_covered` populated

### AC5: Composition Failure Triggers Single-Pass Repair
- **Given** the first resume composition call returns output that fails schema validation
- **When** the repair prompt is invoked
- **Then** exactly one repair attempt is made; if the repair passes, the pipeline continues; if the repair also fails, the run is marked `status = 'failed'` with `failure_reason` containing the validation errors

### AC6: Run Marked Failed on Exception
- **Given** the renderer raises an exception during PDF generation
- **When** the exception propagates through the orchestrator
- **Then** `runs.status = 'failed'`, `runs.failure_reason` contains the stage name and error message, `runs.ended_at` is set, and the exception is re-raised

### AC7: Timing Breakdown Recorded
- **Given** a successful pipeline run
- **When** the run record is queried
- **Then** `timing_breakdown` contains numeric millisecond values for all stages: `retrieval_ms`, `composition_resume_ms`, `composition_cover_letter_ms`, `lint_ms`, `render_ms`, `delivery_ms`, `total_ms`

### AC8: Delivery Directory Created with Correct Structure
- **Given** application for "Acme Corp" role "Senior Engineer" on 2026-02-22
- **When** the pipeline completes successfully
- **Then** the delivery directory is `~/Documents/JobApps/acme_corp/senior_engineer/2026-02-22/` and contains 6 files: resume.pdf, cover_letter.pdf, resume.json, cover_letter.json, lint_report.json, run_summary.md

### AC9: Run Summary Contains All Required Fields
- **Given** a successful pipeline run
- **When** `run_summary.md` is read from the delivery directory
- **Then** it contains: run_id, application_id, company, role, date, atoms used (with IDs and types), keywords covered, must-haves coverage status, lint scores, all prompt versions, all model versions, delivery path

### AC10: Versioned Directory on Same-Day Re-Run
- **Given** a delivery directory already exists for the same company/role/date
- **When** the pipeline completes a second run on the same day
- **Then** the second run's files are in a `_v2` directory (not overwriting the first)

## Test Definition

### Unit Tests
- `test_run_generation_pipeline_success_skip_hitl`: Mock all downstream modules (retriever, composer, linter, renderer, deliverer). Assert run status=success, timing_breakdown populated, prompt_versions recorded, run_outputs inserted.
- `test_unconfirmed_analysis_raises_without_skip_hitl`: Create draft analysis. Call with skip_hitl=False. Assert ValueError, zero runs rows.
- `test_draft_analysis_auto_confirmed_with_skip_hitl`: Create draft analysis. Call with skip_hitl=True. Assert analysis status updated to confirmed, pipeline proceeds.
- `test_missing_analysis_raises`: Call with application_id that has no analysis. Assert ValueError.
- `test_run_selection_persisted`: Mock retriever returning 12 atoms. Assert 12 run_selection rows with correct scores and positions.
- `test_composition_repair_loop_success`: Mock first composition failing validation, repair succeeding. Assert pipeline continues, only one repair invocation made.
- `test_composition_repair_loop_failure`: Mock both composition and repair failing validation. Assert run status=failed, failure_reason contains validation errors.
- `test_renderer_exception_marks_run_failed`: Mock renderer raising RuntimeError. Assert run status=failed, failure_reason contains stage name and error, exception re-raised.
- `test_timing_breakdown_all_stages`: Mock all stages with controlled delays. Assert timing_breakdown keys present and values are positive integers.
- `test_version_tracking_recorded`: Mock LLM calls returning prompt hashes. Assert prompt_versions and model_versions in runs record match expected values.
- `test_delivery_directory_versioning`: Create the expected delivery dir before running. Assert pipeline uses _v2 suffix.
- `test_run_summary_md_content`: After successful run, read run_summary.md. Assert it contains run_id, atom IDs, keyword coverage, lint scores, prompt versions.
- `test_abort_at_hitl_gate_b`: Simulate user abort at Gate B (mock input). Assert run status=aborted, no run_selection rows, no run_outputs.
- `test_pipeline_version_from_git`: Mock subprocess for git rev-parse. Assert pipeline_version is the mocked hash.
- `test_pipeline_version_fallback_no_git`: Mock subprocess raising FileNotFoundError. Assert pipeline_version is "dev".

## Files to Create/Modify
- `pipeline/generate.py` --- Pipeline orchestrator with `run_generation_pipeline()`, stage timing, version tracking, failure handling, HITL gates (create)
- `tests/unit/test_generate.py` --- Unit tests for all orchestrator paths: success, failure, repair, abort, timing, versioning (create)
