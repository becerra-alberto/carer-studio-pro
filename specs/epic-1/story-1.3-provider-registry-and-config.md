---
id: "1.3"
epic: 1
title: "ProviderRegistry and Provider Configuration"
status: done
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: critical
estimation: medium
depends_on: ["1.1", "1.2"]
---

# Story 1.3 — ProviderRegistry and Provider Configuration

## User Story
As a pipeline developer, I want a registry that maps intelligence stages to configured providers so that each pipeline stage (scoring, enrichment, etc.) can use its own provider and model without hardcoding dependencies.

## Technical Context
The registry is the routing layer between pipeline stages and intelligence providers. It reads configuration from environment variables, instantiates provider objects, caches them, and returns the correct provider for a given stage.

**Key design decisions:**
- **Singleton pattern.** One `ProviderRegistry` instance per process. Created lazily on first access via module-level `get_registry()` function. Cached at module level.
- **Configuration via env vars.** Each stage has two env vars: `CAREER_{STAGE}_PROVIDER` (provider type, e.g., `"claude_subprocess"`) and `CAREER_{STAGE}_MODEL` (model ID, e.g., `"haiku"`). Stage names uppercased: `CAREER_SCORING_PROVIDER`, `CAREER_ENRICHMENT_MODEL`, etc.
- **Defaults.** If no env var is set, all stages default to `claude_subprocess` with model `"haiku"`. This ensures zero-config works out of the box.
- **Provider factory.** Internal `_create_provider(provider_type: str, model: str) -> IntelligenceProvider` method. Currently only `"claude_subprocess"` is a valid provider type. Unknown types raise `ValueError` with a clear message listing available providers.
- **Instance caching.** Providers with identical (type, model) tuple share a single instance. A provider configured for scoring/haiku and enrichment/haiku reuses the same `ClaudeSubprocessProvider` object.
- **Health check on first access.** `get_provider(stage)` runs `health_check()` the first time a provider is accessed. If it fails, logs a warning and falls back to the default provider (claude_subprocess/haiku). If the default also fails, raises `RuntimeError`.
- **Settings integration.** Add intelligence-related fields to `pipeline/config.py` `Settings` dataclass. The registry reads from `Settings` (which itself reads env vars), maintaining the existing config pattern.

**Files:**
- `pipeline/intelligence/registry.py` — ProviderRegistry class
- `pipeline/intelligence/config.py` — Intelligence-specific config helpers (stage-to-env-var mapping)
- `pipeline/config.py` — Modified to add intelligence provider settings

## Acceptance Criteria

### AC1: Get Provider by Stage
- **Given** a `ProviderRegistry` instance with default config
- **When** `get_provider("scoring")` is called
- **Then** it returns a `ClaudeSubprocessProvider` instance with model `"haiku"`

### AC2: Stage-Specific Configuration
- **Given** env var `CAREER_SCORING_PROVIDER=claude_subprocess` and `CAREER_SCORING_MODEL=sonnet`
- **When** `get_provider("scoring")` is called
- **Then** it returns a `ClaudeSubprocessProvider` with model `"sonnet"`

### AC3: Default Fallback
- **Given** no env vars are set for any stage
- **When** `get_provider("enrichment")` is called
- **Then** it returns a `ClaudeSubprocessProvider` with model `"haiku"`

### AC4: Instance Caching
- **Given** default config (all stages use claude_subprocess/haiku)
- **When** `get_provider("scoring")` and `get_provider("enrichment")` are called
- **Then** both return the same object instance (`provider_a is provider_b`)

### AC5: Unknown Provider Type Raises Error
- **Given** env var `CAREER_SCORING_PROVIDER=openai_api`
- **When** `get_provider("scoring")` is called
- **Then** it raises `ValueError` with message listing available provider types

### AC6: Invalid Stage Raises Error
- **Given** a `ProviderRegistry` instance
- **When** `get_provider("nonexistent_stage")` is called
- **Then** it raises `ValueError` with message listing valid stages

### AC7: Health Check Fallback
- **Given** a provider whose `health_check()` returns `False`
- **When** `get_provider(stage)` is called for the first time
- **Then** it logs a warning, falls back to default provider, and returns the default if its health check passes

### AC8: List Providers
- **Given** a configured registry
- **When** `list_providers()` is called
- **Then** it returns a `dict[str, str]` mapping each stage name to `"{provider_type}/{model}"` string

### AC9: Settings Integration
- **Given** the `pipeline/config.py` `Settings` dataclass (frozen=True, fields use `field(default_factory=lambda: _env(...))` pattern)
- **When** intelligence-related env vars are set
- **Then** `Settings` exposes the following 10 new fields, all using `_env()` with the specified defaults:
  - `scoring_provider: str` (env: `CAREER_SCORING_PROVIDER`, default: `"claude_subprocess"`)
  - `scoring_model: str` (env: `CAREER_SCORING_MODEL`, default: `"haiku"`)
  - `enrichment_provider: str` (env: `CAREER_ENRICHMENT_PROVIDER`, default: `"claude_subprocess"`)
  - `enrichment_model: str` (env: `CAREER_ENRICHMENT_MODEL`, default: `"haiku"`)
  - `adversarial_review_provider: str` (env: `CAREER_ADVERSARIAL_REVIEW_PROVIDER`, default: `"claude_subprocess"`)
  - `adversarial_review_model: str` (env: `CAREER_ADVERSARIAL_REVIEW_MODEL`, default: `"haiku"`)
  - `composition_provider: str` (env: `CAREER_COMPOSITION_PROVIDER`, default: `"claude_subprocess"`)
  - `composition_model: str` (env: `CAREER_COMPOSITION_MODEL`, default: `"haiku"`)
  - `quality_gate_provider: str` (env: `CAREER_QUALITY_GATE_PROVIDER`, default: `"claude_subprocess"`)
  - `quality_gate_model: str` (env: `CAREER_QUALITY_GATE_MODEL`, default: `"haiku"`)

### AC10: Singleton Access
- **Given** the module-level `get_registry()` function
- **When** called multiple times
- **Then** it returns the same `ProviderRegistry` instance

## Test Definition

### Unit Tests
- **test_get_provider_default**: No env vars set, `get_provider("scoring")` returns ClaudeSubprocessProvider with model haiku.
- **test_get_provider_custom_model**: Set `CAREER_SCORING_MODEL=sonnet` in env, verify provider model is sonnet.
- **test_get_provider_caching**: Call `get_provider` for two stages with same config, verify `is` identity.
- **test_get_provider_different_models**: Set different models for two stages, verify different provider instances.
- **test_unknown_provider_raises**: Set `CAREER_SCORING_PROVIDER=unknown`, verify `ValueError`.
- **test_invalid_stage_raises**: Call `get_provider("fake_stage")`, verify `ValueError`.
- **test_health_check_fallback**: Mock health_check to return False for configured provider, True for default, verify fallback logged and default returned.
- **test_health_check_total_failure**: Mock health_check to return False for all providers, verify `RuntimeError`.
- **test_list_providers**: Verify dict output with correct stage-to-provider mapping.
- **test_get_registry_singleton**: Call `get_registry()` twice, verify same instance.
- **test_settings_intelligence_fields**: Verify Settings dataclass has intelligence provider/model fields with correct defaults.

### Integration/E2E Tests
- None. Provider health checks are mocked.

## Files to Create/Modify
- `pipeline/intelligence/registry.py` — ProviderRegistry class with get_provider, list_providers, get_registry (create)
- `pipeline/intelligence/config.py` — Stage-to-env-var mapping helpers (create)
- `pipeline/config.py` — Add intelligence provider settings to Settings dataclass (modify)
