---
id: "18.4"
epic: 18
title: "CLAUDE.md Update and Phase 4 Finalization"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: low
estimation: small
depends_on: ["18.3"]
---

# Story 18.4 --- CLAUDE.md Update and Phase 4 Finalization

## User Story
As a developer (including AI agents reading CLAUDE.md), I want the project documentation to reflect the completed Phase 4 state so that all architectural decisions, new commands, new endpoints, and new data model tables are discoverable without reading the PRD or individual story specs.

## Technical Context

The `CLAUDE.md` file at the repository root is the authoritative project reference for AI code assistants and human developers. It describes the project identity, phase roadmap, repository structure, commands, server conventions, testing conventions, and key data model tables. Several sections need updating after Phase 4 completes.

This is a housekeeping story that runs last (depends on 18.3, which depends on all other Phase 4 stories transitively). It verifies the full test suite passes, updates documentation, and registers new CLI entry points.

### Sections to Update in CLAUDE.md

1. **Phase Roadmap table** -- Update Phase 3 status from "Planned" to "Complete". Update Phase 4 status from "Planned" to "Complete". Confirm Phase 4 summary matches what was actually implemented.

2. **Commands section** -- Add new CLI commands introduced in Phase 4:
   ```
   status                          # Application status dashboard
   update-status                   # Update application status with history tracking
   insights                        # Analytics: company history, atom usage, lint trends
   search                          # Search/filter application history
   atom-health                     # Atom database health report
   add-atom                        # Manual atom capture (review_status=pending)
   edit-atom                       # Edit atom in $EDITOR
   retire-atom                     # Retire atom from retrieval
   diff-runs                       # Compare two runs of the same application
   ```

3. **FastAPI Server Conventions section** -- Add new endpoints to the endpoint list:
   ```
   GET /dashboard, POST /applications/{id}/status, GET /applications/search,
   GET /atoms/health, POST /atoms, PATCH /atoms/{id}/retire
   ```

4. **Key Data Model Tables section** -- Add new tables:
   - `application_status_history` -- status transition records with timestamps, actor, notes.
   - `application_feedback` -- qualitative feedback from recruiters/interviewers linked to applications.
   - `cache` -- content-hash cache for LLM output caching (key, output_json, prompt_file, created_at).

5. **Atom Type Taxonomy section** -- No changes (no new atom types in Phase 4).

### pyproject.toml Updates

Register all new CLI entry points in `[project.scripts]`. The following should exist after Phase 4:

```toml
status = "pipeline.cli:status_cli"
update-status = "pipeline.cli:update_status_cli"
insights = "pipeline.cli:insights_cli"
search = "pipeline.cli:search_cli"
atom-health = "pipeline.cli:atom_health_cli"
add-atom = "pipeline.cli:add_atom_cli"
edit-atom = "pipeline.cli:edit_atom_cli"
retire-atom = "pipeline.cli:retire_atom_cli"
diff-runs = "pipeline.cli:diff_runs_cli"
```

These entries are added incrementally by individual stories, but this story verifies they are all present and correct.

### Key References

- `CLAUDE.md` -- all sections listed above.
- `pyproject.toml` lines 31--43 -- `[project.scripts]` section.
- Individual story specs for accurate function names and module locations.
- PRD Section 10 (Dependencies) -- lists all new CLI entry points.

## Acceptance Criteria

### AC1: Phase Roadmap Updated
- **Given** the `CLAUDE.md` file
- **When** I read the Phase Roadmap table
- **Then** Phase 3 shows "Complete" and Phase 4 shows "Complete"
- **And** Phase 4 summary reads: "Speed & Session Intelligence, Application Tracker, Atom Health, Quality Feedback" (or equivalent accurate summary)

### AC2: Commands Section Updated
- **Given** the `CLAUDE.md` Commands section
- **When** I read it
- **Then** all 9 new CLI commands are listed with one-line descriptions

### AC3: Server Endpoints Updated
- **Given** the `CLAUDE.md` FastAPI Server Conventions section
- **When** I read the endpoint list
- **Then** all 6 new endpoints are listed: `GET /dashboard`, `POST /applications/{id}/status`, `GET /applications/search`, `GET /atoms/health`, `POST /atoms`, `PATCH /atoms/{id}/retire`

### AC4: Data Model Tables Updated
- **Given** the `CLAUDE.md` Key Data Model Tables section
- **When** I read it
- **Then** `application_status_history`, `application_feedback`, and `cache` tables are documented with one-line descriptions

### AC5: pyproject.toml Entry Points Complete
- **Given** the `pyproject.toml` file
- **When** I read the `[project.scripts]` section
- **Then** all 9 new CLI entry points are present alongside the existing ones

### AC6: pytest Suite Passes
- **Given** all Phase 4 code is implemented and committed
- **When** I run `pytest` from the project root
- **Then** all tests pass with zero failures

### AC7: Playwright Suite Passes
- **Given** all Phase 4 code is implemented and committed
- **When** I run `npm run test:e2e` from the project root
- **Then** all tests pass with zero failures

### AC8: No Stale References
- **Given** the updated `CLAUDE.md`
- **When** I check the Phase Roadmap, Commands, and Endpoints sections
- **Then** there are no references to "Planned" status for Phase 3 or Phase 4
- **And** there are no stale endpoint lists missing the new Phase 4 endpoints

## Test Definition

### Verification Steps (Manual / Script)

This story has no code tests of its own. Instead, it verifies the output of all prior stories:

- `verify_pytest_passes` -- Run `pytest` from project root. Assert exit code 0.

- `verify_playwright_passes` -- Run `npm run test:e2e` from project root. Assert exit code 0.

- `verify_claude_md_phase_roadmap` -- Read `CLAUDE.md`. Assert Phase 3 status is "Complete" and Phase 4 status is "Complete".

- `verify_claude_md_commands` -- Read `CLAUDE.md` Commands section. Assert all 9 new commands are listed: `status`, `update-status`, `insights`, `search`, `atom-health`, `add-atom`, `edit-atom`, `retire-atom`, `diff-runs`.

- `verify_claude_md_endpoints` -- Read `CLAUDE.md` FastAPI Server Conventions section. Assert all 6 new endpoints are listed.

- `verify_claude_md_tables` -- Read `CLAUDE.md` Key Data Model Tables section. Assert `application_status_history`, `application_feedback`, `cache` are documented.

- `verify_pyproject_scripts` -- Read `pyproject.toml` `[project.scripts]`. Assert all 9 new entry points are present.

## Files to Create/Modify
- `CLAUDE.md` -- Update Phase Roadmap, Commands, FastAPI Server Conventions, Key Data Model Tables sections (modify)
- `pyproject.toml` -- Verify/add all 9 new `[project.scripts]` entry points (modify)
