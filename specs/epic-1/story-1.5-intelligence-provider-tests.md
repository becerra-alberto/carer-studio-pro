---
id: "1.5"
epic: 1
title: "Intelligence Provider Unit Tests"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: medium
depends_on: ["1.1", "1.2", "1.3"]
---

# Story 1.5 — Intelligence Provider Unit Tests

## User Story
As a pipeline developer, I want comprehensive unit tests for the intelligence provider layer so that protocol conformance, registry routing, and error handling are verified and regressions are caught early.

## Technical Context
This story creates the test infrastructure and test suites for the intelligence provider subsystem introduced in Stories 1.1-1.3. It is intentionally a separate story because testing cuts across all three foundational stories and includes shared test fixtures (MockProvider) that will be reused by later epics.

**Key design decisions:**
- **MockProvider class.** A reusable test double that implements `IntelligenceProvider` protocol. Configurable: response text, latency simulation, health status, and failure injection. Lives in `tests/unit/conftest.py` or a dedicated `tests/unit/fixtures/mock_provider.py` so it is importable by future test files.
- **No real subprocess calls.** All tests mock `subprocess.run` when testing `ClaudeSubprocessProvider`. The `claude -p` binary is never invoked.
- **No real DB access.** Tests that touch the registry do not need a database. If any config reads require it, use the existing `_open_fresh_db()` pattern from `conftest.py`.
- **Two test files.** `test_intelligence_protocol.py` covers protocol conformance and data models (Story 1.1 + 1.2). `test_intelligence_registry.py` covers registry routing, caching, and fallback (Story 1.3).

**Test organization:**
- `tests/unit/test_intelligence_protocol.py` — Protocol, InvocationResult, IntelligenceStage, ClaudeSubprocessProvider conformance and behavior.
- `tests/unit/test_intelligence_registry.py` — ProviderRegistry routing, caching, health check fallback, config integration.

## Acceptance Criteria

### AC1: MockProvider Implements Protocol
- **Given** the `MockProvider` test fixture
- **When** checked with `isinstance(mock, IntelligenceProvider)`
- **Then** it returns `True`

### AC2: MockProvider Is Configurable
- **Given** `MockProvider(response="custom", healthy=False, latency_ms=100.0)`
- **When** `invoke()` is called, it returns `"custom"`
- **And** `health_check()` returns `False`
- **And** the response is delayed by approximately 100ms (or simulated)

### AC3: Protocol Conformance Tests Pass
- **Given** the `test_intelligence_protocol.py` test file
- **When** `pytest tests/unit/test_intelligence_protocol.py` is run
- **Then** all tests pass, covering: protocol runtime checkability, structural subtyping, InvocationResult immutability, IntelligenceStage members, Pydantic model serialization

### AC4: ClaudeSubprocessProvider Tests Pass
- **Given** the `test_intelligence_protocol.py` test file
- **When** provider-specific tests run
- **Then** all tests pass, covering: protocol conformance, invoke returns string, model flag passthrough, health check success/failure/timeout, error handling, provider_name attribute

### AC5: Registry Tests Pass
- **Given** the `test_intelligence_registry.py` test file
- **When** `pytest tests/unit/test_intelligence_registry.py` is run
- **Then** all tests pass, covering: default provider routing, custom config routing, instance caching, unknown provider error, invalid stage error, health check fallback, total failure RuntimeError, list_providers output, singleton behavior

### AC6: MockProvider Failure Injection
- **Given** `MockProvider(fail_on_invoke=True)`
- **When** `invoke()` is called
- **Then** it raises `LLMInvocationError` (matching the real provider's error type)

### AC7: All Tests Run Without External Dependencies
- **Given** a clean environment with no `claude` CLI available
- **When** the full test suite runs
- **Then** all intelligence tests pass (subprocess is always mocked)

### AC8: Test Coverage
- **Given** the intelligence provider module files
- **When** coverage is measured
- **Then** `pipeline/intelligence/protocol.py`, `pipeline/intelligence/claude_subprocess.py`, and `pipeline/intelligence/registry.py` each have >= 90% line coverage

## Test Definition

### Unit Tests — test_intelligence_protocol.py

**Protocol and data model tests:**
- **test_protocol_is_runtime_checkable**: Verify `@runtime_checkable` on `IntelligenceProvider`.
- **test_mock_provider_satisfies_protocol**: `isinstance(MockProvider(), IntelligenceProvider)` is `True`.
- **test_missing_method_fails_protocol**: Class without `health_check` fails `isinstance` check.
- **test_wrong_signature_class**: Class with `invoke()` taking wrong params — behavior documented (Protocol limitation: runtime_checkable only checks method existence, not signatures).
- **test_invocation_result_frozen**: Mutating a field raises `FrozenInstanceError`.
- **test_invocation_result_fields**: All fields accessible after construction.
- **test_invocation_result_optional_token_count**: `token_count=None` is valid.
- **test_intelligence_stage_members**: All 5 members exist.
- **test_intelligence_stage_values**: Each member's `.value` equals its name string.
- **test_pydantic_provider_status_response**: Construct, serialize, verify fields.
- **test_pydantic_stage_config_response**: Construct, serialize, verify fields.

**ClaudeSubprocessProvider tests:**
- **test_csp_protocol_conformance**: `isinstance` check passes.
- **test_csp_invoke_calls_subprocess**: Mock subprocess, verify `claude -p` called with prompt.
- **test_csp_invoke_returns_raw_string**: Mock subprocess stdout, verify string returned (not dict).
- **test_csp_model_haiku**: Verify `--model haiku` in subprocess args.
- **test_csp_model_sonnet**: Verify `--model sonnet` in subprocess args.
- **test_csp_model_default_no_flag**: Verify no `--model` flag when model is default.
- **test_csp_latency_recorded**: Verify `latency_ms >= 0` after invoke.
- **test_csp_health_check_success**: Mock subprocess exit 0, returns `True`.
- **test_csp_health_check_not_found**: Mock `FileNotFoundError`, returns `False`.
- **test_csp_health_check_timeout**: Mock `TimeoutExpired`, returns `False`.
- **test_csp_invoke_error_raises**: Mock non-zero exit, raises `LLMInvocationError`.
- **test_csp_provider_name**: Returns `"claude_subprocess"`.

### Unit Tests — test_intelligence_registry.py

- **test_default_provider_all_stages**: No env vars, each stage gets claude_subprocess/haiku.
- **test_custom_model_per_stage**: Set `CARER_SCORING_MODEL=sonnet`, verify scoring gets sonnet, others get haiku.
- **test_custom_provider_and_model**: Set both `CARER_ENRICHMENT_PROVIDER` and `CARER_ENRICHMENT_MODEL`.
- **test_instance_caching_same_config**: Two stages with same provider/model return `is`-identical objects.
- **test_instance_caching_different_config**: Two stages with different models return different objects.
- **test_unknown_provider_type**: Set invalid provider type, verify `ValueError` with available types listed.
- **test_invalid_stage_name**: `get_provider("nonexistent")` raises `ValueError` with valid stages listed.
- **test_health_check_fallback**: Primary provider health fails, default succeeds, verify fallback + warning logged.
- **test_health_check_total_failure**: All providers fail health check, verify `RuntimeError`.
- **test_list_providers_format**: Verify dict with stage->provider/model strings.
- **test_get_registry_singleton**: Two calls return same instance.
- **test_registry_reads_from_settings**: Verify registry uses Settings dataclass, not raw os.environ.

### Integration/E2E Tests
- None. All external dependencies mocked.

## Files to Create/Modify
- `tests/unit/test_intelligence_protocol.py` — Protocol conformance + ClaudeSubprocessProvider tests (create)
- `tests/unit/test_intelligence_registry.py` — ProviderRegistry tests (create)
- `tests/unit/conftest.py` — Add MockProvider fixture (modify, or create tests/unit/fixtures/mock_provider.py)
