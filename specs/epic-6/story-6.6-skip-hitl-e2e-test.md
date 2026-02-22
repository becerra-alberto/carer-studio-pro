---
id: "6.6"
epic: 6
title: "Skip-HITL End-to-End Pipeline Test"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: high
estimation: small
depends_on: ["6.5"]
batch: 8
---

# Story 6.6 --- Skip-HITL End-to-End Pipeline Test

## User Story
As a developer, I want a dedicated test that verifies the entire pipeline completes in `--skip-hitl` mode with zero user interaction, producing all 6 output files and a run with `status=success`, so that I have confidence the non-interactive mode works for CI and automated testing scenarios.

## Technical Context

### Relationship to Story 6.5

Story 6.5 creates the golden fixture set and the primary `test_golden_run.py` integration test file. Story 6.6 adds a focused test to the same file that specifically validates the `--skip-hitl` contract: the pipeline runs to completion with **no stdin, no TTY, and no user input prompts**. This is distinct from 6.5 because 6.5 focuses on output correctness (ranking, lint scores, citation integrity), while 6.6 focuses on the non-interactive execution contract.

### Test Strategy

The skip-HITL test exercises the pipeline through the CLI entry point (`generate_assets`) rather than calling `run_generation_pipeline()` directly. This validates the full stack: argument parsing, DB setup, pipeline orchestration, and output printing.

#### Invocation Method

Use `subprocess.run()` to invoke the `generate-assets` CLI command:

```python
result = subprocess.run(
    [
        sys.executable, "-m", "pipeline.cli",  # or the installed entry point
        "generate-assets" equivalent invocation
    ],
    # Actually call the function directly to avoid entry point issues:
)
```

Alternatively, call `generate_assets(argv)` directly from the test (matching the existing CLI test pattern in `test_cli.py`), passing `["--application_id", app_id, "--skip-hitl", "--db", str(temp_db)]`.

The critical requirement: **stdin must be closed or set to `/dev/null`** to prove no interactive input is needed. If the pipeline blocks waiting for input, the test will hang and eventually time out (test timeout: 60 seconds).

#### What This Test Validates

1. **No blocking on input**: The `--skip-hitl` flag causes all HITL gates (Gate A auto-confirm of draft analysis, Gate B auto-selection of atoms, Gate C auto-render) to proceed without prompting.

2. **All 6 output files produced**: The delivery directory contains resume.pdf, cover_letter.pdf, resume.json, cover_letter.json, lint_report.json, run_summary.md.

3. **Run status is `success`**: The `runs` table has exactly one row for this application with `status = 'success'`.

4. **CLI prints delivery directory**: The stdout of the CLI invocation contains the absolute delivery directory path.

5. **Exit code is 0**: The CLI exits cleanly.

6. **Draft analysis auto-confirmed**: If the analysis was seeded as `status = 'draft'`, after the pipeline completes it should be `status = 'confirmed'` (the skip-hitl mode auto-confirms drafts as specified in Story 6.1 AC3).

### Fixture Reuse

This test reuses the golden fixture set from `tests/golden/`:
- Same `jd_text.txt`, `atoms.json`, `expected_analysis.json`.
- Same LLM shim for composition mock responses.
- Same database seeding logic.

The setup is factored into shared helper functions or pytest fixtures to avoid duplication with Story 6.5 tests.

### Shared Pytest Fixtures

Extract common setup into fixtures in `tests/integration/conftest.py` or at the top of `test_golden_run.py`:

```python
@pytest.fixture
def golden_db(tmp_path):
    """Create and seed a temp database with golden fixtures."""
    # Apply migrations, insert application, atoms, roles, analysis
    # Return (db_path, application_id)

@pytest.fixture
def golden_shim():
    """Return the path to the LLM shim configured for golden responses."""
    # Return path to shim script
```

### Timeout Handling

The test uses `pytest.mark.timeout(60)` (or equivalent) to prevent hanging if the pipeline accidentally blocks on input. A hang is treated as a test failure, not a skip.

## Acceptance Criteria

### AC1: Pipeline Completes Without User Input
- **Given** a seeded database with golden fixtures, LLM shim configured, and stdin closed
- **When** `generate_assets(["--application_id", app_id, "--skip-hitl", "--db", temp_db])` is called
- **Then** the function returns without blocking, within 60 seconds

### AC2: All 6 Output Files Produced
- **Given** the pipeline has completed in skip-hitl mode
- **When** the delivery directory is listed
- **Then** it contains exactly 6 files: resume.pdf, cover_letter.pdf, resume.json, cover_letter.json, lint_report.json, run_summary.md

### AC3: Run Status is Success
- **Given** the pipeline has completed in skip-hitl mode
- **When** the `runs` table is queried for this application
- **Then** exactly one run exists with `status = 'success'`

### AC4: CLI Prints Delivery Directory Path
- **Given** the pipeline has completed in skip-hitl mode
- **When** stdout is captured
- **Then** it contains the absolute path to the delivery directory

### AC5: Exit Code is Zero
- **Given** the pipeline completes successfully in skip-hitl mode
- **When** the CLI function returns
- **Then** no `SystemExit` is raised (or `SystemExit(0)` if applicable)

### AC6: Draft Analysis Auto-Confirmed
- **Given** the `application_analysis` is seeded with `status = 'draft'`
- **When** the pipeline completes in skip-hitl mode
- **Then** the `application_analysis` record has `status = 'confirmed'`

### AC7: No Prompts Written to Stdout/Stderr
- **Given** the pipeline runs in skip-hitl mode
- **When** stdout and stderr are captured
- **Then** neither contains interactive prompt strings like "[C]onfirm", "[A]bort", "[E]dit", "[S]wap", "[R]emove", "[P]review", or "[R]ender"

## Test Definition

### Integration Tests
- `test_skip_hitl_completes_no_input`: Close stdin. Call generate_assets with --skip-hitl. Assert returns within 60 seconds without hanging.
- `test_skip_hitl_produces_all_output_files`: After pipeline completes, list delivery directory. Assert 6 files present: resume.pdf, cover_letter.pdf, resume.json, cover_letter.json, lint_report.json, run_summary.md.
- `test_skip_hitl_run_status_success`: Query runs table. Assert one row with status=success for this application_id.
- `test_skip_hitl_prints_delivery_dir`: Capture stdout. Assert delivery directory path (absolute path starting with /) appears in output.
- `test_skip_hitl_exit_code_zero`: Assert no SystemExit raised, or SystemExit with code 0.
- `test_skip_hitl_auto_confirms_draft_analysis`: Seed analysis as draft. Run with --skip-hitl. Query application_analysis. Assert status=confirmed.
- `test_skip_hitl_no_interactive_prompts`: Capture stdout and stderr. Assert no HITL prompt strings ("[C]onfirm", "[A]bort", etc.) appear in output.

## Files to Create/Modify
- `tests/integration/test_golden_run.py` --- Add skip-HITL focused tests verifying non-interactive completion, all 6 outputs, status=success, and no interactive prompts (modify)
