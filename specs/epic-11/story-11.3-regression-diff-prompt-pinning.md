---
id: "11.3"
epic: 11
title: "Regression Diff and Prompt Version Pinning"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: high
estimation: medium
depends_on: ["11.1"]
batch: 4
---

# Story 11.3 --- Regression Diff and Prompt Version Pinning

## User Story
As a developer comparing two regression runs, I want structured diffs showing exactly what changed (metrics, selections, prompts) and the ability to pin prompt versions for reproducibility, so that I can assess whether a prompt update improved or degraded quality and reproduce any historical run.

## Technical Context

### `diff_regression_reports(baseline_id, current_id, conn)`

Add to `pipeline/regression.py`. Compares two regression runs stored in the database and produces a structured diff.

**Signature:**
```python
def diff_regression_reports(
    baseline_id: str,
    current_id: str,
    conn: sqlite3.Connection,
) -> dict[str, Any]:
```

**Algorithm:**

1. **Load both runs:** Query `regression_runs` for `baseline_id` and `current_id`. Raise `ValueError` if either is not found.

2. **Compare prompt versions:** Parse `prompt_versions` JSON from both runs. Identify prompts that changed between baseline and current (version hash differs). Record each change as `{"prompt": name, "baseline_version": hash_a, "current_version": hash_b}`.

3. **Per-fixture comparison:** For each fixture present in both runs, query `regression_fixture_results` for both `regression_run_id`s:
   - **Selection changes:** Compare `selection_diffs` JSON. Identify atoms added (in current but not baseline), atoms removed (in baseline but not current), and rank changes.
   - **Metric changes:** Compare `lint_scores` JSON fields. For each numeric metric (`keyword_coverage`, `quantification_rate`, `estimated_resume_pages`, `estimated_cover_letter_pages`, `readability_grade`), compute delta and classify:
     - `improved`: metric moved in a better direction (higher coverage, lower page count)
     - `regressed`: metric moved in a worse direction
     - `unchanged`: delta is zero (within float tolerance of 0.001)
   - **Threshold breaches:** If a metric crossed below a threshold boundary in the current run, flag it.

4. **Net summary:** Count fixtures as improved (all metrics improved or unchanged, none regressed), regressed (any metric regressed), or unchanged (all metrics unchanged). Report: `"N fixtures improved, N regressed, N unchanged"`.

5. **Return structured dict:**
```python
{
    "baseline_id": str,
    "current_id": str,
    "changed_prompts": [...],
    "fixtures": {
        "fixture_name": {
            "selection_changes": {"added": [...], "removed": [...], "rank_changes": [...]},
            "metric_changes": {
                "keyword_coverage": {"baseline": 0.78, "current": 0.84, "delta": 0.06, "direction": "improved"},
                ...
            },
            "fixture_direction": "improved" | "regressed" | "unchanged",
        },
        ...
    },
    "net_summary": {"improved": N, "regressed": N, "unchanged": N},
}
```

**Terminal output format (FR-14):**
```
=== Diff: [baseline_id] -> [current_id] ===

Changed prompts: composer_resume v2 -> v3

FIXTURE: senior_data_engineer
  Selection:        atom abc123 added (rank 4), atom def456 removed
  keyword_coverage: 0.78 -> 0.84  (+0.06) improved
  quantification:   0.52 -> 0.61  (+0.09) improved

FIXTURE: engineering_manager
  Selection:        no change
  keyword_coverage: 0.71 -> 0.68  (-0.03) regressed (threshold 0.70)
  quantification:   0.55 -> 0.55  unchanged

Net: 1 fixture improved, 1 regressed, 1 unchanged
```

### `pin_prompts(run_id, conn)`

Add to `pipeline/regression.py`. Extracts prompt version information from a historical run and provides reproduction commands.

**Signature:**
```python
def pin_prompts(
    run_id: str,
    conn: sqlite3.Connection,
) -> dict[str, Any]:
```

**Algorithm:**

1. Query the `runs` table for the given `run_id`. Raise `ValueError` if not found. Also check `regression_runs` if not found in `runs` (regression runs store prompt versions too).

2. Parse the `prompt_versions` JSON column. This maps prompt filenames to SHA-256 hashes (e.g., `{"resume_composer_v1.md": "abc123...", "cover_letter_composer_v1.md": "def456..."}`).

3. For each prompt entry, resolve the actual file in `/prompts/` directory. Since prompt files are versioned by filename (`{purpose}_v{N}.md`) and never deleted, the exact file is identifiable by name. Verify the file exists and its current hash matches the stored hash.

4. Build reproduction commands. For a generation run, the command is:
   ```
   generate-assets --application_id <app_id> --skip-hitl --db <db_path>
   ```
   For a regression run:
   ```
   run-regressions --db <db_path>
   ```
   If a prompt hash does not match the current file (prompt was updated since that run), flag it with a warning.

5. **Return structured dict:**
```python
{
    "run_id": str,
    "prompt_versions": {
        "resume_composer_v1.md": {"hash": "abc...", "current_hash": "abc...", "matches": True},
        "cover_letter_composer_v1.md": {"hash": "def...", "current_hash": "ghi...", "matches": False},
    },
    "reproduction_command": str,
    "warnings": ["cover_letter_composer_v1.md has been modified since this run"],
}
```

### CLI Commands

#### `diff_regression_reports_cli` CLI

Add to `pipeline/cli.py`. Named `_cli` suffix to avoid shadowing `pipeline.regression.diff_regression_reports` when imported inside the function body:
```python
def diff_regression_reports_cli(argv: list[str] | None = None) -> None:
```

**Arguments:**
- `--baseline <uuid>` (required): Baseline regression run ID.
- `--current <uuid>` (required): Current regression run ID.
- `--db <path>` (optional): Path to SQLite database.
- `--debug` (flag).

**pyproject.toml entry:**
```toml
diff-regression-reports = "pipeline.cli:diff_regression_reports_cli"
```

#### `pin_prompts_cli` CLI

Add to `pipeline/cli.py`. Named `_cli` suffix to avoid shadowing `pipeline.regression.pin_prompts` when imported inside the function body:
```python
def pin_prompts_cli(argv: list[str] | None = None) -> None:
```

**Arguments:**
- `--run_id <uuid>` (required): Run ID (from `runs` or `regression_runs`).
- `--db <path>` (optional): Path to SQLite database.
- `--debug` (flag).

**pyproject.toml entry:**
```toml
pin-prompts = "pipeline.cli:pin_prompts_cli"
```

### Prompt Version Resolution

The function `pipeline.llm.load_prompt(name)` returns `(template, path, hash)`. The `pin_prompts` function uses the same `load_prompt` to get the current hash and compare against the stored hash. Since prompts follow the `{purpose}_v{N}.md` naming convention and old versions are never deleted, any historical prompt version is always recoverable by filename.

## Acceptance Criteria

### AC0: Pre-flight Check
- **Given** the spec references `pipeline.regression.run_regressions` (from 11.1), `pipeline.llm.load_prompt`, and the `regression_runs` / `regression_fixture_results` / `runs` table schemas
- **When** the developer verifies these exist
- **Then** `run_regressions` returns a dict containing `regression_run_id`; `load_prompt(name)` returns `(template, path, hash)`; the DB tables contain `prompt_versions` JSON columns

### AC1: Diff Identifies Improved Fixtures
- **Given** a baseline run where `senior_data_engineer` has `keyword_coverage = 0.78` and a current run where it has `keyword_coverage = 0.84`
- **When** `diff_regression_reports(baseline_id, current_id, conn)` is called
- **Then** the returned dict shows `keyword_coverage` delta of `+0.06` with direction `"improved"` for that fixture

### AC2: Diff Identifies Regressed Fixtures
- **Given** a baseline run where `engineering_manager` has `keyword_coverage = 0.71` and a current run where it is `0.68` (below threshold 0.70)
- **When** `diff_regression_reports(baseline_id, current_id, conn)` is called
- **Then** the returned dict shows direction `"regressed"` and flags the threshold breach

### AC3: Diff Identifies Unchanged Fixtures
- **Given** a baseline and current run where `staff_consultant` has identical metrics
- **When** `diff_regression_reports(baseline_id, current_id, conn)` is called
- **Then** the returned dict shows direction `"unchanged"` for all metrics of that fixture

### AC4: Selection Changes Reported
- **Given** a baseline where fixture X selected atoms [a, b, c] and current selected [a, b, d]
- **When** `diff_regression_reports()` is called
- **Then** the selection changes show atom `d` added and atom `c` removed

### AC5: Changed Prompt Versions Reported
- **Given** baseline has `composer_resume_v1.md: hash_a` and current has `composer_resume_v2.md: hash_b`
- **When** `diff_regression_reports()` is called
- **Then** `changed_prompts` contains an entry showing the version change

### AC6: pin_prompts Returns Correct Filenames
- **Given** a run with `prompt_versions = {"resume_composer_v1.md": "abc...", "cover_letter_composer_v1.md": "def..."}`
- **When** `pin_prompts(run_id, conn)` is called
- **Then** the returned dict lists both prompt files with their stored hashes, current hashes, match status, and a reproduction command

### AC7: Net Summary Correct
- **Given** a diff where 1 fixture improved, 1 regressed, and 1 is unchanged
- **When** `diff_regression_reports()` is called
- **Then** `net_summary` is `{"improved": 1, "regressed": 1, "unchanged": 1}`

## Test Definition

### Unit Tests (`tests/unit/test_regression.py` -- modify)

- `test_diff_improved` -- Create two regression runs where one fixture's `keyword_coverage` improved. Call `diff_regression_reports()`. Assert direction is `"improved"` and delta is positive.
- `test_diff_regressed` -- Create two runs where one fixture's `keyword_coverage` dropped below threshold. Call `diff_regression_reports()`. Assert direction is `"regressed"` and threshold breach is flagged.
- `test_diff_unchanged` -- Create two runs with identical metrics for a fixture. Call `diff_regression_reports()`. Assert direction is `"unchanged"` and delta is 0.
- `test_selection_changes` -- Create two runs where one fixture has different atom selections. Call `diff_regression_reports()`. Assert `added` and `removed` lists are correct.
- `test_prompt_version_changes` -- Create two runs with different `prompt_versions` JSON. Call `diff_regression_reports()`. Assert `changed_prompts` lists the changed prompt with old and new hashes.
- `test_pin_prompts` -- Create a `runs` row with known `prompt_versions`. Call `pin_prompts()`. Assert returned dict contains correct filenames, hashes, match status, and reproduction command.
- `test_net_summary` -- Create two runs with one improved fixture, one regressed, one unchanged. Call `diff_regression_reports()`. Assert `net_summary` counts are `{improved: 1, regressed: 1, unchanged: 1}`.

## Files to Create/Modify
- `pipeline/regression.py` -- Add `diff_regression_reports()` and `pin_prompts()` functions (modify)
- `pipeline/cli.py` -- Add `diff_regression_reports_cli` and `pin_prompts_cli` CLI entry functions (modify)
- `pyproject.toml` -- Add `diff-regression-reports = "pipeline.cli:diff_regression_reports_cli"` and `pin-prompts = "pipeline.cli:pin_prompts_cli"` script entries (modify)
- `tests/unit/test_regression.py` -- Add diff and pinning tests (modify)
