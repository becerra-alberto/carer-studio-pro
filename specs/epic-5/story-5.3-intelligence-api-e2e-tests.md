---
id: "5.3"
epic: 5
title: "Intelligence API E2E Tests"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: medium
estimation: small
depends_on: ["1.4"]
---

# Story 5.3 — Intelligence API E2E Tests

## User Story
As a developer, I want end-to-end tests for the intelligence framework status and provider listing endpoints so that I can verify the framework's HTTP surface returns valid configuration data and health information.

## Technical Context

Create `tests/e2e/test_intelligence_api.py` following the existing e2e test patterns.

These endpoints are config-driven, not data-driven. They read from the intelligence provider configuration (written in Story 1.4) and return the current provider setup and health status. No database seeding is required.

**Key considerations:**

- **GET /intelligence/status** — Returns provider configuration per pipeline stage (enrichment, scoring, etc.) with health status for each. Health checks may call `claude --version` or similar subprocess probes. If so, mock the subprocess call to avoid test flakiness. If health is derived from config alone (provider registered = healthy), no mocking is needed.
- **GET /intelligence/providers** — Returns the list of available/registered providers with their capabilities and default models. This is a pure config read.
- **Schema validation:** Both endpoints should return JSON that matches expected shapes. Tests should validate field presence and types, not exact values (since config may evolve).
- **No LLM calls:** Neither endpoint triggers LLM invocations, so no LLM mocking is needed unless health checks probe a subprocess.

## Acceptance Criteria

### AC1: Intelligence status returns valid config
- **Given** the FastAPI server is running with default intelligence provider configuration
- **When** the test calls `GET /intelligence/status`
- **Then** the response status is 200 and the body contains a `stages` object (or list) where each stage has a `provider`, `model`, and `healthy` field

### AC2: Intelligence status schema shape
- **Given** the server is running
- **When** the test calls `GET /intelligence/status`
- **Then** every stage entry contains at minimum: `stage` (string), `provider` (string), `model` (string or null), `healthy` (boolean)

### AC3: Providers list returns available providers
- **Given** the FastAPI server is running
- **When** the test calls `GET /intelligence/providers`
- **Then** the response status is 200 and the body contains a list of provider objects, each with at minimum `name` (string) and `capabilities` (list of strings)

### AC4: Providers list is non-empty
- **Given** the server is running with at least the default provider configured
- **When** the test calls `GET /intelligence/providers`
- **Then** the providers list contains at least one entry

### AC5: Both endpoints return valid JSON
- **Given** the server is running
- **When** the test calls each endpoint
- **Then** both responses have `Content-Type: application/json` and parse as valid JSON without errors

## Test Definition

### E2E Tests
All tests below are implemented in `tests/e2e/test_intelligence_api.py`:

1. `test_intelligence_status_returns_200` — GET /intelligence/status, assert 200
2. `test_intelligence_status_schema` — GET /intelligence/status, validate each stage entry has required fields (stage, provider, model, healthy)
3. `test_intelligence_providers_returns_200` — GET /intelligence/providers, assert 200
4. `test_intelligence_providers_non_empty` — GET /intelligence/providers, assert list length >= 1
5. `test_intelligence_providers_schema` — GET /intelligence/providers, validate each provider entry has required fields (name, capabilities)

### Mocking Strategy
- If `GET /intelligence/status` health checks invoke `claude --version` or similar, mock the subprocess to return a canned version string. Check the implementation from Story 1.4 to determine if this is needed.
- If health is purely config-based, no mocking is required.
- No database fixtures needed for either endpoint.

## Files to Create/Modify
- `tests/e2e/test_intelligence_api.py` — all intelligence framework API e2e tests (create)
