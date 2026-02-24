---
id: "1.2"
epic: 1
title: "ClaudeSubprocessProvider Adapter"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: critical
estimation: medium
depends_on: ["1.1"]
---

# Story 1.2 — ClaudeSubprocessProvider Adapter

## User Story
As a pipeline developer, I want a provider adapter that wraps the existing `pipeline/llm.py` subprocess invocation so that the current `claude -p` backend is usable through the new intelligence provider protocol without disrupting existing code paths.

## Technical Context
The existing `pipeline/llm.py` module provides `invoke(prompt_name, variables, ...)` which loads a prompt template, interpolates variables, calls `claude -p`, parses JSON output, and returns a `dict`. This adapter wraps that functionality to satisfy the `IntelligenceProvider` protocol.

**Key design decisions:**
- **Wraps, does not replace.** Existing callers (atomizer, analyzer, composer, linter) continue using `llm.invoke()` directly. This adapter is for new Phase 4.5 code that routes through the provider layer.
- **invoke() signature mismatch.** The protocol's `invoke(prompt: str) -> str` takes a pre-interpolated prompt string, while `llm.invoke()` takes a prompt name + variables dict. The adapter calls `claude -p` directly (via subprocess, same as llm.py does internally) with the already-interpolated prompt. It reuses `llm.compute_cache_key()` and the cache table for consistency.
- **Model selection.** Constructor accepts `model: str` param (default: `"claude"`). Maps to `--model` flag on the `claude -p` call. Valid values: `"haiku"`, `"sonnet"`, `"opus"`, `"claude"` (default, lets claude CLI pick).
- **Timing and metadata.** Each `invoke()` call records wall-clock latency (via `time.perf_counter()`). Token count is `None` (claude CLI does not expose token counts). Returns raw stdout as `str`.
- **health_check()** runs `claude --version` as subprocess, returns `True` if exit code 0 within 5s timeout, `False` otherwise.
- **Error handling.** Subprocess failures (non-zero exit, timeout) raise `LLMInvocationError` from `pipeline/llm.py` to maintain consistent error semantics.

**File:** `pipeline/intelligence/claude_subprocess.py`

## Acceptance Criteria

### AC1: Protocol Conformance
- **Given** an instance of `ClaudeSubprocessProvider`
- **When** checked with `isinstance(obj, IntelligenceProvider)`
- **Then** it returns `True`

### AC2: invoke() Returns Raw String
- **Given** a `ClaudeSubprocessProvider` instance
- **When** `invoke(prompt)` is called with a plain text prompt
- **Then** it returns the raw stdout from `claude -p` as a `str` (not parsed JSON)

### AC3: Model Selection
- **Given** `ClaudeSubprocessProvider(model="haiku")`
- **When** `invoke()` is called
- **Then** the subprocess command includes `--model haiku`

### AC4: Default Model
- **Given** `ClaudeSubprocessProvider()` with no model argument
- **When** `invoke()` is called
- **Then** the subprocess command uses `"claude"` as the model identifier (no `--model` flag, letting the CLI use its default)

### AC5: Latency Tracking
- **Given** a `ClaudeSubprocessProvider` instance
- **When** `invoke()` completes
- **Then** the returned metadata (via a separate `last_invocation_result()` method or stored attribute) includes `latency_ms` as a positive float

### AC6: health_check() Success
- **Given** `claude` CLI is available on PATH
- **When** `health_check()` is called
- **Then** it returns `True`

### AC7: health_check() Failure
- **Given** `claude` CLI is not available (or times out)
- **When** `health_check()` is called
- **Then** it returns `False` (no exception raised)

### AC8: Subprocess Error Handling
- **Given** `claude -p` exits with non-zero status
- **When** `invoke()` is called
- **Then** it raises `LLMInvocationError` with the stderr content

### AC9: output_schema Hint Passthrough
- **Given** `invoke(prompt, output_schema={"type": "object", ...})`
- **When** the subprocess is constructed
- **Then** the schema hint is included as `--output-format json` flag (if the claude CLI supports it), or silently ignored if not applicable

### AC10: provider_name Attribute
- **Given** `ClaudeSubprocessProvider(model="sonnet")`
- **When** `provider_name` is accessed
- **Then** it returns `"claude_subprocess"` (constant, independent of model)

## Test Definition

### Unit Tests
- **test_protocol_conformance**: `isinstance(ClaudeSubprocessProvider(), IntelligenceProvider)` is `True`.
- **test_invoke_calls_subprocess**: Mock `subprocess.run`, call `invoke("test prompt")`, verify subprocess was called with `claude -p` and the prompt.
- **test_invoke_returns_string**: Mock subprocess to return stdout `'{"key": "value"}'`, verify `invoke()` returns that exact string (not a parsed dict).
- **test_model_flag_haiku**: Mock subprocess, create provider with `model="haiku"`, call `invoke()`, verify `--model haiku` in the subprocess args.
- **test_model_flag_default**: Mock subprocess, create provider with no model arg, call `invoke()`, verify no `--model` flag in subprocess args.
- **test_latency_recorded**: Mock subprocess (instant return), call `invoke()`, verify `last_result.latency_ms >= 0`.
- **test_health_check_success**: Mock subprocess returning exit code 0, verify `health_check()` returns `True`.
- **test_health_check_failure**: Mock subprocess raising `FileNotFoundError`, verify `health_check()` returns `False`.
- **test_health_check_timeout**: Mock subprocess raising `subprocess.TimeoutExpired`, verify `health_check()` returns `False`.
- **test_subprocess_error_raises**: Mock subprocess with non-zero exit, verify `LLMInvocationError` raised.
- **test_provider_name**: Verify `provider_name` is `"claude_subprocess"`.

### Integration/E2E Tests
- None. All tests mock the subprocess layer. Real `claude -p` invocation is never called in tests.

## Files to Create/Modify
- `pipeline/intelligence/claude_subprocess.py` — ClaudeSubprocessProvider class (create)
