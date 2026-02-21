---
id: "6.1"
epic: 6
title: "Unit tests for load_prompt, interpolate, invoke with shim — validate logging and error paths"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
priority: medium
estimation: small
depends_on: []
batch: 1
---

# Story 6.1 — Unit Tests for LLM Invocation Contract (load_prompt, interpolate, invoke)

## User Story
As a developer, I want unit tests that verify the LLM invocation layer correctly loads versioned prompts from `/prompts/`, interpolates runtime variables, invokes `claude -p` via subprocess (mocked through the shim), logs all required audit fields (prompt file path, prompt hash, temp file path, duration, exit code), and raises the correct exceptions on error paths — so that the invocation contract defined in FR-12 through FR-15 is provably enforced.

## Technical Context
The LLM invocation layer lives in `pipeline/llm.py` and exposes three public functions:

- `load_prompt(name)` reads a prompt file from the `prompts/` directory and returns `(template, absolute_path, sha256_hash)`. Raises `FileNotFoundError` when the file does not exist (FR-12).
- `interpolate(template, variables)` replaces `{{variable}}` placeholders in the template string. Unmatched placeholders are left as-is (FR-13).
- `invoke(prompt_name, variables, claude_cli=None)` orchestrates the full flow: load prompt, interpolate, call `claude -p` via `subprocess.run`, write raw output to a temp file, parse as JSON. Raises `LLMInvocationError` on non-zero exit or timeout (300s). Raises `LLMParseError` on invalid JSON (FR-14). All invocations are logged with prompt file path, prompt hash, temp file path, duration, and exit code (FR-15).

Test strategy:
- `load_prompt` tests use the real `prompts/atomizer_v1.md` file to validate happy path, and a fabricated missing filename to validate the error path.
- `interpolate` tests use inline template strings with single and multiple placeholders, including cases where a placeholder has no matching variable.
- `invoke` tests use the `claude_shim.py` fixture (pointed to via the `claude_cli` parameter or `CLAUDE_CLI_PATH` env var) to avoid real subprocess calls. The shim supports three modes: valid JSON (default), malformed JSON (`__TEST_INVALID__` in prompt), and empty-field JSON (`__TEST_EMPTY_FIELDS__` in prompt).
- Logging assertions use `caplog` to inspect structured log messages emitted by `pipeline.llm`.
- Timeout and non-zero exit code paths are tested by mocking `subprocess.run` directly (the shim always exits 0, so subprocess-level failures require patching).

## Acceptance Criteria

### AC1: load_prompt Returns Correct Tuple for Existing Prompt
- **Given** the prompt file `atomizer_v1.md` exists in the `prompts/` directory
- **When** `load_prompt("atomizer_v1.md")` is called
- **Then** the returned tuple contains the file content as a non-empty string, an absolute file path ending in `prompts/atomizer_v1.md`, and a 64-character lowercase hex SHA-256 hash that matches the hash computed independently from the file content

### AC2: load_prompt Raises FileNotFoundError for Missing Prompt
- **Given** no prompt file named `nonexistent_v99.md` exists in the `prompts/` directory
- **When** `load_prompt("nonexistent_v99.md")` is called
- **Then** a `FileNotFoundError` is raised with a message containing the missing filename

### AC3: interpolate Replaces Variables and Preserves Unmatched Placeholders
- **Given** a template string containing `{{segment_text}}`, `{{artifact_id}}`, and `{{unknown_var}}`
- **When** `interpolate(template, {"segment_text": "hello", "artifact_id": "abc-123"})` is called
- **Then** the result contains `"hello"` and `"abc-123"` in place of their respective placeholders, and `{{unknown_var}}` remains literally in the output string

### AC4: invoke Logs All Required Audit Fields on Success
- **Given** the shim is configured to return valid JSON and a real prompt file exists
- **When** `invoke("atomizer_v1.md", {"segment_text": "test", "segment_id": "s1", "artifact_id": "a1"}, claude_cli=shim_path)` is called
- **Then** the `pipeline.llm` logger emits an INFO-level log record containing the prompt file path, the prompt hash, a temp file path, a duration value, and exit code 0; the returned dict is valid parsed JSON matching the shim's valid response structure

### AC5: invoke Raises LLMParseError on Non-JSON Output
- **Given** the shim returns malformed JSON (triggered by including `__TEST_INVALID__` in a prompt variable)
- **When** `invoke` is called with a prompt whose interpolated content includes the trigger marker
- **Then** `LLMParseError` is raised with a message mentioning JSON parsing failure, and the logger still emits an invocation log record (logging occurs before JSON parsing is attempted)

## Test Definition

### Unit Tests
- `test_load_prompt_returns_content_path_hash`: Call `load_prompt("atomizer_v1.md")`, assert template is a non-empty string containing `{{segment_text}}`, path is absolute and ends with `prompts/atomizer_v1.md`, hash is 64 hex chars matching `hashlib.sha256(template.encode()).hexdigest()`.
- `test_load_prompt_missing_file_raises`: Call `load_prompt("nonexistent_v99.md")`, assert `FileNotFoundError` is raised.
- `test_interpolate_replaces_single_variable`: Template `"Hello {{name}}"` with `{"name": "World"}` returns `"Hello World"`.
- `test_interpolate_replaces_multiple_variables`: Template with `{{segment_text}}`, `{{segment_id}}`, `{{artifact_id}}` and corresponding dict returns all three substituted.
- `test_interpolate_preserves_unmatched_placeholders`: Template `"{{known}} and {{unknown}}"` with `{"known": "yes"}` returns `"yes and {{unknown}}"`.
- `test_interpolate_empty_variables_dict`: Template `"{{a}} {{b}}"` with `{}` returns the template unchanged.
- `test_invoke_valid_response_returns_parsed_json`: Call `invoke` with shim path and valid prompt, assert return value is a dict with `"segment_id"` and `"candidates"` keys.
- `test_invoke_valid_response_logs_audit_fields`: Using `caplog`, assert the log record contains: prompt file path (absolute), prompt hash (hex string), temp file path (starts with `/`), duration (float), exit code (`0`).
- `test_invoke_valid_response_creates_temp_file`: After calling `invoke`, verify the temp file path from the log record exists on disk and contains the raw shim output.
- `test_invoke_invalid_json_raises_parse_error`: Include `__TEST_INVALID__` in a variable value, call `invoke`, assert `LLMParseError` is raised.
- `test_invoke_invalid_json_still_logs`: Using `caplog`, assert that even when `LLMParseError` is raised, the invocation log record was emitted before the error.
- `test_invoke_nonzero_exit_raises_invocation_error`: Mock `subprocess.run` to return `returncode=1` with stderr content, call `invoke`, assert `LLMInvocationError` is raised with the stderr message.
- `test_invoke_timeout_raises_invocation_error`: Mock `subprocess.run` to raise `subprocess.TimeoutExpired`, call `invoke`, assert `LLMInvocationError` is raised with a message mentioning timeout.
- `test_invoke_uses_claude_cli_parameter`: Pass a custom `claude_cli="/usr/local/bin/fake-claude"`, mock `subprocess.run`, assert the mock was called with `["/usr/local/bin/fake-claude", "-p", ...]`.
- `test_invoke_falls_back_to_env_var`: Set `CLAUDE_CLI_PATH` env var, do not pass `claude_cli`, mock `subprocess.run`, assert the mock was called with the env var value.

### Integration/E2E Tests (if applicable)
- Not applicable -- all tests mock the subprocess layer via the shim or `unittest.mock.patch`. No real `claude -p` calls.

## Files to Create/Modify
- `tests/unit/test_llm_invoke.py` -- New test file covering `load_prompt`, `interpolate`, and `invoke` with all happy and error paths described above (create)
