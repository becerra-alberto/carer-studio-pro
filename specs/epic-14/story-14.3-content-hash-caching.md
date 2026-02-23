---
id: "14.3"
epic: 14
title: "Content-Hash Caching for Analysis LLM Calls"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: medium
depends_on: ["13.3"]
---

# Story 14.3 — Content-Hash Caching for Analysis LLM Calls

## User Story
As a user, when I re-run analysis on an unchanged JD, the result should return instantly from cache without invoking the LLM.

## Technical Context

### Current invocation path

`pipeline/llm.py` `invoke()` (line 80) is the central LLM wrapper. It:
1. Loads prompt template via `load_prompt()` (line 104), returning `(template, prompt_path, prompt_hash)`.
2. Interpolates variables (line 105).
3. Builds the `claude -p` subprocess command (lines 112--118).
4. Runs `subprocess.run()` (line 122) and waits for completion (~30 seconds).
5. Parses and extracts JSON from the output (lines 160--184).
6. Returns the parsed dict.

The function currently has no caching. Every call, even with identical inputs, invokes the full subprocess.

### Cache table

Migration `013_cache_and_feedback.sql` (from story 13.3) creates the `cache` table:

```sql
CREATE TABLE IF NOT EXISTS cache (
    cache_key   TEXT PRIMARY KEY,
    output_json TEXT NOT NULL,
    prompt_file TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
```

### Cache key design (per DD-4)

`sha256(input_text + prompt_version + model_identifier)` where:
- `input_text`: the fully interpolated prompt text (after variable substitution)
- `prompt_version`: the SHA-256 hash of the prompt file (from `load_prompt()`)
- `model_identifier`: the model string (currently `"claude"`)

This ensures that changing any of the three inputs (JD text, prompt version, model) produces a cache miss.

### Callers affected

- `pipeline/analyzer.py` `analyze_jd()` line 87 calls `invoke()` with `JD_ANALYZER_PROMPT` and JD text variables.
- `pipeline/composer.py` calls `invoke()` for both `compose_resume` and `compose_cover_letter`.
- Any future LLM-invoking module that uses `invoke()` automatically benefits from caching.

### CLI flags

- `--no-cache` on `analyze-jd` and `generate-assets`: bypass cache (always invoke LLM).
- `--clear-cache` on `analyze-jd`: delete all rows from `cache` table before proceeding.

The `invoke()` function needs a way to receive the DB connection (for cache lookup/write) and a `no_cache` flag. Since `invoke()` currently takes no DB connection, this will be added as optional kwargs.

### Known limitation: Gate A edits and cache interaction

When a user edits the analysis at Gate A (modifying `must_haves`, `rubric`, etc.), the `application_analysis` record is updated directly in the DB without re-invoking the LLM. If the user later clears this analysis record and re-runs `analyze-jd`, the cache will serve the original LLM-generated analysis (before the Gate A edits), because the JD text and prompt have not changed.

**Mitigation:** Users should use `analyze-jd --no-cache` or `analyze-jd --clear-cache` when they want a fresh analysis after having edited a previous one. This is a known limitation, not a bug. The `--clear-cache` flow is documented in AC6.

## Acceptance Criteria

### AC1: Cache miss — first invocation stores result
- **Given** the `cache` table is empty and the LLM is invoked for the first time with a specific JD
- **When** `invoke()` is called with a DB connection
- **Then** the LLM subprocess is invoked normally
- **And** after successful JSON parsing, the result is stored in `cache` with `cache_key = sha256(interpolated_prompt + prompt_hash + model_id)`, `output_json` = the validated JSON string, `prompt_file` = the prompt filename, and `created_at` = current ISO timestamp
- **And** `CACHE_MISS` is logged with the cache key

### AC2: Cache hit — second invocation returns cached result
- **Given** a cache entry exists for the same JD text, prompt version, and model
- **When** `invoke()` is called with the same inputs
- **Then** the cached JSON is returned directly without invoking the LLM subprocess
- **And** `CACHE_HIT` is logged with the cache key
- **And** the returned dict is identical to the originally cached result

### AC3: Cache miss on prompt version change
- **Given** a cache entry exists for prompt version V1
- **When** `invoke()` is called with prompt version V2 (same JD text)
- **Then** a cache miss occurs and the LLM is invoked
- **And** the new result is stored under the new cache key

### AC4: Cache miss on JD text change
- **Given** a cache entry exists for JD text A
- **When** `invoke()` is called with JD text B (same prompt version)
- **Then** a cache miss occurs and the LLM is invoked

### AC5: --no-cache flag bypasses cache
- **Given** a cache entry exists for the current inputs
- **When** `invoke()` is called with `no_cache=True`
- **Then** the LLM subprocess is invoked regardless of cache state
- **And** the result is NOT written back to the cache
- **And** no `CACHE_HIT` or `CACHE_MISS` is logged for the cache check

### AC6: --clear-cache flag deletes all cache entries
- **Given** the cache table has N entries
- **When** the user runs `analyze-jd --clear-cache --application_id <uuid>`
- **Then** all rows in the `cache` table are deleted before proceeding with analysis

### AC7: Cache does not store failed invocations
- **Given** an LLM invocation fails with `LLMInvocationError` or `LLMParseError`
- **When** the error is caught
- **Then** no cache entry is written for that invocation

### AC8: No cache without DB connection
- **Given** `invoke()` is called without a DB connection (`conn=None`)
- **When** the invocation proceeds
- **Then** caching is entirely skipped (no cache lookup, no cache write)
- **And** the function behaves identically to its pre-caching behavior

## Test Definition

### Unit Tests

- `test_cache_miss_stores_result` — Call `invoke()` with a mock LLM and a temp DB. Verify a `cache` row is written with the correct key and output. Verify `CACHE_MISS` is logged.
- `test_cache_hit_returns_cached` — Seed a cache row. Call `invoke()` with the same inputs. Verify the LLM subprocess is NOT called. Verify the returned dict matches the cached JSON. Verify `CACHE_HIT` is logged.
- `test_cache_miss_on_prompt_change` — Seed a cache row for prompt V1. Call `invoke()` with a different prompt file (V2). Verify the LLM is invoked and a new cache entry is created.
- `test_cache_miss_on_input_change` — Seed a cache row for input A. Call `invoke()` with input B. Verify the LLM is invoked.
- `test_no_cache_flag_bypasses` — Seed a cache row. Call `invoke()` with `no_cache=True`. Verify the LLM is invoked. Verify the cache is not updated.
- `test_clear_cache_deletes_all` — Seed 3 cache rows. Run `analyze-jd --clear-cache`. Verify cache table is empty.
- `test_failed_invocation_not_cached` — Mock LLM to raise `LLMInvocationError`. Verify no cache row is written.
- `test_no_conn_skips_cache` — Call `invoke()` with `conn=None`. Verify no cache operations occur and the LLM is invoked normally.
- `test_cache_key_determinism` — Call cache key computation twice with identical inputs. Verify identical keys.

## Files to Create/Modify

- `pipeline/llm.py` — Add optional `conn` and `no_cache` kwargs to `invoke()`; add cache lookup before LLM call; add cache write after successful parse; add cache key computation helper (modify)
- `pipeline/analyzer.py` — Pass DB connection to `invoke()` call at line 87 (modify)
- `pipeline/cli.py` — Add `--no-cache` flag to `analyze_jd()` and `generate_assets()`; add `--clear-cache` flag to `analyze_jd()`; pass `no_cache` through to underlying calls (modify)
- `pipeline/config.py` — No changes needed (caching is controlled via CLI flags, not config)
- `db/migrations/013_cache_and_feedback.sql` — Creates the `cache` table (dependency from story 13.3; no change needed here)
- `tests/unit/test_llm.py` — Add unit tests for cache hit, miss, bypass, and failure scenarios (modify)
- `tests/unit/test_cli.py` — Add tests for `--no-cache` and `--clear-cache` flags (modify)
