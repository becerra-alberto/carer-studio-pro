# Premortem Report -- Phase 4: Speed & Session Intelligence

**Date:** 2026-02-23
**Scope:** 29 stories across epics 13--18 (Modules I, J, K, L + integration)
**Analyst:** Claude Opus 4.6 (Premortem 1)

---

## Executive Summary

Found **12 issues** across the Phase 4 story specs. **8 fixes applied directly** to spec files. The most critical issue was a schema mismatch in Story 13.1 that would have caused **silent data loss** during the applications table migration. Two additional issues (file conflicts between stories 13.2/16.4, and invalid enum values in 17.2) would have caused implementation failures.

| Severity | Count | Fixed |
|----------|-------|-------|
| HIGH     | 2     | 2     |
| MEDIUM   | 7     | 7     |
| LOW      | 3     | 1     |
| **Total** | **12** | **10** |

---

## Issue 1: Migration 011 Uses Wrong Schema -- Silent Data Loss

**Severity:** HIGH
**Spec:** `specs/epic-13/story-13.1-expand-applications-status.md`
**Risk:** Migration 011 would recreate the `applications` table from the 001_initial_schema.sql definition, which has `role_title` and `jd_text` columns. However, migration 003 renames these to `job_title` and `description`, and adds 4 new columns: `linkedin_job_id`, `work_arrangement`, `employment_type`, `seniority_level`. Using the 001 schema would silently drop all 4 new columns and use the old column names, causing data loss and breaking all post-003 code paths.

**Fix applied:**
- Added explicit documentation of the post-003 schema with all 14 columns
- Added warning that CREATE-INSERT-DROP-RENAME must use the CURRENT schema (post-003), not 001
- Added AC8 (all post-003 columns preserved) and AC9 (linkedin_job_id index recreated)
- Added 2 new unit tests: `test_migration_011_preserves_post_003_columns` and `test_migration_011_recreates_linkedin_job_id_index`
- Updated the Files to Create/Modify to list all required columns explicitly
- Added PRAGMA foreign_keys = OFF/ON requirement (other tables reference applications via FK)

## Issue 2: Invalid Role Archetypes in Story 17.2

**Severity:** HIGH
**Spec:** `specs/epic-17/story-17.2-low-traction-detection.md`
**Risk:** The spec used `backend_engineer`, `frontend_engineer`, `devops`, and `data_scientist` as role archetype values in ACs and test definitions. The `application_analysis.role_archetype` CHECK constraint only allows: `engineering`, `product`, `data`, `design`, `operations`, `leadership`, `other`. Tests seeding these invalid values would fail with IntegrityError.

**Fix applied:**
- Replaced `backend_engineer` with `engineering` (3 occurrences)
- Replaced `frontend_engineer` with `product` (2 occurrences)
- Replaced `devops` with `operations` (2 occurrences)
- Replaced `data_scientist` with `data` (1 occurrence)

## Issue 3: Parallel Composition Closure Thread Safety

**Severity:** MEDIUM
**Spec:** `specs/epic-14/story-14.1-parallel-composition.md`
**Risk:** The `_record_failure` closure in `generate.py` uses `nonlocal _fail_recorded` and reads `current_stage`. Both are shared mutable state accessible from the main thread. If composition futures call `_record_failure` from thread pool threads, there is a data race on `_fail_recorded`. The spec mentioned this concern but ACs did not explicitly require that `_record_failure` be called only from the main thread.

**Fix applied:**
- Extended AC3 to explicitly require that `current_stage` is set to `"composition"` BEFORE submitting futures and is NOT modified from within futures
- Added requirement that `_record_failure` is called from the main thread after `future.result()`, never from within the futures
- Added new test `test_parallel_composition_no_closure_mutation`

## Issue 4: Content Hash Cache -- Gate A Edit Interaction

**Severity:** MEDIUM
**Spec:** `specs/epic-14/story-14.3-content-hash-caching.md`
**Risk:** When a user edits the analysis at Gate A (modifying must_haves, rubric), the `application_analysis` record is updated directly in the DB without re-invoking the LLM. If the user later clears this analysis and re-runs `analyze-jd`, the cache would serve the original (pre-edit) analysis since the JD text and prompt haven't changed. Users must know to use `--no-cache` or `--clear-cache` in this scenario.

**Fix applied:**
- Added "Known limitation" section documenting the Gate A edit / cache interaction
- Documented the mitigation: `--no-cache` or `--clear-cache` flags

## Issue 5: Stories 13.2 and 16.4 Modify Same Files -- Duplicate Work

**Severity:** MEDIUM
**Spec:** `specs/epic-16/story-16.4-retire-atom.md`
**Risk:** Both Story 13.2 and 16.4 specify adding `AND (retirement_status IS NULL)` to the same three retriever queries in `retriever.py`, `hybrid_retriever.py`, and `embeddings.py`. If Ralph implements both sequentially, the second attempt would either be a no-op or cause merge conflicts.

**Fix applied:**
- Updated Story 16.4's Retriever Exclusion Points section to note the changes are ALREADY made by Story 13.2
- Changed Files to Create/Modify: `retriever.py`, `hybrid_retriever.py`, `embeddings.py` from "modify" to "VERIFY (not modify)"
- Story 16.4 now focuses on the `retire_atom()` function, CLI, and verification tests

## Issue 6: Warm Embedding Index Ignores Retired Atoms

**Severity:** MEDIUM
**Spec:** `specs/epic-14/story-14.4-warm-embedding-index.md`
**Risk:** The warm index pre-loads ALL accepted atom embeddings into a numpy matrix. After Story 13.2, `_semantic_candidates()` filters out retired atoms. But the warm index's cached matrix would include retired atoms, causing them to appear in semantic similarity results. Additionally, retiring an atom does not change `MAX(generated_at)` in `atom_embeddings`, so the staleness check would not detect retirements.

**Fix applied:**
- Updated the embedding query description to require `AND (a.retirement_status IS NULL)` filter
- Added AC3a for retirement-triggered staleness detection
- Added requirement for atom count comparison as an additional staleness marker
- Added 2 new tests: `test_warm_index_excludes_retired_atoms` and `test_warm_index_retirement_staleness`
- Updated Files to Create/Modify to include the retirement filter
- Added `depends_on: ["13.2"]` (was `[]`)

## Issue 7: Async Subprocess DB Connection Isolation

**Severity:** MEDIUM
**Spec:** `specs/epic-14/story-14.2-async-analyze-jd.md`
**Risk:** The spec describes `subprocess.Popen` spawning a fresh process but does not explicitly require the subprocess to open its own DB connection via `Settings().db_path_resolved`. While implied by `subprocess.Popen` (which starts a fresh Python process), Ralph could implement the background worker as a function that inherits the parent's connection if the spec is ambiguous.

**Fix applied:**
- Added AC8: subprocess opens its own DB connection, applies pending migrations, closes in `finally` block
- Added test `test_async_worker_opens_own_connection`

## Issue 8: Missing `depends_on` for Story 14.4

**Severity:** MEDIUM
**Spec:** `specs/epic-14/story-14.4-warm-embedding-index.md`
**Risk:** Story 14.4 now references `retirement_status IS NULL` in its embedding query, which requires the `retirement_status` column from migration 012 (Story 13.2). Without the dependency, Ralph could attempt to implement 14.4 before 13.2, causing the query to fail.

**Fix applied:**
- Changed `depends_on: []` to `depends_on: ["13.2"]`

## Issue 9: Display Column Name `role_title` vs `job_title`

**Severity:** MEDIUM
**Specs:** `specs/epic-15/story-15.6-search-filter.md`, `specs/epic-18/story-18.1-server-endpoints-module-j.md`
**Risk:** Story 15.6 used `role_title` as a display column name in the results format description, and Story 18.1 used `role_title` in the Pydantic model field. The actual DB column is `job_title` (renamed in migration 003). Ralph could generate code referencing a non-existent column.

**Fix applied:**
- Changed display label in 15.6 from `role_title` to `job_title`
- Changed Pydantic field in 18.1 from `role_title: str` to `job_title: str`

## Issue 10: Migration 013 Background Tasks Swap -- Missing Safety Note

**Severity:** LOW
**Spec:** `specs/epic-13/story-13.3-cache-table-config.md`
**Risk:** The background_tasks CREATE-INSERT-DROP-RENAME pattern should include a note about safety (no FK references, but still wrap in PRAGMA foreign_keys = OFF/ON for consistency). Also needs explicit mention that ALL columns from 009 must be replicated.

**Fix applied:**
- Added safety note about PRAGMA foreign_keys = OFF/ON and column listing

## Issue 11: HITL Gate Backward Compatibility -- Adequate (No Fix Needed)

**Severity:** LOW
**Spec:** `specs/epic-14/story-14.5-streamlined-hitl-ux.md`
**Finding:** The spec correctly preserves all existing hotkeys. AC2 says "behavior is identical to the current implementation" which covers both short (`c`) and long (`confirm`) forms. Gate B already treats empty input as confirm. Gate C gets the new Enter-to-render behavior. No issues found.

**Fix applied:** None needed.

## Issue 12: Dashboard Query Performance -- Adequate (No Fix Needed)

**Severity:** LOW
**Spec:** `specs/epic-15/story-15.1-status-dashboard.md`
**Finding:** The spec correctly identifies that `idx_applications_status` (recreated in migration 011), `idx_runs_application_id`, and `idx_runs_started_at` cover the dashboard queries. The `run_outputs` primary key is `run_id`, which covers the join. Per DD-6, queries are bounded by <100 applications. AC8 requires completion under 2 seconds. No additional indexes needed.

**Fix applied:** None needed.

---

## Additional Checks

### Dependency Cycles

**Result:** No cycles detected. The dependency graph is a proper DAG. All 29 stories were verified.

### Missing Dependencies

**Found 1:** Story 14.4 was missing `depends_on: ["13.2"]`. Fixed (see Issue 8).

### File Conflicts

**Found 1:** Stories 13.2 and 16.4 both modify `retriever.py`, `hybrid_retriever.py`, `embeddings.py` with identical changes. Fixed by making 16.4 verify-only (see Issue 5).

### Test Isolation

**Result:** All test specs correctly reference:
- Isolated temp SQLite databases (via `CARER_DB_PATH` override)
- Mocked LLM calls (no real `claude -p` invocations)
- No real network requests
- Module-level singleton reset for warm index (`CARER_WARM_INDEX=0` in tests)

No test isolation issues found.

---

## Summary of Changes Applied

| File | Changes |
|------|---------|
| `specs/epic-13/story-13.1-expand-applications-status.md` | Added post-003 schema documentation, PRAGMA foreign_keys requirement, AC8/AC9, 2 new tests, explicit column list in Files section |
| `specs/epic-13/story-13.3-cache-table-config.md` | Added safety note for background_tasks swap, column listing |
| `specs/epic-14/story-14.1-parallel-composition.md` | Extended AC3 for closure thread safety, added test for closure mutation |
| `specs/epic-14/story-14.2-async-analyze-jd.md` | Added AC8 for subprocess DB connection isolation, added test |
| `specs/epic-14/story-14.3-content-hash-caching.md` | Added Gate A edit / cache interaction limitation note |
| `specs/epic-14/story-14.4-warm-embedding-index.md` | Added retirement filter, AC3a, depends_on 13.2, 2 new tests, updated Files section |
| `specs/epic-14/story-14.5-streamlined-hitl-ux.md` | No changes (no issues found) |
| `specs/epic-15/story-15.6-search-filter.md` | Fixed `role_title` to `job_title` in display format |
| `specs/epic-16/story-16.4-retire-atom.md` | Changed retriever files from modify to verify-only, documented 13.2 dependency |
| `specs/epic-17/story-17.2-low-traction-detection.md` | Fixed 4 invalid role archetype values (backend_engineer, frontend_engineer, devops, data_scientist) |
| `specs/epic-18/story-18.1-server-endpoints-module-j.md` | Fixed `role_title` to `job_title` in Pydantic model |
