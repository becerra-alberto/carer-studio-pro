# Premortem 1 Report

**Date:** 2026-02-19
**Scope:** 24 stories across 6 epics (Phase 1: Chrome extension + Python ingestion pipeline)
**Analyst:** Claude Opus 4.6

---

## Critical Issues (fixed)

### C1: Story 1.2 (FastAPI Server) missing dependencies on 1.1 and 1.3
- **What was wrong:** Story 1.2 had `depends_on: []` but its `server/main.py` imports the migration runner from `pipeline.db.migrator` (created by 1.1) and uses shared config from `pipeline.config` (created by 1.3). Running 1.2 in parallel with 1.1/1.3 in batch 1 would produce import references to nonexistent modules.
- **Fix:** Added `depends_on: ["1.1", "1.3"]` to story 1.2. Moved 1.2 from batch 1 to batch 2 in `stories.txt`.
- **Files modified:** `specs/epic-1/story-1.2-fastapi-server.md`, `.ralph/stories.txt`

### C2: Schema missing `failed_atomization` table and several columns referenced by later stories
- **What was wrong:** Stories 3.5, 3.6, 3.7, and 5.3 reference `failed_atomization` table, `confidential` flag on atoms, `suggested_merge_target` column, `domain_tags`, `tool_tags`, `strength_score` on atoms, and `boilerplate_status`/`boilerplate_reclassified` on segments. None of these were specified in story 1.1's schema. Ralph executing story 3.5 would attempt to write to a nonexistent table.
- **Fix:** Updated story 1.1 AC1 to specify 7 tables (adding `failed_atomization`), and explicitly listed all missing columns for `atoms` and `segments` tables in the schema description and file creation spec.
- **Files modified:** `specs/epic-1/story-1.1-sqlite-schema-migration.md`

### C3: Story 2.3 (Popup UI) missing dependency on 2.2 (Content Script)
- **What was wrong:** Story 2.3 had `depends_on: ["2.1"]` but the popup orchestrates extraction by sending messages to the content script created in 2.2. Without 2.2's `content.ts`, the popup's `chrome.tabs.sendMessage({ action: "extract-job" })` call has no receiver.
- **Fix:** Added `depends_on: ["2.1", "2.2"]` to story 2.3.
- **Files modified:** `specs/epic-2/story-2.3-popup-ui-capture.md`

### C4: Story 3.5 (Atomizer) missing dependencies on 1.1 (DB schema) and 1.3 (config)
- **What was wrong:** Story 3.5 had `depends_on: ["1.4", "1.5", "3.2"]` but it writes atoms and failed_atomization entries to the database (needs 1.1 schema) and uses config for DB path (needs 1.3). Without 1.1, there are no tables to write to.
- **Fix:** Added `depends_on: ["1.1", "1.3", "1.4", "1.5", "3.2"]` to story 3.5.
- **Files modified:** `specs/epic-3/story-3.5-atomizer-llm.md`

### C5: Story 1.4 (Atom Models) missing `domain_tags`, `tool_tags`, `strength_score` fields
- **What was wrong:** The `AtomCandidate` Pydantic model in 1.4 defined only `text_canonical`, `atom_type`, `confidence`, and `evidence_refs`. But stories 3.5 (atomizer) and 3.7 (review CLI) reference `domain_tags`, `tool_tags`, and `strength_score` as atom fields. The atomizer would produce these fields but validation would reject them.
- **Fix:** Added `domain_tags` (list of str), `tool_tags` (list of str), and `strength_score` (float 0.0-1.0, optional) to the `AtomCandidate` model definition.
- **Files modified:** `specs/epic-1/story-1.4-atom-type-models.md`

### C6: DB path default inconsistency between 1.3 and CLAUDE.md/3.4
- **What was wrong:** Story 1.3 specified `CARER_DB_PATH` default as `data/carer.db` and `CARER_INBOX_PATH` as `inbox/`. But CLAUDE.md specifies `~/Documents/JobApps/pipeline.db` and story 3.4 scans `~/Documents/JobApps/inbox/artifacts/`. Ralph agents reading 1.3 would produce config defaults that conflict with the paths expected by other stories.
- **Fix:** Updated 1.3 defaults to `~/Documents/JobApps/pipeline.db` and `~/Documents/JobApps/inbox/artifacts/`. Updated AC2, AC5, and test definitions to match.
- **Files modified:** `specs/epic-1/story-1.3-project-config.md`

### C7: Story 1.2 missing CORS middleware for extension cross-origin requests
- **What was wrong:** The Chrome extension popup (running from `chrome-extension://` origin) makes fetch requests to `http://localhost:8099/capture`. Without CORS configuration on the FastAPI server, these requests will be blocked by the browser. Story 1.2 had no mention of CORS.
- **Fix:** Added CORS middleware requirement to story 1.2 technical context and added a `test_cors_allows_extension_origin` test.
- **Files modified:** `specs/epic-1/story-1.2-fastapi-server.md`

---

## Warnings (fixed / skipped with reason)

### W1: Story 4.1 (Test Fixtures) missing dependencies on 1.3 and 1.4 -- FIXED
- **What was flagged:** Story 4.1 had `depends_on: ["2.1"]` but its `generate_fixtures.py` needs `reportlab` and `python-docx` (installed by 1.3's pyproject.toml), and the claude shim validates against atom schema (from 1.4).
- **Decision:** Fixed. Added `depends_on: ["1.3", "1.4", "2.1"]`.
- **Files modified:** `specs/epic-4/story-4.1-test-fixtures.md`

### W2: Story 4.2 (pytest config) missing dependency on 1.3 -- FIXED
- **What was flagged:** Story 4.2 modifies `pyproject.toml` (adding pytest/coverage config) which is created by story 1.3. Without the dependency, 4.2 could run before 1.3 and create a partial pyproject.toml, or 1.3 could overwrite 4.2's additions.
- **Decision:** Fixed. Added `depends_on: ["1.1", "1.3"]`.
- **Files modified:** `specs/epic-4/story-4.2-pytest-config.md`

### W3: Story 3.3 (Boilerplate Detection) missing dependency on 1.3 -- FIXED
- **What was flagged:** Story 3.3 uses the `datasketch` library which is declared in `pyproject.toml` created by story 1.3. Without the dependency, the import would fail.
- **Decision:** Fixed. Added `depends_on: ["1.3", "3.2"]`.
- **Files modified:** `specs/epic-3/story-3.3-boilerplate-detection.md`

### W4: Story 6.1 (E2E capture tests) missing dependency on 1.2 -- FIXED
- **What was flagged:** Story 6.1 tests require the FastAPI server to be running (started by playwright global setup which spawns the server from story 1.2). Without 1.2 in depends_on, the server binary wouldn't exist.
- **Decision:** Fixed. Added `depends_on: ["1.2", "2.2", "2.3", "4.1", "4.3"]`.
- **Files modified:** `specs/epic-6/story-6.1-e2e-capture-tests.md`

### W5: `reportlab` and `beautifulsoup4` missing from pyproject.toml dev dependencies -- FIXED
- **What was flagged:** Story 4.1 needs `reportlab` (PDF generation) and `beautifulsoup4` (HTML fixture validation), and test code needs `httpx` (FastAPI TestClient). None were listed in story 1.3's dependency list.
- **Decision:** Fixed. Updated 1.3 file spec to include `reportlab`, `beautifulsoup4`, `httpx` as dev/test dependencies.
- **Files modified:** `specs/epic-1/story-1.3-project-config.md`

### W6: Story 6.2 AC3 ambiguous HTTP status code (200 vs 201) -- SKIPPED
- **What was flagged:** Story 1.2 AC2 specifies `POST /capture` returns HTTP 201, but story 6.2 AC3 says "200 (or 201)". This ambiguity could cause test assertion failures.
- **Decision:** Skipped. The primary spec is story 1.2 which clearly states 201. Story 6.2's "(or 201)" phrasing is permissive enough to accommodate either. Low risk of Ralph failure.

### W7: Story 3.7 (review CLI) could be in batch 3 instead of batch 4 -- SKIPPED
- **What was flagged:** Story 3.7 depends only on 1.1 and 1.4 (both batch 1). It has no dependency on any batch 2 or batch 3 story. It could be moved to batch 2 or 3 for earlier delivery.
- **Decision:** Skipped. While suboptimal scheduling, this doesn't cause Ralph failures. The review CLI is useless without atoms to review (produced by batch 3 stories), so the current batch 4 placement is functionally sensible even if not dependency-required.

---

## Observations

### O1: Story 2.3 (Popup UI) is the largest single story
- Estimation: `large`. Creates 3 files (popup.ts, popup.html, popup.css) with a complex 6-state UI state machine, async error handling, and manual fallback. This is close to the limit of what a single Claude context can handle well, but the scope is well-defined and all states are clearly specified in the ACs. No split needed.

### O2: No dedicated Node.js/TypeScript toolchain setup story
- The extension build pipeline (tsconfig, esbuild/webpack, npm scripts) is embedded in story 2.1. This means 2.1 must also set up the bundler. The story includes `package.json` with build scripts but doesn't specify which bundler (esbuild, webpack, rollup). Ralph will need to choose one. This is acceptable -- the choice is an implementation detail.

### O3: Root package.json created in two places
- Story 4.3 creates a root `package.json` with `test:e2e` script and Playwright deps. Story 2.1 creates `extension/package.json`. These are different files (root vs extension/) so no conflict. However, if any story attempts to create a root package.json before 4.3, there could be a merge conflict. Currently no story does this.

### O4: Stories 1.1-1.5 define inline tests that aren't executed until later batch test stories
- Each batch 1 story defines unit tests in its spec, but the test files are only created in batch 2+ (stories 4.2, 5.x). The inline test definitions serve as specifications for the later test stories. This is by design but means batch 1 stories are "untested" until batch 2+.

### O5: No integration test for the full pipeline (ingest -> segment -> boilerplate -> atomize -> dedup -> review)
- Individual stories have integration tests, but there's no end-to-end pipeline integration test that exercises the complete flow. This is acceptable for Phase 1 since the pipeline stages are independently testable, but a full pipeline smoke test would increase confidence.

### O6: SimHash implementation in story 3.6 may need a separate library
- Story 3.6 describes SimHash for near-duplicate detection, but `datasketch` (from 1.3 deps) primarily provides MinHash/LSH. SimHash may need to be implemented from scratch or use a separate library like `simhash`. The story says "SimHash implementation uses token-level features" which implies a custom implementation is acceptable.

### O7: Extension testing requires built extension in dist/
- Stories 4.3 and 6.x assume the extension is built and available at `extension/dist/`. No story explicitly builds the extension before running e2e tests. The Playwright global setup would need to run `npm run build` in the extension directory first, or the e2e test script needs a build step. This is a gap but minor -- the build command is defined in 2.1.

### O8: `server/config.py` (story 1.2) vs `pipeline/config.py` (story 1.3) -- two config modules
- Story 1.2 creates `server/config.py` for server-specific config, and story 1.3 creates `pipeline/config.py` as the shared config. The server config should ideally import from the shared config to avoid default value divergence. Story 1.2's technical context mentions the server reads from env vars, which aligns with the shared Settings class from 1.3. The dependency fix (1.2 depends on 1.3) ensures the shared config exists first.

---

## Summary

**14 issues found, 12 fixed, 2 skipped**

| Category | Issues Found | Critical | Warning | Observation |
|----------|-------------|----------|---------|-------------|
| Story Sizing | 1 | 0 | 0 | 1 |
| Dependency & Ordering | 8 | 4 | 4 | 0 |
| AC Quality | 4 | 3 | 1 | 1 |
| Missing Stories | 1 | 0 | 0 | 1 |
| Technical Risks | 4 | 1 | 1 | 3 |
| Test Coverage Gaps | 2 | 0 | 0 | 2 |

### Files Modified
- `.ralph/stories.txt` -- Moved story 1.2 from batch 1 to batch 2
- `specs/epic-1/story-1.1-sqlite-schema-migration.md` -- Added `failed_atomization` table, extra columns on `atoms` and `segments`
- `specs/epic-1/story-1.2-fastapi-server.md` -- Added depends_on 1.1+1.3, CORS middleware, CORS test
- `specs/epic-1/story-1.3-project-config.md` -- Fixed DB/inbox path defaults, added dev deps (reportlab, beautifulsoup4, httpx)
- `specs/epic-1/story-1.4-atom-type-models.md` -- Added domain_tags, tool_tags, strength_score to AtomCandidate
- `specs/epic-2/story-2.3-popup-ui-capture.md` -- Added depends_on 2.2
- `specs/epic-3/story-3.3-boilerplate-detection.md` -- Added depends_on 1.3
- `specs/epic-3/story-3.5-atomizer-llm.md` -- Added depends_on 1.1, 1.3
- `specs/epic-4/story-4.1-test-fixtures.md` -- Added depends_on 1.3, 1.4
- `specs/epic-4/story-4.2-pytest-config.md` -- Added depends_on 1.3
- `specs/epic-6/story-6.1-e2e-capture-tests.md` -- Added depends_on 1.2
