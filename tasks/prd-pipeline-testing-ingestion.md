# PRD: Pipeline Testing & Ingestion -- Phase 1 Completion

**Document version:** 1.0
**Date:** 2026-02-21
**Scope:** Remaining Phase 1 work for Carer-Studio-Pro: pipeline integration testing, ingestion hardening, and end-to-end validation.

---

## 1. Design Decisions

The following questions would normally require stakeholder input. Since this PRD is generated autonomously, each question is answered with the safest, most conventional choice and documented here.

| # | Question | Decision | Rationale |
|---|----------|----------|-----------|
| 1 | **Should atomization run as part of `ingest_artifacts` or as a separate CLI step?** | Separate step. `ingest_artifacts` handles extraction, normalization, and segmentation only. Atomization is triggered independently. | The current codebase already separates these concerns (`ingest.py` vs `atomizer.py`). Keeping them separate allows re-running atomization without re-ingesting, supports iterating on prompts without re-processing files, and matches the existing code structure. |
| 2 | **Should the HITL review queue (`review_atoms`) be tested via automated tests, or is manual QA sufficient?** | Automated unit tests with simulated stdin/stdout. No interactive manual-only tests. | The `review.py` module already accepts `input_fn` and `output_fn` parameters for testability. Automated tests ensure regressions are caught. All tests must pass from cold clone per CLAUDE.md. |
| 3 | **How should the integration test for atomization handle `claude -p` calls?** | Use the existing `claude_shim.py` fixture exclusively. Never call real `claude -p` in tests. | CLAUDE.md mandates no real network requests and no real Claude API calls in tests. The shim already supports valid, invalid JSON, and empty-field response modes. |
| 4 | **Should boilerplate detection be included in the integration test flow, or tested in isolation only?** | Both. Unit tests for `classify_segments` in isolation, plus an integration test that runs ingestion followed by boilerplate classification and validates the `boilerplate_status` column is updated correctly. | Boilerplate detection (`boilerplate.py`) is fully implemented and has a `datasketch` dependency already installed. It is a key step in the pipeline that gates which segments reach atomization. |
| 5 | **Should deduplication be tested at the artifact level (file hash), the atom level (text_canonical hash + SimHash), or both?** | Both. Artifact-level dedup is tested via `ingest.py` (re-ingesting the same file is a no-op). Atom-level dedup is tested via `dedup.py` unit tests and an integration test that creates duplicate atoms and verifies dedup behavior. | Both dedup mechanisms exist in the codebase. Both are critical to data integrity. |

---

## 2. Introduction / Overview

Carer-Studio-Pro is a local-first macOS job application asset pipeline. Phase 1 delivers two independent data flows:

- **Module A (complete):** Chrome extension captures LinkedIn job descriptions, sends them via HTTP to the FastAPI server, which stores them in the `applications` table.
- **Module B (this PRD):** Career documents (PDF, DOCX, TXT) are ingested from a local inbox directory, text is extracted and normalized, segments are classified, atoms are extracted via LLM, and the results are stored in SQLite.

Module B's code is largely written but has not been validated end-to-end. This PRD specifies the remaining testing, hardening, and integration work needed to declare Phase 1 complete.

### Problem Statement

The pipeline modules (`ingest.py`, `segmenter.py`, `atomizer.py`, `dedup.py`, `boilerplate.py`, `review.py`, `llm.py`) exist as individual units with unit tests, but:

1. No integration test validates the full flow from file on disk through to atoms in SQLite.
2. The CLI entry points (`ingest_artifacts`, `review_atoms`) have unit tests but no end-to-end validation.
3. Edge cases (corrupt files, empty documents, partial extraction failures) need explicit test coverage.
4. The `claude_shim.py` needs validation that its responses are schema-conformant with the current Pydantic models.
5. Cross-module contracts (e.g., segment types that reach atomization, boilerplate gating) are tested per-module but not across boundaries.

---

## 3. Goals

| # | Goal | Measurable Criteria |
|---|------|---------------------|
| G-1 | Full pipeline integration test passes end-to-end | A single pytest test ingests a fixture PDF, runs segmentation, atomization (via shim), dedup, and verifies atoms exist in SQLite with correct provenance chain. |
| G-2 | All existing unit tests continue to pass | `pytest` from project root: 0 failures, 0 errors. |
| G-3 | All existing e2e tests continue to pass | `npm run test:e2e` from project root: 0 failures. |
| G-4 | Edge case coverage for ingestion failures | Tests for: corrupt PDF, empty file, unsupported extension, file with zero extractable segments, duplicate file re-ingestion. |
| G-5 | CLI entry points are validated end-to-end | `ingest_artifacts` and `review_atoms` CLI functions produce correct exit behavior and database state when invoked programmatically with test arguments. |
| G-6 | Fail-closed behavior is verified | A test proves that invalid LLM output (from shim) is quarantined in `failed_atomization` and no partial data reaches `atoms`. |
| G-7 | Shim response conformance | The `claude_shim.py` valid response passes `AtomizerOutput.model_validate()` in a dedicated test. |
| G-8 | Boilerplate and dedup integration | An integration test with multiple documents verifies boilerplate classification updates `segments.boilerplate_status` and dedup correctly flags duplicate atoms. |

---

## 4. User Stories

### US-1: First-time ingestion

**As a** job seeker using Carer-Studio-Pro for the first time,
**I want to** drop my resume PDF and cover letter DOCX into `~/Documents/JobApps/inbox/artifacts/` and run `ingest_artifacts`,
**so that** my career documents are parsed, segmented, and stored in my local database without manual intervention.

**Acceptance Criteria:**
- AC-1.1: Running `ingest_artifacts --inbox <dir> --db <db>` with a directory containing a PDF and DOCX creates artifact rows with correct `artifact_type` inference (`resume` for a file named "resume.pdf", `cover_letter` for "cover_letter.docx").
- AC-1.2: Each artifact has non-empty `text_raw` and `text_clean` columns.
- AC-1.3: Each artifact has at least one segment in the `segments` table.
- AC-1.4: The CLI prints a summary report: `"N new files found, M skipped (already processed), P successfully processed, F failed"`.
- AC-1.5: The database file is created if it does not already exist.

### US-2: Duplicate file protection

**As a** user who accidentally runs `ingest_artifacts` twice on the same inbox,
**I want** the second run to skip already-processed files,
**so that** I don't get duplicate artifacts or segments in my database.

**Acceptance Criteria:**
- AC-2.1: A file whose SHA-256 hash matches an existing `artifacts.file_hash` is skipped.
- AC-2.2: The CLI report shows the skipped count.
- AC-2.3: No new rows are created for skipped files.

### US-3: Atomization of segments

**As a** user who has ingested documents,
**I want** the pipeline to extract structured career atoms from my document segments using an LLM,
**so that** I have a searchable, categorized inventory of my career claims.

**Acceptance Criteria:**
- AC-3.1: Only segments with `segment_type` in `('bullet', 'paragraph')` and `boilerplate_status` not in `('boilerplate_generic',)` are sent to the LLM.
- AC-3.2: Each valid LLM response produces atom rows in `atoms` with provenance in `atom_sources`.
- AC-3.3: Each atom has a valid `atom_type` from the `AtomType` enum.
- AC-3.4: The `evidence_refs` JSON in each atom row contains at least one entry with valid `artifact_id`, `segment_id`, `char_offset_start`, `char_offset_end`, and non-empty `quote`.

### US-4: Fail-closed on bad LLM output

**As a** user,
**I want** the pipeline to never write corrupt or partial atoms to my database,
**so that** my career data remains trustworthy.

**Acceptance Criteria:**
- AC-4.1: When the LLM returns invalid JSON, the raw output and error are stored in `failed_atomization`.
- AC-4.2: When the LLM returns structurally valid JSON that fails Pydantic validation (e.g., empty `text_canonical`), it is quarantined in `failed_atomization`.
- AC-4.3: No row is inserted into `atoms` or `atom_sources` for a failed segment.
- AC-4.4: The atomizer continues processing subsequent segments after a failure (does not halt the pipeline).

### US-5: Atom deduplication

**As a** user who has ingested multiple versions of the same resume,
**I want** exact-duplicate atoms to be merged and near-duplicate atoms to be flagged,
**so that** my atom inventory is clean and I can merge related claims during review.

**Acceptance Criteria:**
- AC-5.1: Atoms with identical `text_canonical` (by SHA-256) are merged: the earliest atom survives, later duplicates get `review_status='duplicate'`, and `evidence_refs` are merged into the survivor.
- AC-5.2: Atoms with SimHash Hamming distance <= 3 (and > 0) are flagged with `review_status='near_duplicate'` and `suggested_merge_target` pointing to the paired atom.
- AC-5.3: Dedup never deletes atoms; it only updates `review_status` and `suggested_merge_target`.

### US-6: Interactive atom review

**As a** user,
**I want to** review pending atoms one at a time via `review_atoms`,
**so that** I can accept, edit, reject, mark confidential, or merge atoms before they are used downstream.

**Acceptance Criteria:**
- AC-6.1: Running `review_atoms --db <db>` presents atoms with `review_status='pending'` in database order.
- AC-6.2: Accepting an atom sets `review_status='accepted'`.
- AC-6.3: Editing an atom updates `text_canonical` and sets `review_status='accepted'`.
- AC-6.4: Rejecting an atom sets `review_status='rejected'`.
- AC-6.5: Marking confidential sets `confidential=1` and `review_status='accepted'`.
- AC-6.6: Merging two near-duplicate atoms preserves the canonical one and rejects the other, merging `evidence_refs`.
- AC-6.7: Progress is saved after every action. Resuming a session skips already-reviewed atoms.

### US-7: Boilerplate detection

**As a** user who has ingested multiple career documents,
**I want** repeated boilerplate text (e.g., "references available upon request") to be detected and classified,
**so that** atomization focuses on unique career claims.

**Acceptance Criteria:**
- AC-7.1: Segments appearing verbatim or near-verbatim across multiple documents are classified as `boilerplate_generic` or `boilerplate_reusable`.
- AC-7.2: `boilerplate_generic` segments are excluded from atomization.
- AC-7.3: Reclassifying a segment that already has accepted atoms sets `boilerplate_reclassified=1` without deleting the atoms.

### US-8: Corrupt and edge-case file handling

**As a** user who may have corrupt or unusual files in my inbox,
**I want** the pipeline to skip unprocessable files gracefully and continue with the rest,
**so that** one bad file does not block the entire ingestion run.

**Acceptance Criteria:**
- AC-8.1: A corrupt PDF (unreadable) is logged as failed and counted in the summary.
- AC-8.2: An empty file (0 bytes) is either skipped or results in zero segments (no crash).
- AC-8.3: A file with an unsupported extension (e.g., `.jpg`) is ignored by `scan_inbox`.
- AC-8.4: The pipeline continues processing remaining files after any single file failure.

---

## 5. Functional Requirements

### Ingestion Pipeline

| ID | Requirement |
|----|-------------|
| FR-1 | `scan_inbox(path)` returns only files with extensions in `SUPPORTED_EXTENSIONS` (`.pdf`, `.docx`, `.txt`, `.md`), sorted by name. |
| FR-2 | `compute_sha256(path)` returns a lowercase hex string of the file's SHA-256 hash. |
| FR-3 | `_hash_exists(conn, hash)` returns `True` if the hash already appears in `artifacts.file_hash`. |
| FR-4 | `_infer_artifact_type(path)` returns `"resume"` if the filename contains "resume" or "cv", `"cover_letter"` if it contains "cover", `"perf_review"` if it contains "perf" or "review", else `"other"`. Case-insensitive matching on the stem. |
| FR-5 | `normalize_text(text_raw)` replaces unicode bullets/dashes, normalizes whitespace, strips repeated page headers/footers, collapses excessive blank lines, and strips leading/trailing whitespace. |
| FR-6 | `_store_artifact_and_segments(conn, ...)` inserts one artifact row and N segment rows in a single transaction. If any insert fails, the entire transaction is rolled back. |
| FR-7 | `run_ingestion(inbox_path, db_path)` orchestrates the full flow: scan, hash, dedup check, extract, normalize, segment, store. Returns a summary string. |

### Segmentation

| ID | Requirement |
|----|-------------|
| FR-8 | `segment_text(text_clean)` splits text into typed segments (`bullet`, `paragraph`, `header`, `contact_block`, `signature`, `boilerplate_candidate`) with non-overlapping `start_offset` / `end_offset` character positions. |
| FR-9 | Each bullet line is its own segment. Adjacent non-bullet lines of the same type are merged into a single segment. |
| FR-10 | Contact blocks: if a block has 2+ lines classified as `contact_block`, the entire block is merged into one `contact_block` segment. |
| FR-11 | Signature detection: lines matching signature phrases and all subsequent lines in the block are merged into a `signature` segment. |

### LLM Invocation

| ID | Requirement |
|----|-------------|
| FR-12 | `load_prompt(name)` reads a prompt file from `/prompts/`, returns `(template, absolute_path, sha256_hash)`. Raises `FileNotFoundError` if missing. |
| FR-13 | `interpolate(template, variables)` replaces all `{{variable}}` placeholders. No error if a placeholder has no matching variable (it remains as-is). |
| FR-14 | `invoke(prompt_name, variables)` calls `claude -p` via `subprocess.run`, writes raw output to a temp file, parses as JSON. Raises `LLMInvocationError` on non-zero exit or timeout (300s). Raises `LLMParseError` on invalid JSON. |
| FR-15 | All invocations are logged with: prompt file path, prompt hash, temp file path, duration, exit code. |

### Atomization

| ID | Requirement |
|----|-------------|
| FR-16 | `_fetch_segments(conn)` returns only segments with `segment_type IN ('bullet', 'paragraph')` and `boilerplate_status NOT IN ('boilerplate_generic')`. |
| FR-17 | `atomize(conn)` iterates over eligible segments, invokes the LLM for each, validates output against `AtomizerOutput`, stores valid atoms, quarantines failures. |
| FR-18 | Each valid atom candidate is stored in `atoms` with a new UUID, and its `evidence_refs` are stored in `atom_sources`. |
| FR-19 | Each failure is stored in `failed_atomization` with `segment_id`, `artifact_id`, `prompt_file`, `prompt_version` (hash), `raw_output`, `schema_error`, `failed_at`. |
| FR-20 | Atomization continues processing after a failure (fail-closed per item, not per run). |

### Deduplication

| ID | Requirement |
|----|-------------|
| FR-21 | Exact dedup: atoms with identical SHA-256 of `text_canonical` are merged. The earliest-created atom is the survivor. Later duplicates get `review_status='duplicate'`. The survivor's `evidence_refs` is the union of all duplicates' refs (deduplicated by `(artifact_id, segment_id)`). |
| FR-22 | Near-dedup: atoms with SimHash Hamming distance <= `simhash_threshold` (default 3) and > 0 get `review_status='near_duplicate'` and `suggested_merge_target` set. |
| FR-23 | Atoms already marked as exact duplicates are excluded from near-dedup processing. |

### Boilerplate Detection

| ID | Requirement |
|----|-------------|
| FR-24 | `classify_segments(segments, config)` uses MinHash/LSH to cluster similar segments across documents. Clusters appearing in >= `generic_pct` of documents or >= `generic_abs` documents absolute are `boilerplate_generic`. Clusters in >= `reusable_pct` are `boilerplate_reusable`. All others are `unique_claim`. |
| FR-25 | `apply_classification_to_db(conn, results)` updates `segments.boilerplate_status` and `segments.similarity_group_id`. If a segment with accepted atoms is reclassified from `unique_claim` to boilerplate, `boilerplate_reclassified` is set to `1`. |
| FR-26 | Single-document segments (appearing in only 1 document) are always `unique_claim` regardless of cluster size. |

### HITL Review

| ID | Requirement |
|----|-------------|
| FR-27 | `run_review(conn)` presents pending atoms in `rowid` order. Supports actions: accept, edit, reject, confidential, merge, skip. |
| FR-28 | Merge action is only offered when `suggested_merge_target` is set. The user picks which atom is canonical; the other is rejected with evidence refs merged. |
| FR-29 | Progress is persisted via the `_review_meta` table after every action. Resuming skips already-reviewed atoms. |
| FR-30 | Empty input or Ctrl+C gracefully ends the session without data corruption. |

### CLI

| ID | Requirement |
|----|-------------|
| FR-31 | `ingest_artifacts` CLI accepts `--db`, `--inbox`, `--debug` flags. Defaults come from `Settings` (environment variables with fallbacks). |
| FR-32 | `review_atoms` CLI accepts `--db`, `--debug` flags. Applies migrations before starting the review loop. |
| FR-33 | Both CLIs exit cleanly on errors (no unhandled exceptions reaching the user). |

---

## 6. Non-Goals

The following are explicitly excluded from this PRD:

| # | Non-Goal | Reason |
|---|----------|--------|
| NG-1 | JD analysis (matching atoms to job descriptions) | Phase 2 scope per CLAUDE.md. |
| NG-2 | Atom ranking or scoring for specific JDs | Phase 2 scope. |
| NG-3 | Resume/cover letter PDF composition | Phase 2 scope. |
| NG-4 | Embedding generation for semantic search | Phase 2 scope. |
| NG-5 | Cloud service integration | Hard constraint: everything runs locally. |
| NG-6 | Anthropic SDK usage | All LLM calls via `claude -p` only. |
| NG-7 | New top-level directories | CLAUDE.md prohibits without explicit instruction. |
| NG-8 | UI for ingestion (web dashboard, GUI) | CLI-only for Phase 1. |
| NG-9 | Automatic re-atomization on prompt version change | Out of scope. Users can re-run atomization manually. |
| NG-10 | Form-filling or application submission automation | Phase 2+ scope. |

---

## 7. Design Considerations

### CLI UX

- `ingest_artifacts` output is a single summary line suitable for piping or scripting.
- `review_atoms` is a sequential terminal UI. Single-character action keys for speed. No curses or TUI framework -- plain stdin/stdout.
- Both CLIs use `argparse` with `--help` support.
- `--debug` flag sets logging to DEBUG level for troubleshooting.

### Database Locality

- Default paths (`~/Documents/JobApps/pipeline.db`, `~/Documents/JobApps/inbox/artifacts/`) are overridable via environment variables and CLI flags.
- Tests never touch real user directories. All tests use `tmp_path` fixtures.

### Error Messaging

- Every failure mode has a specific, human-readable log message. No silent failures.
- Pipeline failures (corrupt file, LLM error, validation error) are logged with the item identifier so the user can locate the problem file or segment.

---

## 8. Technical Considerations

### Dependencies

| Component | Dependencies | Already Installed |
|-----------|-------------|-------------------|
| PDF extraction | `pdfplumber` or `PyMuPDF` | Yes (via `pipeline/extractors/pdf.py`) |
| DOCX extraction | `python-docx` | Yes (via `pipeline/extractors/docx.py`) |
| Boilerplate detection | `datasketch` | Yes (imported in `boilerplate.py`) |
| Pydantic validation | `pydantic` v2 | Yes (used in `server/models.py` and `pipeline/models/atom.py`) |
| FastAPI server | `fastapi`, `uvicorn` | Yes |
| Tests | `pytest`, `playwright` | Yes |

### LLM Invocation Contract

- The `claude -p` subprocess is invoked synchronously, one segment at a time.
- Timeout is 300 seconds per invocation.
- The shim (`tests/fixtures/claude_shim.py`) is used in all tests. It supports three modes via prompt content markers:
  - Default: returns a valid `AtomizerOutput` JSON.
  - `__TEST_INVALID__`: returns malformed JSON.
  - `__TEST_EMPTY_FIELDS__`: returns structurally valid JSON with empty required fields.

### Schema Migration Contract

- The migration runner (`pipeline/db/migrator.py`) is run before any database operation.
- The `_review_meta` table is created ad-hoc by the review module (not via migrations) since it is an internal implementation detail, not a schema table.
- Migration `001_initial_schema.sql` defines all 7 core tables.

### Cross-Module Boundaries

```
scan_inbox  -->  extract  -->  normalize  -->  segment  -->  store (artifact + segments)
                                                                |
                                                                v
                                                        classify_segments (boilerplate)
                                                                |
                                                                v
                                                        atomize (LLM via claude -p)
                                                                |
                                                                v
                                                        run_dedup (exact + near)
                                                                |
                                                                v
                                                        run_review (HITL)
```

Each boundary has a clear data contract:
- `extract()` returns `(text_raw: str, parse_meta: dict)`.
- `segment_text()` returns `list[Segment]` with typed, offset-tracked segments.
- `atomize()` returns `dict[str, int]` stats and writes directly to `atoms` + `atom_sources` + `failed_atomization`.
- `run_dedup()` returns `dict[str, int]` stats and updates `atoms.review_status`.
- `classify_segments()` returns `list[ClassificationResult]` applied to DB via `apply_classification_to_db()`.

### Concurrency

- No concurrency in Phase 1. All processing is sequential, single-threaded.
- SQLite WAL mode is not required (single writer).

### Test Isolation

- Each test gets its own temporary SQLite database via the `temp_db` pytest fixture.
- Each test gets its own temporary inbox directory via the `sample_artifacts_dir` fixture.
- `mock_claude` fixture patches `CLAUDE_CLI_PATH` to the shim.
- No test reads from or writes to real user directories.

---

## 9. Success Metrics

| # | Metric | Target |
|---|--------|--------|
| SM-1 | pytest unit test pass rate | 100% (0 failures, 0 errors) |
| SM-2 | Playwright e2e test pass rate | 100% (0 failures) |
| SM-3 | Integration test: ingestion through atomization | 1+ passing test that validates the full chain |
| SM-4 | Integration test: fail-closed behavior | 1+ passing test proving quarantine works |
| SM-5 | Integration test: dedup across multiple documents | 1+ passing test proving exact and near-dedup |
| SM-6 | Integration test: boilerplate gating | 1+ passing test proving boilerplate_generic segments are excluded from atomization |
| SM-7 | Edge case tests | Tests for: corrupt file, empty file, unsupported extension, zero-segment document |
| SM-8 | CLI validation | `ingest_artifacts` and `review_atoms` tested with programmatic arguments |
| SM-9 | Shim conformance | `claude_shim.py` valid output passes `AtomizerOutput.model_validate()` |
| SM-10 | Cold clone pass | Full suite passes from `git clone` + `pip install` + `npm install` with no manual steps |

---

## 10. Open Questions

| # | Question | Impact | Proposed Resolution |
|---|----------|--------|---------------------|
| OQ-1 | Should the integration test for atomization also run dedup as a subsequent step, or should dedup be tested only in isolation? | Affects test scope and execution time. | **Proposed:** Test both in isolation AND as a combined flow in one integration test. The combined test verifies the full happy path; isolated tests verify edge cases. |
| OQ-2 | The `review_atoms` CHECK constraint allows `'pending'`, `'accepted'`, `'rejected'`, `'merged'` but `dedup.py` sets `'duplicate'` and `'near_duplicate'`. Is the CHECK constraint up to date? | If the CHECK constraint does not include `'duplicate'` and `'near_duplicate'`, dedup writes will fail at the database level. | **Action needed:** Verify the migration file. The current `001_initial_schema.sql` has `CHECK (review_status IN ('pending', 'accepted', 'rejected', 'merged'))`. This will need a migration `002_add_dedup_review_statuses.sql` to add `'duplicate'` and `'near_duplicate'` to the constraint. |
| OQ-3 | The `applications` table in the migration uses column names `role_title` and `jd_text`, but `server/main.py` writes to `job_title` and `description`. Is there a schema mismatch? | Server writes would fail against the migration schema. | **Action needed:** Verify whether a later migration altered the column names or whether the migration file shown is outdated. The server code currently references `job_title`, `description`, `linkedin_job_id`, `work_arrangement`, `employment_type`, `seniority_level` which are not in `001_initial_schema.sql`. A migration must have added these columns. |
| OQ-4 | The `atoms` CHECK constraint includes `'merged'` but not `'duplicate'` or `'near_duplicate'`. The dedup module writes these statuses. How should this be resolved? | Database-level constraint violation. | **Proposed:** Create migration `002` (or next available number) to `ALTER TABLE atoms` and update the CHECK constraint to include all used statuses. |
| OQ-5 | Should the test suite measure and enforce a performance budget (e.g., ingestion of 3 fixture files completes in < 10 seconds)? | CLAUDE.md states "pipeline must complete end-to-end in under 5 minutes" for later phases. | **Proposed:** Add a non-blocking performance assertion to the integration test (warn, don't fail) to establish a baseline. Enforce strict timing only when the full pipeline (Phase 2+) is assembled. |
