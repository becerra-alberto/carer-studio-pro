# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Identity

Local-first, macOS-only job application asset pipeline. Converts career documents into structured SQLite atoms, captures job descriptions via Chrome extension, generates tailored resume/cover letter PDFs.

**Hard constraints:**
- Everything runs locally. No data leaves the machine except via `claude -p` subprocess calls.
- Deterministic outputs. Same inputs → same outputs. Non-determinism only inside LLM calls, validated before use.
- Fail closed. Bad output is never silently written. Errors always surfaced.
- Pipeline must complete end-to-end in under 5 minutes (later phases).

**Current phase:** Phase 2 (Modules C–F). Phase 1 (36 stories) is complete and merged.

## Phase Roadmap

| Phase | Modules | Status | Summary |
|-------|---------|--------|---------|
| 1 | A (JD Capture), B (Document Ingestion) | Complete | Chrome extension + ingestion pipeline, 36 stories |
| 2 | C (JD Analyzer), D (Retriever v1), E (Composer), F (Linter/Renderer) | In Progress | End-to-end generation: JD → tailored PDFs |
| 3 | G (Embedding Index & Hybrid Retrieval), H (Regression Harness) | Planned | Semantic retrieval + golden-set regression testing |
| 4 | I (Speed/Caching), J (Application Intelligence), K (Search Dashboard) | Planned | Performance, analytics, and UX polish |
| 5 | L (Form Filler), M (ATS Adapters), N (Outreach Assist), O (Feedback Loop) | Planned | Application submission assist + closing the loop |

PRDs: `phase{1-5}_prd_prompt.md` in the repo root.

**Phase scope rule:** Only implement modules in the current phase. Do not scaffold, stub, or create placeholders for future phase features.

## Repository Structure

```
/extension          # Chrome Extension — TypeScript, Manifest V3
/pipeline           # Python ingestion CLI and processing modules
/server             # FastAPI local server — Python
/prompts            # Versioned prompt files for all claude -p invocations
/tests
  /e2e              # Playwright tests (extension + server)
  /unit             # pytest tests (pipeline)
  /integration      # Cross-module integration tests (smoke tests)
  /fixtures         # Static test assets: PDF, DOCX, TXT, mock LinkedIn HTML
/db
  /migrations       # Numbered SQLite migration files: {NNN}_{description}.sql
/user_docs          # Real career documents (13 files: 11 PDF, 2 MD) — gitignored, not checked in
/data               # Runtime data directory (pipeline.db lives here) — gitignored
```

Do not create new top-level directories without explicit instruction. Shared SQLite schema definitions are the only cross-boundary import between `/pipeline` and `/server`. Extension communicates with server only via HTTP.

## Commands

```bash
# Server
start_server                    # Start FastAPI server (default port 8099)

# Ingestion
ingest_artifacts                # Process career documents from ./user_docs/ (default)
ingest_artifacts --full         # Full pipeline: ingest → boilerplate → atomize → dedup
review_atoms                    # Interactive HITL atom review queue

# Tests
pytest                          # Unit tests (pipeline) from project root
npm run test:e2e                # Playwright tests (extension + server) from project root

# Extension
# Load unpacked from /extension in chrome://extensions with developer mode
```

## Browser Automation — `mcp-run`

`mcp-run` is a CLI tool (not an MCP server) that manages isolated Chromium sessions for AI agents. Use it whenever you need a browser — never launch Chrome directly.

### Extension mode (for manual testing / e2e work with the real extension)

```bash
RESULT=$(mcp-run launch --agent claude --mode extension --profile persistent --background \
  --ext /Users/developer/Tools/Carer-Studio-Pro/extension)
RUN_ID=$(echo "$RESULT" | python3 -c "import sys,json; print(json.load(sys.stdin)['run_id'])")

# Wire the chrome-devtools MCP server to the new session's CDP URL
mcp-run sync-mcp --ext /Users/developer/Tools/Carer-Studio-Pro/extension
# sync-mcp only updates ~/.mcp.json — it cannot reconnect the live MCP connection.
# Tell the USER to run /mcp (Claude Code built-in, unrelated to mcp-run) to reconnect.
```

- Loads the unpacked extension from `/extension`
- Persistent profile — reuses the same browser window across launches (session is reused if already running)
- `sync-mcp` updates `~/.mcp.json` atomically — never edit it directly

### Web mode (for general browser automation without the extension)

```bash
RESULT=$(mcp-run launch --agent claude --mode web --profile ephemeral --background)
RUN_ID=$(echo "$RESULT" | python3 -c "import sys,json; print(json.load(sys.stdin)['run_id'])")
CDP_URL=$(echo "$RESULT" | python3 -c "import sys,json; print(json.load(sys.stdin)['cdp_ws_url'])")
```

### Always stop when done

```bash
mcp-run stop "$RUN_ID"
```

### Other commands

```bash
mcp-run status                  # List all sessions
mcp-run status --run-id ID      # Show one session
mcp-run gc                      # Clean up orphaned sessions
```

### Accessing the Extension Side Panel via CDP

`chrome-devtools-mcp`'s `list_pages` filters out `chrome-extension://` targets, so the
side panel **never appears** as a selectable page. This is a known upstream limitation
(chrome-devtools-mcp issue #96).

**Workaround:** open `sidepanel.html` directly as a regular browser tab. It loads as a
full `"page"` CDP target with complete tool access. All `chrome.*` extension APIs work
normally; only `chrome.sidePanel.*` context APIs are absent (irrelevant for automation).

```
# Extension ID (Job App Asset Pipeline, loaded from /extension)
EXT_ID=hpjkchbjidfdpinejelnnbmlgfoclgck

# Open side panel as a regular tab — becomes a normal list_pages entry
mcp__chrome-devtools__new_page  url=chrome-extension://$EXT_ID/sidepanel.html
```

Use `take_snapshot` → `click` → `evaluate_script` normally from there. The server
connection indicator (green dot) and all UI interactions work identically to the real
side panel.

### Notes

- `mcp-run` is on `$PATH` at `~/.local/bin/mcp-run`
- If `launch` returns `"status": "error"`, stop and report the error — do not attempt to connect
- The skills `/mcp-run:web`, `/mcp-run:extension`, and `/mcp-run:sync-mcp` are shorthand for the above patterns

## LLM Invocation — `claude -p` Only

All LLM calls use `claude -p` as a subprocess. The Anthropic SDK is not used anywhere.

Pattern:
1. Load versioned prompt from `/prompts/`.
2. Interpolate runtime variables.
3. Invoke `claude -p "<prompt>"` → output to temp file.
4. Read temp file, parse as JSON.
5. Validate against schema. Pass → proceed. Fail → log raw output + schema error, halt current item, continue next.

Every invocation logs: prompt file path, prompt version, model, temp file path of raw output.

## Prompt Registry

- All prompts in `/prompts/` as `.md` or `.txt`.
- Filename: `{purpose}_v{N}.md` (e.g., `atomizer_v1.md`).
- Each file starts with header: purpose, input variables, expected output schema, version, date.
- Never modify an existing versioned file. Create a new version.
- Old versions are never deleted.
- Version used is logged to DB alongside output.

## Atom Type Taxonomy

Defined once in `/pipeline/models/atom_type.py`. Imported everywhere. Never redefined inline.

```
achievement            # Specific accomplishment with measurable/observable outcome
project                # Discrete body of work — scope and contribution are the point
responsibility         # Ongoing ownership, not a one-time event
leadership             # Influence over people, direction, or culture
skill_evidence         # Proof of a specific technical or domain capability
process_system_design  # Framework/standard/workflow designed by user, adopted by others
```

Adding a new type requires ALL of: update enum, update atomizer prompt, new migration, update this file.

## Fail-Closed Rule (No Exceptions)

Any LLM output failing JSON parse or schema validation:
1. Log: item identifier, prompt version, raw output, schema error.
2. Place item in `failed_atomization` table/queue.
3. Continue processing next item.
4. Never write partial/unvalidated data to any table.

Empty required fields = validation failure. Check for empty strings, not just structural conformance.

## SQLite Conventions

- Single file at configurable path (default: `./data/pipeline.db` relative to repo root; override with `CARER_DB_PATH`).
- All schema changes via numbered migrations in `/db/migrations/` — `{NNN}_{description}.sql`.
- Server applies pending migrations on startup.
- No ad-hoc `ALTER TABLE` or `CREATE TABLE` in application code.
- All writes wrapped in transactions. Crash must never leave partial records.
- Migration runner is standalone, also callable as CLI.

## Chrome Extension Conventions

- TypeScript, Manifest V3.
- **Side Panel extension** (not a popup). Uses `chrome.sidePanel` API. The extension icon opens the side panel via `chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true })`. UX should be designed for a persistent, taller panel alongside the main browser content — not a transient popup.
- All LinkedIn DOM selectors in single file: `/extension/src/selectors.ts`. Never hardcoded elsewhere.
- Server port configurable in extension config. Default: 8099. Never hardcoded in fetch calls.
- Every error state has a specific human-readable message. No silent or generic failures.
- Manual selection fallback always available regardless of page.

## FastAPI Server Conventions

- Configurable port (default 8099).
- Applies migrations on startup.
- Rotating log file for requests and errors.
- Phase 1 endpoints: `POST /capture`, `GET /status`.
- All request/response bodies validated via Pydantic models.
- New endpoints require a Playwright test before merge.

## Testing

**General rules:**
- No test makes real network requests (no live LinkedIn, no live Claude API).
- No test reads from or writes to `~/Documents/JobApps/` or any real user directory.
- Each test uses an isolated temp SQLite database.
- Full suite must pass from cold clone after dependency install.

**Playwright (e2e):**
- `npm run test:e2e` from project root.
- Spins up FastAPI server as subprocess, tears down after.
- Extension tests use static mock LinkedIn HTML fixture in `/tests/fixtures/` — kept in sync with `/extension/src/selectors.ts`.
- Headless by default, headed mode via flag.

**pytest (unit):**
- `pytest` from project root.
- `claude -p` calls mocked via test shim in `/tests/fixtures/` returning pre-defined JSON.
- Fixture documents (PDF, DOCX, TXT) in `/tests/fixtures/`.

## Key Data Model Tables

`artifacts` — ingested career documents with raw/clean text, SHA-256 hash for dedup.
`segments` — deterministic text segments with type, offsets, boilerplate status.
`atoms` — structured career claims with type, provenance, review status, scores.
`atom_sources` — join table linking atoms to source segments with verbatim quotes.
`applications` — captured job descriptions from extension (Module A writes, later phases read).
`roles` — company/title/dates for atom association.
`failed_atomization` — quarantined LLM outputs that failed schema validation, with raw output and error details.

Full schema in `/db/migrations/001_initial_schema.sql`.
