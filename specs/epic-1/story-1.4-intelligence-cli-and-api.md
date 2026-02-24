---
id: "1.4"
epic: 1
title: "Intelligence CLI Commands and Status API Endpoints"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: medium
depends_on: ["1.3"]
---

# Story 1.4 — Intelligence CLI Commands and Status API Endpoints

## User Story
As a pipeline operator, I want CLI commands and API endpoints to inspect the configured intelligence providers and test their connectivity so that I can verify the system is correctly wired before running pipelines.

## Technical Context
This story adds observability into the intelligence provider layer via two surfaces: CLI commands (for local development/debugging) and FastAPI endpoints (for the GUI and programmatic access).

**CLI commands:**
- `intelligence-status` — Prints a formatted table showing each stage, its configured provider, model, and health check result (pass/fail with latency).
- `intelligence-test --stage <name>` — Sends a trivial prompt (`"Hello, respond with 'OK'"`) through the configured provider for the given stage. Displays: response text, latency in ms, provider name, model ID. Exit code 0 on success, 1 on failure.

**API endpoints:**
- `GET /intelligence/status` — Returns JSON array of stage configs with health check results.
- `GET /intelligence/providers` — Returns JSON array of available provider types and their descriptions.

**Key design decisions:**
- CLI functions follow the existing pattern in `pipeline/cli.py`: standalone functions, argparse-based, registered in `pyproject.toml` `[project.scripts]`.
- API endpoints follow the existing `server/main.py` pattern: Pydantic response models, try/except error handling.
- Health checks are run live on each `intelligence-status` / `GET /intelligence/status` call. Results are not cached (these are diagnostic commands, not hot paths).
- The `intelligence-test` command does NOT use the cache table — it always makes a live call to verify real connectivity.
- Response models from `pipeline/models/intelligence.py` (Story 1.1) are used for both the API response serialization and the CLI's internal data structure.

## Acceptance Criteria

### AC1: intelligence-status CLI Output
- **Given** the intelligence provider layer is configured (default or custom)
- **When** `intelligence-status` is run
- **Then** it prints a table with columns: Stage, Provider, Model, Health, Latency(ms) — one row per stage in `IntelligenceStage`

### AC2: intelligence-status Health Check
- **Given** a stage whose provider health check fails
- **When** `intelligence-status` is run
- **Then** the Health column shows "FAIL" for that stage and the row is visually distinct (e.g., prefixed with a warning marker)

### AC3: intelligence-test Success
- **Given** a healthy provider configured for the "scoring" stage
- **When** `intelligence-test --stage scoring` is run
- **Then** it prints the response text, latency in ms, provider name, and model ID, and exits with code 0

### AC4: intelligence-test Failure
- **Given** a provider that fails to respond
- **When** `intelligence-test --stage scoring` is run
- **Then** it prints an error message and exits with code 1

### AC5: intelligence-test Invalid Stage
- **Given** no stage named "fake"
- **When** `intelligence-test --stage fake` is run
- **Then** it prints an error listing valid stages and exits with code 1

### AC6: GET /intelligence/status Response
- **Given** the FastAPI server is running
- **When** `GET /intelligence/status` is called
- **Then** it returns HTTP 200 with a JSON array of objects, each containing: `stage`, `provider_name`, `model_id`, `healthy` (bool), `latency_ms` (float or null)

### AC7: GET /intelligence/providers Response
- **Given** the FastAPI server is running
- **When** `GET /intelligence/providers` is called
- **Then** it returns HTTP 200 with a JSON array of objects, each containing: `provider_type` (str), `description` (str)

### AC8: CLI Commands Registered in pyproject.toml
- **Given** the updated `pyproject.toml`
- **When** the package is installed
- **Then** `intelligence-status` and `intelligence-test` are available as CLI commands

### AC9: No Cache on Test Command
- **Given** a provider with cached results from a previous call
- **When** `intelligence-test --stage scoring` is run
- **Then** it makes a live call (does not return cached output)

## Test Definition

### Unit Tests
- **test_intelligence_status_cli_output**: Mock registry with 2 stages (one healthy, one not), capture stdout, verify table format with correct columns and values.
- **test_intelligence_status_cli_all_stages**: Mock registry, verify output has one row per `IntelligenceStage` member.
- **test_intelligence_test_cli_success**: Mock provider invoke to return "OK", verify stdout includes response text and latency, verify exit code 0.
- **test_intelligence_test_cli_failure**: Mock provider invoke to raise `LLMInvocationError`, verify error message printed, verify exit code 1.
- **test_intelligence_test_cli_invalid_stage**: Run with `--stage fake`, verify error message lists valid stages, verify exit code 1.
- **test_status_endpoint**: Mock registry, call `GET /intelligence/status` via TestClient, verify 200 response with correct JSON structure.
- **test_providers_endpoint**: Call `GET /intelligence/providers` via TestClient, verify 200 response listing `claude_subprocess`.
- **test_pyproject_scripts**: Parse `pyproject.toml`, verify `intelligence-status` and `intelligence-test` entries exist.

### Integration/E2E Tests
- **test_status_endpoint_e2e** (Playwright): Start server, hit `/intelligence/status`, verify response shape. Provider health checks mocked at the subprocess level.

## Files to Create/Modify
- `pipeline/cli.py` — Add `intelligence_status_cli()` and `intelligence_test_cli()` functions (modify)
- `pyproject.toml` — Register `intelligence-status` and `intelligence-test` commands (modify)
- `server/main.py` — Add `GET /intelligence/status` and `GET /intelligence/providers` endpoints (modify)
- `server/models.py` — Add Pydantic response models for intelligence endpoints if not already covered by Story 1.1 models (modify)
