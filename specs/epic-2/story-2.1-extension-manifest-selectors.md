---
id: "2.1"
epic: 2
title: "Create Extension Manifest and Selectors Constants"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: small
depends_on: []
---

# Story 2.1 — Create Extension Manifest and Selectors Constants

## User Story
As a developer, I want a properly configured Chrome extension scaffold with centralized LinkedIn DOM selectors so that all extraction logic references a single source of truth for selectors and the extension meets Manifest V3 requirements.

## Technical Context
The extension uses Chrome Manifest V3 with minimal permissions (activeTab, scripting). All LinkedIn DOM selectors live in `extension/src/selectors.ts` — they must never be hardcoded elsewhere in the codebase. The server port default (8099) is declared in the extension config and never hardcoded in fetch calls. TypeScript is used throughout with a strict tsconfig. The `package.json` includes build scripts for bundling the extension.

Key decisions:
- Manifest V3 for Chrome Web Store compatibility and security model.
- `activeTab` permission keeps the extension least-privilege; `scripting` enables programmatic content script injection from the popup.
- Selectors are typed constants exported from a dedicated module so changes to LinkedIn's DOM only require updating one file.
- Server port is stored in a config constant alongside selectors, read at runtime by popup code.

## Acceptance Criteria

### AC1: Valid Manifest V3 Configuration
- **Given** the file `extension/manifest.json` exists
- **When** the manifest is loaded by Chrome
- **Then** it declares `manifest_version: 3`, includes permissions `["activeTab", "scripting"]`, specifies a popup action, declares content script matching for LinkedIn job pages, and contains appropriate name/version/description fields.

### AC2: Centralized LinkedIn Selectors
- **Given** the file `extension/src/selectors.ts` exists
- **When** a developer imports selectors
- **Then** it exports typed constants for LinkedIn job posting DOM selectors: `JOB_TITLE`, `COMPANY_NAME`, `JOB_LOCATION`, and `JD_BODY`, each as a CSS selector string. It also exports `SERVER_PORT` with default value `8099` and a helper `getServerUrl()` that constructs the base URL from the port.

### AC3: TypeScript Build Configuration
- **Given** the file `extension/tsconfig.json` exists
- **When** TypeScript compilation runs
- **Then** it targets ES2020+, enables strict mode, outputs to a `dist/` directory, and includes all `src/**/*.ts` files.

### AC4: Package Configuration with Build Scripts
- **Given** the file `extension/package.json` exists
- **When** a developer runs `npm run build`
- **Then** it compiles TypeScript sources and produces a loadable Chrome extension in the `dist/` directory. The package includes `dev`, `build`, and `clean` scripts.

### AC5: Selector Constants Validation
- **Given** the selectors module is imported in a test
- **When** each exported selector constant is checked
- **Then** every selector is a non-empty string, `SERVER_PORT` is a positive integer, and `getServerUrl()` returns a string matching the pattern `http://localhost:{PORT}`.

## Test Definition

### Unit Tests
- Verify all selector constants (`JOB_TITLE`, `COMPANY_NAME`, `JOB_LOCATION`, `JD_BODY`) are non-empty strings.
- Verify `SERVER_PORT` defaults to `8099` and is a positive integer.
- Verify `getServerUrl()` returns `"http://localhost:8099"` with default port.
- Verify `getServerUrl()` correctly interpolates a custom port value if one is provided.
- Verify `manifest.json` is valid JSON and contains required Manifest V3 fields (`manifest_version`, `permissions`, `action`).
- Verify `manifest.json` permissions array includes exactly `"activeTab"` and `"scripting"`.

### Integration/E2E Tests (if applicable)
- Load the unpacked extension in Chrome and confirm it appears in the extensions list without errors.

## Files to Create/Modify
- `extension/manifest.json` — Chrome Manifest V3 configuration with permissions, popup action, and content script declarations (create)
- `extension/src/selectors.ts` — Typed constants for all LinkedIn DOM selectors and server config (create)
- `extension/tsconfig.json` — TypeScript compiler configuration targeting ES2020+ with strict mode (create)
- `extension/package.json` — Package metadata with build, dev, and clean scripts (create)
