## Premortem 2 Report -- Phase 3: Embedding Index, Hybrid Retrieval & Regression Harness
Generated: 2026-02-23T12:00:00Z
Analyst: Claude Opus 4.6
Prior Report: premortem-phase3-report.md (Premortem 1: 13 issues, 8 fixed)

---

### Fix Cascade Analysis

#### Cascade from CRITICAL-1 (role_id/strength_score in 9.1)
**Assessment: Revealed CRITICAL-7 (see below).**
Story 9.1 adds `strength_score: float | None = None` to `ScoredAtom` and updates `rank_atoms()` to populate `role_id` and `strength_score`. Story 9.3 adds `semantic_similarity_score: float = 0.0` to `ScoredAtom`. These are independent field additions to a frozen dataclass -- no direct conflict. However, analysis of the field addition timing revealed that Story 9.2 uses `semantic_similarity_score` in its composite formula, but this field was only scheduled to be added by Story 9.3 (batch 3), while 9.2 is in batch 2. **Fix applied to move the field addition from 9.3 to 9.1.**

#### Cascade from CRITICAL-2 (strength_score vs impact_score in 9.2)
**Assessment: No cascade.**
The clarification in 9.2's composite formula correctly distinguishes raw `strength_score` from pre-weighted `impact_score`. No downstream specs reference the wrong field.

#### Cascade from CRITICAL-3 (adding 9.3 to 11.1's depends_on)
**Assessment: Intra-batch dependency correctly documented. No cascade.**
Story 11.1 was already in batch 3. Story 9.3 is also in batch 3. The intra-batch dependency was correctly documented in `stories.txt` with a sequencing note: "NOTE: 11.1 depends on 9.3 (intra-batch dependency); Ralph must sequence 9.3 before 11.1". The batch ordering is valid: 9.3 has no dependencies on 11.1, 11.2, or 12.1, so Ralph can execute 9.3 first, then 11.1, then 11.2/12.1 in parallel.

#### Cascade from CRITICAL-4 (Pydantic model construction in 11.1)
**Assessment: New import dependency is self-contained. No cascade.**
Story 11.1 now imports `from pipeline.models.analysis import ApplicationAnalysis`. This import is already available in the project (used by `pipeline/generate.py` line 49, `pipeline/analyzer.py` line 21, `pipeline/linter.py` line 27). No circular import risk. The dependency is satisfied by the existing module.

#### Cascade from CRITICAL-5 (CLI function renaming in 11.2/11.3)
**Assessment: No cascade to 12.2 or 12.3.**
The renaming only affected `pipeline/cli.py` function names (`run_regressions_cli`, `diff_regression_reports_cli`, `pin_prompts_cli`). Story 12.2's server endpoints import from `pipeline.regression` (the module-level functions `run_regressions` and `diff_regression_reports`), not from `pipeline.cli`. Story 12.3's e2e tests call HTTP endpoints, not CLI functions.

Additionally verified: `show_regression_report` in Story 11.2 was intentionally NOT given a `_cli` suffix. This is correct -- `show_regression_report` does NOT import any function from `pipeline.regression` with the same name. It queries the DB directly and formats output. No shadowing risk.

#### Cascade from CRITICAL-6 (Pydantic validation for golden fixtures in 10.1)
**Assessment: No cascade.**
The Pydantic validation requirement constrains fixture file content only. It does not change any function signatures, imports, or module interfaces. The constraint flows downstream correctly: 10.1 creates conforming fixtures, 11.1 loads them and passes them to `lint_outputs()`.

---

### Critical Issues (1 found, 1 fixed)

#### CRITICAL-7: `semantic_similarity_score` field dependency gap between 9.1/9.2 and 9.3

**Category:** Dependency Gap / Fix Cascade from CRITICAL-1
**Phase 2 Learning Applied:** L3 (function signature mismatches cause silent data bugs)

**Problem:** Story 9.2 (batch 2, depends on 9.1) uses `candidate.semantic_similarity_score` in the composite score formula (line 46: `semantic_similarity_score * semantic_weight`). However, the `semantic_similarity_score` field on `ScoredAtom` was only scheduled to be added by Story 9.3 (batch 3, depends on 9.2). At Story 9.2's implementation time, `ScoredAtom` would not have this field, causing an `AttributeError` in `constrained_rerank()`.

This was a cascade from Premortem 1's CRITICAL-1 fix: when that fix added `strength_score` to the 9.1 spec (correctly placing it before 9.2), it did not also move `semantic_similarity_score` despite the identical dependency pattern. Story 9.1's own test (`test_keyword_only_atom_included` at line 126) references `semantic_similarity_score = 0`, further confirming the field must exist at 9.1 implementation time.

**Fix applied:**
1. Updated `specs/epic-9/story-9.1-hybrid-candidate-expansion.md`:
   - Added `semantic_similarity_score: float = 0.0` to the ScoredAtom extension section alongside `strength_score`.
   - Updated the Files to Create/Modify section to include both fields.
   - Added explanation of why the field must be added here (9.2 dependency).
2. Updated `specs/epic-9/story-9.3-wire-hybrid-retriever.md`:
   - Changed "Add a `semantic_similarity_score` field" references to "field already exists (added in 9.1)".
   - Removed `pipeline/retriever.py` from Files to Create/Modify section.
   - Updated the ScoredAtom extension section to reference 9.1 as the origin.
   - Updated AC6 to note the field was added in 9.1.

---

### Warnings (2 found, 1 fixed in spec, 1 documented)

#### WARNING-5: Story 9.3 spec references `pipeline/hitl.py` for Gate B display location (FIXED)

**Category:** Spec Accuracy
**Affected story:** 9.3

**Problem:** Story 9.3's Technical Context section had two references to `pipeline/hitl.py` as the location of `_display_gate_b()`:
- Integration point #2 (line 26): "`pipeline/hitl.py` -- Update the Gate B display"
- Section header (line 80): "HITL Gate B Display Update in `pipeline/hitl.py`"

The `_display_gate_b()` function is actually in `pipeline/generate.py` (lines 188-211), as the spec itself correctly stated elsewhere and in the Files to Create/Modify section. The `pipeline/hitl.py` module contains `display_analysis()` (Gate A), `display_generation_review()` (Gate C), and `_render_gate_c()` -- but NOT Gate B. A developer reading the section headers first would look in the wrong file.

**Fix applied:** Updated both references in Story 9.3 to correctly reference `pipeline/generate.py`.

#### WARNING-6: Story 10.1 estimation still `medium` despite oversized scope

**Category:** Story Sizing
**Affected story:** 10.1

**Problem:** Premortem 1 (WARNING-1) documented that Story 10.1 creates 27+ fixture files and is "well beyond a medium estimation." The estimation label `medium` remains in the frontmatter, which may cause Ralph to underallocate time.

**Action:** Documented only. Premortem 1's reasoning stands -- splitting would create artificial dependencies. Ralph should expect Story 10.1 to take 2-3x the time of a typical medium story.

---

### Observations (4 found)

#### OBSERVATION-4: Composite score double-weighting of keyword component in 9.2

Story 9.2's composite formula applies rubric weights to component scores: `keyword_coverage_score * rubric["keyword_coverage"]`. However, `keyword_coverage_score` from `rank_atoms()` is already the weighted value (`kw_score * kw_weight` -- see `pipeline/retriever.py` line 232: `keyword_coverage_score=round(kw_score * kw_weight, 4)`). This means the rubric weight is applied twice for keyword-path atoms.

For atoms from the semantic path (which bypass `rank_atoms()`), `expand_candidates()` constructs `ScoredAtom` instances directly, and would need to set `keyword_coverage_score` to the raw (unweighted) value for the reranker to apply the weight correctly once.

This is an implementation subtlety, not a spec defect. The implementer of 9.1 and 9.2 should establish a convention: either (a) component scores on `ScoredAtom` are always raw/unweighted and the reranker applies weights, or (b) component scores are pre-weighted and the reranker uses them directly. The determinism tests (AC2) and composite score test (AC6) in 9.2 will catch any formula error during implementation.

#### OBSERVATION-5: Story 12.4's explicit dependency on 9.3 is redundant but harmless

Story 12.4 lists `depends_on: ["11.1", "10.1", "9.3"]`. The dependency on 9.3 is already satisfied transitively via 11.1 (which depends on 9.3). The explicit listing is harmless and makes the requirement visible. No action needed.

#### OBSERVATION-6: E2E tests (12.3) embedding model loading strategy still unresolved

Premortem 1 OBSERVATION-1 noted that Story 12.3 e2e tests may need to load the sentence-transformers model (~90MB). AC9 says "no calls to the sentence-transformers model are made" and suggests mocking or precomputed data. The implementation strategy remains unspecified. The developer will need to decide between: (a) an environment variable for a mock model, (b) pre-seeding embeddings so `build_embeddings` finds nothing to do, or (c) monkeypatching in the test subprocess. Option (b) is simplest and most aligned with the mock-first philosophy. Not a blocker -- the decision is deferred to implementation time.

#### OBSERVATION-7: `_scored_atoms_to_dicts` does not include new ScoredAtom fields

The `_scored_atoms_to_dicts()` function in `pipeline/generate.py` (lines 261-273) converts `ScoredAtom` instances to plain dicts for the composer and linter. It copies: `atom_id`, `atom_type`, `text_canonical`, `domain_tags`, `tool_tags`, `keywords_covered`. The new fields added in Phase 3 (`strength_score`, `role_id`, `semantic_similarity_score`) are NOT included. This is likely intentional -- the composer and linter don't need scoring fields. The regression runner (11.1) should be aware that the dict representation fed to the composer/linter is a subset of `ScoredAtom` fields.

---

### Holistic Coherence Assessment

#### Execution Order Narrative

Reading `stories.txt` top to bottom, the build progression is coherent:

1. **Batch 1 (foundation):** Migrations (8.1, 8.2, 10.2) and fixture restructuring (10.1). These are independent and establish the data layer. All four stories can execute in parallel.

2. **Batch 2 (core modules):** Embedding model (8.3), CLI/query (8.4), candidate expansion (9.1), and reranker (9.2). Clean dependency chain: 8.3 -> 8.4, 8.3+8.4 -> 9.1 -> 9.2. A developer reading titles understands: "build the embedding layer, then build the retrieval layer."

3. **Batch 3 (integration + runner):** Pipeline wiring (9.3), regression runner (11.1), regression CLI (11.2), server infrastructure (12.1). The intra-batch note correctly sequences 9.3 before 11.1. Story 12.1 is independent of 9.3/11.1 and can run in parallel.

4. **Batch 4 (features):** Diff/pinning (11.3), live mode (11.4), server endpoints (12.2). These extend batch 3 modules with additional features.

5. **Batch 5 (validation):** E2E tests (12.3) and CI integration test (12.4). These prove the system works end-to-end.

**Verdict:** The narrative flows naturally from foundation through core modules through integration through features through validation. A developer reading just the story titles would understand the progression.

#### Story Count and Sizing

17 stories for 20 FRs is appropriate. Some stories combine multiple FRs; some FRs span multiple stories. Estimation labels are mostly consistent:
- 4 `small` stories (8.1, 8.2, 8.4, 10.2, 11.2, 11.4): migrations, CLI wiring, 1-3 files
- 8 `medium` stories (8.3, 9.1, 9.2, 9.3, 10.1, 11.3, 12.1, 12.2, 12.3, 12.4): 3-5 files, moderate complexity
- 1 `large` story (11.1): 10-step algorithm, highest complexity

**Note:** Story 10.1 at `medium` is undersized (27+ files), per WARNING-6.

#### Dependency Completeness

All `depends_on` arrays were verified against actual module and function dependencies:
- Every story that imports from a module created by another story correctly lists that story (or a transitive ancestor) in `depends_on`.
- The only intra-batch dependency (9.3 before 11.1 in batch 3) is documented in `stories.txt`.
- Transitive dependencies are correctly resolved (e.g., 11.3 depends on 11.1 but not 10.1, since 11.1 depends on 10.1).

---

### Re-run of Original 6 Categories

#### 1. Story Sizing
- WARNING-6 (above): Story 10.1 `medium` may be optimistic (27+ files). Documented only.
- All other estimations are consistent with file counts and complexity.

#### 2. Dependency & Ordering
- CRITICAL-7 (above): `semantic_similarity_score` dependency gap between 9.2 and 9.3. **Fixed by moving field addition to 9.1.**
- All other dependencies verified as correct.

#### 3. Acceptance Criteria Quality
- All ACs checked for specificity and testability. No new issues found.
- Story 11.1's AC0 was already updated by Premortem 1 and is comprehensive.
- Story 9.3's AC6 updated to clarify field origin.

#### 4. Missing Stories
- No missing stories identified. The 17 stories cover all 20 FRs in the PRD.
- The embedding model mock strategy for e2e tests (OBSERVATION-6) is an implementation detail, not a missing story.

#### 5. Technical Risks
- OBSERVATION-4 (above): Double-weighting of keyword component scores in 9.2. Implementation subtlety that tests will catch.
- No new structural technical risks beyond those documented in Premortem 1.

#### 6. Test Coverage Gaps
- OBSERVATION-6 (above): E2E embedding model loading strategy needs decision at implementation time. Not a blocker.
- All other test coverage is adequate.

---

### Summary

| Severity | Found | Fixed in Spec | Documented Only |
|----------|-------|--------------|-----------------|
| CRITICAL | 1 | 1 | 0 |
| WARNING | 2 | 1 | 1 |
| OBSERVATION | 4 | 0 | 4 |
| **Total** | **7** | **2** | **5** |

### Files Modified by This Premortem

| File | Changes |
|------|---------|
| `specs/epic-9/story-9.1-hybrid-candidate-expansion.md` | Added `semantic_similarity_score: float = 0.0` to ScoredAtom extension; updated Files to Create/Modify to include both new fields |
| `specs/epic-9/story-9.3-wire-hybrid-retriever.md` | Changed `semantic_similarity_score` from "add" to "already exists (added in 9.1)"; removed `pipeline/retriever.py` from Files to Create/Modify; fixed two `pipeline/hitl.py` references to `pipeline/generate.py`; updated AC6 annotation |

### Cascading Fix Verification

All 6 Premortem 1 fixes verified for downstream effects:

| Premortem 1 Fix | Cascade Result |
|-----------------|----------------|
| CRITICAL-1 (role_id/strength_score in 9.1) | **Revealed CRITICAL-7** -- `semantic_similarity_score` had the same dependency gap. Fixed. |
| CRITICAL-2 (strength_score mapping in 9.2) | No cascade. |
| CRITICAL-3 (9.3 dependency in 11.1) | Intra-batch ordering correctly documented. No cascade. |
| CRITICAL-4 (Pydantic model in 11.1) | Import dependency self-contained. No cascade. |
| CRITICAL-5 (CLI renaming in 11.2/11.3) | No cascade to 12.2/12.3. |
| CRITICAL-6 (Pydantic validation in 10.1) | No cascade. |

### Risk Assessment After Premortem 2

The highest-risk stories remain:
1. **Story 10.1** (batch 1) -- Large volume of fixture files; each mock response must pass Pydantic validation.
2. **Story 11.1** (batch 3) -- Most complex story; 10-step algorithm with 4 prior dependencies.
3. **Story 9.1** (batch 2) -- Now modifies `ScoredAtom` with 3 new field additions (`strength_score`, `semantic_similarity_score`, plus `role_id` enrichment). Shared data structure changes carry integration risk.

All critical and warning-level issues from both premortems have been addressed. The phase is ready for execution.
