# Phase 4 PRD: Speed & Session Intelligence, Application Tracker, Atom Health & Quality Feedback

**Modules:** I (Speed & Session Intelligence), J (Application Tracker & Search Intelligence), K (Atom Database Health & Incremental Capture), L (Quality Feedback Loop)
**Phase:** 4 of 5
**Status:** Planned
**Date:** 2026-02-23
**Depends on:** Phase 3 complete (Modules G--H merged)

---

## 1. Design Decisions

Autonomous decisions made during PRD formulation, with rationale.

### DD-1: Atom Retirement Column

**Choice:** Add a new `retirement_status TEXT` column on the `atoms` table. Do not repurpose the existing `confidential INTEGER` column.

**Rationale:**
- The existing `confidential` column (`INTEGER NOT NULL DEFAULT 0`) is a binary flag that marks atoms as confidential for content filtering. It has a clear, stable semantic and existing application code depends on it.
- Retirement is a separate concern: a retired atom is excluded from retrieval entirely, while a confidential atom may still be retrieved but handled differently in composition.
- The `retirement_status` column is nullable: `NULL` means active (the default for all existing atoms), `'retired'` means excluded from retrieval. This avoids a data migration -- all existing rows implicitly remain active.
- Both `retriever.py` (`rank_atoms` query at line 213) and `hybrid_retriever.py` (`expand_candidates` query at line 82) currently filter by `review_status = 'accepted'`. Phase 4 adds `AND (retirement_status IS NULL)` to both queries.
- The `atom_health` report distinguishes retired atoms from active ones in its statistics.

### DD-2: Parallel Composition Model

**Choice:** Use `concurrent.futures.ThreadPoolExecutor` to run `compose_resume` and `compose_cover_letter` in parallel within `generate_assets`.

**Rationale:**
- Currently `generate.py` (lines 500--529) calls `compose_resume` then `compose_cover_letter` sequentially. Each call invokes `claude -p` via `pipeline/llm.py`, which is a subprocess wait (I/O-bound). Sequential execution means the user waits ~60 seconds for two ~30-second calls.
- `ThreadPoolExecutor` is safe here because the subprocess calls are I/O-bound. No shared mutable state: each composer receives its own copy of the atoms/analysis dicts. The thread pool merely waits on two independent `subprocess.run()` calls.
- `ThreadPoolExecutor` is stdlib (`concurrent.futures`). No new dependency.
- Falls back gracefully to sequential execution on failure: if one future raises, the other is still collected. Error handling remains per-document (resume error does not prevent cover letter from completing or vice versa).
- Expected speedup: ~50% reduction in composition wall time (from ~60s to ~30s).

### DD-3: Async `analyze_jd`

**Choice:** Use `subprocess.Popen` (not `os.fork`) for background JD analysis.

**Rationale:**
- `os.fork()` crashes when PyTorch (loaded by `sentence-transformers` for the embedding index) has initialized its thread pool. Since Phase 3, PyTorch is a transitive dependency and may be imported in the same Python process.
- `subprocess.Popen` spawns a fresh Python process with no inherited state from the parent. It avoids the PyTorch fork-safety issue entirely.
- The CLI command writes a `background_tasks` record with `status = pending`, spawns the analysis subprocess, and returns the `task_id` immediately.
- The subprocess updates the task record to `running`, then `completed` or `failed` on finish.
- The user polls via `analyze-jd --status <task_id>` or the existing `GET /tasks/{task_id}` server endpoint.
- Multiple `analyze_jd` calls can run concurrently for different applications.

### DD-4: Content Hash Caching

**Choice:** Use `sha256(jd_text + prompt_version + model_identifier)` as the cache key, stored in a dedicated `cache` table.

**Rationale:**
- The cache key covers all inputs that affect LLM output: the JD text, the prompt version (filename hash), and the model identifier. If any of these change, the cache misses and the LLM is invoked fresh.
- Cache entries store the full validated JSON output. The cache is checked before LLM invocation in `pipeline/llm.py` and populated after successful schema validation.
- Cache lookup is a single SQLite SELECT by primary key (the hash). Cache write is a single INSERT OR REPLACE.
- The `cache` table includes a `created_at` column for future expiry policies. Phase 4 does not enforce expiry automatically but includes a `--clear-cache` flag on relevant CLI commands.
- Cache invalidation is deterministic: changing the prompt file creates a new version hash, which produces a new cache key. No manual invalidation needed for prompt updates.

### DD-5: `applications.status` Expansion

**Choice:** Add `interviewing` status to the `applications.status` CHECK constraint via a table-recreation migration (CREATE-INSERT-DROP-RENAME pattern).

**Rationale:**
- The existing CHECK constraint on `applications.status` (in `001_initial_schema.sql`, line 88) only allows `('captured', 'drafted', 'applied', 'rejected', 'offer')`. Module J's application tracker needs `interviewing` as an intermediate status between `applied` and `rejected`/`offer`.
- SQLite does not support `ALTER TABLE` to modify CHECK constraints. The only safe approach is: CREATE new table with updated constraint, INSERT SELECT from old table, DROP old table, ALTER TABLE RENAME new to old.
- The same migration creates the `application_status_history` table for tracking all status transitions with timestamps, the actor (user or system), and optional notes.
- Existing indexes on `applications.status` are recreated in the new table definition.

### DD-6: Dashboard Query Performance

**Choice:** Add `idx_run_selections_atom_id` index on `run_selections(atom_id)`; use materialized CTEs rather than persistent SQLite views.

**Rationale:**
- The status dashboard and atom-usage analytics join across `applications`, `runs`, `run_selections`, `run_outputs`, and `atoms`. The `run_selections` table is queried by both `run_id` (existing index `idx_run_selections_run_id`) and `atom_id` (no existing index). The new index covers the atom-usage analytics path.
- SQLite views are syntactic only (no materialization). Persistent views would add schema complexity with no performance benefit. CTEs within the dashboard query functions give the same readability benefit and are self-contained.
- The dashboard queries are read-only and bounded by the number of applications (typically <100), so they complete in single-digit milliseconds even without additional optimization.

---

## 2. Introduction / Overview

### Problem Statement

Phase 3 delivers a reliable, regression-tested pipeline with hybrid semantic retrieval. However, three gaps prevent it from being a daily-driver tool for a real job search:

1. **Friction accumulates.** Every application involves multiple sequential waits (analysis LLM call, retrieval, two composition LLM calls, linting) interspersed with HITL gates. Each gate is valuable for correctness, but the dead time between gates makes the experience feel slow. Users stop using tools that feel clunky even when the output is excellent.

2. **The search has no memory beyond individual runs.** After Phase 3, every detail of a single run is auditable. But there is no view that answers: how many applications this week? Which companies have I applied to? What is my lint score trend? Which atoms are never selected? This intelligence exists in the database but has no surface. The user coordinates their job search in their head or in a spreadsheet.

3. **The atom database decays invisibly.** Atoms that were strong six months ago may be outdated. New work and responsibilities are never captured because there is no lightweight path to add or update atoms outside of a full ingestion cycle. The database grows stale without any signal.

### Solution

Phase 4 introduces four modules that address these gaps:

- **Module I (Speed & Session Intelligence):** Parallel composition, async analysis, content-hash caching, warm embedding index, and streamlined HITL gates. The pipeline feels fast and responsive without compromising correctness.

- **Module J (Application Tracker & Search Intelligence):** Status dashboard, status history tracking, company/atom/role analytics, lint score trends, search/filter, and a pre-application checklist. The job search becomes legible.

- **Module K (Atom Database Health & Incremental Capture):** Health reporting, manual atom capture, $EDITOR-based atom editing, atom retirement, and post-run capture prompts. The atom database stays fresh.

- **Module L (Quality Feedback Loop):** Application outcome recording, rejection feedback capture, low-traction pattern detection, and cross-run diffing for real applications. Feedback compounds into intelligence.

---

## 3. Goals

| ID | Goal | Measurable Target |
|----|------|-------------------|
| G-1 | Reduce composition wall time | Parallel composition completes in <= 55% of sequential baseline on 3 consecutive runs |
| G-2 | Enable non-blocking JD analysis | `analyze-jd --async` returns a task ID within 2 seconds; analysis completes in background |
| G-3 | Eliminate redundant LLM calls | Re-running `analyze-jd` on an unchanged JD hits cache (zero LLM invocations); cache miss on changed JD |
| G-4 | Reduce cold-start latency | `generate-assets` with warm embedding index starts retrieval within 3 seconds of invocation |
| G-5 | Streamline HITL gates | Confirming the default action at any gate requires a single Enter keypress |
| G-6 | Make job search legible | `status` command displays applications by status, weekly/monthly counts, and avg lint score in < 2 seconds |
| G-7 | Enable status tracking | `update-status` records transitions in `application_status_history` with timestamps |
| G-8 | Surface atom usage patterns | `insights` command shows most/least selected atoms and never-selected atoms |
| G-9 | Detect stale atom database | `atom-health` reports age distribution, pending count, zero-selection atoms, and coverage gaps |
| G-10 | Enable lightweight atom capture | `add-atom` creates a pending atom with `manual_entry` source in < 5 seconds |
| G-11 | Enable atom retirement | Retired atoms excluded from retrieval in both `retriever.py` and `hybrid_retriever.py` |
| G-12 | Close the feedback loop | Application outcomes and rejection feedback are queryable alongside run data |

---

## 4. User Stories

### Module I: Speed & Session Intelligence

**US-1:** As a user, I want composition to run in parallel after I confirm Gate B, so that Gate C appears in roughly half the current wait time.

**US-2:** As a user, I want to run `analyze-jd --async` and immediately move on, knowing the analysis will be ready when I come back. I should be able to queue multiple analyses without waiting.

**US-3:** As a user, when I re-run analysis on an unchanged JD, the result should return instantly from cache without invoking the LLM.

**US-4:** As a user, I want the embedding index to stay warm between runs in the same session, so the first retrieval is fast and subsequent ones are near-instant.

**US-5:** As a user, I want HITL gates to feel like decisions, not ceremonies. Pressing Enter at any gate should confirm the most common action. Typing a hotkey should be required only for less common actions (edit, abort).

### Module J: Application Tracker & Search Intelligence

**US-6:** As a user, I want to run `status` and immediately see where I am in my job search: applications by status, time since last application, weekly/monthly counts, average lint score, and applications in intermediate states.

**US-7:** As a user, I want to update an application's status with a single command and optional note, and have every transition recorded with a timestamp.

**US-8:** As a user, I want to see which companies I have applied to before, and which atoms I use most and least across all applications.

**US-9:** As a user, I want to see which role archetypes and seniority levels I am targeting, to detect if I am spreading too thin or consistently applying above/below my intended level.

**US-10:** As a user, I want to see my lint score trend across recent runs and receive periodic insights about response rates by archetype, lint score patterns, and atom freshness.

**US-11:** As a user, I want to search my application history by company, role title, status, date range, or atom used.

**US-12:** As a user, I want a pre-application checklist that warns me before generating assets if: the atom database is stale (no ingestion in 60+ days), the review queue has 10+ unprocessed atoms, the JD was captured 14+ days ago, or the analysis contains unacknowledged dealbreakers.

### Module K: Atom Database Health & Incremental Capture

**US-13:** As a user, I want `atom-health` to report: last ingestion date, atoms by recency bucket, pending atom count, unquantified atoms (no metrics), zero-selection atoms (dead weight), and roles with no accepted atoms (coverage gaps).

**US-14:** As a user, I want to add a new atom directly from the terminal without running a full ingestion cycle, with `review_status = pending` and a `manual_entry` source.

**US-15:** As a user, I want to edit an existing atom in `$EDITOR`, have its `updated_at` refreshed and its embedding flagged as stale.

**US-16:** As a user, I want to retire atoms that are no longer relevant, excluding them from retrieval without deleting their provenance.

**US-17:** As a user, after a generation run with uncovered must-haves, I want the system to prompt me to add atoms for the gaps, creating a feedback loop where every application improves the database for the next one.

### Module L: Quality Feedback Loop

**US-18:** As a user, I want to record qualitative feedback against an application (recruiter screen booked, rejected with specific feedback, etc.) linked to the application record and the atoms used.

**US-19:** As a user, I want the system to flag when I am repeatedly applying to similar roles with low traction, based on role archetype and seniority patterns in my rejection history.

**US-20:** As a user, I want to compare two runs for the same application to see what changed in atom selection, coverage, and lint scores, using the existing `diff_regression_reports` infrastructure adapted for real applications.

---

## 5. Functional Requirements

### Module I: Speed & Session Intelligence

**FR-1: Parallel Resume + Cover Letter Composition**
Refactor `generate_assets` (in `pipeline/generate.py`, lines 500--529) to run `compose_resume` and `compose_cover_letter` concurrently via `concurrent.futures.ThreadPoolExecutor`:
- Submit both composition calls as futures immediately after Gate B confirmation.
- Collect results with `as_completed()`. If one raises, the other is still awaited and its result preserved.
- Prompt version and model version recording happens after both futures complete, using the same pattern as the current sequential flow.
- The `timing_breakdown` records `composition_parallel_ms` (wall time for both) alongside individual `composition_resume_ms` and `composition_cover_letter_ms`.
- No shared mutable state between the two calls. Each receives its own copy of `analysis_dict` and `atoms_dicts`.
- Fallback: if `ThreadPoolExecutor` initialization fails (e.g., OS thread limit), fall back to sequential execution with a warning log.

**FR-2: Async `analyze_jd` via `subprocess.Popen`**
Add `--async` flag to the `analyze-jd` CLI command:
- When `--async` is passed, the CLI:
  1. Creates a `background_tasks` record with `task_type = 'analyze_jd'`, `status = 'pending'`.
  2. Spawns a new Python subprocess via `subprocess.Popen` that runs the analysis.
  3. Prints the `task_id` and exits immediately.
- The subprocess updates the task to `running`, performs the analysis (including LLM call and schema validation), writes the `application_analysis` record, then updates the task to `completed` or `failed`.
- Add `analyze-jd --status <task_id>` to poll task status from the CLI.
- Without `--async`, `analyze-jd` behaves as before (blocking, synchronous).
- Multiple async analyses can run concurrently for different applications.
- Background task type `'analyze_jd'` is added to the `background_tasks.task_type` CHECK constraint via migration.

**FR-3: Content-Hash Caching for Analysis LLM Calls**
Implement a content-hash cache in `pipeline/llm.py`:
- Cache key: `sha256(jd_text + prompt_version + model_identifier)`.
- Before invoking `claude -p`, check the `cache` table for a matching key.
- On cache hit: return the stored JSON output directly (skip LLM call). Log `CACHE_HIT` with the cache key.
- On cache miss: invoke `claude -p` as normal. After successful schema validation, write the result to the `cache` table. Log `CACHE_MISS`.
- The cache stores: `cache_key` (TEXT PK), `output_json` (TEXT), `prompt_file` (TEXT), `created_at` (TEXT ISO timestamp).
- Add `--no-cache` flag to `analyze-jd` and `generate-assets` to bypass the cache.
- Add `--clear-cache` flag to `analyze-jd` to delete all cache entries.
- Cache entries are never automatically expired in Phase 4. The `created_at` column enables future expiry policies.

**FR-4: Warm Embedding Index (Session-Persistent Model Loading)**
Keep the `sentence-transformers` model and the atom embedding matrix in memory for the duration of a pipeline session:
- On first retrieval call within a session, load the model and read all embeddings from `atom_embeddings` into a NumPy matrix. Store both on a module-level singleton.
- On subsequent retrieval calls, reuse the cached model and matrix.
- If `atom_embeddings` has been modified since the last load (detected via a generation counter or MAX(generated_at) comparison), invalidate and reload.
- The warm index is used by `hybrid_retriever.py` (`expand_candidates`). The public API remains unchanged.
- Add `CAREER_WARM_INDEX` env var (default `1`). Set to `0` to disable warm indexing (cold load on every call, for testing).

**FR-5: Streamlined HITL Gate UX**
Modify all three HITL gates (A, B, C) in `pipeline/hitl.py`:
- Change the prompt from `[C]onfirm  [E]dit  [A]bort >` to `[Enter=Confirm]  [E]dit  [A]bort >`.
- Pressing Enter (empty input) triggers the `confirm` action.
- All other hotkeys remain unchanged: `e`/`edit` for edit, `a`/`abort` for abort.
- The default action is always the most common action for that gate:
  - Gate A: Confirm analysis.
  - Gate B: Confirm selection.
  - Gate C: Confirm lint pass (or accept lint warnings).
- `skip_hitl` behavior is unchanged.

### Module J: Application Tracker & Search Intelligence

**FR-6: `status` Dashboard CLI Command**
Implement `status` as a new CLI entry point:
- Queries across `applications`, `runs`, `run_selections`, `run_outputs`, and `atoms`.
- Displays:
  - Application count by status: captured, drafted, applied, interviewing, rejected, offer.
  - Time since last application (relative: "2 days ago", "3 weeks ago").
  - Applications sent this week / this month.
  - Average lint score across the last 10 completed runs (from `run_outputs.lint_report_json`).
  - Applications in intermediate states (captured but not drafted, drafted but not applied).
- Output format: formatted terminal table. No external dependency (uses string formatting).
- Completes in < 2 seconds on a database with 100 applications.

**FR-7: `update-status` CLI + Status History Tracking**
Implement `update-status` as a new CLI entry point:
- Signature: `update-status --application-id <uuid> --status <status> [--note "..."]`
- Updates `applications.status` to the new value.
- Inserts a record into `application_status_history` with: application_id, old_status, new_status, changed_at (ISO timestamp), changed_by ('user'), note (optional).
- Validates the status transition is logical (e.g., cannot go from `offer` to `captured`). Invalid transitions are rejected with an error message listing valid transitions from the current status.
- Valid transitions:
  - `captured` -> `drafted`, `rejected`
  - `drafted` -> `applied`, `rejected`
  - `applied` -> `interviewing`, `rejected`, `offer`
  - `interviewing` -> `rejected`, `offer`
  - `rejected` -> (terminal, no outbound transitions)
  - `offer` -> (terminal, no outbound transitions)

**FR-8: Company History + Atom Usage Analytics**
Add analytics queries accessible via the `insights` CLI command:
- **Company history:** List all companies applied to, with count of applications per company, most recent application date, and status of each application. Highlight companies with multiple applications.
- **Atom usage:** For each accepted atom, count how many runs it was selected in (from `run_selections`). Display as a ranked list: most-used at top, never-selected at bottom. Flag atoms with zero selections as "dead weight".
- **Atom-company matrix:** Show which atoms were used for which companies, enabling the user to see if they are over-relying on certain atoms for certain company types.

**FR-9: Role Archetype + Seniority Analytics**
Add to the `insights` CLI command:
- Count of applications by `role_archetype` (from `application_analysis`).
- Count of applications by `seniority_level`.
- Cross-tabulation: archetype x seniority showing application distribution.
- Flag clusters: if > 60% of applications target one archetype, note "heavily concentrated in {archetype}".

**FR-10: Lint Score Trends + `insights` Command**
Implement `insights` as a new CLI entry point that aggregates:
- Average lint score per week for the last 8 weeks (from `run_outputs.lint_report_json`).
- Trend direction: improving, declining, or flat (based on linear regression over the weekly averages).
- Atom freshness summary: percentage of accepted atoms created/updated in the last 6 months, 6--18 months, 18+ months.
- Response rate by archetype (if outcome data from Module L is available): applications with status `interviewing` or `offer` vs. total applications, grouped by archetype.

**FR-11: Search/Filter CLI Command**
Implement `search` as a new CLI entry point:
- Signature: `search [--company <name>] [--role <title>] [--status <status>] [--since <date>] [--until <date>] [--atom <atom_id>]`
- All filters are optional and combinable (AND logic).
- `--company` and `--role` use case-insensitive LIKE matching.
- `--atom` filters to applications whose runs selected the given atom (joins through `run_selections`).
- Results display: application_id, company, role_title, status, captured_at, latest lint score (if available).
- Limit to 50 results by default; `--limit N` to override.

**FR-12: Pre-Application Checklist**
Integrate a checklist into `generate_assets` that runs before Stage 1 (analysis retrieval):
- **Stale database check:** Warn if no atom has `created_at` or `updated_at` within the last 60 days. Message: "Atom database has not been updated in {N} days. Consider running `ingest-artifacts` or `add-atom`."
- **Review queue check:** Warn if > 10 atoms have `review_status = 'pending'`. Message: "{N} atoms are pending review. Run `review-atoms` to process them."
- **Stale JD check:** Warn if the application's `captured_at` is > 14 days ago. Message: "This JD was captured {N} days ago. It may no longer be active."
- **Dealbreaker check:** Warn if the analysis contains `dealbreakers` (a new optional field in `application_analysis`) that the user has not acknowledged.
- All warnings are advisory (non-blocking). The user can proceed by pressing Enter at the checklist prompt.
- `--skip-checklist` flag to bypass entirely (for `--skip-hitl` mode, checklist is also skipped).

### Module K: Atom Database Health & Incremental Capture

**FR-13: `atom-health` CLI Command**
Implement `atom-health` as a new CLI entry point:
- Queries the `atoms` and `roles` tables.
- Displays:
  - Date of most recent atom `created_at` and `updated_at`.
  - Atom count by recency bucket: < 6 months, 6--18 months, 18--36 months, 3+ years (based on `created_at`).
  - Count of atoms with `review_status = 'pending'`.
  - Count of atoms with `metrics IS NULL` or `metrics = ''` (unquantified).
  - Count of accepted atoms with zero selections in `run_selections` (dead weight).
  - Count of retired atoms (where `retirement_status = 'retired'`).
  - Roles in `roles` table with no accepted, non-retired atoms (coverage gaps).
- Output format: formatted terminal summary.
- The staleness threshold (60 days) and pending threshold (10) match the pre-application checklist in FR-12.

**FR-14: `add-atom` CLI (Manual Atom Capture)**
Implement `add-atom` as a new CLI entry point:
- Signature: `add-atom --type <atom_type> --text "<canonical text>" [--role <role_id>] [--tags <comma-separated>]`
- Creates an atom record with:
  - `atom_id`: new UUID.
  - `atom_type`: validated against the atom type taxonomy in `pipeline/models/atom_type.py`.
  - `text_canonical`: the provided text.
  - `review_status`: `'pending'` (enters the review queue like any ingested atom).
  - `evidence_refs`: JSON array with a single entry `{"source": "manual_entry", "added_at": "<ISO timestamp>"}`.
  - `domain_tags` and `tool_tags`: parsed from `--tags` if provided.
  - `role_id`: validated against `roles` table if provided.
  - `created_at` and `updated_at`: current ISO timestamp.
- Prints the new `atom_id` on success.
- The atom appears in `review-atoms` queue for acceptance.

**FR-15: `edit-atom` CLI ($EDITOR-based Editing)**
Implement `edit-atom` as a new CLI entry point:
- Signature: `edit-atom --atom-id <uuid>`
- Loads the atom's editable fields into a temporary JSON file: `text_canonical`, `atom_type`, `metrics`, `domain_tags`, `tool_tags`.
- Opens the file in `$EDITOR` (default: `vi`).
- On save and exit:
  - Validates the edited JSON (schema check on atom_type, non-empty text_canonical).
  - Updates the atom record in the database.
  - Sets `updated_at` to the current ISO timestamp.
  - If `text_canonical` changed, sets a stale flag for the embedding (by deleting the `atom_embeddings` row for this atom, so the next `build-embeddings` regenerates it).
- On abort (empty file or unchanged): no-op.

**FR-16: `retire-atom` CLI + Retriever Verification**
Implement `retire-atom` as a new CLI entry point:
- Signature: `retire-atom --atom-id <uuid> [--reason "..."]`
- Sets `atoms.retirement_status = 'retired'` and `updated_at` to current timestamp.
- Records the reason in a new `retirement_reason` column (TEXT, nullable) on `atoms`.
- Prints confirmation: "Atom {atom_id} retired: {text_canonical[:80]}..."
- **Retriever verification:** Both retrieval paths must exclude retired atoms:
  - `pipeline/retriever.py` `rank_atoms` query: add `AND (retirement_status IS NULL)`.
  - `pipeline/hybrid_retriever.py` `expand_candidates` query: add `AND (a.retirement_status IS NULL)`.
  - `pipeline/embeddings.py` `build_embeddings` query: add `AND (retirement_status IS NULL)` to skip embedding generation for retired atoms.
- The atom is NOT deleted. Its provenance, audit trail, and historical run selections remain intact.

**FR-17: Post-Run Atom Capture Prompt**
After a successful generation run in `generate_assets`, if the coverage checklist shows uncovered must-haves:
- Display: "N must-haves were uncovered. Would you like to add atoms for them now? [y/N]"
- If the user accepts, iterate through the uncovered must-haves one at a time:
  - Display the must-have text.
  - Prompt: "Enter atom text for this requirement (or press Enter to skip):"
  - If text is provided, create a pending atom via the same path as `add-atom` (FR-14), with `atom_type = 'achievement'` as default (user can change in review).
  - Record the must-have text in the atom's `evidence_refs` as context.
- If `--skip-hitl` is active, the prompt is skipped entirely.
- This creates a feedback loop: every application with gaps improves the database for the next one.

### Module L: Quality Feedback Loop

**FR-18: Application Outcome Recording + Feedback Capture**
Extend `update-status` (FR-7) to accept qualitative feedback:
- Signature: `update-status --application-id <uuid> --status rejected --note "No feedback" --feedback "Told me they wanted more cloud-native experience"`
- The `--note` field is a short operational note (stored in `application_status_history.note`).
- The `--feedback` field is recruiter/interviewer feedback (stored in a new `application_feedback` table):
  - `feedback_id` (TEXT, UUID, PK)
  - `application_id` (TEXT, FK to `applications`)
  - `feedback_text` (TEXT, NOT NULL)
  - `feedback_source` (TEXT, CHECK IN: 'recruiter', 'interviewer', 'rejection_email', 'self_assessment', 'other')
  - `recorded_at` (TEXT, ISO timestamp)
- The feedback is linked to the application and queryable alongside the atoms used in that application's runs.

**FR-19: Low-Traction Pattern Detection**
Add pattern detection to the `insights` CLI command:
- Identify role archetype + seniority level combinations where:
  - 3+ applications have been submitted (sufficient sample).
  - Zero have progressed beyond `applied` status (no `interviewing` or `offer`).
- Display a warning: "Low traction detected: {N} applications to {archetype}/{seniority} roles with no interviews. Consider reviewing your atom coverage for this archetype or adjusting your targeting."
- This analysis runs only when outcome data is available (at least 3 applications with terminal or advanced status in a given archetype).

**FR-20: Cross-Run Diff for Real Applications**
Implement `diff-runs` as a new CLI entry point:
- Signature: `diff-runs --baseline <run_id> --current <run_id>`
- Both runs must belong to the same `application_id`. Error if they do not.
- Produces a diff showing:
  - Atoms added to selection (present in current, absent in baseline).
  - Atoms removed from selection (present in baseline, absent in current).
  - Rank position changes for atoms present in both.
  - Must-have coverage changes (count and specific items gained/lost).
  - Lint score changes with direction (improved/regressed/unchanged per metric).
- Output format mirrors the regression diff format from Phase 3 (`diff_regression_reports`), adapted for comparing two runs of the same real application rather than two regression reports.

### Server Endpoints

**FR-21: Server Endpoints for Module J**
Add the following endpoints to `server/main.py`:

- `GET /dashboard` -- Returns the status dashboard data as JSON:
  - `applications_by_status`: object with status keys and counts.
  - `last_application_at`: ISO timestamp of most recent application.
  - `this_week_count`: applications captured this week.
  - `this_month_count`: applications captured this month.
  - `avg_lint_score`: average across last 10 completed runs.
  - `intermediate_state_applications`: list of application summaries in intermediate states.
  - Pydantic response model: `DashboardResponse`.

- `POST /applications/{application_id}/status` -- Update application status:
  - Request body: `{status: string, note?: string, feedback?: string, feedback_source?: string}`.
  - Validates status transition (same rules as FR-7).
  - Returns updated application summary.
  - Pydantic request model: `UpdateStatusRequest`, response model: `UpdateStatusResponse`.

- `GET /applications/search` -- Search applications:
  - Query params: `company`, `role`, `status`, `since`, `until`, `atom_id`, `limit`.
  - Returns list of matching application summaries.
  - Pydantic response model: `ApplicationSearchResponse`.

All endpoints validated via Pydantic models. All require corresponding Playwright tests.

**FR-22: Server Endpoints for Module K**
Add the following endpoints to `server/main.py`:

- `GET /atoms/health` -- Returns atom health report as JSON:
  - `last_ingestion_date`: most recent atom created_at.
  - `recency_buckets`: object with bucket labels and counts.
  - `pending_count`: atoms in pending review.
  - `unquantified_count`: atoms with no metrics.
  - `zero_selection_count`: accepted atoms never selected.
  - `retired_count`: atoms with retirement_status = 'retired'.
  - `coverage_gaps`: list of roles with no accepted atoms.
  - Pydantic response model: `AtomHealthResponse`.

- `POST /atoms` -- Create a manual atom:
  - Request body: `{atom_type: string, text_canonical: string, role_id?: string, tags?: string[]}`.
  - Returns the created atom record with `review_status = 'pending'`.
  - Pydantic request model: `CreateAtomRequest`, response model: `CreateAtomResponse`.

- `PATCH /atoms/{atom_id}/retire` -- Retire an atom:
  - Request body: `{reason?: string}`.
  - Returns confirmation with the retired atom summary.
  - Pydantic request model: `RetireAtomRequest`, response model: `RetireAtomResponse`.

All endpoints validated via Pydantic models. All require corresponding Playwright tests.

---

## 6. Non-Functional Requirements

- **No correctness regression.** The output of a parallel composition run must be identical to the output of a sequential run given the same inputs. Cache hits must return byte-identical JSON to what the LLM would have produced.
- **Fail closed.** All new code paths (caching, parallel composition, async analysis) follow the existing fail-closed rule. Invalid cache entries are never returned. A failed future in parallel composition surfaces the error to the user.
- **Local-first.** No new network calls. All analytics are computed from the local SQLite database. No telemetry, no external API calls.
- **All writes transactional.** Status updates, atom creation, cache writes, and feedback recording use SQLite transactions.
- **Backward-compatible DB.** Existing records are unaffected by migrations. `retirement_status IS NULL` means active. New tables have no required foreign keys that would break existing data.
- **Sub-5-minute pipeline.** End-to-end from `analyze-jd` to PDFs in Finder must complete in under 5 minutes (matching the hard constraint from Phase 1). Phase 4 optimizations should bring typical runs well under 3 minutes.

---

## 7. Technical Architecture

### Pipeline Flow (Phase 4)

```
                          +-----------+
                          |  Cache    |
                          |  (FR-3)   |
                          +-----+-----+
                                |
                          cache hit?
                          /         \
                        yes          no
                        |             |
                        v             v
+-------------------+  skip    +-----------+
| analyze_jd        | <-----  | claude -p |
| (sync or async)   |         +-----------+
| (FR-2)            |
+--------+----------+
         |
         v
+--------+----------+     +------------------+
| hybrid_retrieve   | <-- | warm index       |
| (Module G, FR-4)  |     | (session cache)  |
+--------+----------+     +------------------+
         |
         v
+--------+----------+
| Gate B (FR-5)     |   Enter = Confirm
+--------+----------+
         |
    +----+----+
    |         |              ThreadPoolExecutor (FR-1)
    v         v
+-------+ +------------+
|resume | |cover letter|
|compose| |compose     |
+---+---+ +-----+------+
    |           |
    +-----+-----+
          |
          v
+--------+----------+
| lint + Gate C     |
| (FR-5)            |
+--------+----------+
         |
         v
+--------+----------+
| render PDFs       |
+-------------------+
         |
         v
+--------+----------+
| post-run prompt   |
| (FR-17)           |
+-------------------+
```

### Module Interactions

```
Module I (Speed)
  ├── FR-1 (parallel compose)  -- modifies generate.py
  ├── FR-2 (async analyze)     -- modifies cli.py, adds subprocess spawn
  ├── FR-3 (cache)             -- modifies llm.py, new cache table
  ├── FR-4 (warm index)        -- modifies hybrid_retriever.py
  └── FR-5 (HITL UX)          -- modifies hitl.py

Module J (Tracker)
  ├── FR-6 (status dashboard)  -- new dashboard.py, queries across all tables
  ├── FR-7 (update-status)     -- new in cli.py, new status_history table
  ├── FR-8 (company/atom analytics) ─┐
  ├── FR-9 (archetype analytics)     ├── new insights.py
  ├── FR-10 (lint trends)           ─┘
  ├── FR-11 (search/filter)    -- new search.py
  └── FR-12 (pre-app checklist)-- modifies generate.py, calls atom_health

Module K (Atom Health)
  ├── FR-13 (atom-health)      -- new atom_health.py
  ├── FR-14 (add-atom)         -- new in cli.py + atom_ops.py
  ├── FR-15 (edit-atom)        -- new in cli.py + atom_ops.py
  ├── FR-16 (retire-atom)      -- modifies retriever.py, hybrid_retriever.py, embeddings.py
  └── FR-17 (post-run prompt)  -- modifies generate.py, reads coverage from run data

Module L (Feedback)
  ├── FR-18 (outcome + feedback) -- extends FR-7, new feedback table
  ├── FR-19 (low-traction)       -- extends insights.py
  └── FR-20 (cross-run diff)     -- new diff_runs.py, adapts regression diff logic

Server (FR-21, FR-22)
  ├── GET /dashboard
  ├── POST /applications/{id}/status
  ├── GET /applications/search
  ├── GET /atoms/health
  ├── POST /atoms
  └── PATCH /atoms/{id}/retire
```

### Existing Files Affected

| File | Change |
|------|--------|
| `pipeline/generate.py` | FR-1: parallel composition via ThreadPoolExecutor; FR-12: pre-application checklist; FR-17: post-run atom capture prompt |
| `pipeline/hitl.py` | FR-5: Enter = confirm default for all gates |
| `pipeline/llm.py` | FR-3: cache check before invocation, cache write after validation |
| `pipeline/cli.py` | FR-2, FR-6, FR-7, FR-11, FR-13, FR-14, FR-15, FR-16, FR-20: new CLI entry points |
| `pipeline/retriever.py` | FR-16: add `AND (retirement_status IS NULL)` to rank_atoms query |
| `pipeline/hybrid_retriever.py` | FR-4: warm index singleton; FR-16: add retirement_status filter to expand_candidates query |
| `pipeline/embeddings.py` | FR-16: exclude retired atoms from embedding generation |
| `server/main.py` | FR-21, FR-22: new endpoints for dashboard, status updates, search, atom health, atom creation, atom retirement |
| `server/models.py` | FR-21, FR-22: new Pydantic request/response models |
| `pyproject.toml` | New `[project.scripts]` entries for all new CLI commands |

### New Files

| File | Purpose |
|------|---------|
| `pipeline/dashboard.py` | Status dashboard queries and formatting (FR-6) |
| `pipeline/insights.py` | Analytics: company history, atom usage, archetype, lint trends, low-traction (FR-8, FR-9, FR-10, FR-19) |
| `pipeline/search.py` | Application search/filter queries (FR-11) |
| `pipeline/atom_health.py` | Atom database health reporting (FR-13) |
| `pipeline/atom_ops.py` | Manual atom CRUD: add, edit, retire (FR-14, FR-15, FR-16) |
| `pipeline/diff_runs.py` | Cross-run diff for real applications (FR-20) |
| `db/migrations/011_expand_application_status.sql` | Expand status CHECK, create status history table |
| `db/migrations/012_atom_retirement.sql` | Add retirement_status + retirement_reason to atoms; add idx_run_selections_atom_id |
| `db/migrations/013_cache_and_feedback.sql` | Create cache table, application_feedback table; expand background_tasks CHECK |

---

## 8. Migration Plan

Phase 4 continues the numbered migration sequence from Phase 3 (001--010). Next migration is 011.

### Migration 011: Expand `applications.status` CHECK + Status History

SQLite cannot `ALTER TABLE` to modify CHECK constraints. This migration uses the CREATE-INSERT-DROP-RENAME pattern.

```sql
-- 011_expand_application_status.sql
-- Adds 'interviewing' to applications.status CHECK constraint.
-- Creates application_status_history table for transition tracking.
--
-- Depends on: 001_initial_schema.sql

PRAGMA foreign_keys = OFF;

-- Step 1: Create new table with expanded CHECK constraint
CREATE TABLE applications_new (
    application_id TEXT PRIMARY KEY,
    source         TEXT NOT NULL CHECK (source IN ('linkedin', 'manual')),
    source_url     TEXT NOT NULL,
    captured_at    TEXT NOT NULL,
    company        TEXT NOT NULL,
    role_title     TEXT NOT NULL,
    location       TEXT NOT NULL DEFAULT '',
    jd_text        TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'captured'
                       CHECK (status IN ('captured', 'drafted', 'applied',
                                         'interviewing', 'rejected', 'offer')),
    notes          TEXT NOT NULL DEFAULT ''
);

-- Step 2: Copy all existing data
INSERT INTO applications_new
    SELECT application_id, source, source_url, captured_at, company,
           role_title, location, jd_text, status, notes
    FROM applications;

-- Step 3: Drop old table
DROP TABLE applications;

-- Step 4: Rename new table
ALTER TABLE applications_new RENAME TO applications;

-- Step 5: Recreate indexes
CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);

PRAGMA foreign_keys = ON;

-- Status transition history
CREATE TABLE IF NOT EXISTS application_status_history (
    history_id     TEXT PRIMARY KEY,
    application_id TEXT NOT NULL REFERENCES applications(application_id),
    old_status     TEXT NOT NULL,
    new_status     TEXT NOT NULL,
    changed_at     TEXT NOT NULL,
    changed_by     TEXT NOT NULL DEFAULT 'user',
    note           TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_status_history_app_id
    ON application_status_history(application_id);
CREATE INDEX IF NOT EXISTS idx_status_history_changed_at
    ON application_status_history(changed_at);
```

### Migration 012: Atom Retirement + Dashboard Index

```sql
-- 012_atom_retirement.sql
-- Adds retirement_status and retirement_reason columns to atoms.
-- Adds index on run_selections(atom_id) for dashboard analytics.
--
-- Depends on: 001_initial_schema.sql, 006_runs_pipeline.sql

-- Retirement status: NULL = active, 'retired' = excluded from retrieval
ALTER TABLE atoms ADD COLUMN retirement_status TEXT
    CHECK (retirement_status IS NULL OR retirement_status = 'retired');

-- Optional reason for retirement (human-readable)
ALTER TABLE atoms ADD COLUMN retirement_reason TEXT;

-- Index for atom-usage analytics (join from run_selections by atom_id)
CREATE INDEX IF NOT EXISTS idx_run_selections_atom_id
    ON run_selections(atom_id);
```

### Migration 013: Cache Table, Feedback Table, Background Tasks Expansion

```sql
-- 013_cache_and_feedback.sql
-- Creates content-hash cache table for LLM output caching.
-- Creates application_feedback table for qualitative feedback.
-- Expands background_tasks.task_type CHECK to include 'analyze_jd'.
--
-- Depends on: 009_background_tasks.sql

-- Content-hash cache for LLM outputs
CREATE TABLE IF NOT EXISTS cache (
    cache_key   TEXT PRIMARY KEY,
    output_json TEXT NOT NULL,
    prompt_file TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

-- Application feedback from recruiters/interviewers
CREATE TABLE IF NOT EXISTS application_feedback (
    feedback_id     TEXT PRIMARY KEY,
    application_id  TEXT NOT NULL REFERENCES applications(application_id),
    feedback_text   TEXT NOT NULL,
    feedback_source TEXT NOT NULL DEFAULT 'other'
                        CHECK (feedback_source IN (
                            'recruiter', 'interviewer', 'rejection_email',
                            'self_assessment', 'other')),
    recorded_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_feedback_app_id
    ON application_feedback(application_id);

-- Expand background_tasks.task_type CHECK to include 'analyze_jd'
-- SQLite cannot ALTER CHECK constraints, so we recreate the table.
PRAGMA foreign_keys = OFF;

CREATE TABLE background_tasks_new (
    task_id      TEXT PRIMARY KEY,
    task_type    TEXT NOT NULL CHECK (task_type IN (
                     'build_embeddings', 'run_regressions', 'analyze_jd')),
    status       TEXT NOT NULL CHECK (status IN (
                     'pending', 'running', 'completed', 'failed')),
    started_at   TEXT,
    completed_at TEXT,
    result_json  TEXT,
    params_json  TEXT
);

INSERT INTO background_tasks_new
    SELECT task_id, task_type, status, started_at, completed_at,
           result_json, params_json
    FROM background_tasks;

DROP TABLE background_tasks;

ALTER TABLE background_tasks_new RENAME TO background_tasks;

PRAGMA foreign_keys = ON;
```

---

## 9. Testing Strategy

### General Rules (Inherited)

- No test makes real network requests.
- No test reads from or writes to the real DB. Tests set `CAREER_DB_PATH` to a temp path.
- Each test uses an isolated temp SQLite database.
- Full suite must pass from cold clone after dependency install.
- `claude -p` calls mocked via test shim returning pre-defined JSON.

### pytest (Unit -- Pipeline)

| Test | FR | Assertion |
|------|-----|-----------|
| `test_parallel_composition` | FR-1 | Both resume and cover letter compose successfully; wall time < 110% of the slower individual call; results match sequential execution |
| `test_parallel_composition_fallback` | FR-1 | When ThreadPoolExecutor fails, sequential fallback produces identical output |
| `test_async_analyze_creates_task` | FR-2 | `--async` flag creates a background_tasks record and returns task_id |
| `test_cache_hit` | FR-3 | Second invocation with identical inputs returns cached result (zero LLM calls) |
| `test_cache_miss_on_prompt_change` | FR-3 | Changing prompt version produces a different cache key and invokes the LLM |
| `test_cache_miss_on_jd_change` | FR-3 | Changing JD text produces a different cache key |
| `test_no_cache_flag` | FR-3 | `--no-cache` bypasses cache even when a matching entry exists |
| `test_warm_index_reuse` | FR-4 | Second retrieval call reuses cached model and matrix (no file I/O) |
| `test_warm_index_invalidation` | FR-4 | Modifying atom_embeddings triggers reload on next retrieval |
| `test_hitl_enter_confirms` | FR-5 | Empty input (Enter) at each gate produces CONFIRMED result |
| `test_hitl_hotkeys_unchanged` | FR-5 | 'e' and 'a' still produce EDITED and ABORTED respectively |
| `test_status_dashboard` | FR-6 | Given fixture applications and runs, dashboard returns correct counts and averages |
| `test_update_status_valid` | FR-7 | Valid transition updates status and creates history record |
| `test_update_status_invalid` | FR-7 | Invalid transition (e.g., offer -> captured) raises error |
| `test_company_history` | FR-8 | Returns correct company counts and most recent dates |
| `test_atom_usage_ranking` | FR-8 | Atoms ranked correctly by selection frequency; zero-selection atoms flagged |
| `test_archetype_analytics` | FR-9 | Correct archetype and seniority distribution returned |
| `test_lint_trends` | FR-10 | Weekly lint averages computed correctly from fixture data |
| `test_search_by_company` | FR-11 | LIKE matching returns expected applications |
| `test_search_by_atom` | FR-11 | Join through run_selections returns correct applications |
| `test_search_combined_filters` | FR-11 | Multiple filters combine with AND logic |
| `test_pre_app_checklist_stale_db` | FR-12 | Triggers warning when all atoms are older than 60 days |
| `test_pre_app_checklist_skip` | FR-12 | `--skip-hitl` skips checklist entirely |
| `test_atom_health_report` | FR-13 | Correct recency buckets, pending counts, dead-weight counts |
| `test_add_atom` | FR-14 | Creates atom with pending status and manual_entry source |
| `test_add_atom_validates_type` | FR-14 | Invalid atom_type raises error |
| `test_edit_atom_updates_timestamp` | FR-15 | updated_at is refreshed after edit |
| `test_edit_atom_stales_embedding` | FR-15 | Editing text_canonical deletes the atom_embeddings row |
| `test_retire_atom` | FR-16 | Sets retirement_status = 'retired' |
| `test_retired_atom_excluded_retriever` | FR-16 | rank_atoms query excludes retired atoms |
| `test_retired_atom_excluded_hybrid` | FR-16 | expand_candidates query excludes retired atoms |
| `test_retired_atom_excluded_embeddings` | FR-16 | build_embeddings skips retired atoms |
| `test_post_run_prompt_uncovered` | FR-17 | Post-run prompt triggered when must-haves are uncovered |
| `test_post_run_prompt_skipped` | FR-17 | Prompt skipped when skip_hitl is active |
| `test_feedback_recording` | FR-18 | Feedback stored in application_feedback with correct source |
| `test_low_traction_detection` | FR-19 | Pattern detected when 3+ applications to same archetype have no interviews |
| `test_diff_runs_same_app` | FR-20 | Correct diff output for two runs of the same application |
| `test_diff_runs_different_app_error` | FR-20 | Error when runs belong to different applications |

### Playwright (e2e -- Server Endpoints)

| Test | Endpoint | Assertion |
|------|----------|-----------|
| `test_dashboard` | `GET /dashboard` | Returns correct structure with status counts, weekly/monthly counts, avg lint score |
| `test_update_application_status` | `POST /applications/{id}/status` | Valid transition succeeds; invalid transition returns 422 |
| `test_search_applications` | `GET /applications/search` | Filters by company, status, and date range correctly |
| `test_atom_health` | `GET /atoms/health` | Returns correct recency buckets and pending counts |
| `test_create_manual_atom` | `POST /atoms` | Creates atom with pending status; returns atom_id |
| `test_retire_atom` | `PATCH /atoms/{id}/retire` | Sets retirement_status; subsequent health report reflects it |

No real LLM calls or real embedding model calls in Playwright tests.

### Integration Tests

| Test | Scope | Assertion |
|------|-------|-----------|
| `test_parallel_vs_sequential_identical` | FR-1 | Run generate_assets twice (parallel and sequential) against same fixture; outputs are byte-identical |
| `test_cache_round_trip` | FR-3 | analyze_jd writes to cache; second call reads from cache; both produce identical analysis records |
| `test_retirement_end_to_end` | FR-16 | Retire an atom; run retrieval; confirm it is absent from candidates; run atom-health; confirm it appears in retired count |
| `test_status_workflow` | FR-7 | Create application -> update to drafted -> update to applied -> update to interviewing -> update to offer; verify all history records |

---

## 10. Dependencies

### Existing Dependencies (No Changes)

| Package | Purpose |
|---------|---------|
| `sentence-transformers` | Embedding model (Phase 3) |
| `numpy` | Vector math (Phase 3) |
| `fastapi` | Server framework |
| `uvicorn` | ASGI server |
| `pydantic` | Schema validation |

### New Dependencies

**None.** Phase 4 uses only stdlib additions:
- `concurrent.futures` (stdlib) -- ThreadPoolExecutor for parallel composition.
- `subprocess` (stdlib, already in use) -- Popen for async analysis.
- `hashlib` (stdlib, already in use) -- SHA-256 for cache keys.

No new third-party packages are introduced in Phase 4.

### New CLI Entry Points (pyproject.toml)

```toml
status = "pipeline.cli:status_cli"
update-status = "pipeline.cli:update_status_cli"
insights = "pipeline.cli:insights_cli"
search = "pipeline.cli:search_cli"
atom-health = "pipeline.cli:atom_health_cli"
add-atom = "pipeline.cli:add_atom_cli"
edit-atom = "pipeline.cli:edit_atom_cli"
retire-atom = "pipeline.cli:retire_atom_cli"
diff-runs = "pipeline.cli:diff_runs_cli"
```

---

## 11. Out of Scope

- **Playwright form-filling / automated application submission** -- Phase 5 (Module L).
- **ATS adapters** -- Phase 5 (Module M).
- **Email/outreach tracking** -- Phase 5 (Module N).
- **Web or GUI interface** for any part of the pipeline.
- **Automated cache expiry** -- Phase 4 adds the `created_at` column but does not enforce TTL. Manual `--clear-cache` only.
- **Multi-user or shared database.**
- **Export to formats other than PDF** (Word, Google Docs).
- **Integration with LinkedIn API or any external recruiter platform.**
- **GPU acceleration for embeddings** -- CPU-only by design constraint.
- **Automated email parsing for feedback extraction** -- Module L captures feedback manually.
- **Push notifications for async analysis completion** -- Phase 4 uses polling only.
- **Template customization UI** -- not in current roadmap.

---

## 12. Open Questions

| # | Question | Impact | Default if Unresolved |
|---|----------|--------|-----------------------|
| OQ-1 | Should `--async` be the default behavior for `analyze-jd`, with `--sync` as the explicit blocking option? | UX consistency | `--async` is opt-in; synchronous is the default (backward compatible) |
| OQ-2 | Should the pre-application checklist (FR-12) add a `dealbreakers` field to `application_analysis`, or is dealbreaker detection out of scope for Phase 4? | Schema change in Module C output | Defer dealbreaker field to a future prompt update; checklist checks the other 3 conditions only |
| OQ-3 | Should `retire-atom` support bulk retirement (e.g., `--role <role_id>` to retire all atoms for a role)? | CLI ergonomics | Single-atom retirement only in Phase 4; bulk retirement deferred |
| OQ-4 | Should cache entries be scoped to a specific application, or global across all applications? | Cache hit rate vs. isolation | Global -- the cache key includes the JD text, so different applications naturally produce different keys |
| OQ-5 | Should the `insights` command produce machine-readable JSON output in addition to formatted terminal output? | API consumers | Terminal-only in Phase 4; add `--json` flag if needed later |
| OQ-6 | Should status transition validation (FR-7) allow "re-opening" a rejected application (rejected -> captured) for re-application scenarios? | Workflow flexibility | No re-opening in Phase 4; create a new application for re-applications |
