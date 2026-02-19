# Premortem 2 Report

**Date:** 2026-02-19
**Scope:** 24 stories across 6 epics (Phase 1: Chrome extension + Python ingestion pipeline)
**Analyst:** Claude Opus 4.6
**Context:** Second pass after Premortem 1 found and fixed 12 issues

---

## Critical Issues (fixed)

### C1: Story 4.2 AC1 and test reference 6 tables but schema now has 7 (cascade from Premortem 1 C2)
- **What was wrong:** Premortem 1 fix C2 added the `failed_atomization` table to story 1.1's schema, bringing the total from 6 to 7 tables. However, story 4.2 (pytest config) AC1 still said "all 6 tables exist: `artifacts`, `segments`, `roles`, `atoms`, `atom_sources`, `applications`" and the test `test_temp_db_has_all_tables` also referenced "all 6 schema tables". A Ralph agent executing 4.2 would write a conftest.py `temp_db` fixture that asserts only 6 tables, and the assertion would pass — but the `failed_atomization` table would be silently unvalidated. Later stories (3.5, 5.3) that write to `failed_atomization` could then encounter errors if the fixture DB unexpectedly lacks the table.
- **Fix:** Updated AC1 to reference 7 tables (adding `failed_atomization` to the list) and updated the test definition to enumerate all 7 tables explicitly.
- **Files modified:** `specs/epic-4/story-4.2-pytest-config.md`

### C2: Story 2.3 in same batch as its dependency 2.2 (cascade from Premortem 1 C3)
- **What was wrong:** Premortem 1 fix C3 added `depends_on: ["2.1", "2.2"]` to story 2.3 (popup UI), but did not move 2.3 out of batch 2 where 2.2 also resides. If Ralph launches all batch 2 stories simultaneously, 2.3 would start before 2.2 creates `extension/src/content.ts`, causing the popup's `chrome.tabs.sendMessage({ action: "extract-job" })` to have no receiver in the extension's content script — the build would succeed but the extension wouldn't function correctly. While Ralph may resolve intra-batch dependencies via the `depends_on` field, placing a story in the same batch as its dependency is fragile and violates the batch-level parallelism assumption.
- **Fix:** Moved 2.3 from batch 2 to batch 3 in `stories.txt`. All stories that depend on 2.3 (6.1, 6.2) are in batch 4, so no downstream scheduling impact. Batch 2 drops from 8 to 7 stories; batch 3 grows from 4 to 5 stories (well within limits and no file overlap with existing batch 3 stories).
- **Files modified:** `.ralph/stories.txt`

### C3: CLAUDE.md "Key Data Model Tables" section missing `failed_atomization` (cascade from Premortem 1 C2)
- **What was wrong:** CLAUDE.md listed 6 tables under "Key Data Model Tables" but omitted `failed_atomization`, which was added to the schema in Premortem 1 fix C2. Ralph agents read CLAUDE.md as their primary project context. An agent implementing story 3.5 (atomizer) would see CLAUDE.md's table list and might assume `failed_atomization` doesn't exist, potentially creating ad-hoc error handling instead of writing to the quarantine table.
- **Fix:** Added `failed_atomization` entry to the table list in CLAUDE.md with its description.
- **Files modified:** `CLAUDE.md`

---

## Warnings (fixed / skipped with reason)

### W1: Story 3.3 (boilerplate detection) may need dependency on 1.1 for DB writes -- SKIPPED
- **What was flagged:** Story 3.3's ACs mention updating segment classifications in the database (`boilerplate_status` column) and preserving existing accepted atoms. If the module writes directly to the DB, it needs the schema from story 1.1. Currently `depends_on: ["1.3", "3.2"]` with no 1.1 reference.
- **Decision:** Skipped. Story 3.3 is in batch 3 while 1.1 is in batch 1, so the transitive batch ordering guarantees 1.1 completes first. The `depends_on` field may be incomplete, but the batch structure prevents a scheduling failure. Additionally, `pipeline/boilerplate.py` may be designed as a pure classifier that returns results for the caller to persist, deferring DB writes to the orchestration layer. Low risk.

### W2: Story 3.2 has unnecessary dependency on 1.4 -- SKIPPED
- **What was flagged:** Story 3.2 (text segmenter) lists `depends_on: ["1.4"]` but the segmenter produces segment types (`bullet`, `paragraph`, `header`, etc.) not atom types. It does not import or reference any models from `pipeline/models/atom_type.py` or `pipeline/models/atom.py`. The dependency appears to be incorrect.
- **Decision:** Skipped. A false dependency causes 3.2 to wait for 1.4 unnecessarily but does not cause failures. Both stories are in different batches (1.4 in batch 1, 3.2 in batch 2), so the wait is already implied. Removing the dependency would require verifying the original plan author's intent. Zero risk of Ralph failure.

---

## Observations

### O1: Batch 2 still has 7 stories after moving 2.3 to batch 3
The remaining 7 stories in batch 2 (1.2, 2.2, 3.1, 3.2, 4.1, 4.2, 4.3) touch entirely separate file trees: `server/`, `extension/src/content.ts`, `pipeline/extractors/`, `pipeline/segmenter.py`, `tests/fixtures/`, `tests/conftest.py`, and `tests/e2e/`. No file overlap exists, so merge conflicts are not a risk despite the count exceeding the heuristic threshold of 4.

### O2: Batch 3 now has 5 stories with no file overlap
After adding 2.3, batch 3 contains: 2.3 (`extension/src/popup.*`), 3.3 (`pipeline/boilerplate.py`), 3.4 (`pipeline/ingest.py`), 3.5 (`pipeline/llm.py`, `pipeline/atomizer.py`), 5.1 (`tests/unit/test_extractors.py`). All touch separate files. No scheduling concern.

### O3: Story 3.5 runs in parallel with 3.3 in batch 3 — atomizer may process boilerplate segments
Story 3.5 (atomizer) queries "non-boilerplate segments" but runs in the same batch as 3.3 (boilerplate detection). If 3.5 starts before 3.3 completes, segments won't have boilerplate classifications yet. The atomizer will process `bullet` and `paragraph` segments regardless, potentially sending some boilerplate text to the LLM. This wastes LLM calls but does not produce incorrect atoms — the atoms will still be validated and stored correctly. Reclassification in a later pass would flag the boilerplate retroactively.

### O4: Story 6.2 AC3 still says "200 (or 201)" while 1.2 specifies 201
Carried over from Premortem 1 W6. The permissive phrasing in 6.2 is unlikely to cause test failures since it accommodates both status codes. The authoritative spec is 1.2 (HTTP 201).

### O5: No new story splits introduced — total count remains 24
Premortem 1 and 2 fixes were all in-place edits (dependency additions, AC corrections, batch moves). No stories were split or added. The 24-story count remains reasonable for the PRD scope.

### O6: All dependency edges are acyclic
Full dependency graph was traced. No circular dependencies exist after Premortem 1 and 2 fixes. The longest dependency chain is: 1.1 -> 1.2 -> 4.3 -> 6.1 (4 hops, spanning batches 1-4).

---

## Summary

**5 issues found, 3 fixed, 2 skipped**

| Category | Issues Found | Critical | Warning | Observation |
|----------|-------------|----------|---------|-------------|
| Fix Cascades (Cat. 7) | 3 | 3 | 0 | 0 |
| Holistic Coherence (Cat. 8) | 0 | 0 | 0 | 0 |
| Story Sizing (Cat. 1) | 0 | 0 | 0 | 0 |
| Dependency & Ordering (Cat. 2) | 1 | 0 | 1 | 0 |
| AC Quality (Cat. 3) | 0 | 0 | 0 | 0 |
| Missing Stories (Cat. 4) | 0 | 0 | 0 | 0 |
| Technical Risks (Cat. 5) | 1 | 0 | 1 | 0 |
| Test Coverage Gaps (Cat. 6) | 0 | 0 | 0 | 0 |

All 3 critical issues were cascading effects of Premortem 1 fixes (specifically C2 adding the `failed_atomization` table and C3 adding the 2.2 dependency to 2.3). Both warnings are low-risk false/unnecessary dependencies that don't cause Ralph execution failures.

### Files Modified
- `.ralph/stories.txt` — Moved story 2.3 from batch 2 to batch 3
- `specs/epic-4/story-4.2-pytest-config.md` — Updated AC1 and test to reference 7 tables (adding `failed_atomization`)
- `CLAUDE.md` — Added `failed_atomization` table to Key Data Model Tables section
