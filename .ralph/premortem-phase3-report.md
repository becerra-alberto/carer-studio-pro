# Premortem Report -- Phase 3: Embedding Index, Hybrid Retrieval & Regression Harness

**Date:** 2026-02-23
**Scope:** 17 stories (8.1-8.4, 9.1-9.3, 10.1-10.2, 11.1-11.4, 12.1-12.4) across 5 batches
**Source PRD:** tasks/prd-phase3-retrieval-regression.md
**Analyst:** Claude Opus 4.6
**Files analyzed:** 18 spec files + 16 existing codebase files

---

## Critical Issues (6 found, 6 fixed)

### CRITICAL-1: `rank_atoms()` never populates `role_id` on ScoredAtom

**Category:** Function Signature Mismatch
**Phase 2 Learning Applied:** L3 (function signature mismatches cause silent data bugs)

**Problem:** Story 9.2's constrained reranker uses `candidate.role_id` for the diversity constraint (`max_per_role`). The `ScoredAtom` dataclass has `role_id: str | None = None`, but `rank_atoms()` in `pipeline/retriever.py` never queries `role_id` from the `atoms` table -- it always remains `None`. With `role_id = None` for all atoms, `role_counts.get(None, 0) < max_per_role` would be violated after selecting 3 atoms, causing the reranker to reject all remaining candidates as if they share one role.

**Fix applied:** Updated `specs/epic-9/story-9.1-hybrid-candidate-expansion.md` to add a section "Populating role_id and strength_score on ScoredAtom" requiring `expand_candidates()` to enrich `ScoredAtom` instances and `rank_atoms()` to be updated. Added `pipeline/retriever.py` to the story's Files to Create/Modify.

### CRITICAL-2: `ScoredAtom` missing `strength_score` field

**Category:** Function Signature Mismatch
**Phase 2 Learning Applied:** L5 (column/field name assumptions)

**Problem:** Story 9.2's composite score uses `atom.strength_score` for the impact component. The `atoms` table has a `strength_score` column, but the `ScoredAtom` frozen dataclass in `pipeline/retriever.py` does not have a `strength_score` field. The existing `impact_score` on `ScoredAtom` is the already-weighted value (`0.5 * rubric["impact"]`), not the raw strength score the reranker needs. Without the raw score, the reranker would either crash on attribute access or use a stale pre-weighted value.

**Fix applied:** Updated `specs/epic-9/story-9.1-hybrid-candidate-expansion.md` to require adding `strength_score: float | None = None` to `ScoredAtom` and querying it in `rank_atoms()`. Updated `specs/epic-9/story-9.2-constrained-reranker.md` to clarify the distinction between `strength_score` (raw) and `impact_score` (pre-weighted) in the composite score calculation, and to document that `recency_multiplier` defaults to 0.5 for all atoms currently (constant, no differentiation).

### CRITICAL-3: Regression runner uses keyword-only retrieval path

**Category:** Dependency & Ordering
**Phase 2 Learning Applied:** L3 (function signature mismatches)

**Problem:** Story 11.1 (original spec) called `rank_atoms(conn, analysis_dict)` directly in Step 5 for the retrieval phase. But after Story 9.3 wires hybrid retrieval into `generate.py`, the canonical retrieval path routes through `expand_candidates()` + `constrained_rerank()` when embeddings exist. The regression runner was replicating the pre-9.3 logic, meaning regression tests would not exercise the actual retrieval path used in production. This would allow hybrid retrieval bugs to pass regression.

**Fix applied:** Updated `specs/epic-11/story-11.1-regression-runner-mock-mode.md` Step 5 to replicate the hybrid routing logic from `generate.py`: check `atom_embeddings` row count, call `expand_candidates()` + `constrained_rerank()` when embeddings exist, fall back to `rank_atoms()` otherwise. Added `9.3` to `depends_on` array. Updated AC0 to include `pipeline.hybrid_retriever` imports.

### CRITICAL-4: `lint_outputs()` expects Pydantic model, not dict

**Category:** Function Signature Mismatch
**Phase 2 Learning Applied:** L3 (function signature mismatches cause silent data bugs)

**Problem:** Story 11.1's regression runner loads `expected_analysis.json` as a dict and passes it to `lint_outputs()`. However, `lint_outputs(resume, cover_letter, analysis, settings)` expects `analysis` to be an `ApplicationAnalysis` Pydantic model instance, not a plain dict. Passing a dict would cause `AttributeError` when the linter accesses model properties (e.g., `analysis.keywords`, `analysis.must_haves`).

**Fix applied:** Updated `specs/epic-11/story-11.1-regression-runner-mock-mode.md` Step 6 to include explicit construction of the Pydantic model:
```python
from pipeline.models.analysis import ApplicationAnalysis
analysis_model = ApplicationAnalysis.model_validate({**analysis_dict, "application_id": application_id})
```
Updated AC0 to note that `lint_outputs` `analysis` parameter is a Pydantic model, not a dict.

### CRITICAL-5: CLI function names shadow pipeline module functions

**Category:** Import Error / Name Collision
**Phase 2 Learning Applied:** L2 (import errors are the #1 cause of story failure)

**Problem:** Story 11.2 originally named the CLI function `run_regressions`, which would shadow `pipeline.regression.run_regressions` when imported inside the function body. Story 11.3 had the same issue with `diff_regression_reports` and `pin_prompts`. This follows the exact pattern that Story 8.4 already solved with `build_embeddings_cli`. Without the `_cli` suffix, the import inside the function body would resolve to the local function name instead of the module function, causing `TypeError` or infinite recursion.

**Fix applied:** Updated `specs/epic-11/story-11.2-regression-cli-commands.md` to rename `run_regressions` to `run_regressions_cli` with explicit documentation of why. Updated `specs/epic-11/story-11.3-regression-diff-prompt-pinning.md` to rename `diff_regression_reports` to `diff_regression_reports_cli` and `pin_prompts` to `pin_prompts_cli`. Updated all corresponding `pyproject.toml` entries, test definitions, and Files to Create/Modify sections.

### CRITICAL-6: New golden fixture mock responses must validate against Pydantic models

**Category:** AC Quality / Schema Conformance
**Phase 2 Learning Applied:** L6 (pre-flight checks catch schema mismatches)

**Problem:** Story 10.1 creates `engineering_manager/` and `staff_consultant/` fixture directories, each with `mock_resume_response.json` and `mock_cover_letter_response.json`. Story 11.1's regression runner feeds these mock responses into `lint_outputs()`, which validates against Pydantic models `ResumeJSON` and `CoverLetterJSON`. If the mock JSON files don't conform to the exact schema (missing fields, wrong nesting, invalid `atom_ids`), the regression runner will fail at linting -- not at fixture creation. The error would surface 1-2 batches later, making debugging extremely difficult.

**Fix applied:** Added "Mock composition response validation (CRITICAL)" section to `specs/epic-10/story-10.1-restructure-golden-fixtures.md` specifying the exact required JSON structure for both `ResumeJSON` and `CoverLetterJSON`, including field-by-field requirements and the constraint that all `atom_ids` must reference atoms from the fixture's `expected_selection.json` top-N.

---

## Warnings (4 found, 2 fixed in spec, 2 documented)

### WARNING-1: Story 10.1 is oversized (27+ fixture files)

**Category:** Story Sizing
**Affected story:** 10.1

**Problem:** Story 10.1 requires creating 27 new files (9 per fixture x 3 fixtures), deleting 8 flat files, modifying `golden_shim.py`, and updating `test_golden_run.py`. This is well beyond a "medium" estimation. The two new fixtures (`engineering_manager` and `staff_consultant`) each require realistic JD text, 15+ atoms with correct types/tags, expected analysis, expected selection ranking, thresholds, metadata, and 3 mock LLM response files that must pass Pydantic validation.

**Action:** Documented. The spec's `estimation: medium` may be optimistic. Ralph should expect this story to take longer than average. No spec change needed -- the story is correctly scoped as a single deliverable; splitting it would create artificial dependencies.

### WARNING-2: Story 11.1 is large and complex

**Category:** Story Sizing
**Affected story:** 11.1

**Problem:** Story 11.1 creates an entire new module (`pipeline/regression.py`) with a 10-step algorithm, temp DB management, seeding logic, retrieval routing, mock composition loading, linting, threshold comparison, result storage, and terminal report formatting. The `estimation: large` is appropriate, but the story has the highest risk of partial implementation.

**Action:** Documented. The spec already has `estimation: large`. The 10-step algorithm is well-documented with clear interfaces at each step.

### WARNING-3: Batch 3 intra-batch dependency (11.1 depends on 9.3)

**Category:** Dependency & Ordering
**Affected stories:** 9.3, 11.1

**Problem:** Stories 9.3 and 11.1 are both in batch 3, but 11.1 depends on 9.3 (it needs the hybrid routing logic that 9.3 wires into generate.py). If Ralph executes batch 3 stories in parallel or in arbitrary order, 11.1 could start before 9.3 is complete.

**Fix applied:** Added comment to `.ralph/stories.txt` batch 3: `# NOTE: 11.1 depends on 9.3 (intra-batch dependency); Ralph must sequence 9.3 before 11.1`. Updated Story 11.1's `depends_on` to include `"9.3"`.

### WARNING-4: Golden file deletion timing

**Category:** Dependency & Ordering
**Affected stories:** 10.1 (batch 1), test_golden_run.py

**Problem:** Story 10.1 deletes the flat golden files (`atoms.json`, `jd_text.txt`, `expected_ranking.json`, etc.) as part of the restructure. The existing `test_golden_run.py` references these flat paths. If the deletion happens but the test file update fails or is incomplete, the integration test suite will break. Since 10.1 is in batch 1 (foundation), this could block all subsequent stories.

**Action:** Documented. Story 10.1's AC5 explicitly requires the integration test to pass after restructuring, which ensures both the deletion and the test update happen atomically within the story. The risk is bounded by the story's own AC.

---

## Observations (3 found)

### OBSERVATION-1: E2E embedding model mocking strategy

**Category:** Test Coverage Gaps
**Affected stories:** 12.3 (E2E Tests)

Story 12.3 tests server endpoints that trigger embedding operations. The e2e tests spin up a FastAPI server as a subprocess -- this subprocess will try to load the `sentence-transformers` model (~90MB). The spec doesn't specify how to mock the embedding model in e2e tests. Options: (a) set an environment variable to use a tiny mock model, (b) pre-seed embeddings so the model is never invoked, or (c) accept the model load time. This needs a strategy decision during implementation but is not a blocker.

### OBSERVATION-2: `_display_gate_b` location in generate.py

**Category:** Technical Risk (minor)
**Affected story:** 9.3

Story 9.3 correctly identifies that `_display_gate_b()` is in `pipeline/generate.py` (not `pipeline/hitl.py`). The function is at lines 188-211 of `generate.py` and handles the HITL gate for atom selection review. The spec correctly targets this function for modification to display semantic similarity scores. No fix needed.

### OBSERVATION-3: pyproject.toml dependency additions sequenced correctly

**Category:** Missing Story / Technical Risk (minor)
**Affected stories:** 8.1, 8.3

Story 8.1 correctly adds `numpy` and `sentence-transformers` to `pyproject.toml` dependencies. Story 8.3 uses these dependencies. The sequencing is correct (8.1 is batch 1, 8.3 is batch 2). No fix needed.

---

## Summary

| Severity | Found | Fixed in Spec | Documented Only |
|----------|-------|--------------|-----------------|
| CRITICAL | 6 | 6 | 0 |
| WARNING | 4 | 2 | 2 |
| OBSERVATION | 3 | 0 | 3 |
| **Total** | **13** | **8** | **5** |

### Files Modified by This Premortem

| File | Changes |
|------|---------|
| `specs/epic-9/story-9.1-hybrid-candidate-expansion.md` | Added role_id/strength_score population section; added `pipeline/retriever.py` to Files to Create/Modify |
| `specs/epic-9/story-9.2-constrained-reranker.md` | Clarified composite score calculation re: strength_score vs impact_score, recency_multiplier behavior, role_id prerequisite |
| `specs/epic-10/story-10.1-restructure-golden-fixtures.md` | Added "Mock composition response validation (CRITICAL)" section with Pydantic schema requirements |
| `specs/epic-11/story-11.1-regression-runner-mock-mode.md` | Added hybrid routing logic to Step 5; added ApplicationAnalysis model construction to Step 6; added 9.3 to depends_on; updated AC0 |
| `specs/epic-11/story-11.2-regression-cli-commands.md` | Renamed `run_regressions` to `run_regressions_cli`; updated pyproject.toml entry, tests, Files to Create/Modify |
| `specs/epic-11/story-11.3-regression-diff-prompt-pinning.md` | Renamed CLI functions to `diff_regression_reports_cli` and `pin_prompts_cli`; updated pyproject.toml entries |
| `.ralph/stories.txt` | Added intra-batch dependency comment for batch 3 (9.3 before 11.1) |

### Phase 2 Learnings Applied

| Learning | Applied To |
|----------|-----------|
| L1: Missing migrations | Not triggered (migrations correctly sequenced in batch 1) |
| L2: Import errors (#1 cause) | CRITICAL-5: CLI function name shadowing |
| L3: Function signature mismatches | CRITICAL-1, CRITICAL-3, CRITICAL-4: rank_atoms/ScoredAtom fields, lint_outputs model vs dict |
| L4: Migration conflicts | Not triggered (007-010 sequential, no gaps) |
| L5: Column/field name assumptions | CRITICAL-2: strength_score missing from ScoredAtom |
| L6: Pre-flight validation | CRITICAL-6: mock response Pydantic conformance |

### Risk Assessment

The highest-risk stories after this premortem are:

1. **Story 10.1** (batch 1) -- Large volume of fixture files to create. Each mock response must pass Pydantic validation. Errors here cascade to Stories 11.1-11.4.

2. **Story 11.1** (batch 3) -- Most complex story in the phase. 10-step algorithm with temp DB management, hybrid retrieval routing, mock composition loading, and result storage. Depends on 4 prior stories (10.1, 10.2, 9.2, 9.3).

3. **Story 9.1** (batch 2) -- Must modify the existing `ScoredAtom` dataclass (frozen dataclass) and `rank_atoms()` function. Changes to shared data structures carry integration risk.

All 6 critical issues have been addressed with spec fixes. The phase is ready for execution.
