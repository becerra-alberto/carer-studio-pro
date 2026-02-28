# Phase 4.6 Architecture Decision Log

Generated from adversarial interview on 2026-02-25.
All decisions are binding inputs to the PRD and implementation.

---

## API Contracts

### Decision 1: Provider/model overrides on `/atoms/enrich` and `/atoms/score` are BINDING

The caller controls which provider and model are used. The registry is a fallback when
the caller omits the fields, not the only path.

**Constraints:**
- `atom_scores` and `enriched_atoms` tables record `provider_name` and `model_name` per row (migration scope expands)
- Auto-orchestration (Epic 3) forwards user model preference when auto-triggering score/enrich during generation
- `run_selections.enrichment_version` alone is insufficient — must also capture which model produced the enrichment
- Uniqueness on `atom_scores(atom_id, scorer_version)` must be revisited: same atom scored by different models may need different rows
- Related files: `server/models.py`, `server/main.py`, `pipeline/enricher.py`, `pipeline/atom_scorer.py`

---

### Decision 2: SSE is primary push channel; polling is authoritative fallback

SSE is the primary real-time channel for the GUI. `GET /tasks/{task_id}` remains valid
and canonical for the extension and CLI. Both must agree on state.

**Constraints:**
- SSE bus (Epic 1, Story 1.4) is load-bearing for the Pipeline view — not optional
- Every background task that publishes an SSE event must also update `background_tasks.status`
- SSE events are advisory; if the GUI misses an event (reconnect gap), it falls back to polling
- `GET /tasks/{task_id}` contract must not be removed or deprecated in this phase
- Related files: `server/main.py`, `server/tasks.py`

---

### Decision 3: Strict type stability. All response fields normalized at the query layer

No reliance on Pydantic coercion for type correctness. SQLite numeric fields are
explicitly cast before hitting the model.

**Constraints:**
- `pipeline/search.py` gets explicit `float(row["lint_score"]) if row["lint_score"] is not None else None` casts
- Every new Epic 5 endpoint must cast at query time, not at serialization time
- Contract tests assert `isinstance(result["lint_score"], float)` not just truthiness
- Applies to all score fields: `overall_score`, quality scores, enrichment `quality_score`, retrieval scores — all `float | None`, never `str`
- Related files: `pipeline/search.py`, `server/models.py`, `tests/e2e/test_phase2_endpoints.py`

---

## DB / Migrations

### Decision 4: Fresh-migration truth. `db/migrations/` is authoritative. Live DB is a dev artifact

`data/pipeline.db` is reproducible from source docs + re-ingestion. Schema cleanup is
safe. No compatibility shims needed.

**Constraints:**
- Migrations 017–019 written without defensive `IF NOT EXISTS` hedging
- Ghost `_migrations` rows in live DB are noise — no compatibility shims
- "Nuke and rebuild" (`rm data/pipeline.db && start-server`) is a valid recovery path
- Pre-implementation: verify migration sequence is internally consistent on a fresh DB
- Related files: `db/migrations/`, `pipeline/db/migrator.py`, `data/pipeline.db`

---

### Decision 5: `run_selections` (plural) is the single canonical table

`run_selection` (singular) is a ghost that only exists in the live dev DB. No code
queries the singular form — it appears only in function names, comments, and historical
Ralph documents. No migration action required.

**Constraints:**
- New migrations reference `run_selections` exclusively
- No code should ever query `run_selection` (singular)
- Test helpers named `_insert_run_selection()` are fine — function names, not table names
- Related files: `db/migrations/006_runs_pipeline.sql`, `pipeline/generate.py`

---

### Decision 6: `_migrations` is immutable. Applied migration filenames are permanent

Once a migration filename is in `_migrations`, it is a permanent historical artifact.
Never rename or remove applied migration files.

**Constraints:**
- Fix bugs via new numbered migrations — never edit or rename originals
- Ralph and contributors must treat migration files as append-only (like a commit log)
- Migrations 017, 018, 019 must be named correctly the first time
- Related files: `pipeline/db/migrator.py`, `db/migrations/`

---

## Frontend Expectations

### Decision 7: 8099 is the mandated contract. No runtime URL configurability in the extension

Extension always targets `http://localhost:8099`. Changing `CAREER_SERVER_PORT` breaks
the extension — documented and accepted.

**Constraints:**
- No settings UI for server URL in the extension
- GUI SPA is always at `http://localhost:8099/` in production
- CORS (Epic 1) must allow `http://localhost:8099` for same-origin production and `http://localhost:5173` for Vite dev
- Related files: `extension/manifest.json`, `server/config.py`

---

### Decision 8: Client-side validation required for manual capture

Empty `job_title`/`company` are blocked before submission with inline field-level
errors in the extension side panel.

**Constraints:**
- `extension/src/sidepanel.ts` needs inline validation logic before the fetch call
- Server 422 remains as a safety net with generic message
- Same pattern applies to any GUI manual capture flow
- Related files: `extension/src/sidepanel.ts`, `server/models.py`

---

### Decision 9: Versioned payload schema. `POST /capture` includes `schema_version`

Server rejects payloads from incompatible versions with a clear, specific error.

**Constraints:**
- `CaptureRequest` gains `schema_version: int` field — current value is `1`
- Server returns 422 with message `"schema_version X not supported, expected 1"` on mismatch
- Extension `sidepanel.ts` and `content.ts` always send `schema_version` in capture payloads
- Version bumps only on breaking changes (removed/renamed required fields), not additive changes
- The `url`/`source_url` normalization (Epic 5, Story 5.9) is a v1 compatibility patch — canonical field going forward is `source_url`
- Related files: `server/models.py`, `extension/src/content.ts`, `extension/src/background.ts`

---

## Auth / Security

### Decision 10: No auth. `localhost:8099` is trusted by definition

Any local process can call any endpoint. Explicit single-user local-first posture.

**Constraints:**
- No `Authorization` header, no token middleware, no credential management in Phase 4.6
- GUI SPA sends plain requests — no auth headers, no cookies
- If remote-server or multi-user ever becomes a requirement, auth must be added then
- Related files: `server/main.py`, `server/config.py`

---

### Decision 11: Auditability required. All mutation paths record actor and timestamp

Actor values are a closed enum: `"user"`, `"system"`, `"quality_gate"`, `"auto_orchestration"`.

**Constraints:**
- Atom review actions need an audit trail — new `atom_review_history` table or `actor`/`reviewed_at`/`notes` columns on `atoms`
- Gate approval/rejection records: `actor = "user"`, timestamp, and modifications — `run_gate_state.resolved_at` + actor must be explicit
- Quality repair accept/revert must POST back with actor and action (`"accepted_repair"` or `"reverted_repair"`)
- Enrichment triggers record `triggered_by`: `"user"` (manual) or `"auto_orchestration"` (generate flow)
- Related files: `server/main.py`, `db/migrations/`, `pipeline/hitl.py`

---

## Async + HITL Gates

### Decision 12: Durable background tasks. Tasks must survive server restarts

Lightweight durability: detect stale `running` tasks on startup and mark them `failed`.

**Constraints:**
- On server startup: scan `background_tasks` for rows stuck at `running` with `started_at` older than threshold → mark `failed` with `error = "Server restarted during execution"`
- Startup recovery check goes in `server/main.py` lifespan handler
- Generation pipeline checkpoint-resume (Epic 2) provides deeper recovery for runs — gate state persists in `run_gate_state`
- Scoring/enrichment tasks are not resumable mid-batch — they restart from scratch (idempotent: already-scored atoms are skipped)
- Stale threshold configurable via `CAREER_TASK_STALE_THRESHOLD_SECONDS` (default: 300)
- Verify `background_tasks.started_at` column exists (migration 009) — add if missing
- Related files: `server/main.py`, `server/tasks.py`, `pipeline/generate.py`

---

### Decision 13: `generate` is the single owner of all run DB writes. `deliverer` is filesystem-only

All DB writes (run status, run_outputs rows, finalization) happen in `generate.py`
Stage 11 inside a single transaction. Deliverer returns a result struct.

**Constraints:**
- `pipeline/deliverer.py` removes all `run_outputs` INSERT and `runs` UPDATE statements
- `deliverer` returns `DeliveryResult` with file paths, timestamps, and delivery metadata
- `generate.py` Stage 11 receives `DeliveryResult` and commits all DB writes atomically
- Filesystem delivery precedes DB commit — delivery success but commit failure is recoverable; the reverse is impossible
- Epic 2 gate finalization follows the same pattern: all DB state transitions through `generate.py`
- Related files: `pipeline/deliverer.py`, `pipeline/generate.py`

---

### Decision 14: `dealbreakers` is optional metadata

If the analyzer produces it, Gate A surfaces it. No schema enforcement, no blocking
behavior.

**Constraints:**
- `pipeline/models/analysis.py` adds `dealbreakers: list[str] | None = None`
- Gate A serialized state in `run_gate_state` includes `dealbreakers` when non-null
- GUI Gate A shows "Potential Concerns" section only when `dealbreakers` is non-empty
- `checklist.py` and `hitl.py` references made defensive: `analysis.get("dealbreakers") or []`
- No analyzer prompt changes required
- Gate A does NOT block on dealbreakers — advisory only
- Related files: `pipeline/checklist.py`, `pipeline/hitl.py`, `pipeline/models/analysis.py`

---

## SSE

### Decision 15: SSE is GUI-only. Extension continues with existing request/response model

No SSE changes to extension code in Phase 4.6.

**Constraints:**
- `extension/src/sidepanel.ts` and `extension/src/background.ts` untouched by SSE work
- `GET /api/v1/events/stream` is only consumed by the React SPA
- Extension notifications remain synchronous — confirmation comes from `POST /capture` response
- Extension CORS allowance remains `chrome-extension://` — SSE endpoint needs `localhost` CORS only
- Related files: `server/main.py`, `extension/src/sidepanel.ts`

---

### Decision 16: Best-effort, at-most-once, no replay. SSE events are fire-and-forget

Polling (`GET /tasks/{task_id}`) is the authoritative source of truth. SSE is advisory.

**Constraints:**
- No `id` field on SSE events — no `Last-Event-ID` reconnect protocol
- No event log, no ring buffer, no replay endpoint
- GUI SSE hook reconciles missed events by invalidating TanStack Query caches on reconnect
- 30-second ping is the keepalive — client reconnects if 2+ pings are missed
- GUI never treats SSE as ground truth — always falls back to authoritative REST endpoints
- Related files: `server/main.py`, `server/models.py`, `tests/e2e/`
