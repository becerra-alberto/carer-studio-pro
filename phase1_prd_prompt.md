# Phase 1 PRD: Job Application Asset Pipeline — Foundation Modules

## Context & Purpose

This document defines the first two foundational modules of a local-first, deterministic job
application asset pipeline running on macOS. The pipeline's end goal is to convert a captured
job description and a structured personal career knowledge base into tailored, linted, and
rendered resume + cover letter PDFs delivered to a Finder folder in under 5 minutes.

Phase 1 builds the two prerequisite foundations without which nothing else can exist:

1. **Module A — JD Capture Extension**: A Chrome extension that captures job descriptions from
   job postings and sends them to a local pipeline server for storage.

2. **Module B — Career Document Ingestion Pipeline**: A CLI pipeline that processes unstructured
   career documents (resumes, cover letters, performance reviews) into a structured SQLite
   knowledge base of reusable career "atoms."

These two modules are independent and can be built in parallel. They share only the SQLite
database and the local server. Both must be production-quality from day one: resumable,
auditable, schema-validated, and incrementally extensible.

---

## System Constraints (Non-Negotiable)

- **Local-first**: No data leaves the machine except via explicit LLM API calls. No cloud sync,
  no hosted DB, no remote storage.
- **macOS only** (v1). Assumes a standard macOS developer environment.
- **Deterministic outputs**: Given the same inputs, the pipeline must produce the same outputs.
  Non-determinism is only acceptable inside LLM calls, and even there outputs must be
  schema-validated before use.
- **Fail closed**: Any module that receives invalid or schema-failing output from an LLM must
  halt and surface the error rather than pass bad data downstream.
- **Resumable**: Any long-running process (especially ingestion) must be safely restartable.
  Already-processed items must be skipped via content hash checks. No item should be processed
  twice.
- **Auditable**: Every atom in the knowledge base must trace back to a specific source document,
  with the originating text offset recorded. No fact may exist in the database without
  provenance.
- **Incremental**: New documents added later must not require a full re-run of existing
  documents.
- **LLM calls use `claude -p` headless**: All LLM invocations are subprocess calls to Claude
  Code via `claude -p`. Prompts are passed as string arguments. Outputs are written to a
  temp file by the subprocess and read back by the pipeline. All prompts live in a versioned
  prompt registry as `.md` or `.txt` files — never inlined in code.
- **Schema validation is mandatory**: Every LLM output must be parsed against a defined JSON
  schema before being written to the database. Failures trigger a logged error and halt the
  current item's processing.

---

## Tech Stack

- **Chrome Extension**: TypeScript, Manifest V3.
- **Local pipeline server**: Python, FastAPI, running on localhost. This is the bridge between
  the extension and the pipeline.
- **Data pipeline**: Python CLI.
- **Database**: SQLite (single file, local). Schema managed via migrations.
- **PDF extraction**: Python library of Claude Code's choice (must preserve page boundaries,
  line breaks, and bullet markers).
- **DOCX extraction**: Python library of Claude Code's choice.
- **Prompt registry**: Versioned `.md`/`.txt` files in a `/prompts` directory. Each prompt file
  includes a version identifier in its filename or header.
- **LLM invocation**: `claude -p` subprocess. Prompt passed as a string argument. Output
  written to a temp file by the subprocess, read back by the pipeline.

---

## Module A: JD Capture Chrome Extension

### Purpose

Allow the user to be on a LinkedIn job posting page, click a single button, and have the job
title, company name, location, and full job description text captured and stored in the local
applications database — ready for analysis.

### User Journey

1. User is on a LinkedIn job posting page.
2. User clicks the extension icon in the Chrome toolbar.
3. A small popup appears showing a "Capture Job" button and a status area.
4. User clicks "Capture Job."
5. The extension extracts job title, company, location, and JD body from the page.
6. The extension displays a brief preview of what was extracted (title, company, first ~100
   chars of JD) for the user to confirm it looks right.
7. User confirms (or cancels).
8. On confirm, the extension sends the payload to the local FastAPI server via HTTP POST.
9. The server stores the record in the `applications` table and returns a success response
   with the new `application_id`.
10. The popup displays "Captured: [Job Title] at [Company] — ID: [application_id]" and a
    success indicator.
11. If anything fails (server unreachable, extraction returned empty fields, server error),
    the popup displays a clear, specific error message. The user is never left with a silent
    failure.

### LinkedIn-Specific Extraction

The extension must target LinkedIn job posting pages specifically. It must extract:

- **Job title**: From the primary heading of the job posting.
- **Company name**: From the company name element adjacent to the title.
- **Location**: From the location element below the title/company block.
- **JD body**: The full text of the job description section, including all bullet points,
  paragraphs, and requirement blocks. Must capture the complete text, not a truncated
  version.
- **Source URL**: `window.location.href`
- **Captured at**: ISO timestamp generated at capture time in the extension.

All selectors must be defined in a single, clearly labelled constants file so they can be
updated independently of logic when LinkedIn changes its DOM — which it does regularly.

### Manual Selection Fallback

For any page that is not a LinkedIn job posting (or where auto-extraction fails to find one
or more required fields), the extension must fall back to a manual mode:

- User selects text on the page (highlights the JD body).
- User opens the extension popup.
- The popup detects that text is selected and offers "Use selected text as JD body."
- Company, title, and location fields are shown as editable text inputs pre-populated with
  whatever was auto-extracted (even partially).
- User can edit any field manually before submitting.

This fallback makes the extension functional on Greenhouse, Lever, Workday, and generic
company career pages without requiring per-site selectors in v1.

### Local Server Communication

The extension sends a single `POST /capture` request to `http://localhost:{PORT}/capture`.

**Request payload:**
```json
{
  "source": "linkedin" | "manual",
  "source_url": "string",
  "captured_at": "ISO8601 string",
  "company": "string",
  "role_title": "string",
  "location": "string",
  "jd_text": "string"
}
```

**Success response:**
```json
{
  "application_id": "uuid",
  "status": "captured"
}
```

**Error response:**
```json
{
  "error": "string describing what failed"
}
```

The port must be configurable (default suggested: 8099) and stored in the extension's
configuration so it matches the server's configured port without hardcoding.

### Acceptance Criteria — Module A

- Given a user is on a LinkedIn job posting page and clicks Capture, the job title, company,
  location, and full JD text are extracted and stored in the `applications` table with status
  `captured` and a valid UUID `application_id`.
- Given the LinkedIn DOM changes and auto-extraction fails, the manual fallback allows the
  user to submit a capture with manually entered or selected content.
- Given the local server is not running, the popup displays a clear error: "Local pipeline
  server not reachable. Please start the server."
- Given the server returns a validation error, the popup displays the specific error message
  from the server.
- Given a successful capture, the popup displays the application_id and job title/company
  confirmation so the user can verify the right record was created.
- The extension never silently swallows errors.
- Selectors for LinkedIn are isolated in one constants file.
- The port is configurable without a code change.

---

## Module B: Career Document Ingestion Pipeline

### Purpose

Process a folder of raw career documents (PDFs, DOCX, TXT, Markdown) into a SQLite knowledge
base of structured, auditable, deduplicated career "atoms" — the fundamental reusable units
that the downstream composer will select from when generating resumes and cover letters.

This is a CLI tool invoked as `ingest_artifacts`. It is the most data-critical module in
the entire system: the quality of atoms determines the quality of every generated document.

### User Journey

1. User places raw career documents into `~/Documents/JobApps/inbox/artifacts/`.
2. User runs `ingest_artifacts` in the terminal.
3. The CLI scans the inbox folder, skips any files already processed (by content hash), and
   reports how many new files it found.
4. For each new file, the CLI extracts text, normalizes it, and stores an `artifact` record.
5. The CLI segments each artifact into candidate units (bullets, paragraphs, headers).
6. Boilerplate segments (greetings, closings, repeated address blocks) are detected and
   marked — they are not passed to the atomizer.
7. For each non-boilerplate segment, the CLI invokes `claude -p` with a versioned atomizer
   prompt to produce structured atom candidates in JSON.
8. Each atom candidate is schema-validated. Failures are logged and skipped.
9. Near-duplicate atoms (same claim, different phrasing) are detected and flagged for review.
10. All accepted atom candidates enter a HITL review queue.
11. User runs `review_atoms` (a terminal TUI or simple numbered-prompt CLI) to work through
    the queue: accept, edit, reject, mark confidential, or merge with an existing atom.
12. Accepted atoms are written to the `atoms` table with full provenance.
13. When new documents are added later, re-running `ingest_artifacts` processes only the new
    files and adds new atoms to the review queue without touching existing records.

### Document Formats

The pipeline must handle:
- **PDF** — text extraction must preserve page boundaries, line breaks, and bullet markers.
- **DOCX** — must extract body text including bulleted lists and paragraph structure.
- **Plain text / Markdown** — read as-is with minimal normalization.
- **Google Docs exports** — treated as DOCX or plain text depending on export format.

### Extraction & Normalization

For each document:
1. Compute a SHA-256 content hash. If a record with this hash already exists in `artifacts`,
   skip the file entirely and log "already processed."
2. Extract raw text using the appropriate extractor for the file type.
3. Normalize: unify whitespace, normalize unicode bullets and dashes to a standard
   representation, strip repeated headers and footers if detectable across pages.
4. Store `text_raw` (original extraction) and `text_clean` (normalized) separately.
5. Store extraction metadata: extractor used, page count, confidence if available.

### Segmentation

Segmentation converts `text_clean` into typed candidate units using deterministic rules —
no LLM involved at this stage.

Segment types:
- `bullet` — lines beginning with bullet markers or leading action verbs.
- `paragraph` — multi-sentence prose blocks (common in cover letters).
- `header` — section headings (e.g., "Experience," "Education," company names with dates).
- `contact_block` — name, email, phone, address blocks.
- `signature` — closing lines of cover letters.
- `boilerplate_candidate` — anything matching boilerplate detection rules (see below).

Each segment is stored with its character offsets in `text_clean` so it is always
traceable back to the exact source text.

### Boilerplate Detection

Cover letters contain significant repetition that must not pollute the atom database.
Boilerplate detection is deterministic (no LLM):

- Compute a similarity fingerprint (simhash or minhash) for each segment.
- Cluster segments across all documents in the corpus.
- Segments appearing in high-frequency clusters across multiple documents are flagged
  `boilerplate_generic` — excluded from atomization.
- Segments appearing in moderate-frequency clusters are flagged `boilerplate_reusable` —
  stored as style/phrase references but not atomized.
- Low-frequency or unique segments are flagged `unique_claim` — candidates for atomization.

This logic must be re-run as new documents are added, which may re-classify segments from
existing documents. Re-classification must not delete existing accepted atoms — it only
affects the review queue for new candidates.

### Atomization (LLM-Assisted, Schema-Constrained)

For each segment with type `bullet`, `paragraph`, or `unique_claim`, invoke `claude -p`
with the versioned atomizer prompt.

The atomizer's contract is strict:
- **Normalize and structure only.** The LLM may not introduce new facts, claims, or
  metrics that do not exist in the source segment.
- **Output must conform exactly to the atom JSON schema** (see Data Model below).
- **Each output atom must cite its source** via the segment's artifact_id and character
  offsets.
- **One segment may produce 1–3 atom candidates.** Never zero (if the segment has no
  atomizable content, the prompt should return an explicit `{"atoms": []}` — not an error).

If the LLM output fails schema validation, the failure is logged with the raw output and
the segment is placed in a `failed_atomization` queue for manual review. The pipeline
continues processing other segments.

### Atom Type Taxonomy

Every atom must be assigned exactly one type from this enum:

- `achievement` — a specific accomplishment with a measurable or observable outcome.
- `project` — a discrete body of work where scope and contribution are the point.
- `responsibility` — ongoing ownership, not a one-time event.
- `leadership` — influence over people, direction, or culture.
- `skill_evidence` — proof of a specific technical or domain capability.
- `process_system_design` — a framework, standard, or workflow designed by the user
  that was adopted by others.

This enum is the canonical taxonomy for the entire system. It must be defined in one place
and imported everywhere it is used.

### Deduplication

After atomization, run a deduplication pass:

- **Exact duplicates**: identified by matching `text_canonical` hash. The duplicate is
  discarded and the surviving atom's `evidence_refs` is updated to include both sources.
- **Near-duplicates**: identified by semantic similarity (embedding comparison or simhash
  on `text_canonical`). Near-duplicates are flagged in the review queue for the user to
  manually merge or keep separate.

Near-duplicate detection must be conservative: false positives (flagging distinct claims
as duplicates) are worse than false negatives (keeping two similar atoms). When in doubt,
surface both to the user.

### HITL Review Queue (`review_atoms`)

A separate CLI command `review_atoms` works through pending atom candidates one at a time.
For each candidate, it displays:

- The proposed `text_canonical`
- The `atom_type`
- The `domain_tags` and `tool_tags`
- The `strength_score` (suggested by the LLM, 0–1)
- The original source segment text (for context and verification)
- The source document name and page/offset

User actions available per atom:
- **Accept** — write to `atoms` table as-is.
- **Edit** — open the atom fields in a simple inline editor, then accept.
- **Reject** — discard the candidate.
- **Mark confidential** — accept but set `confidentiality = private` (excluded from
  generated documents by default).
- **Merge** — mark as a near-duplicate of an existing atom; user picks which canonical
  atom to keep.
- **Skip** — defer to next session.

Progress is persisted. Restarting `review_atoms` resumes from where the user left off.
The queue displays how many items are pending at the start of each session.

### Data Model (SQLite Tables)

**artifacts**
- `artifact_id` (uuid, primary key)
- `type` (enum: resume | cover_letter | perf_review | other)
- `source_path` (original file path)
- `imported_at` (ISO timestamp)
- `text_raw` (full extracted text)
- `text_clean` (normalized text)
- `parse_meta` (json: extractor, page_count, confidence)
- `hash` (SHA-256 of file content — used for dedup/skip)
- `notes` (optional user notes)

**segments**
- `segment_id` (uuid, primary key)
- `artifact_id` (foreign key → artifacts)
- `segment_text`
- `segment_type` (enum: bullet | paragraph | header | contact_block | signature |
  boilerplate_candidate)
- `boilerplate_status` (enum: unique_claim | boilerplate_reusable | boilerplate_generic | unclassified)
- `start_offset`, `end_offset` (character offsets in text_clean)
- `similarity_group_id` (for boilerplate clustering)
- `quality_score` (heuristic 0–1)

**roles**
- `role_id` (uuid, primary key)
- `company`
- `title`
- `start_date`, `end_date`
- `location`
- `domain_tags` (json array)
- `tool_tags` (json array)

**atoms**
- `atom_id` (uuid, primary key)
- `role_id` (nullable foreign key → roles)
- `atom_type` (enum — see taxonomy above)
- `text_canonical` (the primary resume-bullet phrasing)
- `text_variants` (json: {ats, concise, technical, narrative} — populated later)
- `metrics` (json: {value, unit, context} — nullable)
- `domain_tags` (json array)
- `tool_tags` (json array)
- `seniority_signal` (float 0–1)
- `confidentiality` (enum: public | redacted | private)
- `strength_score` (float 0–1)
- `recency_score` (float 0–1 — based on role dates if available)
- `evidence_refs` (json array of {artifact_id, segment_id, start_offset, end_offset, quote})
- `review_status` (enum: pending | accepted | rejected | merged)
- `created_at`, `updated_at`

**atom_sources**
- `atom_id` (foreign key → atoms)
- `segment_id` (foreign key → segments)
- `artifact_id` (foreign key → artifacts)
- `start_offset`, `end_offset`
- `quote` (the verbatim text from the source segment this atom was derived from)

**applications** (written by Module A, read by later pipeline phases)
- `application_id` (uuid, primary key)
- `source` (enum: linkedin | manual)
- `source_url`
- `captured_at` (ISO timestamp)
- `company`
- `role_title`
- `location`
- `jd_text`
- `status` (enum: captured | drafted | applied | rejected | offer)
- `notes`

All schema changes must be implemented as numbered migration files. The pipeline checks
the schema version at startup and applies pending migrations automatically.

### FastAPI Server (Shared Infrastructure)

The FastAPI server is the local backend for both modules. It must:

- Run on a configurable port (default 8099).
- Expose `POST /capture` as defined in Module A.
- Expose `GET /status` returning server health and SQLite connection status.
- On startup, apply any pending SQLite migrations.
- Log all requests and errors to a rotating log file.
- Be startable with a single command: `start_server` or equivalent.

The server does not process ingestion — it only handles capture writes. Ingestion runs
as a separate CLI process.

### Prompt Registry

All prompts used by `claude -p` must live in a `/prompts` directory at the project root.
Each prompt file must include:
- A version identifier in the filename (e.g., `atomizer_v1.md`).
- A header comment documenting what the prompt does, its expected input variables, and
  its expected output schema.

The pipeline must log which prompt file version was used for each LLM invocation, stored
alongside the output. This enables future regression testing when prompts are updated.

---

## Shared Acceptance Criteria (Both Modules)

- Running the full pipeline from a cold start (empty DB, new documents) to a populated
  atom review queue must be achievable by following a README with no ambiguity.
- All CLI commands (`ingest_artifacts`, `review_atoms`, `start_server`) must display
  `--help` documentation.
- All SQLite writes are transactional. A crash mid-write must never leave the DB in a
  corrupt or partial state.
- No PII or document content is logged to stdout in normal operation. Debug logging
  (opt-in via flag) may include content for development purposes.
- The codebase must be organized so Module A (extension) and Module B (pipeline + server)
  are clearly separated. They share only the SQLite schema definitions and the server.
- A `README.md` at the project root covers: prerequisites, installation, starting the
  server, running the extension, running ingestion, running the review queue, and file
  path conventions.

---

## Automated Testing Requirements

The system must be fully autonomously testable from day one. Testing is not an afterthought —
every module ships with its test suite. No feature is considered complete until its tests pass.

### Playwright — Chrome Extension & Server (Primary Test Suite)

Playwright is the test runner for all browser-facing and HTTP-facing behaviour. It must cover:

**Chrome Extension (popup UI):**
- Launching the extension popup on a LinkedIn job posting page (real or locally mocked).
- Verifying that job title, company, location, and JD body are correctly extracted and
  displayed in the preview before submission.
- Confirming a successful capture results in the success state displaying the
  `application_id` and job/company name.
- Confirming that when the server is unreachable, the popup displays the specific
  "server not reachable" error message — not a generic or silent failure.
- Confirming that when auto-extraction fails (DOM not matching selectors), the manual
  fallback UI is presented with editable fields.
- Confirming that the manual fallback correctly submits a capture with user-entered data.
- Confirming the port configuration is respected (test against a non-default port).

**FastAPI Server (HTTP endpoints):**
- `POST /capture` with a valid payload returns a 200 with a valid `application_id` uuid
  and status `captured`.
- `POST /capture` with a missing required field returns a 422 with a descriptive error.
- `POST /capture` called twice with identical content creates two separate records
  (captures are not deduplicated at the server level).
- `GET /status` returns a 200 with server health and SQLite connection status.
- All responses conform to their defined JSON schemas.

**Test infrastructure requirements:**
- A local mock LinkedIn page (static HTML fixture) must be included in the test suite so
  extension tests do not depend on LinkedIn's live site or network access.
- The mock page must include the same DOM structure and CSS selectors as a real LinkedIn
  job posting, kept in sync with the LinkedIn selectors constants file.
- The Playwright test suite must be runnable with a single command: `npm run test:e2e` or
  equivalent from the project root.
- Tests must spin up the FastAPI server as a subprocess before running and tear it down
  after. Tests must not assume the server is already running.
- Each test must use an isolated SQLite database (temp file) so tests are stateless and
  never interfere with each other or with the user's real data.
- Playwright tests must be runnable in headless mode for CI and headed mode for local
  debugging.

### Python CLI Tests (Ingestion Pipeline)

The ingestion pipeline is tested via Python's standard test runner (pytest or equivalent).
Playwright does not apply here. Coverage must include:

- `ingest_artifacts` correctly skips a file whose hash already exists in the DB.
- `ingest_artifacts` correctly processes PDF, DOCX, and plain text files and produces
  artifact records with `text_raw`, `text_clean`, and `parse_meta` populated.
- Segmentation produces the correct segment types for known fixture documents (supply at
  least one resume fixture and one cover letter fixture with known expected segments).
- Boilerplate detection correctly flags repeated segments as `boilerplate_generic` when
  the same text appears across multiple fixture documents.
- Schema validation of LLM output: given a fixture JSON response that fails the atom
  schema, the pipeline logs an error and does not write to the DB.
- Schema validation of LLM output: given a valid fixture JSON response, the pipeline
  writes the correct atom record with the correct `evidence_refs`.
- Deduplication: given two fixture segments with identical `text_canonical`, only one
  atom is written and its `evidence_refs` contains both sources.
- All SQLite writes are transactional: a simulated mid-write failure leaves the DB
  unchanged (no partial records).
- `review_atoms` correctly advances queue state: accepting an atom sets its
  `review_status` to `accepted`; rejecting sets it to `rejected`; skipping leaves it
  `pending`.

**CLI test infrastructure requirements:**
- All fixture documents (PDFs, DOCX, text files) live in a `/tests/fixtures/` directory.
- LLM calls (`claude -p`) must be mockable in tests — the test suite must never make real
  LLM API calls. Provide a mock `claude -p` shim that returns fixture JSON responses.
- Tests must be runnable with a single command: `pytest` or equivalent from the project
  root.
- Each test must use a temporary SQLite database that is created fresh and torn down after
  the test.

### General Testing Constraints

- The full test suite (Playwright + pytest) must be runnable from a cold clone of the
  repository with no manual setup beyond installing dependencies.
- No test may depend on the user's real `~/Documents/JobApps/` folder or real career
  documents.
- No test may make real network requests (no live LinkedIn, no live Claude API).
- Test coverage must be reported. A coverage report command must be documented in the
  README.
- All tests must pass before any phase is considered complete.

---

## Out of Scope for Phase 1

- JD analysis (extracting must-haves, keywords, rubric from the captured JD) — Phase 2.
- Atom retrieval and ranking — Phase 2.
- Resume/cover letter composition — Phase 2.
- PDF rendering and delivery — Phase 2.
- Playwright form assist — Phase 3+.
- Any automated application submission.
- Multi-machine sync or cloud backup.
- LinkedIn scraping at scale (extension capture only).
