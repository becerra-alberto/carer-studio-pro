---
id: "1.1"
epic: 1
title: "IntelligenceProvider Protocol and Data Models"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: critical
estimation: small
depends_on: []
---

# Story 1.1 — IntelligenceProvider Protocol and Data Models

## User Story
As a pipeline developer, I want a formally defined intelligence provider protocol and shared data models so that all LLM-backed stages use a consistent interface and new providers can be added without modifying consuming code.

## Technical Context
Phase 4.5 introduces a modular intelligence provider layer. Today, all LLM calls go through `pipeline/llm.py` which directly wraps `claude -p`. This story defines the foundational abstractions that decouple consuming code from any specific LLM backend.

**Key design decisions:**
- Use `typing.Protocol` (structural subtyping), not `abc.ABC`. Any class with matching method signatures satisfies the protocol without explicit inheritance. This keeps providers lightweight and testable.
- `invoke()` returns raw `str` (not parsed dict). The caller is responsible for JSON parsing and schema validation. This mirrors how `llm.invoke()` works internally before its own parse step, and keeps the protocol backend-agnostic.
- `output_schema` is an optional `dict | None` parameter on `invoke()` — a hint the provider MAY use (e.g., to pass `--output-format json` or structured output flags) but is not required to enforce.
- `InvocationResult` is a frozen dataclass capturing response metadata for observability: latency, token count, provider name, model ID.
- `IntelligenceStage` enum defines the set of pipeline stages that consume intelligence providers: scoring, enrichment, adversarial_review, composition, quality_gate. This enum is the key for provider routing in the registry (Story 1.3).

**Package layout:**
- `pipeline/intelligence/__init__.py` — re-exports public API (`IntelligenceProvider`, `InvocationResult`, `IntelligenceStage`).
- `pipeline/intelligence/protocol.py` — protocol class and result dataclass.
- `pipeline/models/intelligence.py` — Pydantic response models for API/CLI status reporting.

## Acceptance Criteria

### AC1: Protocol Class Definition
- **Given** the `pipeline/intelligence/protocol.py` module exists
- **When** a developer imports `IntelligenceProvider`
- **Then** it is a `typing.Protocol` with:
  - `provider_name: str` (read-only property)
  - `invoke(prompt: str, *, output_schema: dict | None = None) -> str`
  - `health_check() -> bool`

### AC2: InvocationResult Dataclass
- **Given** the `pipeline/intelligence/protocol.py` module exists
- **When** a developer imports `InvocationResult`
- **Then** it is a frozen dataclass with fields: `response_text: str`, `latency_ms: float`, `token_count: int | None`, `provider_name: str`, `model_id: str`

### AC3: IntelligenceStage Enum
- **Given** the `pipeline/intelligence/protocol.py` module exists
- **When** a developer imports `IntelligenceStage`
- **Then** it is a `str` enum with members: `scoring`, `enrichment`, `adversarial_review`, `composition`, `quality_gate`

### AC4: Pydantic Response Models
- **Given** the `pipeline/models/intelligence.py` module exists
- **When** a developer imports `ProviderStatusResponse` and `StageConfigResponse`
- **Then** `ProviderStatusResponse` has fields: `provider_name: str`, `model_id: str`, `healthy: bool`, `latency_ms: float | None`
- **And** `StageConfigResponse` has fields: `stage: str`, `provider_name: str`, `model_id: str`

### AC5: Package Re-exports
- **Given** the `pipeline/intelligence/__init__.py` module exists
- **When** a developer writes `from pipeline.intelligence import IntelligenceProvider, InvocationResult, IntelligenceStage`
- **Then** all three are importable without reaching into submodules

### AC6: Structural Subtyping Works
- **Given** a plain class with matching method signatures (`provider_name`, `invoke`, `health_check`)
- **When** checked with `isinstance` or used where `IntelligenceProvider` is type-hinted
- **Then** it satisfies the protocol without inheriting from it (verified by `runtime_checkable` decorator and an explicit test)

## Test Definition

### Unit Tests
- **test_protocol_is_runtime_checkable**: Verify `IntelligenceProvider` has `@runtime_checkable` decorator.
- **test_plain_class_satisfies_protocol**: Create a minimal class with `provider_name`, `invoke()`, `health_check()` — assert `isinstance(obj, IntelligenceProvider)` is `True`.
- **test_missing_method_fails_protocol**: Create a class missing `health_check()` — assert `isinstance(obj, IntelligenceProvider)` is `False`.
- **test_invocation_result_frozen**: Instantiate `InvocationResult`, attempt mutation — assert `FrozenInstanceError` is raised.
- **test_invocation_result_fields**: Instantiate with all fields, verify attribute access.
- **test_intelligence_stage_members**: Verify all 5 enum members exist and `.value` matches member name.
- **test_pydantic_models_serialize**: Instantiate `ProviderStatusResponse` and `StageConfigResponse`, call `.model_dump()`, verify dict output.

### Integration/E2E Tests
- None required. This story defines types only.

## Files to Create/Modify
- `pipeline/intelligence/__init__.py` — package init, re-exports public API (create)
- `pipeline/intelligence/protocol.py` — Protocol class, InvocationResult dataclass, IntelligenceStage enum (create)
- `pipeline/models/intelligence.py` — Pydantic response models for status/config endpoints (create)
