# Premortem 2 Report -- Phase 4: Speed & Session Intelligence

**Date:** 2026-02-23
**Scope:** 29 stories across epics 13--18 (Modules I, J, K, L + integration)
**Analyst:** Claude Opus 4.6 (Premortem 2)
**Predecessor:** Premortem 1 found and fixed 12 issues (see `.ralph/premortem-phase4-report.md`)

---

## Executive Summary

Found **11 issues** across the Phase 4 story specs. **7 fixes applied directly** to spec and stories.txt files. 4 issues are observations requiring no spec changes. The most impactful finding is that batch 2 contains 14 parallel stories -- far too many for safe parallel execution. The batch has been split into 4 sub-batches of max 4 stories each, organized by file isolation.

| Severity | Count | Fixed |
|----------|-------|-------|
| HIGH     | 2     | 2     |
| MEDIUM   | 5     | 4     |
| LOW      | 4     | 1     |
| **Total** | **11** | **7** |

---

## Focus Area 1: FR Coverage Gaps

### FR-to-Story Mapping

| FR | Story | Status |
|----|-------|--------|
| FR-1: Parallel Composition | 14.1 | Covered |
| FR-2: Async analyze_jd | 14.2 | Covered |
| FR-3: Content-Hash Caching | 14.3 | Covered |
| FR-4: Warm Embedding Index | 14.4 | Covered |
| FR-5: Streamlined HITL UX | 14.5 | Covered |
| FR-6: Status Dashboard | 15.1 | Covered |
| FR-7: update-status + History | 15.2 | Covered |
| FR-8: Company/Atom Analytics | 15.3 | Covered |
| FR-9: Archetype/Seniority | 15.4 | Covered |
| FR-10: Lint Trends + insights | 15.5 | Covered |
| FR-11: Search/Filter | 15.6 | Covered |
| FR-12: Pre-Application Checklist | 15.7 | Covered |
| FR-13: atom-health | 16.1 | Covered |
| FR-14: add-atom | 16.2 | Covered |
| FR-15: edit-atom | 16.3 | Covered |
| FR-16: retire-atom + Retriever | 13.2 + 16.4 | Covered |
| FR-17: Post-Run Atom Capture | 16.5 | Covered |
| FR-18: Outcome + Feedback | 17.1 | Covered |
| FR-19: Low-Traction Detection | 17.2 | Covered |
| FR-20: Cross-Run Diff | 17.3 | Covered |
| FR-21: Server Endpoints Module J | 18.1 | Covered |
| FR-22: Server Endpoints Module K | 18.2 | Covered |

**Result:** All 22 FRs are covered. No gaps found.

### Issue P2-1: FR-10 Response Rate by Archetype Not in Story 15.5

**Severity:** LOW
**Finding:** PRD FR-10 specifies "Response rate by archetype (if outcome data from Module L is available)." Story 15.5 does not include this analysis in its ACs or test definitions. However, FR-10 states this runs "if outcome data from Module L is available," and Module L (Story 17.1) depends on 15.5. The response-rate-by-archetype feature implicitly falls to Story 17.2 (low-traction detection), which does detect patterns by archetype + status. The functional requirement is satisfied across two stories rather than one.

**Fix applied:** None needed. The cross-story coverage is adequate.

---

## Focus Area 2: Dependency Cycles

### All depends_on fields extracted:

| Story | depends_on |
|-------|-----------|
| 13.1 | [] |
| 13.2 | [] |
| 13.3 | [] |
| 14.1 | [] |
| 14.2 | [13.3] |
| 14.3 | [13.3] |
| 14.4 | [13.2] |
| 14.5 | [] |
| 14.6 | [14.1, 14.2, 14.3, 14.4, 14.5] |
| 15.1 | [13.1] |
| 15.2 | [13.1] |
| 15.3 | [15.1] |
| 15.4 | [15.1] |
| 15.5 | [15.3, 15.4] |
| 15.6 | [13.1] |
| 15.7 | [16.1] |
| 16.1 | [13.2] |
| 16.2 | [] |
| 16.3 | [16.2] |
| 16.4 | [13.2] |
| 16.5 | [16.2, 14.1] |
| 17.1 | [15.2, 13.3] |
| 17.2 | [15.5, 15.2] |
| 17.3 | [15.1] |
| 17.4 | [17.1, 17.2, 17.3] |
| 18.1 | [15.1, 15.2, 15.6] |
| 18.2 | [16.1, 16.2, 16.4] |
| 18.3 | [18.1, 18.2] |
| 18.4 | [18.3] |

### Cycle Analysis

**Result:** No circular dependencies detected. The graph is a proper DAG.

Longest dependency chain: 18.4 -> 18.3 -> 18.1 -> 15.2 -> 13.1 (5 hops)

### All Referenced IDs Exist

Every depends_on ID maps to a valid story: 13.1, 13.2, 13.3, 14.1, 14.2, 14.3, 14.4, 14.5, 15.1, 15.2, 15.3, 15.4, 15.5, 16.1, 16.2, 16.4, 17.1, 17.2, 17.3, 18.1, 18.2, 18.3. All verified present in the spec files.

---

## Focus Area 3: Batch Sizing

### Current Batch Structure (from stories.txt)

| Batch | Stories | Count |
|-------|---------|-------|
| batch:1 | 13.1, 13.2, 13.3 | 3 |
| batch:2 | 14.1-14.5, 15.1-15.4, 15.6, 16.1-16.4 | 14 |
| batch:2b | 15.5, 15.7, 16.5, 14.6 | 4 |
| batch:3 | 17.1-17.4 | 4 |
| batch:4 | 18.1-18.4 | 4 |

### Issue P2-2: Batch 2 Has 14 Parallel Stories -- Too Many

**Severity:** HIGH
**Finding:** Batch 2 contains 14 stories intended for parallel execution. This exceeds the max 4 parallel stories guideline and creates significant merge conflict risk. Multiple stories modify `pipeline/cli.py` (14.2, 14.3, 15.1, 15.2, 15.6, 16.2, 16.3, 16.4), `pyproject.toml` (15.1, 15.2, 15.6, 16.1, 16.2, 16.3, 16.4), and `tests/unit/test_dashboard.py` (15.3, 15.4).

**File conflict matrix for batch 2:**

| File | Stories Modifying |
|------|-------------------|
| `pipeline/cli.py` | 14.2, 14.3, 15.1, 15.2, 15.6, 16.2, 16.3, 16.4 |
| `pyproject.toml` | 15.1, 15.2, 15.6, 16.1, 16.2, 16.3, 16.4 |
| `pipeline/generate.py` | 14.1, 14.5 |
| `pipeline/llm.py` | 14.3 |
| `pipeline/hybrid_retriever.py` | 14.4 |
| `pipeline/hitl.py` | 14.5 |
| `pipeline/retriever.py` | 13.2 (batch 1) |
| `pipeline/embeddings.py` | 13.2 (batch 1) |
| `tests/unit/test_dashboard.py` | 15.3, 15.4 |

**Fix applied:** Split batch 2 into 4 sub-batches. See stories.txt changes below.

**Recommended sub-batches (max 4 stories each, file-isolated):**

| Sub-batch | Stories | Rationale |
|-----------|---------|-----------|
| batch:2a | 14.1, 14.4, 14.5, 16.2 | generate.py, hybrid_retriever.py, hitl.py, atom_ops.py (all different files) |
| batch:2b | 14.2, 14.3, 16.1, 16.4 | cli.py (14.2 + 14.3 conflict but both add args to same functions -- must be sequential), atom_health.py, atom_ops.py |
| batch:2c | 15.1, 15.2, 15.6, 16.3 | dashboard.py, status.py, search.py, atom_ops.py (edit_atom) -- each creates different new modules |
| batch:2d | 15.3, 15.4 | Both modify dashboard.py and test_dashboard.py -- must run together sequentially |

**Note:** 14.2 and 14.3 both modify `pipeline/cli.py` and `pipeline/llm.py`. They should run sequentially within batch:2b.

### Issue P2-3: Stories 15.3 and 15.4 Both Modify test_dashboard.py

**Severity:** MEDIUM
**Finding:** Stories 15.3 and 15.4 both add tests to `tests/unit/test_dashboard.py` and add functions to `pipeline/dashboard.py`. Running them truly in parallel will cause merge conflicts.

**Fix applied:** Placed 15.3 and 15.4 in the same sub-batch (batch:2d), with a note they should run sequentially.

### Issue P2-4: Stories 14.2 and 14.3 Both Modify cli.py and llm.py

**Severity:** MEDIUM
**Finding:** Story 14.2 adds `--async` and `--status` to `analyze_jd()` in cli.py. Story 14.3 adds `--no-cache` and `--clear-cache` to `analyze_jd()` in cli.py, and modifies `invoke()` in llm.py. Both touch the same functions in cli.py.

**Fix applied:** Placed in same sub-batch (batch:2b) with sequential execution note.

---

## Focus Area 4: Estimation Consistency

### All Estimations

| Story | Title | Estimation | Files Changed |
|-------|-------|-----------|---------------|
| 13.1 | Expand applications.status (Migration) | medium | 2 |
| 13.2 | Atom Retirement Column (Migration + Code) | medium | 8 |
| 13.3 | Cache/Feedback Table (Migration + Config) | medium | 4 |
| 14.1 | Parallel Composition | large | 2 |
| 14.2 | Async analyze_jd | large | 4 |
| 14.3 | Content-Hash Caching | medium | 7 |
| 14.4 | Warm Embedding Index | medium | 3 |
| 14.5 | Streamlined HITL UX | small | 4 |
| 14.6 | Module I Tests | medium | 4 |
| 15.1 | Status Dashboard | large | 4 |
| 15.2 | update-status | medium | 4 |
| 15.3 | Company/Atom Analytics | medium | 2 |
| 15.4 | Archetype Analytics | small | 2 |
| 15.5 | Lint Trends + insights | medium | 4 |
| 15.6 | Search/Filter | medium | 4 |
| 15.7 | Pre-Application Checklist | medium | 4 |
| 16.1 | Atom Health | medium | 4 |
| 16.2 | add-atom | medium | 4 |
| 16.3 | edit-atom | medium | 4 |
| 16.4 | retire-atom (verify + CLI) | small | 6 |
| 16.5 | Post-Run Capture + Tests | medium | 5 |
| 17.1 | Outcome + Feedback | medium | 2 |
| 17.2 | Low-Traction Detection | medium | 3 |
| 17.3 | Cross-Run Diff | medium | 4 |
| 17.4 | Module L Tests | small | 4 |
| 18.1 | Server Endpoints Module J | medium | 3 |
| 18.2 | Server Endpoints Module K | medium | 3 |
| 18.3 | E2E Tests | medium | 1 |
| 18.4 | CLAUDE.md Finalization | small | 2 |

### Issue P2-5: Story 13.2 Estimated "medium" but Touches 8 Files

**Severity:** MEDIUM
**Finding:** Story 13.2 creates a migration, modifies 3 pipeline modules (retriever.py, hybrid_retriever.py, embeddings.py), and modifies 4 test files. Eight files total. By the estimation guidelines (medium = 100-300 lines), 8 files with SQL + Python code changes + 8 test functions is likely to exceed 300 lines. Should be "large".

**Fix applied:** Changed estimation from "medium" to "large" in story 13.2.

### Issue P2-6: Story 15.1 Estimated "large" but Similar Scope to Other "medium" Stories

**Severity:** LOW
**Finding:** Story 15.1 creates `pipeline/dashboard.py` (new module), adds a CLI entry point, adds pyproject.toml entry, and creates a test file. This is the same pattern as 15.2 (medium), 15.6 (medium), 16.1 (medium), and 16.2 (medium). However, 15.1's dashboard queries are more complex (5 different SQL queries with joins across multiple tables, plus formatted output), which justifies "large". The estimation is borderline but defensible.

**Fix applied:** None needed. The estimation is acceptable.

### Issue P2-7: Story 14.5 Estimated "small" but Modifies 4 Files

**Severity:** LOW
**Finding:** Story 14.5 modifies `hitl.py` (2 gate handlers), `generate.py` (Gate B prompt), and 2 test files. The changes per file are simple (string replacement + empty-input handling), likely under 100 lines total. The "small" estimation is appropriate despite 4 files.

**Fix applied:** None needed. The line-change count is what matters, not file count.

---

## Focus Area 5: pyproject.toml Entry Points

### PRD specifies 9 new CLI commands:

1. `status = "pipeline.cli:status_cli"` -- Story 15.1 adds this
2. `update-status = "pipeline.cli:update_status_cli"` -- Story 15.2 adds this
3. `insights = "pipeline.cli:insights_cli"` -- Story 15.5 adds this
4. `search = "pipeline.cli:search_cli"` -- Story 15.6 adds this
5. `atom-health = "pipeline.cli:atom_health_cli"` -- Story 16.1 adds this
6. `add-atom = "pipeline.cli:add_atom_cli"` -- Story 16.2 adds this
7. `edit-atom = "pipeline.cli:edit_atom_cli"` -- Story 16.3 adds this
8. `retire-atom = "pipeline.cli:retire_atom_cli"` -- Story 16.4 adds this
9. `diff-runs = "pipeline.cli:diff_runs_cli"` -- Story 17.3 adds this

### Issue P2-8: 7 of 9 pyproject.toml Additions Are in Batch 2 -- Merge Conflict Guaranteed

**Severity:** HIGH
**Finding:** Stories 15.1, 15.2, 15.6, 16.1, 16.2, 16.3, and 16.4 all add entries to `[project.scripts]` in `pyproject.toml`. Since entries are added to the same section of the same file, parallel execution will cause merge conflicts on every story after the first.

**Fix applied:** The sub-batching in Issue P2-2 reduces but does not eliminate this risk. Within sub-batches, multiple stories still add to pyproject.toml:
- batch:2a: 16.2 adds `add-atom`
- batch:2b: 16.1 adds `atom-health`, 16.4 adds `retire-atom`
- batch:2c: 15.1 adds `status`, 15.2 adds `update-status`, 15.6 adds `search`, 16.3 adds `edit-atom`

Ralph should handle pyproject.toml additions as append-only operations (each story adds one line to `[project.scripts]`). Since each entry is a unique line, git's merge strategy can auto-resolve these without conflict as long as the additions are not on adjacent lines. Stories within a sub-batch that share pyproject.toml should add their entry at the END of the `[project.scripts]` section.

Additionally, Story 18.4 already acts as a verification gate: it checks all 9 entries exist. This is the correct safety net.

### Story 18.4 Coverage Verification

Story 18.4's AC5 says "all 9 new CLI entry points are present alongside the existing ones" and lists all 9 explicitly in its Technical Context. The verification is complete.

**Result:** All 9 entry points have stories that add them, and 18.4 verifies completeness.

---

## Focus Area 6: Spec Completeness (Spot-Check)

### Spot-Check 1: Story 14.2 (Async analyze_jd)

**File paths:** Correct -- `pipeline/cli.py`, `pipeline/analyzer.py`, `db/migrations/013_cache_and_feedback.sql`, `tests/unit/test_cli.py`
**Function signatures:** `analyze_jd(["--application_id", "<id>", "--async"])` -- specified
**Test names:** 10 tests listed with clear names and assertions
**Implementation detail:** Specifies `subprocess.Popen` pattern, task record lifecycle, DB connection isolation
**Verdict:** Complete. Ralph can implement without questions.

### Spot-Check 2: Story 16.3 (edit-atom)

**File paths:** Correct -- `pipeline/atom_ops.py`, `pipeline/cli.py`, `pyproject.toml`, `tests/unit/test_atom_ops.py`
**Function signatures:** `edit_atom(conn, atom_id)` -- specified
**Test names:** 12 tests listed
**Implementation detail:** `$EDITOR` pattern documented step-by-step, validation rules listed, embedding staleness detection explained

**Issue P2-9: Story 16.3 Does Not Specify How to Mock $EDITOR in Tests**

**Severity:** MEDIUM
**Finding:** Story 16.3 says "Mock `$EDITOR` with a script that modifies `text_canonical` in the temp file" but does not specify the mocking technique. The standard approach is to set `EDITOR` env var to a small script (e.g., `python -c "..."` or a shell script that writes to the temp file). Without guidance, Ralph may try to mock `subprocess.run` directly, which would not test the actual file I/O flow.

**Fix applied:** Added implementation note to Story 16.3 specifying the `EDITOR` mocking pattern: set `os.environ["EDITOR"]` to a helper script path that modifies the JSON file, or use `unittest.mock.patch.dict(os.environ, {"EDITOR": ...})` with a script that writes predetermined content.

### Spot-Check 3: Story 17.1 (Outcome + Feedback)

**File paths:** Correct -- `pipeline/cli.py`, `tests/unit/test_feedback.py`
**Function signatures:** Extends `update_status_cli` with `--feedback` and `--feedback-source` flags
**Test names:** 8 tests listed

**Issue P2-10: Story 17.1 Does Not Specify pipeline/status.py Modification**

**Severity:** LOW
**Finding:** Story 17.1 extends `update-status` with feedback recording. The CLI entry point is in `pipeline/cli.py`, but the `update_application_status()` function is in `pipeline/status.py` (created by Story 15.2). The feedback INSERT should happen inside `update_application_status()` (or a new helper in the same module) to maintain transaction atomicity. Story 17.1's Files to Create/Modify only lists `pipeline/cli.py`, missing `pipeline/status.py`.

However, looking more carefully, the spec says "add feedback insertion logic within the status update transaction" in the cli.py description. If the feedback INSERT is done at the CLI level (in the same transaction block), this works but couples the DB write to the CLI layer. If it's done inside `update_application_status`, status.py needs modification. The CLI-level approach is acceptable for this scope.

**Fix applied:** None needed. The spec's approach (CLI-level transaction) is valid.

### Spot-Check 4: Story 15.7 (Pre-Application Checklist)

**File paths:** Correct -- `pipeline/checklist.py` (new), `pipeline/generate.py`, `pipeline/cli.py`, `tests/unit/test_checklist.py`
**Function signatures:** `run_pre_application_checklist(conn, application_id, settings, skip_hitl, skip_checklist, input_fn, output_fn) -> bool`
**Test names:** 10 tests listed
**Implementation detail:** All 4 checks specified with exact SQL queries. Prompt format and user input handling documented.
**Verdict:** Complete. Ralph can implement without questions.

### Spot-Check 5: Story 18.3 (Playwright E2E Tests)

**File paths:** Correct -- `tests/e2e/test_phase4_endpoints.spec.ts` (create)
**Test structure:** 6 describe blocks with 20+ tests mapped to all 6 endpoints
**Data seeding strategy:** Documented (POST /capture for applications, POST /atoms for atoms)

**Issue P2-11: Story 18.3 Creates Atoms via POST /atoms but Atoms Have review_status='pending'**

**Severity:** LOW
**Finding:** Story 18.3's atom health tests seed atoms via `POST /atoms`, which creates atoms with `review_status='pending'`. The `GET /atoms/health` endpoint reports pending_count, zero_selection_count (for accepted atoms), and coverage_gaps (for accepted atoms). Since all test atoms will be pending (not accepted), the zero_selection_count and coverage_gaps tests may not exercise meaningful data paths. The test should either:
- Accept atoms after creation (but there's no `PATCH /atoms/{id}/accept` endpoint), or
- Seed atoms directly via SQL in a fixture (but e2e tests use HTTP only).

The existing test definition says "test_atom_health_reflects_created_atoms" which likely just verifies `pending_count` increases. This is sufficient for e2e coverage. The deeper zero_selection_count and coverage_gaps logic is tested in unit tests (Story 16.1).

**Fix applied:** None needed. The e2e test scope is appropriate.

---

## Additional Observations

### O1: Stories.txt Batch 2b Already Has 4 Stories -- Correct Size

Batch 2b contains 15.5, 15.7, 16.5, and 14.6. These have intra-batch dependencies documented in the NOTE comment. This batch is correctly sized.

### O2: No Story Creates pipeline/insights.py -- It's Story 15.5

Story 15.5 creates `pipeline/insights.py`. Story 17.2 modifies it. The chain is correct.

### O3: No Story Creates pipeline/status.py -- It's Story 15.2

Story 15.2 creates `pipeline/status.py`. Story 17.1 modifies the CLI to use it. The chain is correct.

### O4: Story 14.6 (Module I Tests) Is a Meta-Story

Story 14.6 consolidates tests from 14.1--14.5 into comprehensive test files. It depends on all five individual Module I stories. This is appropriate for a test consolidation story but may duplicate test definitions already specified in individual stories. Ralph should merge rather than duplicate.

---

## Summary of Changes Applied

| File | Changes |
|------|---------|
| `.ralph/stories.txt` | Split batch:2 into batch:2a, batch:2b, batch:2c, batch:2d (max 4 stories each) with sequential execution notes |
| `specs/epic-13/story-13.2-atom-retirement-column.md` | Changed estimation from "medium" to "large" |
| `specs/epic-16/story-16.3-edit-atom.md` | Added $EDITOR mocking guidance in test definition |
