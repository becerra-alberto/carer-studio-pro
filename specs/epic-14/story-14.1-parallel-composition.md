---
id: "14.1"
epic: 14
title: "Parallel Resume + Cover Letter Composition"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: large
depends_on: []
---

# Story 14.1 — Parallel Resume + Cover Letter Composition

## User Story
As a user, I want composition to run in parallel after I confirm Gate B, so that Gate C appears in roughly half the current wait time.

## Technical Context

`pipeline/generate.py` lines 499--529 execute resume and cover letter composition sequentially. Each call invokes `compose_resume` or `compose_cover_letter`, which internally calls `pipeline/llm.py` `invoke()` (line 80), spawning a `claude -p` subprocess via `subprocess.run()` (line 122). These are I/O-bound waits (~30 seconds each), making the composition stage ~60 seconds total.

### Current sequential flow (generate.py lines 499--529)

```python
# Stage 5: Compose resume
current_stage = "composition_resume"
t0 = time.monotonic()
resume_obj = compose_resume(analysis_dict, atoms_dicts, claude_cli=claude_cli)
timing["composition_resume_ms"] = int((time.monotonic() - t0) * 1000)

resume_dict = resume_obj.model_dump()

# Record prompt and model versions for resume composition
_, _, resume_prompt_hash = load_prompt(RESUME_COMPOSER_PROMPT)
prompt_versions[RESUME_COMPOSER_PROMPT] = resume_prompt_hash
model_versions["resume_composition"] = "claude"

# Stage 6: Compose cover letter
current_stage = "composition_cover_letter"
t0 = time.monotonic()
cl_obj = compose_cover_letter(
    analysis_dict, cl_atoms_dicts, claude_cli=claude_cli
)
timing["composition_cover_letter_ms"] = int((time.monotonic() - t0) * 1000)

cl_dict = cl_obj.model_dump()

# Record prompt and model versions for cover letter composition
_, _, cl_prompt_hash = load_prompt(COVER_LETTER_COMPOSER_PROMPT)
prompt_versions[COVER_LETTER_COMPOSER_PROMPT] = cl_prompt_hash
model_versions["cover_letter_composition"] = "claude"
```

### Key constraints

- `compose_resume` and `compose_cover_letter` (imported from `pipeline/composer.py` at line 37) are stateless functions. Each receives its own copy of `analysis_dict` and `atoms_dicts`/`cl_atoms_dicts`. No shared mutable state.
- `ThreadPoolExecutor` is stdlib (`concurrent.futures`). No new dependency.
- The `current_stage` variable (line 427) is used by the `_record_failure` closure (line 430) for error tracking. With parallel composition, `current_stage` must be set to `"composition"` (covering both), and individual errors must be attributed correctly.
- `timing` dict (line 352) records per-stage durations. Parallel execution adds a new `composition_parallel_ms` key (wall time for both), alongside the individual `composition_resume_ms` and `composition_cover_letter_ms`.
- `prompt_versions` and `model_versions` dicts (lines 353--354) are populated after both futures complete.

### Design per DD-2

Use `concurrent.futures.ThreadPoolExecutor` with `max_workers=2`. Submit both calls as futures. Collect with `as_completed()`. If one raises, the other is still awaited and its result preserved. Fall back to sequential on `ThreadPoolExecutor` initialization failure.

## Acceptance Criteria

### AC1: Parallel execution — wall time reduction
- **Given** a confirmed analysis and selected atoms
- **When** `run_generation_pipeline` executes the composition stage
- **Then** both `compose_resume` and `compose_cover_letter` are submitted to a `ThreadPoolExecutor` concurrently
- **And** `timing["composition_parallel_ms"]` records the wall time for both calls combined
- **And** `timing["composition_resume_ms"]` and `timing["composition_cover_letter_ms"]` record individual durations
- **And** the wall time is less than the sum of individual durations (within measurement tolerance)

### AC2: Output identity — parallel matches sequential
- **Given** the same `analysis_dict`, `atoms_dicts`, and `cl_atoms_dicts` inputs
- **When** composition runs in parallel
- **Then** the resulting `resume_dict` and `cl_dict` are identical to what sequential execution would produce
- **And** `prompt_versions` and `model_versions` are populated identically

### AC3: No shared mutable state
- **Given** two composition futures running concurrently
- **When** both are executing
- **Then** neither future reads or writes any shared mutable state (each receives its own copies of analysis and atoms dicts)
- **And** neither future modifies `current_stage` directly (it must be set to `"composition"` before submitting futures, and individual stage names `"composition_resume"` / `"composition_cover_letter"` are only used for timing keys and error attribution, not via the shared closure variable)
- **And** the `_record_failure` closure is NOT called from within the futures -- instead, exceptions are collected via `future.result()` and `_record_failure` is called from the main thread after both futures complete

### AC4: Single-future failure handling
- **Given** `compose_resume` raises a `CompositionError`
- **When** the future is collected
- **Then** `compose_cover_letter`'s future is still awaited and its result preserved if successful
- **And** the `CompositionError` is surfaced to the caller with `current_stage` set to `"composition_resume"`
- **And** `_fail_run` records the failure with the correct stage

### AC5: ThreadPoolExecutor initialization fallback
- **Given** `ThreadPoolExecutor` initialization fails (e.g., OS thread limit reached)
- **When** the failure is caught
- **Then** the pipeline falls back to sequential execution (resume first, then cover letter)
- **And** a warning is logged: "ThreadPoolExecutor init failed, falling back to sequential"
- **And** all timing keys are still populated correctly

### AC6: Both-futures failure handling
- **Given** both `compose_resume` and `compose_cover_letter` raise exceptions
- **When** futures are collected
- **Then** the first exception encountered is raised to the caller
- **And** `_fail_run` records the failure

## Test Definition

### Unit Tests

- `test_parallel_composition_both_succeed` — Mock `compose_resume` and `compose_cover_letter` with sleep(0.1) + return. Verify both are called, `composition_parallel_ms` < sum of individuals, and output dicts match.
- `test_parallel_composition_resume_fails` — Mock `compose_resume` to raise `CompositionError`. Verify the error propagates and `compose_cover_letter` still executes.
- `test_parallel_composition_cover_letter_fails` — Mock `compose_cover_letter` to raise `CompositionError`. Verify the error propagates and `compose_resume` result is not lost.
- `test_parallel_composition_fallback_sequential` — Patch `ThreadPoolExecutor.__init__` to raise `RuntimeError`. Verify sequential fallback produces identical output and a warning is logged.
- `test_parallel_timing_keys` — Verify `timing` dict contains `composition_parallel_ms`, `composition_resume_ms`, and `composition_cover_letter_ms` after successful parallel execution.
- `test_parallel_prompt_model_versions` — Verify `prompt_versions` and `model_versions` are populated correctly after parallel completion.
- `test_parallel_composition_no_closure_mutation` — Verify that `current_stage` is set to `"composition"` before futures are submitted, and that `_record_failure` is not invoked from within the futures (mock `_fail_run` and verify it is only called from the main thread after `future.result()`).

## Files to Create/Modify

- `pipeline/generate.py` — Refactor lines 499--529 to use `ThreadPoolExecutor` for parallel composition; add `composition_parallel_ms` timing key; add fallback to sequential on `ThreadPoolExecutor` failure (modify)
- `tests/unit/test_generate.py` — Add unit tests for parallel composition, failure handling, and sequential fallback (modify)
