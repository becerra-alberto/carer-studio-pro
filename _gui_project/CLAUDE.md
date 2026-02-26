# GUI Project — Context & Index

## What this directory is

`_gui_project/` is the working directory for the CSP GUI collaboration loop between **Claude Code (CC)** and **Google AI Studio (GAS)**, with the user acting as bridge. No code changes happen to the real CSP codebase from this directory — everything here is plans, specs, drafts, review artifacts, and integration contracts.

## How the collaboration works

1. **GAS** generates/iterates GUI prototypes (visual output, HTML/React code)
2. **CC** (this agent) evaluates against spec, assesses implementation realism, guards extraction readiness
3. **The user** bridges between both, carrying screenshots/prompts/direction

CC operates with a **VP of UX** lens — Apple HIG rigor, Notion/Craft aesthetic sensibility, implementation realism, and long-term maintainability.

## Current Phase

**Phase 2: Pipeline Gate B + Gate C + Dashboard interactions — Round 5 complete.**

All core pipeline flows implemented and verified via MCP. Next: Round 6 (Quality Lab view + any remaining Phase 2 polish).

## Document Index

| File | Purpose | Status |
|------|---------|--------|
| `gui_spec.md` | Canonical GUI specification & architecture plan — 5 views, 5 phases, technical blockers, data model | **Source of truth** |
| `GUI_Collaboration_Initiative_(CC_↔_GAS)_—_Alignment_+_Integration_Plan_Request.md` | Initiative brief defining what CC should prepare for the collaboration loop | Read, responded |
| `vp_of_design_gui_project_collab.md` | Kickoff message establishing CC's role, operating mode, and constraints | Read, active |
| `cc_initial_response.md` | CC's structured response to the initiative brief: protocol, integration plan, prep tasks, review template, risk register | **Reference document** |
| `gas_phase1_complete_brief.md` | Complete Phase 1 direction for GAS Round 2: Dashboard sections, sidebar, animations, states, colors, typography, responsiveness | **Active — send to GAS** |
| `contracts/api-types.ts` | TypeScript interfaces for all Phase 1 GUI-consumed endpoints (Dashboard, Search, AtomHealth, Status, Capture) | **Complete** |
| `contracts/view-states.md` | Every Phase 1 view x every state (loading, populated, empty, error, refreshing) | **Complete** |
| `fixtures/dashboard-populated.json` | Realistic mock data matching real CSP API response shapes — 7 applications, lint scores, atoms health | **Complete** |
| `fixtures/dashboard-empty.json` | Zero-data fixture for empty state testing | **Complete** |
| `rounds/round-1.md` | Round 1 review: GAS Phase 1 visual output — Dashboard + Pipeline assessed | **Complete** |
| `rounds/round-2.md` | Round 2 review: Dashboard fully populated from fixture data | **Complete** |
| `rounds/round-3.md` | Round 3 review: All 6 tabs with placeholder content, 5/5 spec alignment | **Complete** |
| `rounds/round-4.md` | Round 4 review: Settings Intelligence Provider + Pipeline Gate A + Atoms Review Queue — 10/10 ACs via MCP live testing | **Complete** |
| `gas_phase2_round4_brief.md` | Round 4 GAS brief: Intelligence Provider section, Gate A interaction, Atoms Review Queue | **Delivered** |
| `gas_phase2_round5_brief.md` | Round 5 GAS brief: Gate B (Atom Selection) + Gate C (Generation Review) + Dashboard Needs Attention | **Delivered** |
| `rounds/round-5.md` | Round 5 review: Gate B + Gate C + Dashboard Needs Attention — 10/10 ACs via MCP. Includes GAS↔CSP delta analysis. | **Complete** |
| `gas_testability_brief.md` | 4 sequential GAS prompts: data-testid, data-state, window.__appState, ?reset=true — all verified | **Complete** |
| `mcp-testing-playbook.md` | How to connect MCP to Chrome, interact with GAS iframe, handle native selects, structured assertions, reset pattern | **Reference** |

## Key Decisions Log

| # | Date | Decision | Rationale |
|---|------|----------|-----------|
| 1 | 2026-02-24 | Three-layer separation: Presentation / Behavioral Logic / Data | GAS output is extractable at the presentation layer only; logic and data layers are rewritten to CSP contracts |
| 2 | 2026-02-24 | `gui_spec.md` remains canonical source of truth | All accepted changes from rounds get patched back into it; GAS output is evaluated against it |
| 3 | 2026-02-24 | No CSP codebase changes during collaboration setup phase | All proposals go to `_gui_project/` first |
| 4 | 2026-02-24 | Change tracking via round-based changelog tables | Each round gets a `rounds/round-{N}.md` with requested/implemented/verdict tracking |
| 5 | 2026-02-24 | Dashboard is first/default nav tab | User sees wholistic overview first. Changed from spec (which had Pipeline first). |
| 6 | 2026-02-24 | Keep "Recent Activity" feed | Not in original spec, but adds value. Placed in Dashboard bottom-right alongside Insights charts. |
| 7 | 2026-02-24 | GAS interactivity is declared, not assumed | GAS has strong interactive capabilities but they must be explicitly specified and verified per round |

## Spec Deviations (accepted changes vs gui_spec.md)

These deviations have been approved and should be patched into `gui_spec.md` when we reach a stable point:

| # | Spec says | We changed to | Reason |
|---|-----------|--------------|--------|
| 1 | Nav order: Pipeline, Atoms, Dashboard, Quality, Settings | Dashboard, Pipeline, Atoms, Quality Lab, Settings | Dashboard as home/overview makes more sense |
| 2 | "Quality" tab name | "Quality Lab" | More descriptive, approved in Round 1 |
| 3 | Dashboard has: summary cards + needs attention + search + insights | Add: Recent Activity feed in bottom-right | Valuable addition; shows real-time system events |

## Open Questions

- What toolchain did GAS produce? (Vite + React + Tailwind as spec'd, or something else?)
- Does GAS output include any state management or is it pure static HTML?
- What level of interactivity exists in the GAS prototype? (clickable nav? working search? just visual?)

## Process Notes

- **GAS changes may take multiple passes.** Complex sections (animations, multi-state components, chart implementations) often need 2-3 rounds to land correctly. Don't treat a partial implementation as a failure — identify what landed, what's still off, and issue a focused follow-up brief for the remainder.

- **Planned: Automated CC↔GAS loop via MCP browser session.** Once the manual protocol is stable (target: after 2-3 rounds), automate the mechanical steps using `mcp-run` (persistent profile, Google logged in) + `chrome-devtools` MCP to drive GAS. Loop: CC drafts brief → browser navigates to GAS, pastes brief, submits → waits for generation → screenshots + code extracted → CC evaluates → HITL checkpoint → repeat. HITL gates: user approves each "send next brief", any spec deviation requiring a human call, and all "accept and lock" decisions. Key risks to solve before automating: resilient GAS selectors (UI shifts), robust `wait_for` logic for variable generation times, code extraction (not just screenshots) for extraction readiness assessment.

## Conventions

- **Round files** follow the review packet template in `cc_initial_response.md`
- **Contract files** use TypeScript for type definitions (matching the planned GUI stack)
- **Fixture files** use JSON with realistic CSP data shapes matching actual Pydantic models in `server/models.py`. Each fixture uses `_key` fields for inline documentation: `_title`, `_description`, `_source`, `_usage`, and `_section_*` per top-level section. These keys are ignored at runtime but make the fixture self-explanatory when pasted inline into GAS (since GAS rejects `.json` file uploads).
- **No code changes** to `/server/`, `/pipeline/`, `/extension/`, `/gui/` from this directory
- **GAS briefs** (`gas_phase{N}_*.md`) are the documents the user carries to GAS — they're self-contained with all visual specs, data, and acceptance criteria
