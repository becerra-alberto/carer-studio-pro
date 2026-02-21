# Premortem 1 Report

**Date:** 2026-02-21
**Scope:** Pipeline Testing & Ingestion -- 13 stories across 7 epics
**Source PRD:** tasks/prd-pipeline-testing-ingestion.md
**Analyst:** Claude Opus 4.6

---

## Critical Issues (fixed)

### C1: `tests/integration/` directory does not exist

**Likelihood:** Certain failure
**Impact:** Stories 3.1, 3.2, 3.3, 4.1, and 7.1 all create test files under `tests/integration/` (e.g., `tests/integration/test_pipeline_integration.py`). This directory does not exist in the worktree. Without it, every batch 2-4 story will fail immediately when trying to create files.

**Fix applied:** Added prerequisite P1 to story 3.1 spec requiring creation of `tests/integration/` and `tests/integration/__init__.py`. Since 3.1 is the first story in batch 2 and all other integration test stories depend on it, this ensures the directory exists before any downstream story runs.

**Files modified:** `specs/epic-3/story-3.1-pipeline-integration.md`

### C2: Shim hardcoded `evidence_refs` IDs cause foreign key violations in integration tests

**Likelihood:** Certain failure
**Impact:** The `claude_shim.py` returns hardcoded `artifact_id` (`art-00000000-...`) and `segment_id` (`seg-00000000-...`) in its `evidence_refs`. The `atomize()` function calls `_store_atom()` which inserts these IDs into `atom_sources`, which has foreign key constraints (`REFERENCES artifacts(artifact_id)` and `REFERENCES segments(segment_id)`). With `PRAGMA foreign_keys = ON` (set in both `conftest.py` line 37 and `get_connection()`), these inserts will raise `sqlite3.IntegrityError`.

This breaks **every integration test that runs atomization**: Stories 3.1, 3.2, 3.3, 4.1, and 7.1.

**Root cause:** The shim was designed for unit tests where foreign keys might be off or `atom_sources` inserts are mocked. Integration tests use real DB connections with foreign keys enabled.

**Fix applied:** Added prerequisite P2 to story 3.1 spec. The shim must be updated to parse `artifact_id` and `segment_id` from the interpolated prompt text and echo them back in `evidence_refs`. This is the recommended approach because:
- The atomizer prompt template contains `{{artifact_id}}` and `{{segment_id}}` placeholders
- After interpolation, the actual IDs are present in the prompt text
- The shim receives the full prompt text and can extract these IDs
- Story 3.1 is listed as the file modifier for `tests/fixtures/claude_shim.py`

**Files modified:** `specs/epic-3/story-3.1-pipeline-integration.md`, `specs/epic-4/story-4.1-dedup-integration.md`, `specs/epic-7/story-7.1-e2e-smoke-test.md`

### C3: Story 1.2 references non-existent migration `004_extend_review_status_check.sql`

**Likelihood:** Certain confusion/wasted effort
**Impact:** Story 1.2's AC5 referenced `004_extend_review_status_check.sql` and discussed the possibility that migration 002 might be "absent from this branch." In reality, `002_add_dedup_review_statuses.sql` **already exists** at `db/migrations/` in this worktree. The story's conditional logic about creating migration 004 was unnecessary and would confuse the implementing agent.

**Fix applied:** Removed AC5 entirely. Removed the conditional file creation of `004_extend_review_status_check.sql` from the Files to Create/Modify section. Updated the technical context to state that migration 002 exists in this branch.

**Files modified:** `specs/epic-1/story-1.2-constraint-compatibility.md`

### C4: `run_ingestion()` manages its own DB connection -- tests cannot share `temp_db` fixture

**Likelihood:** High -- will cause test design errors
**Impact:** Stories 3.1, 4.1, 5.1, and 7.1 call `run_ingestion(inbox_path, db_path)`, which internally opens its own connection via `get_connection()` and closes it when done. The `temp_db` fixture from `conftest.py` yields a `sqlite3.Connection`, not a `db_path`. Tests that call `run_ingestion()` followed by `atomize(conn)` need to:
1. Derive `db_path` from `tmp_path` (not use `temp_db`)
2. Call `run_ingestion(inbox, db_path)` which creates and closes its own conn
3. Open a new connection via `get_connection(str(db_path))` for `atomize()` calls and assertions

The `temp_db` fixture remains useful for stories that only need a pre-migrated connection (3.2, 3.3, 5.2) where data is seeded directly via SQL INSERT.

**Fix applied:** Added prerequisite P3 to story 3.1 and P1 to story 7.1 documenting the correct DB connection pattern.

**Files modified:** `specs/epic-3/story-3.1-pipeline-integration.md`, `specs/epic-7/story-7.1-e2e-smoke-test.md`

---

## Warnings (fixed / skipped with reason)

### W1: Story 7.1 references wrong fixture filenames -- FIXED

**Likelihood:** Medium (immediate assertion failures)
**Impact:** Story 7.1 AC1 referenced `sample_cover_letter.docx` and `sample_notes.txt`, but actual fixture files are `sample_cover.docx` and `sample_plain.txt` (per `tests/fixtures/__init__.py`).

**Fix applied:** Updated all references to correct filenames.

**Files modified:** `specs/epic-7/story-7.1-e2e-smoke-test.md`

### W2: Story 7.1 assumes 3 fixture files but `sample_artifacts_dir` copies 4 -- FIXED

**Likelihood:** Medium (count assertion failures)
**Impact:** The `sample_artifacts_dir` fixture copies ALL matching `*.pdf`, `*.docx`, `*.txt` files from `tests/fixtures/`. The fixture directory contains 4 matching files: `sample_resume.pdf`, `sample_cover.docx`, `sample_plain.txt`, `sample_resume.txt`. Story 7.1 assumed 3 artifacts.

**Fix applied:** Updated AC1, AC5, and test descriptions to expect 4 artifacts. Added note about the 4-file count.

**Files modified:** `specs/epic-7/story-7.1-e2e-smoke-test.md`

### W3: Story 3.3 missing dependency on story 1.1 -- FIXED

**Likelihood:** Medium (confusing failure chain)
**Impact:** Story 3.3 uses the claude shim for atomization. Story 1.1 validates shim conformance. If 1.1 reveals shim drift, 3.3 would also fail with confusing errors. Adding 1.1 as a dependency makes the failure chain explicit.

**Fix applied:** Added `"1.1"` to story 3.3's `depends_on`.

**Files modified:** `specs/epic-3/story-3.3-boilerplate-integration.md`

### W4: Near-dedup tests impossible via shim -- FIXED

**Likelihood:** High (test cannot produce the needed state)
**Impact:** Story 4.1 AC3 and AC4 require atoms with `text_canonical` values that differ by 1-2 words (SimHash Hamming distance 1-3). The shim always returns the same hardcoded `text_canonical` values, so all atoms produced via the shim will be exact duplicates (distance = 0), making near-dedup untestable.

**Fix applied:** Added prerequisite P1 to story 4.1 documenting that near-dedup tests must seed atoms directly via SQL INSERT with controlled text, bypassing the shim.

**Files modified:** `specs/epic-4/story-4.1-dedup-integration.md`

### W5: Story 5.2 `depends_on: ["1.2"]` -- SKIPPED

**Impact:** Story 5.2 tests the review CLI. Its only formal dependency is 1.2 (for the CHECK constraint migration allowing all review statuses). The story seeds atoms directly via SQL INSERT, so it does not need the full pipeline from 3.1. The dependency is correct.

**Skipped:** Current dependency chain is valid.

### W6: Story 2.2 hidden file behavior ambiguous -- SKIPPED

**Impact:** `scan_inbox` filters by `f.suffix.lower() in SUPPORTED_EXTENSIONS`. A file like `.hidden_resume.pdf` has suffix `.pdf` and WOULD pass the filter. Story 2.2 AC2 says hidden files should be excluded, but includes a self-correcting note: "If the implementation does include hidden files with valid extensions, this test documents that behavior."

**Skipped:** The story already has a self-correcting note.

---

## Observations

### O1: Story sizing -- all stories fit within context window

All stories touch 1-3 files to create/modify. Even the "large" stories (3.1, 7.1) create a single test file plus the shim modification. The main context pressure is understanding multiple pipeline modules simultaneously, but the specs provide detailed technical context with key file paths and function signatures.

### O2: Batch ordering is correct

- **Batch 1** (1.1, 1.2, 2.1, 2.2, 6.1): All independent, foundational tests. No cross-dependencies. Correct.
- **Batch 2** (3.1, 3.2, 3.3): Integration tests depending on batch 1 shim/migration validation. Correct.
- **Batch 3** (4.1, 5.1, 5.2): Depend on batch 2 integration patterns. Correct.
- **Batch 4** (7.1): Full smoke test depending on all prior work. Correct.

### O3: No merge conflict risk between parallel stories in same batch

Each batch has stories writing to different files:
- Batch 1: 5 different test files, no overlap
- Batch 2: 3 different test files (plus shared shim fix in 3.1)
- Batch 3: 3 different test files, no overlap
- Batch 4: single file

The only shared file is `claude_shim.py` which is modified by story 3.1. Since 3.1 is a dependency for all downstream integration tests, this modification happens before any parallel work needs it.

### O4: `conftest.py` fixtures are available to `tests/integration/`

pytest discovers `conftest.py` files hierarchically, so `tests/conftest.py` fixtures (`temp_db`, `mock_claude`, `sample_artifacts_dir`) are automatically available to tests in `tests/integration/`. An `__init__.py` in `tests/integration/` is sufficient for proper package resolution.

### O5: Story 3.2 fail-closed tests -- atomizer commits per segment

Looking at `atomizer.py`, each segment's success or failure is committed individually (`conn.commit()` after each `_store_atom` or `_store_failure`). Story 3.2's narrative about "transaction isolation" implies more complexity than exists. The tests will still pass -- the implementation is simpler than the story describes.

### O6: PRD OQ-3 about `applications` table column mismatch

The PRD notes a potential schema mismatch between `applications` table column names in migration 001 (`role_title`, `jd_text`) vs server code (`job_title`, `description`). Migration 003 (`003_add_job_metadata_columns.sql`) likely addresses this, but no story in this PRD validates the fix. This is outside scope (pipeline testing, not server testing).

### O7: `AtomizerOutput.segment_id` is not validated for non-emptiness

The `AtomizerOutput` model has `segment_id: str = Field(...)` without a `min_length` constraint. The shim's empty-fields response sets `segment_id: ""`, but the Pydantic validation may not reject this since there is no `min_length=1` on the field. Story 1.1 AC4 tests that the empty-fields response fails validation, but the failure may come from `AtomCandidate` fields (empty `text_canonical`, empty `quote`) rather than the empty `segment_id`. The test will still pass since at least one validation error is raised, but the root cause may differ from expectation.

---

## Summary

**8 issues found, 7 fixed, 1 skipped (W5, W6 are validations that required no action)**

| ID | Category | Severity | Status | Description |
|----|----------|----------|--------|-------------|
| C1 | Missing scaffolding | Critical | Fixed | `tests/integration/` directory missing |
| C2 | Technical risk | Critical | Fixed | Shim hardcoded IDs cause FK violations |
| C3 | Spec accuracy | Critical | Fixed | Story 1.2 references non-existent migration 004 |
| C4 | Test design | Critical | Fixed | `run_ingestion` owns connection vs `temp_db` |
| W1 | Spec accuracy | Warning | Fixed | Story 7.1 wrong fixture filenames |
| W2 | Spec accuracy | Warning | Fixed | `sample_artifacts_dir` copies 4 files not 3 |
| W3 | Dependencies | Warning | Fixed | Story 3.3 missing dependency on 1.1 |
| W4 | Test design | Warning | Fixed | Near-dedup tests need direct INSERT |

### Files Modified by This Premortem

| File | Change |
|------|--------|
| `specs/epic-1/story-1.2-constraint-compatibility.md` | Removed AC5 and migration 004 reference; updated technical context |
| `specs/epic-3/story-3.1-pipeline-integration.md` | Added prerequisites P1 (create dir), P2 (fix shim), P3 (DB conn); added files to create/modify |
| `specs/epic-3/story-3.3-boilerplate-integration.md` | Added `"1.1"` to depends_on |
| `specs/epic-4/story-4.1-dedup-integration.md` | Added prerequisites P1 (direct INSERT for near-dedup), P2 (shim fix dependency) |
| `specs/epic-7/story-7.1-e2e-smoke-test.md` | Fixed fixture filenames; updated artifact count to 4; added prerequisites P1 (DB conn), P2 (shim fix) |
