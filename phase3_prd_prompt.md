# Phase 3 PRD: Job Application Asset Pipeline — Quality, Smart Retrieval & Regression Harness

## Context & Purpose

Phase 2 delivers a working end-to-end pipeline: job description in, PDFs out. Phase 3 makes
that pipeline trustworthy enough to use for real applications and safe enough to iterate on
without fear of regression.

Phase 2's retrieval is naive — keyword matching is blunt and misses semantically relevant
atoms that don't share exact terminology with the JD. Phase 2 also has no regression safety:
updating a prompt or template could silently degrade output quality with no way to detect it.

Phase 3 addresses both problems:

1. **Module G — Embedding Index & Hybrid Retrieval**: Replaces naive keyword-only retrieval
   with a hybrid approach — semantic similarity recall combined with the existing keyword
   matching — and introduces a deterministic reranker that solves a constrained selection
   problem to maximise keyword coverage with diversity.

2. **Module H — Regression Harness**: Introduces a golden JD set and a regression runner
   that detects quality regressions whenever prompts, templates, or ranking logic change.
   Prompt version pinning ensures any historical run can be reproduced exactly.

These two modules are largely independent and can be built in parallel. Module G improves
the quality of new runs. Module H protects quality over time. Together they represent the
threshold at which the system is reliable enough to trust for real job applications.

---

## System Constraints (Inherited — Non-Negotiable)

- Local-first. No data leaves the machine except via `claude -p` subprocess calls.
- macOS only.
- Deterministic outputs. Same inputs must produce same outputs. This constraint applies
  to the reranker with particular force: the selection algorithm must be a deterministic
  function of its inputs with no stochastic elements.
- Fail closed. Invalid or schema-failing output halts the current operation.
- All LLM calls use `claude -p` subprocess. Prompts versioned in `/prompts/`. Never
  inlined in code.
- Schema validation mandatory on all LLM output.
- All SQLite writes transactional.
- Every run fully auditable.

---

## Phase 3 Constraints (Additional)

- **Embeddings are local.** The embedding model runs locally — no embedding API calls.
  Use a model that runs on CPU without GPU requirements (the pipeline must work on any
  standard macOS developer machine).
- **Hybrid retrieval is additive, not replacing.** Phase 2 keyword scoring remains in
  the reranker. Semantic recall is a new first-stage candidate expansion. The reranker
  combines both signals deterministically.
- **The reranker is a constrained optimisation, not a sort.** Ranking is not simply
  sorting by score descending. It solves a small selection problem: pick N atoms that
  maximise a coverage objective subject to diversity constraints. The algorithm must be
  deterministic and explainable.
- **The regression harness is read-only during runs.** The regression runner never writes
  to the real atom database or applications table. It operates against fixture data only.
- **The regression runner always uses `--skip-hitl`.** All pipeline invocations inside
  `run_regressions` pass `--skip-hitl` to `generate_assets`. HITL gates are never
  triggered during regression runs. Any code path that requires user input will cause the
  regression runner to hang — this is a bug, not a feature.
- **Prompt version pinning is retroactive.** Any run recorded in `runs` must be
  reproducible using its logged prompt versions, even if newer versions exist.
- **Golden JD set is version-controlled.** Golden fixtures live in `/tests/golden/` and
  are committed to the repository. This is the same directory used by the Phase 2 golden
  run integration test — one canonical location for all golden fixtures across all phases.
  Changes to golden fixtures are tracked with comments in `metadata.json`.

---

## Tech Stack

- **Python** — all pipeline modules (embedding builder, retriever, reranker, regression
  runner).
- **Local embedding model** — Claude Code selects an appropriate model that runs on CPU
  on macOS without GPU. Must produce consistent embeddings for the same input text across
  runs (deterministic).
- **SQLite with vector extension** — or a lightweight local vector index stored as a
  file alongside the SQLite database (Claude Code selects the approach). Must support
  cosine similarity search over atom embeddings.
- **FastAPI** — extended with new endpoints for embedding management and regression runs.
- **`claude -p`** — no new LLM call types in Phase 3. The regression runner reuses
  the existing analysis and composition prompts.
- **Playwright** — e2e tests for all new server endpoints.
- **pytest** — unit and integration tests for embedding, retrieval, reranker, and
  regression runner.

---

## New CLI Commands in Phase 3

All commands display `--help` documentation.

- `build_embeddings` — builds or rebuilds the embedding index for all accepted atoms.
  Skips atoms with a current embedding (hash match). Accepts `--rebuild-all` flag.
- `run_regressions` — runs the full pipeline against all golden fixtures and produces
  a regression report.
- `run_regressions --fixture <name>` — runs regression for a single named fixture.
- `run_regressions --live` — uses real `claude -p` calls instead of fixture mock
  responses. Used when intentionally updating prompt versions.
- `show_regression_report --report_id <uuid>` — displays a saved regression report.
- `diff_regression_reports --baseline <report_id> --current <report_id>` — shows
  what changed between two regression reports.
- `pin_prompts --run_id <uuid>` — displays the exact prompt versions used in a
  historical run to enable reproduction.

---

## Module G: Embedding Index & Hybrid Retrieval

### Purpose

Expand candidate recall beyond keyword matching by adding semantic similarity search,
then apply a deterministic constrained reranker to produce a final selection that
maximises JD requirement coverage with diversity.

### Embedding Build (`build_embeddings`)

For each atom with `review_status = accepted`:

1. Compute sha256 of the atom's current `text_canonical`.
2. Check `atom_embeddings` for a record with this `atom_id`. If the stored
   `text_canonical_hash` matches, skip this atom (embedding is current).
3. If no record exists or the hash has changed, generate an embedding vector using
   the local embedding model.
4. Store the embedding vector, model version, and hash in `atom_embeddings`.
5. Log: atom_id, model version, whether this was a new embedding or a refresh.

The build must complete for 100+ atoms in under 2 minutes on a standard macOS machine
without GPU. If the selected model cannot meet this, a lighter model must be chosen.

When a user edits an atom's `text_canonical` via `review_atoms`, the next
`build_embeddings` run detects the hash mismatch and regenerates the embedding.
The pipeline does not auto-trigger embedding builds — this is an explicit user action.

### Hybrid Retrieval — Two Stage

**Stage 1: Candidate expansion**

1. Generate an embedding vector for the query string: concatenation of
   `application_analysis.must_haves` and `application_analysis.keywords`.
2. Run cosine similarity search over `atom_embeddings` to retrieve the top K
   semantically similar atoms (default K: 40, configurable).
3. Also collect all atoms scoring above zero on Phase 2 keyword matching.
4. Take the union of both sets. This is the expanded candidate pool (typically 40–80
   atoms).

**Stage 2: Deterministic reranker**

For each candidate in the pool, compute a composite score:

- Keyword coverage score × `rubric.keyword_coverage` weight.
- Domain fit score × `rubric.domain_fit` weight.
- Impact score (atom.strength_score) × `rubric.impact` weight.
- Leadership score × `rubric.leadership` weight.
- Semantic similarity score (cosine similarity, normalised 0–1) × configurable weight
  (default 0.20, subtracted proportionally from other weights).
- Recency multiplier applied after weighted sum.

Then solve the constrained selection problem to pick N atoms:

- **Objective**: maximise count of `must_haves` covered by the selected set.
- **Diversity constraint**: no more than `max_per_role` atoms from any single `role_id`
  (default 3, configurable).
- **Type balance constraint** (soft): selection should include at least one `achievement`
  atom. If the top candidates don't include one, expand selection by one to include the
  highest-scoring `achievement` atom.
- **Tiebreaker**: when multiple candidate sets achieve the same must-have coverage count,
  the set with the highest total composite score wins.

This is a small combinatorial problem. Implement with a greedy algorithm or exhaustive
search — not an LLM. The algorithm must be deterministic: same inputs always produce the
same selection.

### Updated HITL Gate B Display

```
=== Atom Selection: [Role Title] at [Company] ===

Retrieval:  hybrid (semantic + keyword)
Pool:       [N] candidates evaluated
Selected:   [N] atoms

 #   Score  Sim    Type                    Preview
 1   0.94   0.91   achievement             Reduced deployment time by 40%...
 2   0.91   0.87   project                 Built internal analytics dashboard...
 3   0.88   0.72   skill_evidence          Extensive use of dbt, Airflow...
 ...

Must-haves:
  ✓ Python                 (atoms #3, #7)
  ✓ Data pipeline design   (atom #2)
  ✗ Stakeholder management (NOT COVERED)

Nice-to-haves:
  ✓ dbt experience         (atom #3)
  ~ Spark                  (atom #6, low confidence)

[C]onfirm  [S]wap <#> <rank>  [A]dd <atom_id>  [R]emove <#>  [A]bort >
```

The `Sim` column shows the semantic similarity score for each atom, giving the user
visibility into which atoms were selected primarily by keyword vs. semantic similarity.

### Embedding Data Model

**atom_embeddings** (new table)
- `atom_id` (foreign key → atoms, primary key)
- `embedding_vector` (blob — serialised vector)
- `embedding_model_version` (string)
- `text_canonical_hash` (sha256 of text_canonical at embedding time)
- `created_at`, `updated_at`

---

## Module H: Regression Harness

### Purpose

Provide a safety net for prompt, template, and ranking logic changes. Any change that
degrades output quality on the golden JD set is detected before it reaches a real
application.

### Golden JD Set

Golden fixtures live in `/tests/golden/`. Each fixture is a directory:

```
/tests/golden/<fixture_name>/
  jd.txt                    # Full JD text
  atoms.json                # Atom fixture set (minimum 15 atoms)
  expected_analysis.json    # Expected application_analysis output
  expected_selection.json   # Expected atom selection (atom_ids in expected order)
  thresholds.json           # Minimum acceptable lint scores
  metadata.json             # Fixture name, role, company, date created, notes
```

`thresholds.json` contains:
- `min_keyword_coverage` (float 0–1)
- `min_quantification_rate` (float 0–1)
- `max_estimated_pages_resume` (float)
- `required_must_haves_covered` (integer — minimum count)
- `required_atom_types_present` (array of atom_type strings that must appear in
  the selection)

The initial golden set must contain a minimum of 3 fixtures representing distinct role
archetypes. Golden fixtures are version-controlled. Changes require a comment in
`metadata.json` explaining the update.

### Regression Runner (`run_regressions`)

For each golden fixture, the runner:

1. Loads the fixture JD and atom set into an isolated temp SQLite database.
   The real database is never touched.
2. Runs analysis. In mock mode, uses `expected_analysis.json` as the LLM response.
   In `--live` mode, invokes real `claude -p` and compares to `expected_analysis.json`.
3. Records field-level diffs on analysis output.
4. Runs retrieval and reranking against the fixture atom set. Compares selected atom IDs
   and rank order to `expected_selection.json`. Records additions, removals, and rank
   changes.
5. Runs composition. In mock mode, uses pre-defined fixture composition outputs.
   In `--live` mode, invokes real `claude -p`.
6. Runs the linter. Compares scores against `thresholds.json`. Records pass/fail per
   threshold.
7. Stores results in `regression_runs` and `regression_fixture_results`.

Each fixture gets an `overall_status`:
- `pass` — analysis diffs are zero, selection matches exactly, all thresholds met.
- `warn` — minor selection reordering only (no atoms added/removed), all thresholds met.
- `fail` — atoms added or removed from selection, or any threshold not met.

### Regression Report Format

Terminal output:

```
=== Regression Report: [timestamp] ===
Prompt versions: analyzer_v[N], composer_resume_v[N], composer_cover_letter_v[N]
Fixtures: [total]  Pass: [N]  Warn: [N]  Fail: [N]

FIXTURE: senior_data_engineer        WARN
  Analysis:  PASS (no diffs)
  Selection: WARN (2 atoms swapped rank: #3↔#4, no atoms added/removed)
  Lint:      PASS (keyword_coverage 0.81 ≥ 0.70 ✓)

FIXTURE: engineering_manager         FAIL
  Analysis:  PASS
  Selection: FAIL (atom abc123 removed, was in expected_selection)
  Lint:      FAIL (keyword_coverage 0.61 < threshold 0.70 ✗)

FIXTURE: staff_consultant            PASS
  Analysis:  PASS
  Selection: PASS
  Lint:      PASS

To see diffs:
  diff_regression_reports --baseline <prev_id> --current <this_id>
```

Any FAIL means the change under test must not proceed until the failure is resolved or
the golden fixture is intentionally updated with an explanation in `metadata.json`.

### Regression Diff (`diff_regression_reports`)

```
=== Diff: [baseline_id] → [current_id] ===

Changed prompts: composer_resume v2 → v3

FIXTURE: senior_data_engineer
  Selection:        atom abc123 added (rank 4), atom def456 removed
  keyword_coverage: 0.78 → 0.84  (+0.06) ✓ improved
  quantification:   0.52 → 0.61  (+0.09) ✓ improved

FIXTURE: engineering_manager
  Selection:        no change
  keyword_coverage: 0.71 → 0.68  (-0.03) ✗ regressed (threshold 0.70)
  quantification:   0.55 → 0.55  unchanged

Net: 1 fixture improved, 1 regressed, 1 unchanged
```

### Prompt Version Pinning

`pin_prompts --run_id <uuid>` displays the exact prompt filenames and versions logged
in the `runs` record for that run, and outputs the commands needed to run the pipeline
using those exact versions. Since prompt files are versioned by filename and never
deleted, any historical run is always reproducible.

### New Database Tables and Columns (Phase 3 Migrations)

All schema changes added via numbered migration files continuing from Phase 2's sequence.

**Migration: add `jd_embedding` to `application_analysis`**

This column is required by the hybrid retriever and must be added before Module G
can be used. The migration adds:
- `jd_embedding` (BLOB, nullable) — the embedding vector for the concatenated
  must_haves + keywords query string, generated at analysis time and stored alongside
  the analysis record. Generated by the same local embedding model used for atoms.
  Nullable because records created before Phase 3 will not have this field populated.
  The `build_embeddings` command does not backfill JD embeddings — they are generated
  fresh when `analyze_jd` is re-run, or lazily at retrieval time if absent.

**atom_embeddings** (new table)
- `embedding_id` (uuid, primary key)
- `atom_id` (foreign key → atoms, unique)
- `embedding` (BLOB — raw float array, numpy-serialisable)
- `text_canonical_hash` (string — SHA-256 of the atom's text_canonical at embedding time)
- `model_version` (string — identifies the embedding model used)
- `generated_at` (ISO timestamp)

**background_tasks** (new table — shared infrastructure for async server endpoints)

Phase 3 introduces long-running operations triggered via HTTP (`build_embeddings`,
`run_regressions`). These run as background tasks and return a `task_id` immediately.
Task state is tracked in a lightweight SQLite table — no external job queue required.

- `task_id` (uuid, primary key)
- `task_type` (enum: build_embeddings | run_regressions)
- `status` (enum: pending | running | completed | failed)
- `started_at` (ISO timestamp)
- `completed_at` (ISO timestamp, nullable)
- `result_json` (text, nullable — task output or error on completion)
- `params_json` (text — parameters the task was invoked with)

Server endpoints that trigger background tasks:
1. Return `{task_id, status: "pending"}` immediately on receipt.
2. Write a `background_tasks` record with `status = pending`.
3. Start the operation as a FastAPI `BackgroundTasks` function.
4. The task updates `status` to `running` on start, `completed` or `failed` on finish.
5. Polling endpoints read from this table. Playwright tests poll these endpoints to
   assert task completion before asserting output correctness.

**regression_runs** (new table)
- `regression_run_id` (uuid, primary key)
- `started_at`, `ended_at`
- `prompt_versions` (json)
- `fixture_names` (json array)
- `overall_status` (enum: pass | warn | fail)
- `report_json` (text — full structured report)
- `mode` (enum: mock | live)

**regression_fixture_results** (new table)
- `regression_run_id` (foreign key → regression_runs)
- `fixture_name` (string)
- `analysis_status` (enum: pass | warn | fail)
- `selection_status` (enum: pass | warn | fail)
- `lint_status` (enum: pass | warn | fail)
- `overall_status` (enum: pass | warn | fail)
- `analysis_diffs` (json)
- `selection_diffs` (json)
- `lint_scores` (json)
- `lint_threshold_results` (json)
- Primary key: (regression_run_id, fixture_name)

---

## FastAPI Server — Phase 3 Additions

- `POST /embeddings/build` — triggers `build_embeddings` as a background task. Returns
  `{task_id}` immediately.
- `GET /embeddings/status` — returns index status: total atoms, atoms with current
  embeddings, atoms with stale embeddings, last build timestamp.
- `POST /regressions/run` — triggers `run_regressions` as a background task. Accepts
  optional `{fixture, live}` params. Returns `{task_id}`.
- `GET /regressions/runs` — lists regression runs with status and timestamp.
- `GET /regressions/runs/{regression_run_id}` — returns full regression report.
- `GET /regressions/diff?baseline={id}&current={id}` — returns structured diff between
  two regression runs.

All endpoints validated via Pydantic models. All require corresponding Playwright tests.

---

## Automated Testing Requirements

All Phase 1 and Phase 2 testing conventions apply. Phase 3 additions:

**Playwright (e2e — new server endpoints):**
- `POST /embeddings/build` returns a task_id and background processing completes
  correctly against a fixture atom set.
- `GET /embeddings/status` returns correct counts (total, current, stale) after a build.
- `POST /regressions/run` triggers a mock-mode run and returns a task_id.
- `GET /regressions/runs/{id}` returns correct report structure after completion.
- `GET /regressions/diff` returns correct diff structure given two fixture report IDs.
- No real LLM calls or real embedding model calls in Playwright tests.

**pytest (unit — pipeline):**
- Embedding build: given a fixture atom set, `build_embeddings` generates embeddings for
  each atom with the correct `text_canonical_hash` stored.
- Embedding incremental: re-running `build_embeddings` on an unchanged set triggers zero
  new embedding operations.
- Stale detection: an atom whose `text_canonical` changed since embedding is detected as
  stale (hash mismatch) and regenerated.
- Hybrid retrieval: given a fixture atom set with pre-computed embeddings and a fixture
  JD query, candidate expansion returns the expected atoms (verified against known
  similarity scores).
- Reranker determinism: given identical inputs, the reranker produces the identical
  selection on every invocation.
- Coverage maximisation: given a fixture where atom A covers 2 must-haves and atom B
  covers 1 must-have at a higher raw score, the reranker selects atom A (coverage
  objective takes priority over raw score when diversity constraints are not violated).
- Diversity constraint: given a fixture with 6 atoms from the same `role_id` and
  `max_per_role = 3`, the selection contains at most 3 atoms from that role.
- Regression runner (mock mode): given the 3 initial golden fixtures with matching
  expected outputs and current prompts, `run_regressions` produces `overall_status = pass`
  for all fixtures.
- Regression failure detection: given a golden fixture where the current composition
  mock output misses a required must-have, the runner reports `overall_status = fail`.
- Regression diff: given two fixture reports with known differences, the diff correctly
  identifies changed metrics and direction (improved vs. regressed).
- Prompt version pinning: given a `runs` record with known prompt versions, `pin_prompts`
  returns the exact correct prompt filenames.

**Regression integration test:**
- `test_regression_harness_full` runs `run_regressions` in mock mode against all 3
  initial golden fixtures with current prompt versions and asserts all fixtures pass.
- This test must pass before Phase 3 is considered complete.
- This test is added to the standard CI suite and must pass on every subsequent change
  to prompts, templates, or ranking logic.

---

## Acceptance Criteria — Phase 3

- `build_embeddings` completes for 100+ atoms in under 2 minutes on a standard macOS
  developer machine without GPU.
- The hybrid retriever produces a demonstrably higher must-have coverage count than the
  Phase 2 keyword-only retriever on at least 2 of the 3 golden fixtures, measurable by
  the coverage checklist at HITL Gate B.
- The reranker is deterministic: running `generate_assets --skip-hitl` twice against
  the same application and atom database produces identical `run_selection` records.
- `run_regressions` in mock mode completes in under 60 seconds for the full golden set.
- After intentionally substituting a known-worse prompt version, `run_regressions`
  correctly reports FAIL for at least one fixture.
- After restoring the original prompt, `run_regressions` returns to all-PASS.
- `diff_regression_reports` correctly identifies which metrics improved and which
  regressed between the two runs above.
- The regression integration test passes and is included in the CI suite.
- All Playwright and pytest tests pass.

---

## Out of Scope for Phase 3

- Playwright form-filling / application assist.
- Multi-template support or template customisation UI.
- Request-level embedding caching (performance optimisation — Phase 5).
- Parallel resume and cover letter composition (performance optimisation — Phase 5).
- Per-ATS adapter logic.
- Email or outreach tracking.
- Any automated submission.
- Sidecar career coaching agent.
