# Premortem 2 Report — Phase 2

**Date:** 2026-02-22
**Scope:** Phase 2: End-to-End Generation (JD -> tailored PDFs) -- 30 stories across 6 epics, 8 batches
**Source PRD:** phase2_prd_prompt.md
**Prior Report:** premortem-phase2-report.md (Premortem 1: 19 issues, 10 fixed)
**Analyst:** Claude Opus 4.6

---

## Critical Issues (fixed)

### C2-1: Story 5.1 redefines `LintResult` as a dataclass, duplicating Story 1.2's Pydantic model

**Category:** Fix Cascades (Premortem 1 fix C2 missed lint models)

Premortem 1 fix C2 cleaned up model duplication for analysis and composition models across Stories 2.1 and 4.1. However, it missed the lint models. Story 1.2 (batch 1) creates `LintResult`, `LintScores`, and `FixSuggestion` as Pydantic models in `pipeline/models/lint.py`, complete with a pass/fail consistency model validator and JSON alias for the `pass` field. Story 5.1 (batch 3) independently describes creating `LintResult` as a "dataclass" in `pipeline/linter.py`. These are different implementations (Pydantic model vs frozen dataclass) of the same type. If Story 5.1 creates its own `LintResult`, the models in `pipeline/models/lint.py` become dead code, and the pass/fail validator and JSON alias from Story 1.2 are lost.

**Fix applied:** Updated Story 5.1 to import `LintResult`, `LintScores`, and `FixSuggestion` from `pipeline.models.lint` (created by Story 1.2). Removed the duplicate definition from `pipeline/linter.py`'s files-to-create description. Added a note clarifying the import relationship.

**Files modified:** `specs/epic-5/story-5.1-deterministic-linter.md`

### C2-2: Story 4.2 claims cover letter models "All defined in `pipeline/composer.py`"

**Category:** Fix Cascades (Premortem 1 fix C2 updated Story 4.1 but not Story 4.2)

Premortem 1 fix C2 established that Story 1.2 creates all composition Pydantic models in `pipeline/models/composition.py` and updated Story 4.1 to import rather than redefine them. However, Story 4.2 (cover letter composition) was not updated and still says: "Pydantic models: `CoverLetterJSON`, `CoverLetterRecipient`, `CoverLetterOpening`, `CoverLetterBody`, `CoverLetterClosing`. All defined in `pipeline/composer.py` alongside the resume models." This contradicts the Story 1.2 canonical definition and would cause the implementing agent to create duplicate models. Additionally, Story 4.2 uses `CoverLetterBody` while Story 1.2 uses `CoverLetterBodyParagraph` -- a naming mismatch.

**Fix applied:** Updated Story 4.2 to state models are defined in `pipeline/models/composition.py` (Story 1.2), that `compose_cover_letter()` imports them, and corrected the class name from `CoverLetterBody` to `CoverLetterBodyParagraph`. Updated both the technical context and files-to-create sections.

**Files modified:** `specs/epic-4/story-4.2-cover-letter-composition.md`

### C2-3: Story 5.5 contains stale text saying `pipeline/hitl.py` "does not yet exist"

**Category:** Fix Cascades (Premortem 1 fix C6 established 2.2 as canonical creator but 5.5 text not updated)

Premortem 1 fix C6 established Story 2.2 as the canonical creator of `pipeline/hitl.py` and changed Stories 3.4 and 5.5 from "(create)" to "(modify)" in the files-to-create section. However, Story 5.5's technical context paragraph still reads: "Gate C is implemented by extending `pipeline/hitl.py` (which does not yet exist as a Phase 2 module -- it will be created here, or extend the existing `pipeline/review.py` pattern)." The files section correctly says "(modify)" but the body text contradicts it. A Ralph agent reading the body text first would be confused about whether to create or extend the file.

**Fix applied:** Updated Story 5.5's technical context and "Key files" section to correctly reference `pipeline/hitl.py` as created by Story 2.2 (Gate A) and extended by Story 3.4 (Gate B).

**Files modified:** `specs/epic-5/story-5.5-hitl-gate-c-generation-review.md`

### C2-4: Story 3.1 hardcodes `0.8^n` diversity penalty instead of using `settings.diversity_penalty_factor`

**Category:** Fix Cascades / AC Quality (Premortem 1 O1 identified this but only logged it)

Premortem 1 observation O1 noted that Story 1.3 defines `diversity_penalty_factor = 0.85` while Story 3.1 uses `0.8^n` in the formula description and AC6 test assertions. This was only logged as an observation, not fixed. However, this causes a concrete test failure: AC6 asserts `0.8^1 = 0.8`, `0.8^2 = 0.64`, `0.8^3 = 0.512`, but the implementation should use `settings.diversity_penalty_factor` (default `0.85`), producing `0.85^1 = 0.85`, `0.85^2 = 0.7225`, `0.85^3 = 0.614125`. An implementing agent following AC6 literally would hardcode 0.8, making the config field dead code.

**Fix applied:** Updated Story 3.1 formula description and AC6 to reference `settings.diversity_penalty_factor` (default 0.85). Updated AC6 expected values: `0.85^0 = 1.0`, `0.85^1 = 0.85`, `0.85^2 = 0.7225`, `0.85^3 = 0.614125`. Updated the corresponding test definition to use the corrected values.

**Files modified:** `specs/epic-3/story-3.1-keyword-scoring-engine.md`

---

## Warnings (fixed / skipped with reason)

### W2-1: `pytest-timeout` still not in pyproject.toml dev dependencies

**Category:** Technical Risks (carries forward from Premortem 1 O2)

Story 6.6 uses `pytest.mark.timeout(60)` but `pytest-timeout` is not in the `[project.optional-dependencies] dev` list in `pyproject.toml`. Without the plugin, the timeout marker is silently ignored and the test could hang indefinitely if skip-hitl mode has a regression.

**Skipped:** No spec file to fix -- this is a pyproject.toml concern. Story 6.6 does not list `pyproject.toml` in its files-to-modify. The implementing agent for Story 6.5 or 6.6 should add `"pytest-timeout>=2.1.0"` to dev dependencies. Low risk since the golden-run test (6.5) already validates the same pipeline without timeout markers.

### W2-2: Batch 5 has parallel modifications to `tests/unit/test_hitl.py`

**Category:** File Conflicts

Batch 5 contains stories 3.5, 4.4, 5.4, 5.5, 6.3. Stories 5.5 modifies `tests/unit/test_hitl.py` (adding Gate C tests). Story 3.5 also modifies `tests/unit/test_hitl.py` (adding Gate B fixture tests). Both run in parallel.

**Skipped:** The modifications touch different sections of the file (Story 3.5 adds Gate B integration tests, Story 5.5 adds Gate C tests). Git merge should handle this without conflicts since additions are in different locations.

### W2-3: Story 6.1 has 11 dependencies -- verbose but correct

**Category:** Dependency & Ordering (reaffirms Premortem 1 W3)

Story 6.1 lists 11 dependencies: `["2.1", "3.1", "3.3", "3.4", "4.1", "4.2", "4.4", "5.1", "5.3", "5.4", "5.5"]`. Many are transitively covered (e.g., 3.4 already depends on 3.1 and 3.3). The list is verbose but correct. Ralph handles transitive dependencies properly.

**Skipped:** Same reasoning as Premortem 1 W3.

### W2-4: Story 4.2 `depends_on` only lists `["4.1"]` -- transitive dependency on 1.2 is implicit

**Category:** Dependency & Ordering

Story 4.2 imports `CoverLetterJSON` from `pipeline/models/composition.py` (Story 1.2). However, its `depends_on` only lists `["4.1"]`. Story 4.1 depends on `["1.2", "3.3"]`, so 1.2 is transitively satisfied. No fix needed, but noting for awareness.

**Skipped:** Transitive dependency is correctly satisfied.

---

## Observations

### O2-1: Migration numbering is clean after Premortem 1 fixes

Existing migrations: 001-004 (Phase 1). Story 1.1 creates 005 (Phase 2 tables). No other story creates a migration. Premortem 1 fix C1 removed the duplicate 005 from Story 2.1. No gaps or collisions detected.

### O2-2: File ownership is clear after Premortem 1 fixes

After Premortem 1's C2, C6, and C7 fixes:
- `pipeline/models/analysis.py`: Story 1.2 creates, Story 2.1 imports. Clear.
- `pipeline/models/composition.py`: Story 1.2 creates, Stories 4.1 and 4.2 import. Clear.
- `pipeline/models/lint.py`: Story 1.2 creates, Story 5.1 imports. Clear (after C2-1 fix above).
- `pipeline/hitl.py`: Story 2.2 creates, Stories 3.4 and 5.5 modify. Clear.
- `pipeline/config.py`: Story 1.3 creates Phase 2 fields, Stories 5.1 and 5.3 add new fields. Clear (sequential batches).

### O2-3: `depends_on` arrays are all correct after Premortem 1 fixes

Verified every story's `depends_on` against its imports and file creation/modification requirements. All dependencies are satisfied either directly or transitively. No missing critical dependencies found.

### O2-4: Stories.txt execution order is coherent

Reading stories.txt top-to-bottom: batch 1 (schema, models, config) -> batch 2 (core modules: analyzer, retriever, run manager) -> batch 3 (secondary modules: HITL, endpoints, coverage, linter, templates, composer) -> batch 4 (CLI, gates, renderer, cover letter, citation, tests) -> batch 5 (repair, deliverer, Gate C, endpoints, tests) -> batch 6 (orchestrator, unit tests) -> batch 7 (CLI + e2e) -> batch 8 (golden run). A developer reading just the titles understands the build progression.

### O2-5: 30 stories for 4 modules is reasonable

The PRD defines 4 modules (C, D, E, F) plus cross-cutting infrastructure (migration, models, config, orchestrator, CLI, endpoints, tests). The breakdown: 3 foundational, 5 Module C, 5 Module D, 5 Module E, 6 Module F, 6 integration/testing. The coverage depth (separate stories for unit test suites) is intentional per the fail-closed philosophy. No redundancy detected.

### O2-6: Estimation labels are consistent

Stories touching 1-2 files: "small" (1.3, 2.3, 4.3, 6.6). Stories touching 3-4 files with moderate logic: "medium" (2.2, 2.4, 2.5, 3.2, 3.3, 3.5, 4.2, 4.4, 4.5, 5.3, 5.4, 5.5, 5.6, 6.2, 6.3, 6.4). Stories touching 4+ files with substantial logic: "large" (1.2, 2.1, 3.1, 4.1, 5.1, 6.1, 6.5). No sizing mismatches found.

### O2-7: Batch sizes are reasonable

Batch 1: 3 stories. Batch 2: 3 stories. Batch 3: 6 stories (largest, verified safe in Premortem 1 W2). Batch 4: 6 stories (spread across different modules). Batch 5: 5 stories. Batch 6: 3 stories. Batch 7: 2 stories. Batch 8: 2 stories. No batch exceeds 6 stories, and the larger batches have verified file-conflict safety.

### O2-8: `CoverLetterBody` naming inconsistency in Story 4.2 was both a model location and name issue

Story 1.2 defines `CoverLetterBodyParagraph` while Story 4.2 referenced `CoverLetterBody`. This was fixed in C2-2. The correct name is `CoverLetterBodyParagraph` throughout.

### O2-9: Story 5.2 creates `/templates/` as a new top-level directory (reaffirming Premortem 1 O3)

CLAUDE.md says "Do not create new top-level directories without explicit instruction." The PRD explicitly specifies `/templates/`. Reaffirming awareness.

---

## Summary

**13 issues found, 4 fixed (4 critical), 4 warnings skipped with reason, 9 observations logged.**

All four critical issues were cascading effects from Premortem 1 fixes:

1. **LintResult model duplication** (C2-1) -- Premortem 1's C2 fix cleaned up analysis and composition model duplication but missed lint models, leaving Story 5.1 still defining its own `LintResult`.
2. **Cover letter model location and naming** (C2-2) -- Premortem 1's C2 fix updated Story 4.1 (resume) but not Story 4.2 (cover letter), which still claimed models lived in `composer.py` and used the wrong class name `CoverLetterBody` instead of `CoverLetterBodyParagraph`.
3. **Stale hitl.py text** (C2-3) -- Premortem 1's C6 fix changed the files list from "(create)" to "(modify)" but did not update the technical context paragraph in Story 5.5.
4. **Diversity penalty hardcoded value** (C2-4) -- Premortem 1's O1 identified the 0.8 vs 0.85 mismatch but only logged it as an observation. The AC and test assertions still used the wrong value, guaranteeing either a test failure or dead config.

No new structural issues (dependency ordering, missing stories, batch conflicts) were found. The Premortem 1 fixes were effective at the structural level but left some inconsistent prose, one model duplication in the lint domain, and one uncorrected observation that was actually critical.

### Files Modified by This Premortem

| File | Change |
|------|--------|
| `specs/epic-5/story-5.1-deterministic-linter.md` | Removed LintResult dataclass redefinition; added import note from `pipeline.models.lint` (Story 1.2) |
| `specs/epic-4/story-4.2-cover-letter-composition.md` | Fixed model location from `composer.py` to `pipeline/models/composition.py`; fixed class name `CoverLetterBody` to `CoverLetterBodyParagraph`; updated files-to-create |
| `specs/epic-5/story-5.5-hitl-gate-c-generation-review.md` | Replaced stale "does not yet exist" text with correct provenance (created by 2.2, extended by 3.4) |
| `specs/epic-3/story-3.1-keyword-scoring-engine.md` | Replaced hardcoded `0.8^n` with `settings.diversity_penalty_factor^n` (default 0.85); updated AC6 expected values and test definitions |
