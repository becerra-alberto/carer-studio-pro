# Premortem 2 Report -- Phase 4.5 Intelligence Writing

**Date:** 2026-02-24
**Scope:** Phase 4.5 Intelligence-Guided Career Writing -- 22 stories across 5 epics, 6 batches
**Source PRD:** tasks/prd-phase45-intelligence-writing.md
**Analyst:** Claude Opus 4.6
**Context:** Post-fix verification of Premortem 1 changes (7 critical, 1 warning fixed)

---

## Critical Issues (fixed)

### C1: Story 5.3 response schema contradicts Story 1.4 -- field names do not match

- **Category:** 3 (Acceptance Criteria Quality)
- **Affected:** story 5.3 (AC3, test definition item 5), story 1.4 (AC7)
- **Risk:** Story 1.4 AC7 defines `GET /intelligence/providers` returning objects with `provider_type` (str) and `description` (str). Story 5.3 AC3 expects `name` (string) and `capabilities` (list of strings). These are completely different field names AND different types (`description: str` vs `capabilities: list[str]`). The e2e test would be written against the wrong schema, passing on wrong assertions or failing when the endpoint returns the correct shape.
- **Fix applied:** Updated Story 5.3 AC3 and test definition item 5 to use `provider_type` (string) and `description` (string), matching Story 1.4 AC7.
- **Files modified:** `specs/epic-5/story-5.3-intelligence-api-e2e-tests.md`

### C2: Story 3.3 adds `raw_text` to frozen `ScoredAtom` dataclass without acknowledging immutability

- **Category:** 5 (Technical Risks)
- **Affected:** story 3.3 (AC5, technical context for hybrid_retriever changes)
- **Risk:** `ScoredAtom` in `pipeline/retriever.py` is `@dataclass(frozen=True)`. Story 3.3 says: "Store original raw text in a new optional field `ScoredAtom.raw_text`" and "populate `ScoredAtom.text` with the enriched text." You cannot mutate fields on a frozen dataclass -- `atom.text = enriched_text` raises `FrozenInstanceError`. The implementing agent must (a) add the field to the class definition with a default, and (b) use `dataclasses.replace()` to create new instances. Additionally, the story fails to list `pipeline/retriever.py` in "Files to Create/Modify".
- **Fix applied:** Added implementation note to Story 3.3 specifying that `ScoredAtom` is frozen and must use `dataclasses.replace()`. Added `pipeline/retriever.py` to the files list.
- **Files modified:** `specs/epic-3/story-3.3-upgrade-composer-enriched-atoms.md`

### C3: Story 2.3 technical context contradicts its own AC6 fix from Premortem 1

- **Category:** 3 (Acceptance Criteria Quality) -- cascade from Premortem 1 fix C1
- **Affected:** story 2.3 (technical context, line 61)
- **Risk:** Premortem 1 correctly rewrote AC6 to document the caller-loads-and-passes pattern for `{{career_writing_principles}}`. However, the Technical Context section still says: "`load_prompt()` resolves this variable by reading the file contents." This directly contradicts the fixed AC6 and could mislead the implementer into thinking auto-resolution is real, since technical context is typically read first.
- **Fix applied:** Updated the Technical Context bullet to match the corrected AC6 pattern: "each caller loads this file via `load_prompt('career_writing_principles_v1.md')` and passes the content in the `variables` dict to `interpolate()`."
- **Files modified:** `specs/epic-2/story-2.3-career-writing-principles.md`

### C4: Story 5.3 health check calls will fail in Ralph -- same subprocess cross-process mocking gap as C6 from Premortem 1

- **Category:** 5 (Technical Risks) / 6 (Test Coverage Gaps) -- cascade from Premortem 1 fix C6
- **Affected:** story 5.3 (mocking strategy)
- **Risk:** Story 5.3 runs e2e tests against a server subprocess. `GET /intelligence/status` runs live health checks that invoke `claude --version` via subprocess (Story 1.2 AC6). The mocking strategy said "Check the implementation from Story 1.4 to determine if this is needed" -- this is the same cross-process subprocess mocking gap that Premortem 1 identified in C6 for Story 5.2. In Ralph execution context (CLAUDECODE env var set), `claude --version` may fail or behave unexpectedly. Story 5.3 must use the `CARER_TEST_MODE=1` MockProvider mechanism created by Story 5.2.
- **Fix applied:** Rewrote the mocking strategy to explicitly reference the `CARER_TEST_MODE=1` mechanism from Story 5.2. Added `"5.2"` to Story 5.3's `depends_on` to make the infrastructure dependency explicit. Added intra-batch dependency note in stories.txt.
- **Files modified:** `specs/epic-5/story-5.3-intelligence-api-e2e-tests.md`, `.ralph/stories.txt`

---

## Warnings (fixed / skipped)

### W1: Story 3.3 does not specify the caller-loads-and-passes pattern for career_writing_principles (FIXED)

- **Category:** 3 (Acceptance Criteria Quality) -- cascade from Premortem 1 fix C1
- **Affected:** story 3.3 (technical context, line 34)
- **Risk:** Story 3.3 says "also interpolate `{{career_writing_principles}}` (loaded from a principles file or config -- defined in Story 2.3)" which is vague about HOW to load it. Given that Premortem 1 went to significant effort to clarify the caller-loads-and-passes pattern (C1), Story 3.3 should be explicit about this same pattern.
- **Likelihood:** Medium
- **Action:** Fixed. Updated Story 3.3 to reference the explicit `load_prompt('career_writing_principles_v1.md')` + `interpolate()` pattern.
- **Files modified:** `specs/epic-3/story-3.3-upgrade-composer-enriched-atoms.md`

### W2: Batch 5 has two intra-batch dependency pairs that Ralph must sequence (FIXED)

- **Category:** 2 (Dependency & Ordering) -- cascade from Premortem 1 fix C4
- **Affected:** stories 4.3/4.4, stories 3.3/3.4 in batch 5
- **Risk:** Batch 5 has five stories. Two dependency pairs exist within the batch: 4.4 depends on 4.3 (added by Premortem 1), and 3.4 depends on 3.3 (pre-existing). If Ralph processes batch 5 stories in parallel without respecting intra-batch dependencies, 3.4 and 4.4 will fail. Ralph must topologically sort within each batch.
- **Likelihood:** Medium (depends on Ralph's batch execution strategy)
- **Action:** Fixed. Added explicit comments in stories.txt documenting the intra-batch dependencies so Ralph's execution engine can handle them.
- **Files modified:** `.ralph/stories.txt`

### W3: Story 4.1 has no dependencies but is in batch 3 -- could run in batch 1 (SKIPPED)

- **Category:** 2 (Dependency & Ordering)
- **Affected:** story 4.1
- **Risk:** Premortem 1 correctly removed the false dependency on 2.1, making `depends_on: []`. This means 4.1 (Quality Gate Data Models) could theoretically run in batch 1 alongside 1.1. However, 4.1 creates Pydantic models in `pipeline/models/quality.py` which are consumed by 4.2 (batch 4). Moving 4.1 earlier would not break anything, but it would be an isolated module created 3 batches before anything uses it.
- **Likelihood:** N/A (efficiency concern, not a failure risk)
- **Action:** Skipped. Current placement keeps it contextually grouped with other quality gate stories. No risk of failure.

### W4: Story 3.3 references `ScoredAtom.text` which does not exist -- actual field is `text_canonical` (SKIPPED)

- **Category:** 3 (Acceptance Criteria Quality)
- **Affected:** story 3.3 (AC5, technical context)
- **Risk:** Multiple ACs reference `ScoredAtom.text` but the actual field name is `text_canonical`. The implementer will discover this when reading the code, but the spec is misleading. The design choice of whether to rename `text_canonical` to `text` (breaking change for other consumers) or keep both and use `text_canonical` as the raw field is left to the implementer.
- **Likelihood:** Low (implementer will read the actual class)
- **Action:** Skipped. The implementation note added for C2 alerts the implementer to read the frozen dataclass carefully, which will surface this naming discrepancy.

### W5: Pre-existing duplicate fields in `ScoredAtom` -- `strength_score` and `semantic_similarity_score` each appear twice (SKIPPED)

- **Category:** 5 (Technical Risks)
- **Affected:** `pipeline/retriever.py` lines 50-54 (pre-existing bug), story 3.3
- **Risk:** `ScoredAtom` has `strength_score` defined at line 50 and again at line 53; `semantic_similarity_score` at line 51 and again at line 54. Python dataclasses silently use the last definition. While this doesn't cause a crash, Story 3.3 modifies this class by adding `raw_text` -- the implementer should clean up the duplicates while they're in the file.
- **Likelihood:** Low (pre-existing, not introduced by Phase 4.5)
- **Action:** Skipped. Not a Phase 4.5 issue. Noted for implementer awareness.

### W6: Story 2.5 `--provider` override creates a provider directly, bypassing health check fallback (SKIPPED)

- **Category:** 5 (Technical Risks)
- **Affected:** story 2.5 (AC9)
- **Risk:** The story says "--provider overrides the registry lookup... the CLI creates the named provider directly instead of going through the registry." Direct provider creation bypasses the health check fallback logic in the registry (Story 1.3 AC7). If the user specifies a broken provider via --provider, the command will fail with an unhandled error instead of falling back gracefully.
- **Likelihood:** Low (explicit override implies user intent)
- **Action:** Skipped. This is acceptable behavior -- an explicit override should fail loudly, not silently fall back.

---

## Observations

### O1: Estimation labels are consistent with scope

Verified all 22 stories. Size distribution: 4 small (1.1, 2.1, 2.3, 2.5), 14 medium, 2 large (2.4, 4.2). Stories touching 4+ files (3.3 with 4 files, 4.3 with 4 files) are labeled medium, not small -- appropriate given the changes are localized within each file. The two large stories each create 3 files including 2 substantial prompts. No mislabeled stories found.

### O2: Story count (22) is reasonable for 4 modules

Phase 4.5 covers modules P (Atom Scoring & Enrichment), Q (Intelligent Composition), R (Deep Quality Gate), and S (Intelligence Provider Framework). At ~5.5 stories per module, this is within typical range. Previous phases: Phase 1 had 36 stories for 2 modules (18/module), Phase 4 had ~29 stories for 3 modules (~10/module). 5.5/module is lean but achievable given the modular architecture.

### O3: Build progression is narratively coherent from titles alone

Reading batch titles in order:
1. **Protocol + adapter** (foundation) -- IntelligenceProvider, ClaudeSubprocessProvider
2. **Registry + config + principles + migration** (wiring + reference data) -- ProviderRegistry, Settings, career_writing_principles, enriched_atoms table
3. **CLI/API + tests + scorer + enricher + quality models** (core features) -- intelligence-status, MockProvider, atom_scorer, enricher, BulletQualityScore
4. **CLI + tests + prompts + evaluator** (user-facing + quality logic) -- score-atoms, enrich-atoms, resume_composer_v2, quality_evaluator
5. **Composer upgrade + quality wiring + API + tests** (integration) -- enriched atom fallback, quality gate pipeline, API endpoints
6. **E2E tests** (validation) -- enrichment API e2e, intelligence API e2e

This follows a clear bottom-up build: abstractions -> implementations -> wiring -> testing.

### O4: No story creates the `CARER_TEST_MODE` mechanism explicitly

Story 5.2 (Premortem 1 fix C6) specifies that the server should register a MockProvider when `CARER_TEST_MODE=1` is set. Story 5.3 now depends on the same mechanism. However, no story is specifically dedicated to creating this mechanism -- it's embedded as infrastructure work within 5.2. This is noted as a scope addition to 5.2 (acknowledged in Premortem 1 W7) but should not block execution.

### O5: All stories correctly mock LLM calls

Every story that tests LLM-backed functionality (1.5, 2.2, 2.4, 2.6, 3.4, 4.2, 4.4, 5.1, 5.2, 5.3) specifies MockProvider or subprocess mocking. No story inadvertently makes real `claude -p` calls in tests.

### O6: Deferred scope remains correctly excluded

No story references HTTPAPIProvider, BrowserAutomationProvider, or provider comparison benchmarks. The only forward reference is Story 2.1's note about `provider_name` and `model_id` columns being present for future use.

### O7: Quality gate prompt (4.2) does not use `{{career_writing_principles}}`

Story 4.2's quality evaluator prompt uses `{{resume_json}}`, `{{cover_letter_json}}`, `{{analysis_json}}`, and `{{enriched_atoms_json}}` but does NOT use `{{career_writing_principles}}`. This is a deliberate design choice -- the quality gate evaluates writing quality using its own rubric embedded in the prompt, not the shared principles document. This avoids a circular dependency where the quality gate would grade against the same rules that guided the composition.

### O8: Story 1.4 Pydantic response models may duplicate Story 1.1 models

Story 1.4 lists `server/models.py` as "modify" with note "Add Pydantic response models for intelligence endpoints if not already covered by Story 1.1 models." Story 1.1 creates `pipeline/models/intelligence.py` with `ProviderStatusResponse` and `StageConfigResponse`. Story 1.4's server may need to import from there or create separate server-side models. The "if not already covered" phrasing handles this correctly -- the implementer will check.

---

## Cascade Analysis

### Premortem 1 Fix C1 (career_writing_principles interpolation pattern) -- CASCADED

The fix to Story 2.3 AC6 was correct but incomplete. The Technical Context section of the same story still contained the old incorrect statement (fixed here as C3). Additionally, Story 3.3 referenced the principles loading vaguely without specifying the caller-loads-and-passes pattern (fixed here as W1). The C1 fix in Premortem 1 should have audited ALL references to `{{career_writing_principles}}` across all stories, not just the primary AC.

**Stories affected by cascade:** 2.3 (technical context), 3.3 (technical context)
**Stories NOT affected:** 3.1, 3.2 (prompt-only stories that just include the variable; the loading pattern is the composer's responsibility in 3.3), 2.4 (already had implementation note added by Premortem 1)

### Premortem 1 Fix C3 (4.1 dependency removal) -- NO CASCADE

Removing `depends_on: ["2.1"]` from Story 4.1 to `[]` is safe. Story 4.1 creates `pipeline/models/quality.py` with pure Pydantic models. It imports nothing from Phase 4.5 modules. The story remains in batch 3 (which is where it was before), so execution timing is unchanged. It COULD move to batch 1, but there is no benefit and it would add cognitive load to batch 1 (which is focused on provider protocol).

### Premortem 1 Fix C4 (4.4 depends_on 4.3) -- CASCADED (minor)

Adding `"4.3"` to 4.4's depends_on created an intra-batch dependency within batch 5. Both stories were already in batch 5 and this fix did not move either story to a different batch. However, Ralph's batch execution engine must now handle within-batch ordering for batch 5 (two pairs: 3.3->3.4 and 4.3->4.4). This is documented in stories.txt (fixed here as W2).

### Premortem 1 Fix C6 (e2e mock strategy) -- CASCADED

The CARER_TEST_MODE mock provider strategy introduced for Story 5.2 also affects Story 5.3 (intelligence API e2e tests), which has the same cross-process subprocess mocking gap for health checks. Fixed here as C4 by aligning 5.3's mocking strategy with 5.2's and adding the dependency.

### Premortem 1 Fixes C2, C5, C7 -- NO CASCADE

These fixes were localized and self-contained:
- C2 (Settings fields): added 10 explicit field names. No other story was affected since they consume Settings indirectly through the registry.
- C5 (background task provider resolution): localized to 5.1's ACs. No other story invokes background tasks.
- C7 (MockProvider location): localized to 2.6. Story 1.5 defines it; other test stories already depend on 1.5 transitively.

---

## Summary

**10 issues found, 6 fixed (4 critical + 2 warnings), 4 skipped**

| ID | Category | Severity | Status | Description |
|----|----------|----------|--------|-------------|
| C1 | AC Quality | Critical | Fixed | Story 5.3 response schema contradicts Story 1.4 (name/capabilities vs provider_type/description) |
| C2 | Technical | Critical | Fixed | Story 3.3 adds raw_text to frozen ScoredAtom without acknowledging immutability |
| C3 | AC Quality (cascade) | Critical | Fixed | Story 2.3 technical context still says load_prompt() auto-resolves, contradicting fixed AC6 |
| C4 | Technical (cascade) | Critical | Fixed | Story 5.3 health checks will fail in Ralph -- same cross-process gap as Premortem 1 C6 |
| W1 | AC Quality (cascade) | Warning | Fixed | Story 3.3 vague about career_writing_principles loading pattern |
| W2 | Dependency (cascade) | Warning | Fixed | Batch 5 has two intra-batch dependency pairs requiring sequencing |
| W3 | Dependency | Warning | Skipped | Story 4.1 could run in batch 1 but is in batch 3 (harmless) |
| W4 | AC Quality | Warning | Skipped | Story 3.3 references ScoredAtom.text but actual field is text_canonical |
| W5 | Technical | Warning | Skipped | Pre-existing duplicate fields in ScoredAtom (not Phase 4.5 issue) |
| W6 | Technical | Warning | Skipped | Provider override in 2.5 bypasses health check fallback (acceptable) |

### Cascading Fix Verification

| Premortem 1 Fix | Cascade Result |
|-----------------|----------------|
| C1 (career_writing_principles pattern) | **Cascaded** -- tech context in 2.3 still wrong, 3.3 vague. Fixed as C3 + W1. |
| C2 (Settings fields) | No cascade. |
| C3 (4.1 dependency removal) | No cascade. |
| C4 (4.4 depends_on 4.3) | **Cascaded (minor)** -- intra-batch sequencing needed. Fixed as W2. |
| C5 (background task provider resolution) | No cascade. |
| C6 (e2e mock strategy) | **Cascaded** -- 5.3 has same gap for health checks. Fixed as C4. |
| C7 (MockProvider location) | No cascade. |

### Files Modified by This Premortem

| File | Change |
|------|--------|
| `specs/epic-5/story-5.3-intelligence-api-e2e-tests.md` | Fixed response schema (provider_type/description), mocking strategy (CARER_TEST_MODE), added depends_on 5.2 |
| `specs/epic-3/story-3.3-upgrade-composer-enriched-atoms.md` | Added frozen dataclass implementation note, added retriever.py to files list, clarified principles loading pattern |
| `specs/epic-2/story-2.3-career-writing-principles.md` | Fixed technical context to match corrected AC6 (caller-loads-and-passes) |
| `.ralph/stories.txt` | Added intra-batch dependency comments for batches 5 and 6 |
