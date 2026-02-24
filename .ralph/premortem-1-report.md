# Premortem 1 Report -- Phase 4.5 Intelligence Writing

**Date:** 2026-02-24
**Scope:** Phase 4.5 Intelligence-Guided Career Writing -- 22 stories across 5 epics, 6 batches
**Source PRD:** tasks/prd-phase45-intelligence-writing.md
**Analyst:** Claude Opus 4.6

---

## Critical Issues (fixed)

### C1: Story 2.3 assumes `load_prompt()` auto-resolves `{{career_writing_principles}}` -- it does not

- **Category:** 3 (Acceptance Criteria Quality) / 5 (Technical Risks)
- **Affected:** story 2.3 (AC6), story 2.4 (AC8), story 3.1, story 3.2
- **Risk:** Story 2.3 AC6 says: "`load_prompt()` resolves this variable by reading the file contents." But `pipeline/llm.py` `load_prompt()` returns `(template, path, hash)` with frontmatter stripped; interpolation happens in `interpolate(template, variables)` which does simple `{{key}}` replacement using a caller-supplied dict. There is no magic auto-resolution of `{{career_writing_principles}}` from a reference file. Every caller (enricher, composer, quality gate) must manually load the principles file via `load_prompt('career_writing_principles_v1.md')` and include its content in the `variables` dict. No story documented this pattern.
- **Fix applied:** Updated story 2.3 AC6 to specify the caller-loads-and-passes pattern explicitly. Added an implementation note to story 2.4 clarifying the same.
- **Files modified:** `specs/epic-2/story-2.3-career-writing-principles.md`, `specs/epic-2/story-2.4-enricher-adversarial-review.md`

### C2: Story 1.3 AC9 is vague about which Settings fields to add to the frozen dataclass

- **Category:** 7 (Config/CLI Registration)
- **Affected:** story 1.3 (AC9)
- **Risk:** `Settings` is `@dataclass(frozen=True)` with `field(default_factory=lambda: _env(...))` pattern. Story 1.3 says "Add intelligence-related fields to Settings" but does not specify field names, env var names, or defaults. The implementing agent must guess. Additionally, 1.3 creates `pipeline/intelligence/config.py` for "stage-to-env-var mapping helpers" but AC9 says Settings should have `settings.scoring_provider` etc. That is 10 new fields (5 stages x 2 fields) with unspecified names and defaults.
- **Fix applied:** Updated story 1.3 AC9 to explicitly list all 10 field names, their env var names, and their defaults (all `"claude_subprocess"` / `"haiku"`).
- **Files modified:** `specs/epic-1/story-1.3-provider-registry-and-config.md`

### C3: Story 4.1 has incorrect dependency `depends_on: ["2.1"]`

- **Category:** 2 (Dependency & Ordering)
- **Affected:** story 4.1
- **Risk:** Story 4.1 creates `pipeline/models/quality.py` with pure Pydantic models (`BulletQualityScore`, `QualityGateResult`). It does not import from `pipeline/models/enrichment.py` (story 2.1) or any other Phase 4.5 module. The dependency is fictitious. In batch 3, this false dependency means 4.1 waits for 2.1 (batch 2) unnecessarily -- which is harmless since 2.1 finishes before batch 3 starts. But the dependency metadata is misleading for future readers.
- **Fix applied:** Changed `depends_on` from `["2.1"]` to `[]`.
- **Files modified:** `specs/epic-4/story-4.1-quality-gate-data-models.md`

### C4: Story 4.4 missing dependency on story 4.3 -- will fail if executed first in batch 5

- **Category:** 2 (Dependency & Ordering)
- **Affected:** story 4.4
- **Risk:** Story 4.4 (`depends_on: ["4.2"]`) tests the quality gate wiring from story 4.3 (LintResult extension, merged_pass method, pipeline integration). Both 4.3 and 4.4 are in batch 5. If Ralph executes 4.4 before 4.3 completes, the tests will fail because `LintResult` does not yet have quality fields, `merged_pass` does not exist, and the pipeline wiring is not in place. Story 4.4's "Gate logic tests" section explicitly tests `evaluate_quality` being called in the pipeline, which only happens after 4.3's wiring.
- **Fix applied:** Added `"4.3"` to story 4.4's `depends_on`: now `depends_on: ["4.2", "4.3"]`.
- **Files modified:** `specs/epic-4/story-4.4-quality-gate-unit-tests.md`

### C5: Story 5.1 batch endpoints do not specify how provider is obtained in background task context

- **Category:** 3 (Acceptance Criteria Quality) / 5 (Technical Risks)
- **Affected:** story 5.1 (AC7, AC8)
- **Risk:** Story 5.1 creates `POST /atoms/enrich` and `POST /atoms/score` as background tasks using `server/tasks.py`. The AC says "background worker iterates pending atoms, calls the enrichment pipeline" but does not specify how the `IntelligenceProvider` is obtained inside the background task (no request context, no dependency injection). The provider must come from the registry singleton via `get_registry().get_provider(stage)`.
- **Fix applied:** Added clarifying notes to AC7 and AC8 specifying that the background worker obtains its provider via `get_registry().get_provider(IntelligenceStage.enrichment)` / `get_registry().get_provider(IntelligenceStage.scoring)`.
- **Files modified:** `specs/epic-5/story-5.1-enrichment-scoring-api.md`

### C6: Story 5.2 e2e test mocking strategy is wrong -- patching subprocess in test process does not affect server subprocess

- **Category:** 6 (Test Coverage Gaps) / 5 (Technical Risks)
- **Affected:** story 5.2 (AC7, AC8)
- **Risk:** E2E tests spin up the FastAPI server as a separate subprocess. The batch enrich/score endpoints trigger background tasks that call `claude -p` through the provider layer. The spec says "Mock at the subprocess level (patch `subprocess.run` or use a test fixture)" but patching `subprocess.run` in the test process has zero effect on the server subprocess -- they are separate OS processes with separate memory spaces. The tests would make real `claude -p` calls (which fail in Ralph due to CLAUDECODE env var), causing every batch endpoint test to fail.
- **Fix applied:** Rewrote the mocking strategy to use environment variable configuration (`CARER_TEST_MODE=1` or equivalent) that causes the server to register a MockProvider at startup. The test process sets this env var before spawning the server subprocess.
- **Files modified:** `specs/epic-5/story-5.2-enrichment-api-e2e-tests.md`

### C7: Story 2.6 may recreate MockProvider defined by story 1.5 due to ambiguous location

- **Category:** 2 (Dependency & Ordering) / 3 (Acceptance Criteria Quality)
- **Affected:** story 2.6
- **Risk:** Story 1.5 says MockProvider lives in "tests/unit/conftest.py or a dedicated tests/unit/fixtures/mock_provider.py." Story 2.6 says it "should be defined in tests/unit/conftest.py (or a shared test fixtures module) if not already present from Story 1.x tests." The ambiguity means the story 2.6 implementer might create a duplicate MockProvider, leading to import conflicts or inconsistent test doubles across the test suite.
- **Fix applied:** Updated story 2.6 to explicitly state: "MockProvider is defined by Story 1.5 in `tests/unit/conftest.py`. This story reuses it; do not create a duplicate."
- **Files modified:** `specs/epic-2/story-2.6-scorer-enricher-unit-tests.md`

---

## Warnings (fixed / skipped)

### W1: Story 2.4 is large (3 files, 11 ACs, 2 substantial prompts) -- context window risk

- **Category:** 1 (Story Sizing)
- **Affected:** story 2.4
- **Risk:** Story 2.4 creates `pipeline/enricher.py` with 3 public functions, `prompts/enricher_v1.md` (career_writing_principles interpolation, transformation rules, output schema, before/after examples), and `prompts/enrichment_reviewer_v1.md` (violation type definitions, 5 check categories). The prompt files are content-heavy. This is close to the context window limit for a single Ralph story execution.
- **Likelihood:** Medium
- **Action:** Fixed. Added implementation note to story 2.4 specifying phased implementation order: module first with stub prompts, verify tests, then flesh out prompts.
- **Files modified:** `specs/epic-2/story-2.4-enricher-adversarial-review.md`

### W2: Story 1.2 duplicates subprocess invocation logic from `llm.py` with potentially different flags

- **Category:** 5 (Technical Risks)
- **Affected:** story 1.2
- **Risk:** `ClaudeSubprocessProvider.invoke()` calls `claude -p` directly via subprocess, duplicating the pattern from `llm.invoke()`. But `llm.invoke()` uses `--output-format json`, `--system-prompt`, `--tools ""`, `--no-session-persistence`. Story 1.2 does not specify which flags to use. If the adapter uses different flags, behavior will diverge.
- **Likelihood:** Medium
- **Action:** Skipped. The protocol deliberately returns raw `str` (not parsed dict), so the adapter intentionally does NOT use `--output-format json` envelope parsing. This is a valid design choice. The callers handle their own JSON parsing.

### W3: Story 3.3 adds `ScoredAtom.raw_text` field -- may conflict with frozen type

- **Category:** 5 (Technical Risks)
- **Affected:** story 3.3
- **Risk:** Story 3.3 adds a new optional field `raw_text` to `ScoredAtom` in `pipeline/hybrid_retriever.py`. The spec does not verify whether `ScoredAtom` is a frozen dataclass, NamedTuple, or regular class. If frozen, adding a field requires special handling.
- **Likelihood:** Low-Medium
- **Action:** Skipped. The implementing agent will read the actual type definition and handle accordingly.

### W4: Health checks in tests may accidentally call real `claude --version` during Ralph execution

- **Category:** 5 (Technical Risks)
- **Affected:** stories 4.2, 1.4, 1.5
- **Risk:** `ClaudeSubprocessProvider.health_check()` runs `claude --version`. During Ralph execution in Claude Code, the CLAUDECODE env var may cause `claude` CLI calls to behave unexpectedly. If any test or module init triggers an unmocked health check, it could fail.
- **Likelihood:** Medium
- **Action:** Skipped. All specs correctly state that tests mock health checks and subprocess calls. The risk is implementer oversight.

### W5: Story 4.3 modifies 4 files -- near upper bound of story sizing

- **Category:** 1 (Story Sizing)
- **Affected:** story 4.3
- **Risk:** Modifies `pipeline/generate.py`, `pipeline/models/lint.py`, `pipeline/linter.py`, `pipeline/hitl.py`. The `LintResult` extension requires careful Pydantic model surgery (model_validator with alias handling, adding optional fields without breaking the pass consistency validator).
- **Likelihood:** Low-Medium
- **Action:** Skipped. Changes to each file are localized. Achievable by an experienced implementer.

### W6: No story updates CLAUDE.md with Phase 4.5 commands and info

- **Category:** 4 (Missing Stories)
- **Affected:** overall project
- **Risk:** Phase 4.5 adds CLI commands (`intelligence-status`, `intelligence-test`, `score-atoms`, `enrich-atoms`), endpoints, env vars, and migration 015. CLAUDE.md should be updated. No story covers this.
- **Likelihood:** Low (does not block execution)
- **Action:** Skipped. Post-phase cleanup task. Not a Ralph execution blocker.

### W7: Story 5.2 e2e tests need a test-mode provider registration mechanism that no story creates

- **Category:** 4 (Missing Stories) / 6 (Test Coverage Gaps)
- **Affected:** story 5.2
- **Risk:** After fixing C6 above, the e2e tests need the server to register a MockProvider when `CARER_TEST_MODE=1` is set. This test fixture must be defined in the server startup path. No existing story creates this mechanism. Story 5.2 must create it inline, adding scope to that story.
- **Likelihood:** Medium
- **Action:** Skipped (noted in C6 fix). The story 5.2 implementer must create this mechanism as part of their test infrastructure work. This increases story 5.2's scope slightly but is manageable.

### W8: Story 5.3 could run earlier (batch 4 instead of batch 6) since it only depends on 1.4 (batch 3)

- **Category:** 2 (Dependency & Ordering)
- **Affected:** story 5.3
- **Risk:** Not a failure risk. Story 5.3 (intelligence API e2e tests) is placed in batch 6 but only depends on 1.4 (batch 3). This delays intelligence API validation by 3 batches.
- **Likelihood:** N/A (efficiency concern)
- **Action:** Skipped. Current placement keeps all e2e tests together in the final batch, which is a reasonable organizational choice.

---

## Observations

### O1: All stories correctly avoid referencing deferred scope

No spec references implementing HTTPAPIProvider, BrowserAutomationProvider, or provider comparison benchmarks. Story 2.1 mentions "provider_name and model_id columns are present for future use but no comparison workflow is built." Correctly scoped.

### O2: Migration 015 is correctly numbered

Migrations 001-014 exist in `db/migrations/`. Story 2.1 creates 015. No conflict.

### O3: `pipeline/intelligence/` package init is correctly chained through dependencies

Story 1.1 creates `pipeline/intelligence/__init__.py`. Stories 1.2 and 1.3 both create files inside the package and depend on 1.1. The dependency chain ensures the `__init__.py` exists before any submodule is created.

### O4: Story 1.2 `invoke()` returns raw string -- intentional divergence from `llm.invoke()` returning dict

This is documented in story 1.1: "invoke() returns raw str (not parsed dict). The caller is responsible for JSON parsing." The consuming modules (scorer 2.2, enricher 2.4, quality gate 4.2) must each parse JSON themselves. Consistent design choice.

### O5: CLI command naming follows existing conventions

Existing commands: `ingest-artifacts`, `review-atoms`, `atom-health`, `add-atom`, `edit-atom`, `retire-atom`. New commands: `intelligence-status`, `intelligence-test`, `score-atoms`, `enrich-atoms`. All follow the hyphenated-verb-noun pattern.

### O6: Stories 3.1 and 3.2 define prompt contracts that story 3.3 must implement

Stories 3.1/3.2 (batch 4) define v2 prompts referencing `{{enriched_atoms_json}}`. The shape of this payload is defined by story 3.3 (batch 5). The dependency flows from prompt (contract) to code (implementation), which is correct -- prompts define what they expect, code conforms.

### O7: Story 4.4 gate logic tests overlap with story 4.3 inline test definitions

Story 4.3 defines unit tests for wiring logic. Story 4.4 also defines "Gate logic tests" covering the same area. Minor duplication but not harmful -- 4.4 is the comprehensive test story.

### O8: Batch ordering within batches respects all `depends_on` constraints

Verified all 6 batches. Within-batch dependencies (e.g., 1.2 depends on 1.1 in batch 1) are correctly captured in `depends_on` metadata, allowing Ralph to sequence them.

### O9: Story 3.3 AC7 (backward compatibility with no enriched_atoms table) requires try/except on SQL access

The composer must catch `sqlite3.OperationalError: no such table: enriched_atoms` gracefully when migration 015 has not been applied. The AC is explicit about this requirement.

### O10: No `tqdm` dependency added for progress bars in story 2.5

Story 2.5 mentions "progress bar (tqdm or simple counter to stderr)." The "or simple counter" fallback makes tqdm optional. If chosen, pyproject.toml needs updating.

---

## Summary

**17 issues found, 8 fixed (7 critical + 1 warning), 9 skipped**

| ID | Category | Severity | Status | Description |
|----|----------|----------|--------|-------------|
| C1 | AC Quality / Technical | Critical | Fixed | `load_prompt()` does not auto-resolve `{{career_writing_principles}}` |
| C2 | Config/CLI | Critical | Fixed | Settings fields for intelligence config unspecified |
| C3 | Dependency | Critical | Fixed | Story 4.1 false dependency on 2.1 |
| C4 | Dependency | Critical | Fixed | Story 4.4 missing dependency on 4.3 |
| C5 | AC Quality | Critical | Fixed | Background task provider resolution unspecified |
| C6 | Test Coverage | Critical | Fixed | E2E subprocess mocking strategy incorrect |
| C7 | Dependency / AC | Critical | Fixed | MockProvider location ambiguous in 2.6 |
| W1 | Story Sizing | Warning | Fixed | Story 2.4 is large, added phased implementation note |
| W2 | Technical | Warning | Skipped | Subprocess flag divergence between adapter and llm.py |
| W3 | Technical | Warning | Skipped | ScoredAtom.raw_text may conflict with frozen type |
| W4 | Technical | Warning | Skipped | Health checks may hit real CLI in Ralph |
| W5 | Story Sizing | Warning | Skipped | Story 4.3 touches 4 files |
| W6 | Missing Story | Warning | Skipped | No CLAUDE.md update story |
| W7 | Missing Story | Warning | Skipped | No test-mode provider registration story |
| W8 | Dependency | Warning | Skipped | Story 5.3 could run earlier |

### Files Modified by This Premortem

| File | Change |
|------|--------|
| `specs/epic-2/story-2.3-career-writing-principles.md` | Rewrote AC6 to document caller-loads-and-passes pattern |
| `specs/epic-1/story-1.3-provider-registry-and-config.md` | Expanded AC9 with explicit field names, env vars, and defaults |
| `specs/epic-4/story-4.1-quality-gate-data-models.md` | Changed `depends_on` from `["2.1"]` to `[]` |
| `specs/epic-4/story-4.4-quality-gate-unit-tests.md` | Added `"4.3"` to `depends_on` |
| `specs/epic-5/story-5.1-enrichment-scoring-api.md` | Added provider resolution notes to AC7/AC8 |
| `specs/epic-5/story-5.2-enrichment-api-e2e-tests.md` | Rewrote LLM mocking strategy for e2e tests |
| `specs/epic-2/story-2.6-scorer-enricher-unit-tests.md` | Clarified MockProvider reuse from story 1.5 |
| `specs/epic-2/story-2.4-enricher-adversarial-review.md` | Added implementation note for phased approach and principles loading pattern |
