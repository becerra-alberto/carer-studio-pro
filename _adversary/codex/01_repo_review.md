## 1) Repo map (key modules/files and what they do)

| Area | Key files | What it does |
|---|---|---|
| Runtime API | [server/main.py](/Users/developer/Tools/Carer-Studio-Pro/server/main.py), [server/models.py](/Users/developer/Tools/Carer-Studio-Pro/server/models.py), [server/tasks.py](/Users/developer/Tools/Carer-Studio-Pro/server/tasks.py), [server/config.py](/Users/developer/Tools/Carer-Studio-Pro/server/config.py) | FastAPI server, request/response models, background-task persistence, server env/config. |
| Core pipeline orchestrator | [pipeline/generate.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/generate.py) | End-to-end run orchestration: retrieve -> compose -> lint/quality -> HITL -> render -> deliver -> persist run state. |
| Ingestion/atomization | [pipeline/ingest.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/ingest.py), [pipeline/atomizer.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/atomizer.py), [pipeline/dedup.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/dedup.py) | Imports source docs into artifacts/segments, extracts atoms via LLM, then deduplicates exact/near dupes. |
| Analysis/retrieval | [pipeline/analyzer.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/analyzer.py), [pipeline/retriever.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/retriever.py), [pipeline/hybrid_retriever.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/hybrid_retriever.py), [pipeline/embeddings.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/embeddings.py) | JD analysis, keyword ranking, semantic+keyword hybrid expansion/rerank, embedding build/cache. |
| Composition/delivery | [pipeline/composer.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/composer.py), [pipeline/linter.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/linter.py), [pipeline/quality_gate.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/quality_gate.py), [pipeline/renderer.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/renderer.py), [pipeline/deliverer.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/deliverer.py) | LLM composition, structural/quality checks, PDF rendering, filesystem delivery + DB output writes. |
| Enrichment/scoring | [pipeline/enricher.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/enricher.py), [pipeline/atom_scorer.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/atom_scorer.py) | Phase 4.5 atom scoring and enrichment with review verdicts. |
| Intelligence provider layer | [pipeline/intelligence/protocol.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/intelligence/protocol.py), [pipeline/intelligence/registry.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/intelligence/registry.py), [pipeline/intelligence/claude_subprocess.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/intelligence/claude_subprocess.py), [pipeline/intelligence/mock_provider.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/intelligence/mock_provider.py) | Stage-to-provider routing, health checks, real/mock provider adapters. |
| Operational CLI | [pipeline/cli.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/cli.py), [pyproject.toml](/Users/developer/Tools/Carer-Studio-Pro/pyproject.toml) | Entrypoints for ingest/review/analyze/generate/status/search/regression/server/intelligence/scoring/enrichment. |
| Persistence contracts | [db/migrations/001_initial_schema.sql](/Users/developer/Tools/Carer-Studio-Pro/db/migrations/001_initial_schema.sql) through [db/migrations/016_expand_task_types.sql](/Users/developer/Tools/Carer-Studio-Pro/db/migrations/016_expand_task_types.sql), [pipeline/db/migrator.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/db/migrator.py) | SQLite schema + migration runner; `_migrations` is source of applied migration history. |
| Extension client | [extension/src/content.ts](/Users/developer/Tools/Carer-Studio-Pro/extension/src/content.ts), [extension/src/background.ts](/Users/developer/Tools/Carer-Studio-Pro/extension/src/background.ts), [extension/src/sidepanel.ts](/Users/developer/Tools/Carer-Studio-Pro/extension/src/sidepanel.ts), [extension/manifest.json](/Users/developer/Tools/Carer-Studio-Pro/extension/manifest.json) | LinkedIn extraction, tab scan, `/capture` posting UI. |
| Contract verification tests | [tests/e2e/test_phase2_endpoints.py](/Users/developer/Tools/Carer-Studio-Pro/tests/e2e/test_phase2_endpoints.py), [tests/e2e/test_phase3_endpoints.py](/Users/developer/Tools/Carer-Studio-Pro/tests/e2e/test_phase3_endpoints.py), [tests/e2e/test_enrichment_api.py](/Users/developer/Tools/Carer-Studio-Pro/tests/e2e/test_enrichment_api.py), [tests/e2e/test_intelligence_api.py](/Users/developer/Tools/Carer-Studio-Pro/tests/e2e/test_intelligence_api.py), [tests/e2e/test_phase4_endpoints.spec.ts](/Users/developer/Tools/Carer-Studio-Pro/tests/e2e/test_phase4_endpoints.spec.ts) | Current API behavior expectations; several tests also encode historical schema drift assumptions. |

## 2) Contract inventory (DB schema, API routes, event payloads, config/env)

### DB schema (truth on ground from migrations + code)
Core tables:
- `artifacts`, `segments`, `roles`, `atoms`, `atom_sources`, `applications`, `failed_atomization`
- `application_analysis`
- `runs`, `run_selections`, `run_outputs`
- `atom_embeddings`, `background_tasks`
- `regression_runs`, `regression_fixture_results`
- `application_status_history`, `application_feedback`
- `cache`, `enriched_atoms`, `atom_scores`
- `_migrations`

Important DB contracts:
- `applications.status` allowed: `captured|drafted|applied|interviewing|rejected|offer`.
- `background_tasks.task_type` allowed: `build_embeddings|run_regressions|analyze_jd|enrich_atoms|score_atoms`.
- `application_analysis.status`: `draft|confirmed`.
- `runs.status`: `in_progress|success|failed|aborted`.
- `regression_* status`: `pass|warn|fail`.
- `enriched_atoms.review_verdict`: `pending_review|passed|flagged|accepted|reverted`.
- `atom_scores` unique `(atom_id, scorer_version)`, `enriched_atoms` unique `(atom_id, enrichment_version)`.

Observed persistence drift signal:
- checked-in DB `data/pipeline.db` has both `run_selection` and `run_selections`, and historical 006 migration filenames in `_migrations` not present in current `db/migrations`.

### API routes (FastAPI)
From [server/main.py](/Users/developer/Tools/Carer-Studio-Pro/server/main.py):
- `POST /capture`
- `GET /status`
- `POST /analyze`
- `GET /analysis/{application_id}`
- `GET /runs`
- `GET /runs/{run_id}`
- `POST /runs/{run_id}/abort`
- `POST /embeddings/build`
- `GET /embeddings/status`
- `GET /tasks/{task_id}`
- `POST /regressions/run`
- `GET /regressions/runs`
- `GET /regressions/runs/{regression_run_id}`
- `GET /regressions/diff`
- `GET /dashboard`
- `POST /applications/{application_id}/status`
- `GET /applications/search`
- `GET /atoms/health`
- `POST /atoms`
- `PATCH /atoms/{atom_id}/retire`
- `GET /intelligence/status`
- `GET /intelligence/providers`
- `GET /atoms/enrichment/status`
- `GET /atoms/{atom_id}/enrichment`
- `GET /atoms/{atom_id}/scores`
- `POST /atoms/enrich`
- `POST /atoms/score`

### Async/event/task contracts
No SSE/WebSocket/streaming endpoints detected in `server/` or `pipeline/`.
Async is polling-based:
- Trigger endpoints return `task_id`.
- Client polls `GET /tasks/{task_id}` for `pending|running|completed|failed`.
- Background execution uses FastAPI `BackgroundTasks` in-process.

### Extension message/event payloads
From extension TS:
- Runtime message: `{ action: "scan-tabs" }` from sidepanel -> service worker.
- Content extraction message: `{ action: "extract-job" }` service worker -> content script.
- Capture POST payload includes:
  - `job_title`, `company`, `location`, `description`, `source_url`, `captured_at`, `linkedin_job_id`, `work_arrangement`, `employment_type`, `seniority_level`.

### Config/env contracts
Server/runtime:
- `CAREER_DB_PATH`, `CAREER_SERVER_PORT`, `CAREER_LOG_PATH`, `CAREER_DEBUG`
- `CAREER_LOG_LEVEL`, `CAREER_INBOX_PATH`, `CAREER_DELIVERY_BASE_PATH`
- `CAREER_WARM_INDEX`, `CAREER_CACHE_ENABLED`, lint threshold env vars
- Intelligence stage envs: `CAREER_*_PROVIDER`, `CAREER_*_MODEL`
- `CAREER_TEST_MODE` (forces mock provider routing)
- `CLAUDE_CLI_PATH` for subprocess provider and llm wrapper

Extension:
- Hardcoded default `http://localhost:8099` and host permission only on `http://localhost:8099/*`.

## 3) Risk register (top 15)

| # | Risk | Evidence path(s) | How to validate quickly |
|---|---|---|---|
| 1 | **Migration history drift between fresh DB and long-lived DB** may produce inconsistent runtime behavior. | [db/migrations/006_runs_pipeline.sql](/Users/developer/Tools/Carer-Studio-Pro/db/migrations/006_runs_pipeline.sql), [tests/e2e/test_phase2_endpoints.py](/Users/developer/Tools/Carer-Studio-Pro/tests/e2e/test_phase2_endpoints.py), checked DB `data/pipeline.db` `_migrations` includes removed 006 files and both `run_selection`/`run_selections`. | Create fresh DB, run migrations, compare `.schema` and `_migrations` to `data/pipeline.db`; run Phase2 e2e against both DB states. |
| 2 | **`/atoms/enrich` and `/atoms/score` request fields `provider/model` are accepted but ignored** (API contract mismatch). | [server/models.py](/Users/developer/Tools/Carer-Studio-Pro/server/models.py), [server/main.py](/Users/developer/Tools/Carer-Studio-Pro/server/main.py) | Call `/atoms/enrich` with distinct provider/model overrides; inspect created task params/result and provider used in persisted rows. |
| 3 | **Duplicate `retire_atom_cli` definitions**; later one silently overrides earlier logic. | [pipeline/cli.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/cli.py) | `python3 -c "import pipeline.cli as c; print(c.retire_atom_cli.__code__.co_firstlineno)"`. |
| 4 | **Two separate atom health implementations** can drift and return inconsistent metrics. | [pipeline/atom_ops.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/atom_ops.py), [pipeline/atom_health.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/atom_health.py), [server/main.py](/Users/developer/Tools/Carer-Studio-Pro/server/main.py) | Run both functions on same DB fixture; diff JSON outputs. |
| 5 | **Scoring math likely double-applies rubric weights in hybrid reranker** (`keyword_coverage_score` already weighted in retriever). | [pipeline/retriever.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/retriever.py), [pipeline/hybrid_retriever.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/hybrid_retriever.py) | Unit test with controlled atoms comparing expected raw-vs-weighted formula; assert ranking stability. |
| 6 | **Run finalization writes happen in two modules** (`deliverer` and `generate`) risking conflicting run state/outputs. | [pipeline/deliverer.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/deliverer.py), [pipeline/generate.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/generate.py) | Inject failure between deliverer DB commit and generate final update; verify final run status/outputs correctness. |
| 7 | **Background task durability is weak** (in-process `BackgroundTasks` only; restart loses in-flight jobs). | [server/main.py](/Users/developer/Tools/Carer-Studio-Pro/server/main.py), [server/tasks.py](/Users/developer/Tools/Carer-Studio-Pro/server/tasks.py) | Start long task, kill server, restart, poll task; confirm task remains stuck `running/pending` without recovery. |
| 8 | **No authn/authz on local API**; any local process can mutate data. | [server/main.py](/Users/developer/Tools/Carer-Studio-Pro/server/main.py), [server/config.py](/Users/developer/Tools/Carer-Studio-Pro/server/config.py) | Curl `POST /capture` and mutation endpoints from arbitrary local process; confirm unrestricted access. |
| 9 | **Extension/server port coupling**: extension fixed to `8099`; server can move via env/CLI, causing silent extension failures. | [extension/src/selectors.ts](/Users/developer/Tools/Carer-Studio-Pro/extension/src/selectors.ts), [extension/manifest.json](/Users/developer/Tools/Carer-Studio-Pro/extension/manifest.json), [server/config.py](/Users/developer/Tools/Carer-Studio-Pro/server/config.py) | Run server on non-8099, open extension capture flow, observe network failures. |
| 10 | **Manual sidepanel capture can send `null` for required fields** (`job_title/company`) and trigger 422 UX failures. | [extension/src/sidepanel.ts](/Users/developer/Tools/Carer-Studio-Pro/extension/src/sidepanel.ts), [server/models.py](/Users/developer/Tools/Carer-Studio-Pro/server/models.py) | Submit empty manual form; verify 422 and user-facing message quality. |
| 11 | **Task helper docs are stale vs actual DB constraint** (mentions only older task types). | [server/tasks.py](/Users/developer/Tools/Carer-Studio-Pro/server/tasks.py), [db/migrations/016_expand_task_types.sql](/Users/developer/Tools/Carer-Studio-Pro/db/migrations/016_expand_task_types.sql) | Lint/doc consistency check; add unit test asserting allowed task types list. |
| 12 | **Search API `lint_score` type drift** (`str|None` extracted, model expects `Optional[float]` via coercion). | [pipeline/search.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/search.py), [server/models.py](/Users/developer/Tools/Carer-Studio-Pro/server/models.py) | Add strict typing test on response JSON (ensure numeric type), or disable coercion and run tests. |
| 13 | **Dealbreaker logic appears orphaned**: checklist/HITL expect `dealbreakers`, analysis model/rubric doesn’t define it. | [pipeline/checklist.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/checklist.py), [pipeline/hitl.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/hitl.py), [pipeline/models/analysis.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/models/analysis.py) | Trace analyzer output schema and confirm whether dealbreakers can ever be produced/persisted. |
| 14 | **Provider health fallback semantics are bypassed in status endpoints** by direct private method usage. | [server/main.py](/Users/developer/Tools/Carer-Studio-Pro/server/main.py), [pipeline/intelligence/registry.py](/Users/developer/Tools/Carer-Studio-Pro/pipeline/intelligence/registry.py) | Compare output of `/intelligence/status` to `registry.get_provider(stage)` behavior under failing provider setup. |
| 15 | **Test suite itself encodes stale schema assumptions**, reducing trust in green CI as proof of production behavior. | [tests/e2e/test_phase2_endpoints.py](/Users/developer/Tools/Carer-Studio-Pro/tests/e2e/test_phase2_endpoints.py), [db/migrations/006_runs_pipeline.sql](/Users/developer/Tools/Carer-Studio-Pro/db/migrations/006_runs_pipeline.sql) | Run e2e suite against truly fresh DB and remove compatibility patch helpers; measure breakages. |

## 4) Questions to ask before approving PRD changes (must-answer set)

1. Is the authoritative DB contract “fresh migration set” or “backward-compatible with historical local DBs”?
2. Do we officially support both `run_selection` and `run_selections`, or should one be migrated away?
3. Should `/atoms/enrich` and `/atoms/score` provider/model overrides be honored end-to-end, or removed from API models?
4. Is background execution allowed to be best-effort/in-process, or do we need durable resumable workers?
5. What is the security model for local API mutation endpoints (same-user-only, token, none)?
6. Should extension server URL/port be configurable at runtime, or is `8099` mandated permanently?
7. What are the exact run state ownership boundaries between `deliverer` and `generate`?
8. Are hybrid retrieval component scores meant to be raw or pre-weighted? Which formula is canonical?
9. Do we need `dealbreakers` as a first-class analysis contract? If yes, where is it stored and validated?
10. Should search responses guarantee numeric `lint_score` in JSON, or is string coercion acceptable?
11. Which atom health implementation is canonical, and should one be deleted?
12. Are duplicated CLI commands acceptable in this monolithic CLI file, or do we enforce one symbol per command?
13. Is regression harness expected to validate against mocks only, or must live mode be CI-gated?
14. What migration policy applies when files are renamed/removed but existing `_migrations` rows persist?
15. For PRD changes touching endpoints: do we require e2e contract tests first, or can behavior drift with only unit coverage?

