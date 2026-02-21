# Premortem 2 Report

**Date:** 2026-02-21
**Scope:** Pipeline Testing & Ingestion -- 12 stories across 7 epics
**Source:** Premortem 1 fixes applied, second-pass cascade analysis
**Analyst:** Claude Opus 4.6

---

## Critical Issues (fixed)

### C1: Story 7.1 `test_smoke_reingestion_is_noop` still asserts 3 artifacts instead of 4

**Likelihood:** Certain test failure
**Impact:** Premortem 1 W2 correctly updated AC1 and AC5 text to reference 4 artifacts (since `sample_artifacts_dir` copies 4 files). However, the test definition for `test_smoke_reingestion_is_noop` still reads "asserts artifact count remains 3." This directly contradicts AC5 which says "the `artifacts` table still contains exactly 4 rows." The implementing agent will see conflicting instructions in the same spec and either write a test that fails or have to guess which is correct.

**Fix applied:** Updated `test_smoke_reingestion_is_noop` test description to assert artifact count remains 4 and summary indicates all 4 files skipped.

**Files modified:** `specs/epic-7/story-7.1-e2e-smoke-test.md`

### C2: Story 3.3 missing dependency on 3.1 for shim fix (FK violation cascade)

**Likelihood:** High -- `IntegrityError` in `atom_sources` inserts
**Impact:** Story 3.3 runs `atomize()` with the claude shim in its test `test_atomizer_skips_boilerplate_generic_segments`. The shim (pre-fix) returns hardcoded `artifact_id` and `segment_id` values that do not reference real rows, causing FK violations when `_store_atom()` inserts into `atom_sources` (since `PRAGMA foreign_keys = ON`). Story 3.1 P2 fixes the shim to echo back real IDs from the prompt text. Both 3.1 and 3.3 are in batch 2, and story 3.3 depends on `["1.1", "1.2"]` but NOT `"3.1"`. Without this dependency, 3.3 could execute in parallel with 3.1, running before the shim fix is applied.

Premortem 1 W3 added `"1.1"` to story 3.3's depends_on. But it missed the more critical dependency on `"3.1"` for the shim fix itself.

**Fix applied:** Added `"3.1"` to story 3.3's `depends_on` list.

**Files modified:** `specs/epic-3/story-3.3-boilerplate-integration.md`

### C3: Story 3.2 missing dependency on 3.1 for shim fix (FK violation cascade)

**Likelihood:** High -- `IntegrityError` in `atom_sources` inserts
**Impact:** Story 3.2's tests `test_pipeline_continues_after_invalid_json`, `test_pipeline_continues_after_empty_fields`, and `test_mixed_valid_and_invalid_segments` all seed one valid segment alongside failing segments, then run `atomize()`. The valid segment path calls `_store_atom()` which inserts into `atom_sources` using the IDs from the shim's `evidence_refs`. Without the 3.1 shim fix, these are hardcoded IDs that do not match the seeded rows, causing FK violations.

Story 3.2 depends on `["1.1"]` but not `"3.1"`. Both are batch 2. If 3.2 runs before 3.1's shim fix, every test involving valid segment atomization will crash.

**Fix applied:** Added `"3.1"` to story 3.2's `depends_on` list.

**Files modified:** `specs/epic-3/story-3.2-fail-closed.md`

---

## Warnings (fixed / skipped with reason)

### W1: Story 1.2 near-dedup test needs SimHash-qualifying example text -- FIXED

**Likelihood:** Medium -- implementing agent may waste time crafting test data
**Impact:** Story 1.2 test `test_dedup_near_duplicate_no_integrity_error` requires two atoms with `text_canonical` values that have SimHash Hamming distance <= 3. The spec says "Insert two atoms with similar `text_canonical` (SimHash Hamming distance <= 3)" but provides no example values. The implementing agent must either understand the SimHash algorithm well enough to craft qualifying inputs, or trial-and-error until they find good text. This is the same problem Premortem 1 W4 solved for story 4.1 (direct INSERT with controlled text) but story 1.2 did not receive similar guidance.

**Fix applied:** Added a note to story 1.2's `test_dedup_near_duplicate_no_integrity_error` test definition with example SimHash-qualifying strings and advice to pre-verify Hamming distance programmatically.

**Files modified:** `specs/epic-1/story-1.2-constraint-compatibility.md`

### W2: Story 5.1 summary format "new files found" counts all files including already-processed -- SKIPPED

**Impact:** Story 5.1 AC3 expects `"{N} new files found, 0 skipped"`. Looking at `ingest.py` lines 296-299, `total = len(files)` counts ALL supported files (including those that will be skipped on re-run). So the report says "4 new files found, 4 skipped" on second run, which is semantically odd ("new" but "skipped") but is the actual code behavior. Story 5.1's `test_ingest_cli_summary_with_skipped_files` would need to match this exact format.

**Skipped:** The test assertions will match the actual code output. The semantic oddity is a code design question, not a spec problem.

### W3: `sample_artifacts_dir` fixture does not glob `*.md` files -- SKIPPED

**Impact:** The `conftest.py` fixture globs `*.pdf`, `*.docx`, `*.txt` but not `*.md`. `SUPPORTED_EXTENSIONS` includes `.md`. No current story or fixture file requires `.md`, so this is not a blocking issue.

**Skipped:** Out of scope -- no story depends on `.md` fixtures.

---

## Observations

### O1: DB connection pattern propagation is properly contained

Premortem 1 C4 established that `run_ingestion()` manages its own connection. This was added as prerequisites to stories 3.1 (P3) and 7.1 (P1). Checking downstream stories:
- **Story 3.2**: Seeds data via INSERT, calls `atomize(conn)`. Does NOT call `run_ingestion()`. `temp_db` is correct. No propagation needed.
- **Story 3.3**: Seeds data via INSERT, calls `classify_segments()` and `atomize(conn)`. Does NOT call `run_ingestion()`. `temp_db` is correct. No propagation needed.
- **Story 4.1**: AC1/AC2 call `run_ingestion()` and depend on 3.1 which documents P3. Pattern will propagate naturally via the dependency. AC3/AC4 use direct INSERT.
- **Story 5.1**: Calls `ingest_artifacts()` which wraps `run_ingestion()`. Spec already says "No dependency on `temp_db` fixture." Correct.

No additional propagation needed.

### O2: Removing migration 004 from story 1.2 left no gaps

Premortem 1 C3 removed AC5 and the migration 004 reference. The constraint coverage is: migration 001 defines original CHECK (`pending`, `accepted`, `rejected`, `merged`), migration 002 extends it (`duplicate`, `near_duplicate`). Story 1.2 tests both states. No gap.

### O3: Batch 2 is now partially serialized (by design)

After fixes C2 and C3, batch 2's dependency graph becomes:
- 3.1: depends on [1.1, 1.2] (batch 1 only)
- 3.2: depends on [1.1, 3.1]
- 3.3: depends on [1.1, 1.2, 3.1]

3.1 must complete before 3.2 or 3.3 start. 3.2 and 3.3 can run in parallel after 3.1 finishes. This is correct -- 3.1 creates `tests/integration/` and fixes the shim, both prerequisites for 3.2 and 3.3.

### O4: Execution order narrative coherence

Reading `stories.txt` top to bottom, the build progression is clear:
1. **Batch 1**: Validate tools and contracts (shim conformance, migration constraints, edge cases, scan logic, LLM wrapper)
2. **Batch 2**: Test module integration (full pipeline, fail-closed, boilerplate gating)
3. **Batch 3**: Test higher-level features (dedup, CLI ingest, CLI review)
4. **Batch 4**: Full end-to-end smoke test

A developer reading just titles understands the progression. The 12-story count is reasonable for the scope.

### O5: Estimation labels are consistent

- **Small** (1.1, 1.2, 2.2, 6.1): 1 test file, 6-15 tests, no infrastructure changes.
- **Medium** (2.1, 3.2, 3.3, 4.1, 5.1, 5.2): 1 test file, 5-10 tests, may need fixture/seed data.
- **Large** (3.1, 7.1): 1 test file + infrastructure (directory creation, shim modification, pattern establishment).

No sizing concerns.

### O6: `AtomizerOutput.segment_id` lacks `min_length` validation

Carried from Premortem 1 O7. The field allows empty strings. Story 1.1 AC4 tests empty-fields response failing validation, which will succeed because `AtomCandidate.text_canonical` and `EvidenceRef.quote` have non-empty validators that fire first. The test passes for the right reason (validation fails) even if the specific failing field differs from expectation. Not a test failure risk.

### O7: Story 3.3 dependency on 1.2 is conservative but harmless

Story 3.3 depends on `["1.1", "1.2", "3.1"]` after fixes. The 1.2 dependency is for the CHECK constraint migration. Story 3.3 writes `review_status='pending'` and `review_status='accepted'` (in AC5) -- both allowed by the original 001 CHECK constraint without migration 002. The dependency is overly broad but causes no harm beyond a minor scheduling constraint.

---

## Summary: 7 issues found, 4 fixed, 3 skipped

| ID | Category | Severity | Status | Description |
|----|----------|----------|--------|-------------|
| C1 | Fix cascade (P1 W2 incomplete) | Critical | Fixed | Story 7.1 `test_smoke_reingestion_is_noop` asserts 3 artifacts instead of 4 |
| C2 | Fix cascade (P1 C2 shim) | Critical | Fixed | Story 3.3 missing dependency on 3.1 for shim fix |
| C3 | Fix cascade (P1 C2 shim) | Critical | Fixed | Story 3.2 missing dependency on 3.1 for shim fix |
| W1 | Test design | Warning | Fixed | Story 1.2 near-dedup test needs example SimHash-qualifying text |
| W2 | Spec accuracy | Warning | Skipped | Summary format "new files found" counts all files |
| W3 | Fixture completeness | Warning | Skipped | `sample_artifacts_dir` does not glob `*.md` files |
| -- | Dependency breadth | Observation | -- | Story 3.3 dep on 1.2 is conservative but harmless |

### Files Modified by This Premortem

| File | Change |
|------|--------|
| `specs/epic-7/story-7.1-e2e-smoke-test.md` | Fixed `test_smoke_reingestion_is_noop` to assert 4 artifacts instead of 3 |
| `specs/epic-3/story-3.3-boilerplate-integration.md` | Added `"3.1"` to `depends_on` for shim fix dependency |
| `specs/epic-3/story-3.2-fail-closed.md` | Added `"3.1"` to `depends_on` for shim fix dependency |
| `specs/epic-1/story-1.2-constraint-compatibility.md` | Added note on near-dedup test with example SimHash-qualifying strings |
