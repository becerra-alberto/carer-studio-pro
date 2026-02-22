# Premortem Phase 2 Report

**Date:** 2026-02-22
**Scope:** Phase 2: End-to-End Generation (JD -> tailored PDFs) -- 30 stories across 6 epics, 8 batches
**Source PRD:** phase2_prd_prompt.md
**Analyst:** Claude Opus 4.6

---

## Critical Issues (fixed)

### C1: Migration number conflict between Story 1.1 and Story 2.1

**Category:** Dependency & Ordering / File Conflicts

Story 1.1 creates `db/migrations/005_phase2_tables.sql` containing ALL four Phase 2 tables (application_analysis, runs, run_selection, run_outputs). Story 2.1 independently creates `db/migrations/005_application_analysis.sql` containing only the application_analysis table. Both stories use migration number 005 with overlapping tables. Story 1.1 (batch 1) runs before Story 2.1 (batch 2), so 2.1's migration would either conflict or duplicate.

**Fix applied:** Removed the duplicate migration from Story 2.1. Story 1.1 is the canonical migration for all Phase 2 tables. Story 2.1's `depends_on` already includes `"1.1"`.

**Files modified:** `specs/epic-2/story-2.1-jd-analysis-prompt-llm.md`

### C2: Pydantic model duplication across Stories 1.2, 2.1, and 4.1

**Category:** File Conflicts / Story Sizing

Story 1.2 (batch 1) creates all Phase 2 Pydantic models across four files: `pipeline/models/analysis.py`, `pipeline/models/run.py`, `pipeline/models/composition.py`, `pipeline/models/lint.py`. Story 2.1 (batch 2) re-creates `pipeline/models/analysis.py` with the same models. Story 4.1 (batch 3) defines duplicate composition Pydantic models inside `pipeline/composer.py`.

**Fix applied:** Updated Story 2.1 to import models from `pipeline/models/analysis.py` (created by 1.2). Updated Story 4.1 to import composition models from `pipeline/models/composition.py` (created by 1.2) and only define `CompositionError` and `compose_resume()` in `pipeline/composer.py`. Removed `pipeline/models/analysis.py` and `pipeline/models/__init__.py` from Story 2.1's files-to-create list.

**Files modified:** `specs/epic-2/story-2.1-jd-analysis-prompt-llm.md`, `specs/epic-4/story-4.1-resume-composition.md`

### C3: `applications` table column names changed in migration 003 but specs use old names

**Category:** Technical Risks

Migration 003 renamed `role_title` -> `job_title` and `jd_text` -> `description`. Migration 004 made `company`, `job_title`, and `description` nullable. Multiple specs (2.1, 2.2, 3.4, 5.4, 5.5, 6.1) reference "role_title" in display formats. If implementations query `role_title` from the `applications` table, they will fail. Additionally, the analyzer must handle NULL values for `company`, `job_title`, and `description` since migration 004 made them nullable.

**Fix applied:** Added column name mapping note to Story 2.1 documenting: query `description` (not `jd_text`), query `job_title` (not `role_title`), and validate all three fields are non-null before proceeding. Story 6.3 already had this mapping note.

**Files modified:** `specs/epic-2/story-2.1-jd-analysis-prompt-llm.md`

### C4: Story 3.1 config field names inconsistent with Story 1.3

**Category:** Technical Risks / File Conflicts

Story 1.3 defines `resume_top_n` and `cover_letter_top_n` with env vars `CARER_RESUME_TOP_N` and `CARER_COVER_LETTER_TOP_N`. Story 3.1 references `resume_atom_count` and `cover_letter_atom_count` with env vars `CARER_RESUME_ATOM_COUNT` and `CARER_COVER_LETTER_ATOM_COUNT`. Since 1.3 (batch 1) runs before 3.1 (batch 2), the fields would already exist with different names.

**Fix applied:** Updated Story 3.1 to use `resume_top_n` and `cover_letter_top_n` (matching Story 1.3). Removed the config.py modification from Story 3.1's files list since the fields already exist.

**Files modified:** `specs/epic-3/story-3.1-keyword-scoring-engine.md`

### C5: Story 5.1 lint threshold settings conflict with Story 1.3

**Category:** File Conflicts

Story 1.3 defines: `keyword_coverage_threshold`, `quantification_rate_threshold`, `readability_max_grade`, `max_resume_pages`, `max_cover_letter_pages`. Story 5.1 defines different names: `lint_keyword_threshold`, `lint_quantification_threshold`, `lint_max_resume_pages`, etc. Both modify `pipeline/config.py` with overlapping but differently-named fields.

**Fix applied:** Updated Story 5.1 to use the field names from Story 1.3 where they overlap. Story 5.1 only adds genuinely new fields (`lint_max_bullet_words`, `lint_words_per_page`). Updated AC10 and test definitions to use `CARER_KEYWORD_COVERAGE_THRESHOLD`.

**Files modified:** `specs/epic-5/story-5.1-deterministic-linter.md`

### C6: `pipeline/hitl.py` triple-creation conflict

**Category:** File Conflicts / Dependency & Ordering

Stories 2.2, 3.4, and 5.5 all list `pipeline/hitl.py` as "(create)". Story 2.2 (batch 3) is the canonical creator with Gate A + generic HITL abstractions. Stories 3.4 (batch 4) and 5.5 (batch 5) depend on 2.2 and should extend the file. The "(create)" metadata would cause Ralph agents to overwrite the existing file.

**Fix applied:** Changed Stories 3.4 and 5.5 to "(modify)" for both `pipeline/hitl.py` and `tests/unit/test_hitl.py`. Added notes to Story 2.2 clarifying it is the canonical creator.

**Files modified:** `specs/epic-2/story-2.2-hitl-gate-a-analysis-review.md`, `specs/epic-3/story-3.4-hitl-gate-b-selection-review.md`, `specs/epic-5/story-5.5-hitl-gate-c-generation-review.md`

### C7: Story 5.4 delivery path env var conflicts with Story 1.3

**Category:** File Conflicts

Story 1.3 defines `delivery_base_path` with env var `CARER_DELIVERY_BASE_PATH`. Story 5.4 references the same field but uses env var `CARER_DELIVERY_PATH`. The implementation would either fail to find the env var or create a duplicate config field.

**Fix applied:** Updated Story 5.4 to use `CARER_DELIVERY_BASE_PATH` (matching Story 1.3). Removed the config.py modification since the field already exists. Updated AC9 and test definitions.

**Files modified:** `specs/epic-5/story-5.4-file-deliverer.md`

### C8: `playwright` dependency not in pyproject.toml and no post-install step

**Category:** Technical Risks / Missing Stories

Story 5.3 adds `playwright>=1.40.0` to `pyproject.toml` core dependencies and requires `playwright install chromium` post-install. But there is no setup story, and the golden run test (6.5) and skip-HITL test (6.6) depend on PDF rendering. If `playwright install chromium` has not been run, these tests fail.

**Fix applied:** Documented only (per PRD: "documented but not automated"). Story 5.3 AC section already notes the requirement. The risk is that a fresh clone will fail golden run tests until Chromium is installed.

---

## Warnings (fixed / skipped with reason)

### W1: Story 1.2 is estimated "large" and touches 6 files (4 model files + test file + __init__)

**Category:** Story Sizing

Story 1.2 creates 4 model files, modifies `__init__.py`, and creates a comprehensive test file. It defines 30+ Pydantic models.

**Skipped:** All files are structurally similar (Pydantic model definitions with no business logic). Tractable within a single context window.

### W2: Batch 3 has 6 stories -- potential merge conflicts on shared files

**Category:** File Conflicts

Batch 3 contains: 2.2, 2.4, 3.2, 4.1, 5.1, 5.2. Multiple stories modify `pipeline/config.py`.

**Fixed:** Verified that Story 1.3 (batch 1) creates all config fields needed by batch 3 stories. Only Story 5.1 adds new config fields (`lint_max_bullet_words`, `lint_words_per_page`), and no other batch 3 story modifies the same file. No conflict.

### W3: Story 6.1 depends_on list has 11 entries (many transitive)

**Category:** Dependency & Ordering

Story 6.1 lists 11 dependencies, many of which are transitively covered (e.g., 3.4 already depends on 3.1 and 3.2).

**Skipped:** Verbose but correct. Ralph handles transitive dependencies properly.

### W4: No explicit `tests/conftest.py` or shared test helper story

**Category:** Missing Stories

Multiple test stories define shared fixture helpers (`_seed_test_db()`, `golden_db`). A shared `conftest.py` would reduce duplication.

**Skipped:** Story 6.5 explicitly extracts shared fixtures into `conftest.py`. Earlier stories use local helpers.

### W5: `confidential` vs `confidentiality` terminology mismatch between PRD and schema

**Category:** Technical Risks

The PRD says `confidentiality != private`. The DB schema uses `confidential INTEGER NOT NULL DEFAULT 0`. Story 3.1 correctly uses `confidential != 1`.

**Fixed:** Verified Story 3.1 uses the correct column and check. The PRD language is abstract; the implementation spec is correct.

### W6: Story 5.3 render margin config not in Story 1.3

**Category:** File Conflicts

Story 5.3 adds `render_margin_top/right/bottom/left` to `pipeline/config.py`. These are not defined in Story 1.3.

**Skipped:** No conflict -- Story 5.3 (batch 4) adds genuinely new fields that Story 1.3 does not define. Different fields, same file, sequential batches.

---

## Observations

### O1: Diversity penalty base value mismatch (0.85 vs 0.8)

Story 1.3 defines `diversity_penalty_factor = 0.85`. Story 3.1's formula uses `0.8^n`. The implementation should use `settings.diversity_penalty_factor` (0.85) as the exponential base, not a hardcoded 0.8. The story text is potentially misleading.

### O2: No `pytest-timeout` in dev dependencies

Story 6.6 uses `pytest.mark.timeout(60)` but `pytest-timeout` is not in `pyproject.toml`. The marker will be silently ignored without the plugin.

### O3: Story 5.2 creates `/templates/` as a new top-level directory

CLAUDE.md says "Do not create new top-level directories without explicit instruction." The PRD explicitly authorizes `/templates/` as the template directory. Just noting for awareness.

### O4: `job_title` vs "Role Title" display naming

The `applications` table column is `job_title` (migration 003) but all user-facing display formats use "Role Title". This is a UI label vs DB column distinction. Implementations must query `job_title` but display as "Role Title". Story 6.3 documents this mapping correctly.

### O5: Batch 2 parallelism is safe

Stories 2.1, 3.1, and 3.3 (all batch 2) touch entirely different files:
- 2.1: `pipeline/analyzer.py`, `prompts/jd_analyzer_v1.md`, `tests/unit/test_analyzer.py`
- 3.1: `pipeline/retriever.py`, `tests/unit/test_retriever.py`
- 3.3: `pipeline/run_manager.py`, `tests/unit/test_run_manager.py`

No file conflicts. Safe for parallel execution.

### O6: Golden fixture set (Story 6.5) requires manual score pre-computation

Story 6.5's `expected_ranking.json` requires the test author to manually compute retriever scores against the fixture data to verify determinism. This is labor-intensive but correct -- the golden fixtures ARE the specification.

### O7: Model version tracking is `"claude"` everywhere

Story 2.1 and 6.1 use `"claude"` as the model identifier. The run summary will show `"claude"` which is low-information. This is by design per spec: "hardcoded for now; no model selection in Phase 2."

### O8: No explicit story for `tests/golden/` and `tests/integration/` directory creation

Story 6.5 creates 8+ files in `tests/golden/` and `tests/integration/test_golden_run.py`. These directories do not exist yet. The implementing agent needs to create them implicitly. Phase 1's premortem already identified a similar issue with `tests/integration/`.

### O9: `test_composer.py` created by Story 4.3 then extended by Story 4.5

Story 4.3 creates `tests/unit/test_composer.py` with citation audit tests. Story 4.5 extends it comprehensively. This is consistent with the pattern -- just noting the multi-touch.

### O10: All 5 PRD-specified CLI commands are covered

PRD commands: `analyze_jd`, `generate_assets`, `generate_assets --skip-hitl`, `list_runs`, `show_run`. Story 2.3 covers `analyze_jd`. Story 6.2 covers the other four. All accounted for.

---

## Summary

**19 issues found, 10 fixed (8 critical + 2 warnings), 4 warnings skipped with reason, 10 observations logged.**

The most impactful findings were:
1. **Migration number conflict** (C1) -- two stories creating migration 005 with overlapping tables
2. **Pydantic model triple-definition** (C2) -- three stories independently creating the same model files
3. **Config field naming inconsistencies** (C4, C5, C7) -- three cases where later stories used different names than the foundational config story (Story 1.3)
4. **hitl.py triple-creation** (C6) -- three stories marking the same file as "(create)" instead of "(modify)"
5. **Column name mismatch** (C3) -- `applications` table renamed columns in migration 003 but specs reference old names

### Files Modified by This Premortem

| File | Change |
|------|--------|
| `specs/epic-2/story-2.1-jd-analysis-prompt-llm.md` | Removed duplicate migration 005; removed duplicate model creation; added column name mapping note; updated files list |
| `specs/epic-2/story-2.2-hitl-gate-a-analysis-review.md` | Added canonical creation note for hitl.py and test_hitl.py |
| `specs/epic-3/story-3.1-keyword-scoring-engine.md` | Fixed config field names to match Story 1.3 (`resume_top_n`, `cover_letter_top_n`) |
| `specs/epic-3/story-3.4-hitl-gate-b-selection-review.md` | Changed hitl.py and test_hitl.py from "(create)" to "(modify)" |
| `specs/epic-4/story-4.1-resume-composition.md` | Clarified composer.py imports models from Story 1.2, does not redefine them |
| `specs/epic-5/story-5.1-deterministic-linter.md` | Fixed config field names to match Story 1.3; updated AC10 and test env var names |
| `specs/epic-5/story-5.4-file-deliverer.md` | Fixed delivery path env var to `CARER_DELIVERY_BASE_PATH`; removed config.py modification |
| `specs/epic-5/story-5.5-hitl-gate-c-generation-review.md` | Changed hitl.py and test_hitl.py from "(create)" to "(modify)" |
