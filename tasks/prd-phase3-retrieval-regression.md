# Phase 3 PRD: Embedding Index, Hybrid Retrieval & Regression Harness

**Modules:** G (Embedding Index & Hybrid Retrieval), H (Regression Harness)
**Phase:** 3 of 5
**Status:** Planned
**Date:** 2026-02-22
**Depends on:** Phase 2 complete (Modules C--F merged)

---

## 1. Design Decisions

Autonomous decisions made during PRD formulation, with rationale.

### DD-1: Embedding Model -- `sentence-transformers/all-MiniLM-L6-v2`

**Choice:** Use the `sentence-transformers` Python library with the `all-MiniLM-L6-v2` model.

**Rationale:**
- Runs entirely on CPU -- no GPU, no Metal, no ONNX runtime required. Works on any macOS developer machine.
- Produces 384-dimensional vectors. Compact enough for SQLite BLOB storage, expressive enough for career-document semantics.
- Deterministic with fixed seed and `torch.no_grad()` inference. Same input text produces identical embeddings across runs.
- Embeds 100+ atoms in well under 2 minutes on CPU (typical: 5--15 seconds for 200 short texts).
- Widely used, well-documented, Apache 2.0 licensed.
- The `sentence-transformers` library is the only new Python dependency required.

### DD-2: Vector Storage -- NumPy BLOBs in SQLite

**Choice:** Store embedding vectors as `numpy` float32 arrays serialized to bytes via `ndarray.tobytes()`, stored in SQLite BLOB columns. Retrieval uses brute-force cosine similarity computed with `numpy`.

**Rationale:**
- The dataset is small: hundreds of atoms, not millions. Brute-force cosine similarity over 200 vectors of dimension 384 completes in under 1 millisecond.
- No additional vector database dependency (no FAISS, no sqlite-vss, no Chroma). Only `numpy` is needed, which `sentence-transformers` already depends on.
- SQLite BLOBs are transactional, backed up with the rest of the database, and require no separate file management.
- Deserialization is trivial: `np.frombuffer(blob, dtype=np.float32)`.
- If the dataset ever grows to thousands of atoms (unlikely for a personal career pipeline), a vector index can be added as a transparent optimization without schema changes.

### DD-3: Golden Fixture Structure -- Per-Fixture Subdirectories

**Choice:** Restructure `tests/golden/` from flat files into per-fixture subdirectories.

**Rationale:**
- Phase 2 uses flat golden files (`tests/golden/atoms.json`, `tests/golden/jd_text.txt`, etc.) for a single golden run integration test.
- Phase 3 requires a minimum of 3 distinct golden fixtures representing different role archetypes. Flat files cannot disambiguate fixtures.
- The PRD specifies the subdirectory structure explicitly: `tests/golden/<fixture_name>/` containing `jd.txt`, `atoms.json`, `expected_analysis.json`, `expected_selection.json`, `thresholds.json`, and `metadata.json`.
- The existing Phase 2 flat files will be migrated into a subdirectory (e.g., `tests/golden/senior_data_engineer/`) and the Phase 2 golden run integration test updated to point at the new path.

### DD-4: Background Task Implementation -- FastAPI BackgroundTasks + SQLite State

**Choice:** Use FastAPI's built-in `BackgroundTasks` with a `background_tasks` SQLite table for state tracking.

**Rationale:**
- No external task queue (Celery, RQ, Dramatiq) required. The pipeline is local-first and single-user.
- SQLite-backed state means task status survives server restarts (the background task itself does not, but the `failed` state is detectable).
- Polling via `GET /tasks/{task_id}` reads directly from the same database. No additional infrastructure.
- FastAPI's `BackgroundTasks` runs in the same process, simplifying access to the database connection and avoiding serialization overhead.

### DD-5: Reranker Algorithm -- Greedy Set-Cover

**Choice:** Implement the constrained selection as a greedy set-cover algorithm.

**Rationale:**
- The objective is to maximize the count of `must_haves` covered by the selected atom set, subject to diversity constraints (max atoms per role) and a type balance soft constraint (at least one achievement atom).
- Greedy set-cover is well-suited: at each step, select the candidate that covers the most uncovered must-haves, breaking ties by composite score.
- Determinism is guaranteed by sorting candidates consistently (by composite score descending, then by atom_id ascending as a stable tiebreaker) before each greedy iteration.
- The candidate pool is small (40--80 atoms). Greedy runs in microseconds. Exhaustive search is feasible for the diversity constraints but unnecessary -- greedy achieves near-optimal coverage on these small instances and is simpler to debug and explain.
- The algorithm is fully explainable: for each selected atom, the reason includes which previously-uncovered must-haves it added.

---

## 2. Introduction / Overview

### Problem Statement

Phase 2 delivers a working end-to-end pipeline: job description in, tailored PDFs out. However, it has two critical gaps that prevent it from being trustworthy enough for real job applications:

1. **Retrieval quality is limited by keyword matching.** The Phase 2 retriever (`pipeline/retriever.py`) scores atoms purely on keyword overlap with the JD analysis. Semantically relevant atoms that use different terminology (e.g., "built data pipelines" vs. JD requiring "ETL experience") are missed entirely. This leads to lower must-have coverage and weaker tailoring.

2. **No regression safety net.** Updating a prompt version, adjusting ranking weights, or modifying a template could silently degrade output quality across all future runs. There is no mechanism to detect regressions before they affect real applications.

### Solution

Phase 3 introduces two largely independent modules:

- **Module G (Embedding Index & Hybrid Retrieval):** Adds a local embedding model to compute semantic vectors for all accepted atoms. Retrieval becomes a two-stage process: semantic similarity + keyword matching produce an expanded candidate pool, then a deterministic constrained reranker selects the final atom set that maximizes JD requirement coverage with diversity.

- **Module H (Regression Harness):** Introduces a golden JD fixture set and a regression runner that detects quality regressions whenever prompts, templates, or ranking logic change. Prompt version pinning ensures any historical run can be reproduced exactly.

Together, these modules represent the threshold at which the system is reliable enough to trust for real job applications.

---

## 3. Goals

| ID | Goal | Measurable Target |
|----|------|-------------------|
| G-1 | Improve retrieval quality via semantic expansion | Hybrid retriever produces higher must-have coverage count than Phase 2 keyword-only retriever on at least 2 of 3 golden fixtures |
| G-2 | Ensure retrieval determinism | Running `generate_assets --skip-hitl` twice against the same inputs produces identical `run_selections` records |
| G-3 | Keep embedding build fast | `build_embeddings` completes for 100+ atoms in under 2 minutes on a standard macOS machine without GPU |
| G-4 | Detect quality regressions | After intentionally substituting a known-worse prompt version, `run_regressions` reports FAIL for at least one fixture |
| G-5 | Confirm regression recovery | After restoring the original prompt, `run_regressions` returns to all-PASS |
| G-6 | Enable regression diffing | `diff_regression_reports` correctly identifies which metrics improved and which regressed |
| G-7 | Regression speed | `run_regressions` in mock mode completes in under 60 seconds for the full golden set |
| G-8 | CI integration | The regression integration test passes and is included in the CI suite |

---

## 4. User Stories

### US-1: Embedding Build

**As a** pipeline operator,
**I want to** run `build_embeddings` to compute semantic vectors for all accepted atoms,
**so that** the hybrid retriever has semantic similarity data for candidate expansion.

**Acceptance criteria:**
- Running `build_embeddings` computes embeddings for all accepted atoms with `review_status = accepted`.
- Atoms with a current embedding (matching `text_canonical_hash`) are skipped.
- Running `build_embeddings` a second time on an unchanged atom set triggers zero new embedding operations.
- Editing an atom's `text_canonical` and re-running `build_embeddings` regenerates only that atom's embedding.
- The `--rebuild-all` flag forces regeneration of all embeddings regardless of hash state.
- The build completes for 100+ atoms in under 2 minutes on CPU.
- Each embedding operation is logged: atom_id, model version, new vs. refresh.

### US-2: Hybrid Retrieval

**As a** pipeline operator,
**I want** the retriever to find semantically relevant atoms even when they don't share exact keywords with the JD,
**so that** must-have coverage improves without manual atom hunting.

**Acceptance criteria:**
- Stage 1 generates a query embedding from concatenated `must_haves` + `keywords`.
- Stage 1 retrieves top K (default 40) atoms by cosine similarity.
- Stage 1 also includes all atoms scoring above zero on Phase 2 keyword matching.
- The union of both sets forms the expanded candidate pool.
- The expanded pool is passed to the constrained reranker (Stage 2).
- Must-have coverage count is higher than keyword-only retrieval on at least 2 of 3 golden fixtures.

### US-3: Deterministic Constrained Reranker

**As a** pipeline operator,
**I want** the reranker to deterministically select atoms that maximize JD requirement coverage,
**so that** I can trust the selection is optimal and reproducible.

**Acceptance criteria:**
- The reranker computes composite scores using: keyword coverage, domain fit, impact, leadership, semantic similarity (default weight 0.20), and recency multiplier.
- The selection objective maximizes the count of `must_haves` covered by the selected set.
- No more than `max_per_role` (default 3) atoms from any single `role_id` are selected.
- If the top candidates don't include an `achievement` atom, the selection expands by one to include the highest-scoring achievement atom (soft type balance constraint).
- Ties in must-have coverage are broken by highest total composite score.
- Same inputs always produce the same selection (deterministic).
- Coverage prioritizes correctly: atom A covering 2 must-haves is selected over atom B covering 1 must-have at a higher raw score, when diversity constraints are not violated.

### US-4: Updated HITL Gate B Display

**As a** pipeline operator reviewing atom selection,
**I want to** see semantic similarity scores alongside composite scores,
**so that** I can understand which atoms were selected by keyword vs. semantic relevance.

**Acceptance criteria:**
- The HITL Gate B display includes a `Sim` column showing semantic similarity score per atom.
- The display header shows `Retrieval: hybrid (semantic + keyword)` and pool size.
- Must-have coverage checklist remains present with covered/uncovered indicators.
- All existing HITL Gate B actions (Confirm, Swap, Add, Remove, Abort) continue to work.

### US-5: Regression Runner (Mock Mode)

**As a** developer modifying prompts or ranking logic,
**I want to** run `run_regressions` in mock mode to verify I haven't degraded output quality,
**so that** I catch regressions before they affect real applications.

**Acceptance criteria:**
- `run_regressions` loads each golden fixture's JD and atom set into an isolated temp database.
- In mock mode, uses `expected_analysis.json` as the LLM response (no real `claude -p` calls).
- Runs retrieval, reranking, composition, and linting for each fixture.
- Compares results against expected outputs and thresholds.
- Produces per-fixture status: pass, warn, or fail.
- Produces an overall status: pass only if all fixtures pass.
- Completes in under 60 seconds for the full golden set.
- All pipeline invocations pass `--skip-hitl` to avoid hanging.

### US-6: Regression Runner (Live Mode)

**As a** developer intentionally updating prompt versions,
**I want to** run `run_regressions --live` to see how real LLM outputs compare to golden expectations,
**so that** I can update golden fixtures when the change is intentional and beneficial.

**Acceptance criteria:**
- `run_regressions --live` invokes real `claude -p` for analysis and composition.
- Compares real outputs against `expected_analysis.json` and thresholds.
- Reports diffs between live output and golden expectations.
- Supports `--fixture <name>` to run a single fixture.

### US-7: Regression Diff

**As a** developer,
**I want to** compare two regression reports to see exactly what changed,
**so that** I can assess whether a prompt change improved or degraded quality.

**Acceptance criteria:**
- `diff_regression_reports --baseline <id> --current <id>` produces a structured diff.
- Shows changed prompts between the two runs.
- For each fixture, shows: selection changes, metric changes with direction (improved/regressed/unchanged).
- Produces a net summary: N fixtures improved, N regressed, N unchanged.

### US-8: Prompt Version Pinning

**As a** developer debugging a historical run,
**I want to** see exactly which prompt versions were used in a past run,
**so that** I can reproduce the run exactly.

**Acceptance criteria:**
- `pin_prompts --run_id <uuid>` reads the `runs` record and displays prompt filenames and versions.
- Outputs the commands needed to reproduce the run with those exact prompt versions.
- Works for any historical run because prompt files are versioned by filename and never deleted.

### US-9: Server Endpoints for Background Tasks

**As a** future UI consumer,
**I want** HTTP endpoints for embedding builds and regression runs,
**so that** these long-running operations can be triggered and monitored asynchronously.

**Acceptance criteria:**
- `POST /embeddings/build` triggers `build_embeddings` as a background task and returns `{task_id}` immediately.
- `GET /embeddings/status` returns index status: total atoms, current embeddings, stale embeddings, last build timestamp.
- `POST /regressions/run` triggers `run_regressions` as a background task; accepts optional `{fixture, live}` params.
- `GET /regressions/runs` lists regression runs with status and timestamp.
- `GET /regressions/runs/{id}` returns the full regression report.
- `GET /regressions/diff?baseline={id}&current={id}` returns a structured diff.
- All endpoints validated via Pydantic models.
- All endpoints have corresponding Playwright tests.

---

## 5. Functional Requirements

### Module G: Embedding Index & Hybrid Retrieval

**FR-1: Local Embedding Model Integration**
Integrate the `sentence-transformers/all-MiniLM-L6-v2` model via the `sentence-transformers` Python library. The model runs on CPU. Embedding generation uses `torch.no_grad()` for deterministic inference. The model version string is stored alongside every embedding record.

**FR-2: Embedding Build Pipeline (`build_embeddings` CLI)**
Implement the `build_embeddings` CLI command that:
- Iterates all atoms with `review_status = accepted`.
- Computes SHA-256 of each atom's `text_canonical`.
- Skips atoms where `atom_embeddings.text_canonical_hash` matches (embedding is current).
- Generates a 384-dimensional embedding vector for new or stale atoms.
- Stores the embedding as a numpy float32 BLOB, model version, and hash in `atom_embeddings`.
- Logs each operation: atom_id, model version, new vs. refresh.
- Supports `--rebuild-all` flag to force regeneration of all embeddings.
- Displays `--help` documentation.
- Completes for 100+ atoms in under 2 minutes on CPU.

**FR-3: Embedding Staleness Detection**
When an atom's `text_canonical` is modified (e.g., via `review_atoms`), the next `build_embeddings` run detects the SHA-256 hash mismatch and regenerates the embedding. The pipeline does not auto-trigger builds -- this is an explicit user action.

**FR-4: JD Query Embedding Generation**
At retrieval time, generate an embedding vector for the query string: the concatenation of `application_analysis.must_haves` and `application_analysis.keywords`. Store the JD embedding in `application_analysis.jd_embedding` (new BLOB column, nullable for pre-Phase-3 records). Generate lazily at retrieval time if absent.

**FR-5: Hybrid Retrieval -- Stage 1 (Candidate Expansion)**
Implement two-path candidate expansion:
1. **Semantic path:** Cosine similarity search over `atom_embeddings` using the JD query embedding. Retrieve top K candidates (default K=40, configurable).
2. **Keyword path:** All atoms scoring above zero on Phase 2 keyword matching (existing `rank_atoms` logic).
3. **Union:** Take the union of both sets to form the expanded candidate pool (typically 40--80 atoms).

**FR-6: Hybrid Retrieval -- Stage 2 (Deterministic Constrained Reranker)**
For each candidate in the expanded pool, compute a composite score:
- `keyword_coverage_score * rubric.keyword_coverage` weight
- `domain_fit_score * rubric.domain_fit` weight
- `impact_score (atom.strength_score) * rubric.impact` weight
- `leadership_score * rubric.leadership` weight
- `semantic_similarity_score (cosine, normalized 0--1) * semantic_weight` (default 0.20, subtracted proportionally from other weights)
- Recency multiplier applied after weighted sum

Then solve the constrained selection problem using greedy set-cover:
- **Objective:** Maximize count of `must_haves` covered by the selected set.
- **Diversity constraint:** No more than `max_per_role` atoms (default 3) from any single `role_id`.
- **Type balance constraint (soft):** At least one `achievement` atom. If absent from top candidates, expand by one to include the highest-scoring achievement atom.
- **Tiebreaker:** When multiple candidate sets achieve equal must-have coverage, the set with the highest total composite score wins.
- **Determinism:** Candidates sorted by (composite score descending, atom_id ascending) before each greedy iteration. Same inputs always produce same outputs.

**FR-7: Updated HITL Gate B Display**
Extend the HITL Gate B display to include:
- A `Sim` column showing semantic similarity score for each selected atom.
- Header showing `Retrieval: hybrid (semantic + keyword)` and candidate pool size.
- Must-have and nice-to-have coverage checklists with indicators.
- All existing actions (Confirm, Swap, Add, Remove, Abort) remain functional.

**FR-8: `atom_embeddings` Table (New Migration)**
Create migration `007_atom_embeddings.sql`:
- `embedding_id` (TEXT, UUID, primary key)
- `atom_id` (TEXT, foreign key to `atoms`, unique)
- `embedding` (BLOB -- raw float32 array, numpy-serializable)
- `text_canonical_hash` (TEXT -- SHA-256 of atom's `text_canonical` at embedding time)
- `model_version` (TEXT -- embedding model identifier)
- `generated_at` (TEXT -- ISO timestamp)

**FR-9: `jd_embedding` Column on `application_analysis` (New Migration)**
Create migration `008_jd_embedding.sql`:
- Add `jd_embedding` (BLOB, nullable) column to `application_analysis`.
- Nullable because pre-Phase-3 records will not have embeddings.
- Generated at analysis time or lazily at retrieval time if absent.

**FR-10: Embedding Build Server Endpoint**
- `POST /embeddings/build` -- triggers `build_embeddings` as a FastAPI background task. Returns `{task_id, status: "pending"}` immediately.
- `GET /embeddings/status` -- returns: total atoms, atoms with current embeddings, atoms with stale embeddings, last build timestamp.

### Module H: Regression Harness

**FR-11: Golden JD Fixture Set**
Establish a minimum of 3 golden fixtures in `tests/golden/`, each in its own subdirectory:
```
tests/golden/<fixture_name>/
  jd.txt                    # Full JD text
  atoms.json                # Atom fixture set (minimum 15 atoms)
  expected_analysis.json    # Expected application_analysis output
  expected_selection.json   # Expected atom selection (atom_ids in expected order)
  thresholds.json           # Minimum acceptable lint scores
  metadata.json             # Fixture name, role, company, date created, notes
```

The initial 3 fixtures must represent distinct role archetypes. The existing Phase 2 flat golden files are migrated into a subdirectory. Golden fixtures are version-controlled. Changes to fixtures require a comment in `metadata.json` explaining the update.

`thresholds.json` schema:
- `min_keyword_coverage` (float 0--1)
- `min_quantification_rate` (float 0--1)
- `max_estimated_pages_resume` (float)
- `required_must_haves_covered` (integer -- minimum count)
- `required_atom_types_present` (array of atom_type strings that must appear in selection)

**FR-12: Regression Runner (`run_regressions` CLI)**
Implement `run_regressions` that for each golden fixture:
1. Loads fixture JD and atom set into an isolated temp SQLite database. The real database is never touched.
2. Runs analysis. In mock mode, uses `expected_analysis.json` as the LLM response. In `--live` mode, invokes real `claude -p` and compares to expectations.
3. Records field-level diffs on analysis output.
4. Runs retrieval and reranking against the fixture atom set. Compares selected atom IDs and rank order to `expected_selection.json`. Records additions, removals, and rank changes.
5. Runs composition. In mock mode, uses pre-defined fixture composition outputs. In `--live` mode, invokes real `claude -p`.
6. Runs the linter. Compares scores against `thresholds.json`. Records pass/fail per threshold.
7. Stores results in `regression_runs` and `regression_fixture_results`.

Per-fixture `overall_status`:
- **pass** -- analysis diffs are zero, selection matches exactly, all thresholds met.
- **warn** -- minor selection reordering only (no atoms added/removed), all thresholds met.
- **fail** -- atoms added or removed from selection, or any threshold not met.

**All pipeline invocations inside `run_regressions` pass `--skip-hitl`.** HITL gates are never triggered during regression runs.

Supports:
- `--fixture <name>` to run a single named fixture.
- `--live` to use real `claude -p` calls instead of fixture mock responses.
- `--help` documentation.

**FR-13: Regression Report Format**
Terminal output format:
```
=== Regression Report: [timestamp] ===
Prompt versions: analyzer_v[N], composer_resume_v[N], composer_cover_letter_v[N]
Fixtures: [total]  Pass: [N]  Warn: [N]  Fail: [N]

FIXTURE: senior_data_engineer        WARN
  Analysis:  PASS (no diffs)
  Selection: WARN (2 atoms swapped rank: #3<->#4, no atoms added/removed)
  Lint:      PASS (keyword_coverage 0.81 >= 0.70)

FIXTURE: engineering_manager         FAIL
  Analysis:  PASS
  Selection: FAIL (atom abc123 removed, was in expected_selection)
  Lint:      FAIL (keyword_coverage 0.61 < threshold 0.70)

FIXTURE: staff_consultant            PASS
  Analysis:  PASS
  Selection: PASS
  Lint:      PASS

To see diffs:
  diff_regression_reports --baseline <prev_id> --current <this_id>
```

Any FAIL means the change under test must not proceed until the failure is resolved or the golden fixture is intentionally updated with an explanation in `metadata.json`.

**FR-14: Regression Diff (`diff_regression_reports` CLI)**
Implement `diff_regression_reports --baseline <report_id> --current <report_id>` that produces:
```
=== Diff: [baseline_id] -> [current_id] ===

Changed prompts: composer_resume v2 -> v3

FIXTURE: senior_data_engineer
  Selection:        atom abc123 added (rank 4), atom def456 removed
  keyword_coverage: 0.78 -> 0.84  (+0.06) improved
  quantification:   0.52 -> 0.61  (+0.09) improved

FIXTURE: engineering_manager
  Selection:        no change
  keyword_coverage: 0.71 -> 0.68  (-0.03) regressed (threshold 0.70)
  quantification:   0.55 -> 0.55  unchanged

Net: 1 fixture improved, 1 regressed, 1 unchanged
```

**FR-15: Prompt Version Pinning (`pin_prompts` CLI)**
Implement `pin_prompts --run_id <uuid>` that:
- Reads the `runs` record for the given run_id.
- Displays the exact prompt filenames and versions from `prompt_versions` JSON.
- Outputs the commands needed to reproduce the run using those exact versions.
- Works for any historical run because prompt files are versioned by filename and never deleted.

**FR-16: Regression Database Tables (New Migrations)**
Create migrations for:

**`background_tasks` table** (shared infrastructure for async server endpoints):
- `task_id` (TEXT, UUID, primary key)
- `task_type` (TEXT, CHECK IN: build_embeddings, run_regressions)
- `status` (TEXT, CHECK IN: pending, running, completed, failed)
- `started_at` (TEXT, ISO timestamp)
- `completed_at` (TEXT, ISO timestamp, nullable)
- `result_json` (TEXT, nullable -- task output or error on completion)
- `params_json` (TEXT -- parameters the task was invoked with)

**`regression_runs` table:**
- `regression_run_id` (TEXT, UUID, primary key)
- `started_at` (TEXT), `ended_at` (TEXT)
- `prompt_versions` (TEXT, JSON)
- `fixture_names` (TEXT, JSON array)
- `overall_status` (TEXT, CHECK IN: pass, warn, fail)
- `report_json` (TEXT -- full structured report)
- `mode` (TEXT, CHECK IN: mock, live)

**`regression_fixture_results` table:**
- `regression_run_id` (TEXT, foreign key to `regression_runs`)
- `fixture_name` (TEXT)
- `analysis_status` (TEXT, CHECK IN: pass, warn, fail)
- `selection_status` (TEXT, CHECK IN: pass, warn, fail)
- `lint_status` (TEXT, CHECK IN: pass, warn, fail)
- `overall_status` (TEXT, CHECK IN: pass, warn, fail)
- `analysis_diffs` (TEXT, JSON)
- `selection_diffs` (TEXT, JSON)
- `lint_scores` (TEXT, JSON)
- `lint_threshold_results` (TEXT, JSON)
- Primary key: (`regression_run_id`, `fixture_name`)

**FR-17: Regression Server Endpoints**
- `POST /regressions/run` -- triggers `run_regressions` as background task. Accepts optional `{fixture, live}` params. Returns `{task_id}`.
- `GET /regressions/runs` -- lists regression runs with status and timestamp.
- `GET /regressions/runs/{regression_run_id}` -- returns full regression report.
- `GET /regressions/diff?baseline={id}&current={id}` -- returns structured diff between two runs.

All endpoints validated via Pydantic models. All require corresponding Playwright tests.

**FR-18: Background Task Server Infrastructure**
Implement the background task pattern for long-running HTTP-triggered operations:
1. Endpoint returns `{task_id, status: "pending"}` immediately.
2. Writes a `background_tasks` record with `status = pending`.
3. Starts the operation as a FastAPI `BackgroundTasks` function.
4. Task updates `status` to `running` on start, `completed` or `failed` on finish.
5. Polling via `GET /tasks/{task_id}` reads from the `background_tasks` table.
6. Playwright tests poll endpoints to assert task completion before checking output correctness.

**FR-19: Regression Integration Test**
Implement `test_regression_harness_full` that:
- Runs `run_regressions` in mock mode against all 3 initial golden fixtures.
- Asserts all fixtures produce `overall_status = pass` with current prompt versions.
- This test must pass before Phase 3 is considered complete.
- This test is added to the CI suite and must pass on every subsequent change to prompts, templates, or ranking logic.

**FR-20: `show_regression_report` CLI**
Implement `show_regression_report --report_id <uuid>` that displays a saved regression report from the `regression_runs` table.

---

## 6. Non-Goals (Out of Scope for Phase 3)

- **Playwright form-filling / application assist** -- Phase 5 (Module L).
- **Multi-template support or template customization UI** -- not in current roadmap.
- **Request-level embedding caching** -- performance optimization deferred to Phase 5 (Module I).
- **Parallel resume and cover letter composition** -- performance optimization deferred to Phase 5 (Module I).
- **Per-ATS adapter logic** -- Phase 5 (Module M).
- **Email or outreach tracking** -- Phase 5 (Module N).
- **Automated application submission** -- Phase 5 (Module L/M).
- **Sidecar career coaching agent** -- not in current roadmap.
- **GPU acceleration for embeddings** -- CPU-only by design constraint.
- **External vector database** -- dataset too small to justify.

---

## 7. Design Considerations

### Architecture

Phase 3 adds two new pipeline modules alongside the existing Phase 2 pipeline:

```
                    +-------------------+
                    |  build_embeddings |  (new CLI)
                    |  (Module G)       |
                    +--------+----------+
                             |
                             v
+----------+    +-----------+-----------+    +------------------+
| analyze  | -> | hybrid_retrieve       | -> | compose + lint   |
| (Mod C)  |    | (semantic + keyword)  |    | (Mod E + F)      |
+----------+    | (Module G replaces D) |    +------------------+
                +-----------------------+

+-------------------+
| run_regressions   |  (new CLI, Module H)
| (golden fixtures) |
+-------------------+
```

Module G **replaces** the Phase 2 retriever's ranking path but preserves its keyword scoring as one input signal. The `rank_atoms` function in `pipeline/retriever.py` is refactored: keyword scoring extracted as a helper, hybrid retrieval and constrained reranking added as the new top-level flow.

Module H is independent of Module G. It exercises the full pipeline (analyze -> retrieve -> compose -> lint) against fixture data, comparing outputs against golden expectations.

### Embedding Lifecycle

1. Atoms ingested and atomized (Phase 1) -> reviewed and accepted (Phase 1).
2. User runs `build_embeddings` -> embeddings generated for all accepted atoms.
3. User edits an atom via `review_atoms` -> `text_canonical` changes -> hash becomes stale.
4. User runs `build_embeddings` again -> stale embeddings regenerated, current ones skipped.
5. Embeddings are never auto-generated. Always an explicit user action.

### Regression Safety Model

- **Default (mock) mode:** No LLM calls. Uses fixture expectations as mock responses. Fast, deterministic, safe for CI.
- **Live mode:** Real `claude -p` calls. Used when intentionally updating prompts. Output compared against golden expectations to measure impact.
- **Golden fixture update workflow:** When a prompt change is intentional and improves quality, the developer updates the golden fixture's expected outputs and adds a note to `metadata.json`.

### Migration Strategy

Phase 3 continues the numbered migration sequence from Phase 2:
- `007_atom_embeddings.sql` -- `atom_embeddings` table
- `008_jd_embedding.sql` -- `jd_embedding` BLOB column on `application_analysis`
- `009_background_tasks.sql` -- `background_tasks` table
- `010_regression_tables.sql` -- `regression_runs` and `regression_fixture_results` tables

Server applies pending migrations on startup (existing behavior).

---

## 8. Technical Considerations

### System Constraints (Inherited)

- **Local-first.** No data leaves the machine except via `claude -p` subprocess calls.
- **macOS only.**
- **Deterministic outputs.** Same inputs must produce same outputs. The reranker is a deterministic function of its inputs with no stochastic elements.
- **Fail closed.** Invalid or schema-failing output halts the current operation.
- **All LLM calls use `claude -p` subprocess.** Prompts versioned in `/prompts/`. Never inlined.
- **Schema validation mandatory** on all LLM output.
- **All SQLite writes transactional.**
- **Every run fully auditable.**

### Phase 3 Additional Constraints

- **Embeddings are local.** The embedding model runs locally on CPU. No embedding API calls.
- **Hybrid retrieval is additive.** Phase 2 keyword scoring remains in the reranker. Semantic recall is a new first-stage candidate expansion.
- **The reranker is a constrained optimization, not a sort.** Selection solves a coverage maximization problem, not a simple score-descending sort.
- **The regression harness is read-only.** Never writes to the real atom database or applications table. Operates against fixture data only.
- **The regression runner always uses `--skip-hitl`.** Any code path that requires user input will cause the runner to hang -- this is a bug, not a feature.
- **Prompt version pinning is retroactive.** Any run in `runs` must be reproducible using its logged prompt versions.
- **Golden JD set is version-controlled.** Changes tracked with comments in `metadata.json`.

### New Dependencies

| Package | Purpose | License |
|---------|---------|---------|
| `sentence-transformers` | Local embedding model (`all-MiniLM-L6-v2`) | Apache 2.0 |
| `numpy` | Vector math, BLOB serialization/deserialization | BSD |
| `torch` (transitive via sentence-transformers) | Model inference runtime | BSD |

`numpy` is already a transitive dependency of `sentence-transformers`. No other new dependencies are required.

### Integration Points

- **`pipeline/retriever.py`** -- Refactored to support hybrid retrieval. Existing `rank_atoms` keyword scoring preserved as a helper.
- **`pipeline/generate.py`** -- Updated to call hybrid retriever instead of keyword-only retriever.
- **`pipeline/hitl.py`** -- HITL Gate B display extended with `Sim` column and hybrid header.
- **`server/` endpoints** -- New routes for embedding management and regression runs.
- **`pipeline/cli.py`** -- New CLI commands: `build_embeddings`, `run_regressions`, `show_regression_report`, `diff_regression_reports`, `pin_prompts`.
- **`tests/golden/`** -- Restructured from flat files to per-fixture subdirectories.

### Existing Files Affected

| File | Change |
|------|--------|
| `pipeline/retriever.py` | Refactor: extract keyword scoring, add hybrid retrieval + constrained reranker |
| `pipeline/generate.py` | Update retrieval call to use hybrid path |
| `pipeline/hitl.py` | Extend HITL Gate B display |
| `pipeline/cli.py` | Add 5 new CLI commands |
| `server/main.py` | Add 6 new endpoints |
| `tests/golden/*` | Restructure flat files into per-fixture subdirectories |
| `tests/integration/test_golden_run.py` | Update to use new fixture path structure |

### New Files

| File | Purpose |
|------|---------|
| `pipeline/embeddings.py` | Embedding model wrapper, build pipeline |
| `pipeline/hybrid_retriever.py` | Hybrid retrieval and constrained reranker (or integrated into `retriever.py`) |
| `pipeline/regression.py` | Regression runner, diff, report generation |
| `db/migrations/007_atom_embeddings.sql` | `atom_embeddings` table |
| `db/migrations/008_jd_embedding.sql` | `jd_embedding` column |
| `db/migrations/009_background_tasks.sql` | `background_tasks` table |
| `db/migrations/010_regression_tables.sql` | `regression_runs` + `regression_fixture_results` |
| `tests/golden/senior_data_engineer/` | Golden fixture (migrated from flat files) |
| `tests/golden/engineering_manager/` | Golden fixture (new) |
| `tests/golden/staff_consultant/` | Golden fixture (new) |

---

## 9. Success Metrics

| Metric | Target | Measurement Method |
|--------|--------|--------------------|
| Embedding build speed | < 2 minutes for 100+ atoms on CPU | Timed `build_embeddings` run |
| Retrieval quality improvement | Higher must-have coverage on 2/3 golden fixtures vs. Phase 2 keyword-only | Coverage checklist comparison at HITL Gate B |
| Reranker determinism | Identical `run_selections` on repeated runs | Run `generate_assets --skip-hitl` twice, diff results |
| Regression runner speed (mock) | < 60 seconds for full golden set | Timed `run_regressions` run |
| Regression detection | Correctly reports FAIL on known-worse prompt | Substitute known-worse prompt, run regressions |
| Regression recovery | Returns to all-PASS after prompt restoration | Restore original prompt, run regressions |
| Regression diff accuracy | Correctly identifies improved/regressed metrics | Compare diff output against manual analysis |
| Test suite | All Playwright and pytest tests pass | CI run |
| Regression CI integration | `test_regression_harness_full` in CI suite, passing | CI run |

---

## 10. Testing Requirements

### Playwright (e2e -- Server Endpoints)

| Test | Endpoint | Assertion |
|------|----------|-----------|
| Embedding build trigger | `POST /embeddings/build` | Returns `task_id`, background task completes against fixture atoms |
| Embedding status | `GET /embeddings/status` | Returns correct counts (total, current, stale) after a build |
| Regression run trigger | `POST /regressions/run` | Triggers mock-mode run, returns `task_id` |
| Regression report | `GET /regressions/runs/{id}` | Returns correct report structure after completion |
| Regression diff | `GET /regressions/diff` | Returns correct diff structure given two fixture report IDs |

No real LLM calls or real embedding model calls in Playwright tests.

### pytest (Unit -- Pipeline)

| Test | Module | Assertion |
|------|--------|-----------|
| Embedding build correctness | G | Given fixture atoms, `build_embeddings` generates embeddings with correct `text_canonical_hash` |
| Embedding incremental skip | G | Re-running on unchanged set triggers zero new operations |
| Stale detection | G | Atom with changed `text_canonical` detected and regenerated |
| Hybrid retrieval candidates | G | Given fixture atoms with pre-computed embeddings and fixture JD query, expansion returns expected atoms |
| Reranker determinism | G | Identical inputs produce identical selection on every invocation |
| Coverage maximization | G | Atom covering 2 must-haves selected over atom covering 1 at higher raw score |
| Diversity constraint | G | 6 atoms from same `role_id` with `max_per_role=3` produces at most 3 from that role |
| Regression mock pass | H | 3 golden fixtures with matching expectations produce all-PASS |
| Regression failure detection | H | Fixture with mismatched composition output reports FAIL |
| Regression diff | H | Two reports with known differences produce correct diff with direction |
| Prompt version pinning | H | `runs` record with known versions produces correct prompt filenames |

### Regression Integration Test

`test_regression_harness_full`:
- Runs `run_regressions` in mock mode against all 3 golden fixtures with current prompt versions.
- Asserts all fixtures pass.
- Added to CI suite; must pass on every subsequent change to prompts, templates, or ranking logic.

---

## 11. Open Questions

| # | Question | Impact | Default if Unresolved |
|---|----------|--------|-----------------------|
| OQ-1 | Should the semantic similarity weight (default 0.20) be configurable per role archetype, or global? | Affects scoring granularity | Global default 0.20 for all archetypes |
| OQ-2 | How should the existing Phase 2 golden run integration test (`test_golden_run.py`) be adapted -- keep as-is pointing at the first fixture subdirectory, or merge into the regression harness? | Test organization | Adapt to point at first fixture subdirectory, keep separate from regression harness |
| OQ-3 | Should `build_embeddings` be auto-triggered after `review_atoms` accepts an atom, or remain strictly manual? | UX convenience vs. explicit control | Remain strictly manual per PRD constraint |
| OQ-4 | What are the 3 initial golden fixture role archetypes? The PRD mentions "distinct archetypes" but doesn't specify. | Fixture design | senior_data_engineer (migrated from Phase 2), engineering_manager (new), staff_consultant (new) |
| OQ-5 | Should regression FAIL block `git commit` via a pre-commit hook, or remain advisory? | Enforcement strictness | Advisory only -- developer decides |
| OQ-6 | How large will `torch` be as a transitive dependency? Is there a lighter alternative for CPU-only inference? | Disk space, install time | Accept torch; it is the standard runtime for sentence-transformers. Consider `onnxruntime` only if torch install proves problematic. |
