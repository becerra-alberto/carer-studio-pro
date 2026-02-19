# Product Requirements Document: Job Application Asset Pipeline — Foundation Modules (Phase 1)

**Version**: 1.0
**Date**: 2026-02-19
**Status**: Draft

---

## 1. Design Decisions

The following questions would normally require stakeholder input. Since this feature is being developed autonomously, each question has been resolved with the safest, most conventional answer. These decisions are documented here for traceability and can be revisited.

### DD-1: PDF extraction library choice

**Question**: Which Python library should handle PDF text extraction with page boundary, line break, and bullet marker preservation?

**Decision**: Use `pdfplumber`. It provides precise page-by-page text extraction with positional information, preserves whitespace and bullet characters, and is well-maintained. Alternative considered: `PyMuPDF` (faster but less reliable bullet/list preservation). `pdfplumber` is the safer choice for documents where structural fidelity matters (resumes, cover letters).

### DD-2: DOCX extraction library choice

**Question**: Which Python library should handle DOCX body text extraction including bulleted lists and paragraph structure?

**Decision**: Use `python-docx`. It is the standard Python library for DOCX processing, handles paragraph and list extraction natively, and has no external dependencies beyond `lxml`. It is the most conventional and widely-used option.

### DD-3: Near-duplicate detection strategy for atoms

**Question**: Should near-duplicate detection use embedding-based semantic similarity or fingerprint-based similarity (simhash/minhash)?

**Decision**: Use **simhash on `text_canonical`** for Phase 1. This avoids introducing an embedding model dependency (which would add complexity, a large model download, and potential non-determinism). Simhash is deterministic, fast, and sufficient for catching near-duplicate career claims that differ only in minor phrasing. Embedding-based similarity can be added in a later phase if simhash proves insufficient.

### DD-4: Boilerplate detection algorithm

**Question**: Should boilerplate clustering use simhash or minhash fingerprints?

**Decision**: Use **minhash with LSH (Locality-Sensitive Hashing)** via the `datasketch` library. Minhash/LSH is better suited for set-similarity comparisons across document segments (which is the boilerplate detection use case) and has well-established thresholds for cluster identification. Simhash is reserved for atom-level deduplication (DD-3) where Hamming distance on single strings is more appropriate.

### DD-5: HITL review queue interface style

**Question**: Should `review_atoms` be a terminal TUI (e.g., using `textual` or `curses`) or a simple numbered-prompt CLI?

**Decision**: Use a **simple numbered-prompt CLI** (standard `input()` prompts with numbered options). This avoids a TUI framework dependency, works in any terminal emulator, is easier to test, and is the most conventional approach for a v1 review workflow. A richer TUI can be introduced later if the review volume justifies it.

---

## 2. Introduction / Overview

### Problem Statement

Job seekers maintain career information across dozens of unstructured documents -- resumes, cover letters, performance reviews -- in various formats. When applying for a new position, they must manually re-read these documents, extract relevant claims, and tailor them to each job description. This process is slow, error-prone, and results in inconsistent quality across applications.

### Solution

The Job Application Asset Pipeline is a local-first, macOS-only system that automates the transformation of raw career documents and captured job descriptions into tailored, high-quality application materials. Phase 1 builds the two foundational modules that all downstream functionality depends on:

- **Module A -- JD Capture Chrome Extension**: A TypeScript/Manifest V3 Chrome extension that extracts job descriptions from LinkedIn (with a manual fallback for any site) and sends them to a local FastAPI server for storage.

- **Module B -- Career Document Ingestion Pipeline**: A Python CLI that processes career documents (PDF, DOCX, TXT, Markdown) into a structured SQLite knowledge base of reusable career "atoms" -- the fundamental units from which resumes and cover letters will be composed in later phases.

These modules are independent and can be built in parallel. They share a SQLite database and a local FastAPI server. Both are production-quality from day one: resumable, auditable, schema-validated, and incrementally extensible.

---

## 3. Goals

| ID | Goal | Measurable Criteria |
|----|------|-------------------|
| G-1 | Enable one-click job description capture from LinkedIn | User captures a JD in under 10 seconds with a single button click; data is stored in `applications` table with a valid UUID |
| G-2 | Provide a universal manual fallback for JD capture | User can capture a JD from any website (Greenhouse, Lever, Workday, generic career pages) via text selection and manual field entry |
| G-3 | Convert unstructured career documents into structured, reusable atoms | Given a folder of career documents, `ingest_artifacts` produces schema-validated atom candidates in the review queue with full provenance tracing |
| G-4 | Ensure full auditability of every career atom | Every atom in the database traces back to a specific source document, segment, and character offset with a verbatim quote |
| G-5 | Enable incremental processing | Re-running `ingest_artifacts` after adding new documents processes only the new files; already-processed files are skipped via SHA-256 content hash |
| G-6 | Ensure resumability of long-running ingestion | The pipeline can be interrupted and restarted safely; no item is processed twice; partial progress is preserved |
| G-7 | Achieve zero-silent-failure operation | Every error state in both modules produces a specific, human-readable error message; no operation fails silently |
| G-8 | Full test suite from cold clone | The complete Playwright + pytest test suite passes from a fresh repository clone with no manual setup beyond dependency installation |

---

## 4. User Stories

### Module A -- JD Capture

**US-A1: LinkedIn auto-capture**
> As a job seeker browsing LinkedIn, I want to capture a job posting's title, company, location, and full description with a single click so that I can store it for later tailoring without copy-pasting.

*Acceptance Criteria:*
- Given the user is on a LinkedIn job posting page and clicks "Capture Job," the job title, company, location, and full JD text are extracted and stored in the `applications` table with status `captured` and a valid UUID `application_id`.
- The popup displays a preview (title, company, first ~100 characters of JD) before submission.
- On successful capture, the popup displays "Captured: [Job Title] at [Company] -- ID: [application_id]".

**US-A2: Manual fallback capture**
> As a job seeker on a non-LinkedIn career page, I want to select the job description text and manually enter the title, company, and location so that I can capture jobs from any site.

*Acceptance Criteria:*
- Given the LinkedIn DOM has changed and auto-extraction fails, the manual fallback UI is presented with editable fields pre-populated with whatever was partially extracted.
- Given the user selects text on any page and opens the extension, the popup offers "Use selected text as JD body."
- The manual fallback correctly submits a capture with user-entered data and `source: "manual"`.

**US-A3: Error visibility**
> As a user, I want to see a clear error message when capture fails so that I can diagnose and fix the issue.

*Acceptance Criteria:*
- Given the local server is not running, the popup displays: "Local pipeline server not reachable. Please start the server."
- Given the server returns a validation error, the popup displays the specific error message from the server response.
- The extension never silently swallows errors.

**US-A4: Port configurability**
> As a developer, I want the server port to be configurable without a code change so that I can avoid port conflicts.

*Acceptance Criteria:*
- The port is configurable in the extension's configuration (default: 8099).
- Tests confirm the port configuration is respected by testing against a non-default port.

### Module B -- Career Document Ingestion

**US-B1: Document ingestion**
> As a user, I want to drop career documents (PDF, DOCX, TXT) into an inbox folder and run a single command to process them into the pipeline.

*Acceptance Criteria:*
- `ingest_artifacts` scans `~/Documents/JobApps/inbox/artifacts/`, processes all new files, and reports how many new files were found.
- PDF extraction preserves page boundaries, line breaks, and bullet markers.
- DOCX extraction captures body text including bulleted lists and paragraph structure.
- Plain text and Markdown files are read with minimal normalization.
- Each artifact record stores `text_raw`, `text_clean`, `parse_meta`, and SHA-256 `hash`.

**US-B2: Incremental processing**
> As a user, I want to add new documents later and re-run ingestion without reprocessing existing documents.

*Acceptance Criteria:*
- Given a file whose SHA-256 hash already exists in `artifacts`, the CLI skips it and logs "already processed."
- New documents are processed without touching existing records.
- New atoms enter the review queue independently of previously accepted atoms.

**US-B3: Atomization with provenance**
> As a user, I want each career claim to be structured and traceable to its source document so that I can verify and trust the generated content.

*Acceptance Criteria:*
- Each atom has `evidence_refs` containing `artifact_id`, `segment_id`, `start_offset`, `end_offset`, and `quote`.
- The `atom_sources` join table links atoms to source segments with verbatim quotes.
- The atomizer prompt instructs the LLM to normalize and structure only -- never introduce new facts, claims, or metrics not present in the source segment.

**US-B4: Schema validation and fail-closed behavior**
> As a user, I want the pipeline to never write bad data to the database, even if the LLM produces invalid output.

*Acceptance Criteria:*
- Every LLM output is parsed against the defined atom JSON schema before database writes.
- Given a schema-failing LLM response, the pipeline logs the raw output and schema error, places the segment in the `failed_atomization` queue, and continues processing other segments.
- Empty required fields are treated as validation failures (not just structural conformance).
- No partial or unvalidated data is ever written to any table.

**US-B5: Boilerplate filtering**
> As a user, I want repeated cover letter boilerplate to be filtered out so that it does not pollute my atom database.

*Acceptance Criteria:*
- Segments appearing in high-frequency clusters across multiple documents are flagged `boilerplate_generic` and excluded from atomization.
- Moderate-frequency segments are flagged `boilerplate_reusable` and stored as style references but not atomized.
- Unique segments are flagged `unique_claim` and are candidates for atomization.
- Re-running boilerplate detection with new documents does not delete existing accepted atoms.

**US-B6: Deduplication**
> As a user, I want duplicate career claims to be detected and merged so that my atom database stays clean.

*Acceptance Criteria:*
- Exact duplicates (matching `text_canonical` hash) are merged: the duplicate is discarded and the surviving atom's `evidence_refs` includes both sources.
- Near-duplicates (simhash similarity) are flagged for manual review.
- Near-duplicate detection is conservative: false positives (flagging distinct claims) are worse than false negatives (keeping similar atoms).

**US-B7: HITL review queue**
> As a user, I want to review, accept, edit, reject, or merge atom candidates before they become permanent records.

*Acceptance Criteria:*
- `review_atoms` displays each candidate with: `text_canonical`, `atom_type`, `domain_tags`, `tool_tags`, `strength_score`, original source segment text, source document name and page/offset.
- Available actions: Accept, Edit, Reject, Mark confidential, Merge, Skip.
- Progress is persisted; restarting `review_atoms` resumes from where the user left off.
- The queue displays how many items are pending at the start of each session.
- Accepting sets `review_status` to `accepted`; rejecting sets it to `rejected`; skipping leaves it `pending`.

---

## 5. Functional Requirements

### Module A -- JD Capture Chrome Extension

**FR-1**: The extension SHALL extract job title, company name, location, JD body (full text), source URL, and captured-at timestamp from LinkedIn job posting pages using DOM selectors defined in a single constants file (`/extension/src/selectors.ts`).

**FR-2**: The extension SHALL display a popup with a "Capture Job" button and a status area when the user clicks the extension icon.

**FR-3**: After extraction, the extension SHALL display a preview showing the job title, company name, and first ~100 characters of the JD body for user confirmation before submission.

**FR-4**: On user confirmation, the extension SHALL send an HTTP POST to `http://localhost:{PORT}/capture` with the following JSON payload:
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

**FR-5**: On a successful server response, the extension SHALL display: "Captured: [Job Title] at [Company] -- ID: [application_id]" with a success indicator.

**FR-6**: When auto-extraction fails (one or more required fields not found in the DOM), the extension SHALL fall back to manual mode: editable text inputs for company, title, and location, pre-populated with any partially extracted values.

**FR-7**: The extension SHALL detect user-selected text on the page and offer "Use selected text as JD body" in the popup.

**FR-8**: When the server is unreachable, the extension SHALL display: "Local pipeline server not reachable. Please start the server."

**FR-9**: When the server returns a validation error, the extension SHALL display the specific error message from the server response body.

**FR-10**: The server port SHALL be configurable in the extension's configuration with a default of 8099. The port SHALL NOT be hardcoded in fetch calls.

**FR-11**: All LinkedIn DOM selectors SHALL be isolated in `/extension/src/selectors.ts` and SHALL NOT appear in any other source file.

### FastAPI Server (Shared Infrastructure)

**FR-12**: The server SHALL run on a configurable port (default 8099) and be startable with a single command (`start_server`).

**FR-13**: The server SHALL expose `POST /capture` accepting the payload defined in FR-4 and returning:
- On success (200): `{"application_id": "uuid", "status": "captured"}`
- On validation error (422): `{"error": "string describing what failed"}`

**FR-14**: The server SHALL expose `GET /status` returning server health and SQLite connection status with HTTP 200.

**FR-15**: The server SHALL apply any pending SQLite migrations from `/db/migrations/` on startup.

**FR-16**: The server SHALL log all requests and errors to a rotating log file.

**FR-17**: All request and response bodies SHALL be validated via Pydantic models.

**FR-18**: `POST /capture` called twice with identical content SHALL create two separate records (captures are not deduplicated at the server level).

**FR-19**: The server SHALL store each capture in the `applications` table with a generated UUID `application_id` and status `captured`.

### Module B -- Career Document Ingestion Pipeline

**FR-20**: `ingest_artifacts` SHALL scan `~/Documents/JobApps/inbox/artifacts/` for PDF, DOCX, TXT, and Markdown files.

**FR-21**: For each file, the pipeline SHALL compute a SHA-256 content hash and skip any file whose hash already exists in the `artifacts` table, logging "already processed."

**FR-22**: The pipeline SHALL extract raw text using the appropriate extractor for the file type:
- PDF: `pdfplumber` (preserving page boundaries, line breaks, bullet markers)
- DOCX: `python-docx` (body text including bulleted lists and paragraph structure)
- TXT/Markdown: read as-is with minimal normalization

**FR-23**: The pipeline SHALL normalize extracted text: unify whitespace, normalize Unicode bullets and dashes to a standard representation, strip repeated headers and footers if detectable across pages. Both `text_raw` (original) and `text_clean` (normalized) SHALL be stored.

**FR-24**: The pipeline SHALL store extraction metadata (`parse_meta`): extractor used, page count, confidence if available.

**FR-25**: The pipeline SHALL segment `text_clean` into typed candidate units using deterministic rules (no LLM). Segment types: `bullet`, `paragraph`, `header`, `contact_block`, `signature`, `boilerplate_candidate`.

**FR-26**: Each segment SHALL be stored with its character offsets (`start_offset`, `end_offset`) in `text_clean`.

**FR-27**: The pipeline SHALL perform deterministic boilerplate detection using minhash/LSH fingerprinting:
- Segments in high-frequency clusters across multiple documents: `boilerplate_generic` (excluded from atomization)
- Moderate-frequency clusters: `boilerplate_reusable` (stored as references, not atomized)
- Low-frequency / unique segments: `unique_claim` (candidates for atomization)

**FR-28**: Boilerplate re-classification when new documents are added SHALL NOT delete existing accepted atoms.

**FR-29**: For each segment with type `bullet`, `paragraph`, or `unique_claim`, the pipeline SHALL invoke `claude -p` with a versioned atomizer prompt from `/prompts/`. The prompt filename SHALL follow the pattern `{purpose}_v{N}.md`.

**FR-30**: The atomizer prompt SHALL instruct the LLM to normalize and structure only. The LLM SHALL NOT introduce new facts, claims, or metrics not present in the source segment.

**FR-31**: Each atomizer output SHALL cite its source via `artifact_id` and character offsets. One segment may produce 0-3 atom candidates. Zero atoms SHALL be represented as `{"atoms": []}`, not as an error.

**FR-32**: Every LLM output SHALL be parsed against the defined atom JSON schema before any database write. Failures SHALL:
1. Log the item identifier, prompt version, raw output, and schema error.
2. Place the item in the `failed_atomization` queue.
3. Continue processing the next item.
4. Never write partial or unvalidated data to any table.

**FR-33**: Empty required fields SHALL be treated as validation failures (checking for empty strings, not just structural conformance).

**FR-34**: Every LLM invocation SHALL log: prompt file path, prompt version, model, temp file path of raw output.

**FR-35**: The pipeline SHALL assign each atom exactly one type from the canonical enum defined in `/pipeline/models/atom_type.py`: `achievement`, `project`, `responsibility`, `leadership`, `skill_evidence`, `process_system_design`.

**FR-36**: After atomization, the pipeline SHALL run a deduplication pass:
- Exact duplicates (matching `text_canonical` hash): discard the duplicate, update the surviving atom's `evidence_refs` to include both sources.
- Near-duplicates (simhash similarity): flag for manual review in the HITL queue.

**FR-37**: `review_atoms` SHALL present each pending atom candidate with: `text_canonical`, `atom_type`, `domain_tags`, `tool_tags`, `strength_score`, original source segment text, source document name and page/offset.

**FR-38**: `review_atoms` SHALL support the following actions per atom: Accept, Edit (inline editor), Reject, Mark confidential (`confidentiality = private`), Merge (pick canonical atom to keep), Skip (defer).

**FR-39**: `review_atoms` progress SHALL be persisted. Restarting the command SHALL resume from where the user left off. The queue SHALL display the pending item count at session start.

### Data Model

**FR-40**: The SQLite database SHALL be a single file at a configurable path (default: `~/Documents/JobApps/pipeline.db`).

**FR-41**: All schema changes SHALL be implemented as numbered migration files in `/db/migrations/` following the pattern `{NNN}_{description}.sql`.

**FR-42**: The initial migration (`001_initial_schema.sql`) SHALL create the following tables with the schemas specified:

**`artifacts`**: `artifact_id` (uuid PK), `type` (enum: resume|cover_letter|perf_review|other), `source_path`, `imported_at` (ISO timestamp), `text_raw`, `text_clean`, `parse_meta` (json), `hash` (SHA-256), `notes`.

**`segments`**: `segment_id` (uuid PK), `artifact_id` (FK->artifacts), `segment_text`, `segment_type` (enum: bullet|paragraph|header|contact_block|signature|boilerplate_candidate), `boilerplate_status` (enum: unique_claim|boilerplate_reusable|boilerplate_generic|unclassified), `start_offset`, `end_offset`, `similarity_group_id`, `quality_score` (0-1).

**`roles`**: `role_id` (uuid PK), `company`, `title`, `start_date`, `end_date`, `location`, `domain_tags` (json array), `tool_tags` (json array).

**`atoms`**: `atom_id` (uuid PK), `role_id` (nullable FK->roles), `atom_type` (enum from taxonomy), `text_canonical`, `text_variants` (json: {ats, concise, technical, narrative}), `metrics` (json: {value, unit, context}, nullable), `domain_tags` (json array), `tool_tags` (json array), `seniority_signal` (float 0-1), `confidentiality` (enum: public|redacted|private), `strength_score` (float 0-1), `recency_score` (float 0-1), `evidence_refs` (json array of {artifact_id, segment_id, start_offset, end_offset, quote}), `review_status` (enum: pending|accepted|rejected|merged), `created_at`, `updated_at`.

**`atom_sources`**: `atom_id` (FK->atoms), `segment_id` (FK->segments), `artifact_id` (FK->artifacts), `start_offset`, `end_offset`, `quote` (verbatim source text).

**`applications`**: `application_id` (uuid PK), `source` (enum: linkedin|manual), `source_url`, `captured_at` (ISO timestamp), `company`, `role_title`, `location`, `jd_text`, `status` (enum: captured|drafted|applied|rejected|offer), `notes`.

**FR-43**: All SQLite writes SHALL be wrapped in transactions. A crash mid-write SHALL never leave partial records.

**FR-44**: The migration runner SHALL be standalone and also callable as a CLI tool.

### Prompt Registry

**FR-45**: All prompts used by `claude -p` SHALL live in `/prompts/` as `.md` or `.txt` files with version identifiers in the filename (e.g., `atomizer_v1.md`).

**FR-46**: Each prompt file SHALL include a header documenting: purpose, input variables, expected output schema, version, and date.

**FR-47**: Existing versioned prompt files SHALL NOT be modified. New versions SHALL be created as new files. Old versions SHALL NOT be deleted.

**FR-48**: The prompt version used SHALL be logged to the database alongside the output for each LLM invocation.

### CLI Requirements

**FR-49**: All CLI commands (`ingest_artifacts`, `review_atoms`, `start_server`) SHALL display `--help` documentation.

**FR-50**: No PII or document content SHALL be logged to stdout in normal operation. Debug logging SHALL be opt-in via a flag.

### Testing

**FR-51**: Playwright e2e tests SHALL cover: LinkedIn auto-extraction, manual fallback, server unreachable error, validation error display, successful capture confirmation, port configuration, `POST /capture` valid/invalid payloads, duplicate capture behavior, and `GET /status`.

**FR-52**: Playwright tests SHALL use a static mock LinkedIn HTML fixture in `/tests/fixtures/` kept in sync with `/extension/src/selectors.ts`.

**FR-53**: Playwright tests SHALL spin up the FastAPI server as a subprocess before running and tear it down after. Tests SHALL NOT assume the server is already running.

**FR-54**: Each test SHALL use an isolated temporary SQLite database.

**FR-55**: pytest unit tests SHALL cover: hash-based skip, PDF/DOCX/TXT extraction, segmentation correctness, boilerplate detection, schema validation (pass and fail cases), deduplication, transactional integrity, and `review_atoms` queue state transitions.

**FR-56**: `claude -p` calls SHALL be mocked in tests via a shim in `/tests/fixtures/` returning predefined JSON. No test SHALL make real LLM API calls.

**FR-57**: No test SHALL make real network requests or access `~/Documents/JobApps/` or any real user directory.

**FR-58**: The full test suite (Playwright + pytest) SHALL be runnable from a cold clone after dependency installation.

**FR-59**: Test coverage SHALL be reported. A coverage report command SHALL be documented in the README.

---

## 6. Non-Goals

The following are explicitly out of scope for Phase 1 and SHALL NOT be scaffolded, stubbed, or placeholder-created:

- **JD analysis**: Extracting must-haves, keywords, or rubrics from captured job descriptions (Phase 2).
- **Atom retrieval and ranking**: Selecting and scoring atoms against a specific JD (Phase 2).
- **Resume/cover letter composition**: Generating tailored documents from atoms (Phase 2).
- **PDF rendering and delivery**: Converting composed documents to PDF (Phase 2).
- **Embeddings**: Vector embeddings for semantic search or similarity (Phase 2+).
- **Playwright form assist**: Browser automation for filling application forms (Phase 3+).
- **Automated application submission**: Any form of auto-submit or auto-apply.
- **Multi-machine sync or cloud backup**: All data remains local to a single machine.
- **LinkedIn scraping at scale**: The extension performs single-page capture only; no bulk scraping.
- **Cross-platform support**: macOS only in v1.

---

## 7. Design Considerations

### Chrome Extension UI (Module A)

- **Popup layout**: Minimal popup with a "Capture Job" button, status area, and preview section. No tabs, no navigation.
- **Preview before submit**: After extraction, show job title, company name, and first ~100 characters of JD body. User must explicitly confirm or cancel.
- **Manual fallback UI**: Editable text inputs for company, title, location, and a textarea for JD body. Fields pre-populated with any partially extracted values. A clear label indicating manual mode is active.
- **Error states**: Every error has a specific, human-readable message displayed in the popup. Error messages are contextual (server unreachable vs. validation error vs. extraction failure). No generic "Something went wrong" messages.
- **Success state**: Display application_id, job title, and company name with a visual success indicator.

### CLI UX (Module B)

- **`ingest_artifacts`**: Reports progress per-file. Shows total files found, files skipped (already processed), files being processed. On completion, summarizes: files processed, segments created, atoms generated, items in review queue.
- **`review_atoms`**: Displays pending count at session start. Presents one atom at a time with full context. Numbered options for each action (1=Accept, 2=Edit, 3=Reject, 4=Mark confidential, 5=Merge, 6=Skip). Input validation on user responses. Clear confirmation after each action.
- **`--help`**: All commands have complete help text explaining usage, arguments, and options.

### Information Architecture

- Module A (extension) and Module B (pipeline + server) are clearly separated in the repository.
- They share only the SQLite schema definitions and the server.
- The extension communicates with the server only via HTTP.
- No shared TypeScript/Python code beyond the database schema contract.

---

## 8. Technical Considerations

### System Constraints

- **Local-first**: No data leaves the machine except via explicit `claude -p` subprocess calls. No cloud sync, no hosted DB, no remote storage.
- **macOS only (v1)**: Assumes a standard macOS developer environment.
- **Deterministic outputs**: Same inputs produce same outputs. Non-determinism only inside LLM calls, which are schema-validated before use.
- **Fail closed**: Invalid or schema-failing LLM output halts the current item and surfaces the error. Bad data is never silently written.

### Tech Stack

| Component | Technology |
|-----------|-----------|
| Chrome Extension | TypeScript, Manifest V3 |
| Local Server | Python, FastAPI, localhost |
| Data Pipeline | Python CLI |
| Database | SQLite (single file, local), migrations |
| PDF Extraction | `pdfplumber` (see DD-1) |
| DOCX Extraction | `python-docx` (see DD-2) |
| Boilerplate Detection | `datasketch` (minhash/LSH) (see DD-4) |
| Near-Duplicate Detection | simhash (see DD-3) |
| Prompt Registry | Versioned `.md`/`.txt` files in `/prompts/` |
| LLM Invocation | `claude -p` subprocess |
| E2E Testing | Playwright |
| Unit Testing | pytest |

### Repository Structure

```
/extension          # Chrome Extension -- TypeScript, Manifest V3
/pipeline           # Python ingestion CLI and processing modules
/server             # FastAPI local server -- Python
/prompts            # Versioned prompt files for all claude -p invocations
/tests
  /e2e              # Playwright tests (extension + server)
  /unit             # pytest tests (pipeline)
  /fixtures         # Static test assets: PDF, DOCX, TXT, mock LinkedIn HTML
/db
  /migrations       # Numbered SQLite migration files: {NNN}_{description}.sql
```

No new top-level directories without explicit instruction. Shared SQLite schema definitions are the only cross-boundary import between `/pipeline` and `/server`. Extension communicates with server only via HTTP.

### LLM Invocation Pattern

1. Load versioned prompt from `/prompts/`.
2. Interpolate runtime variables.
3. Invoke `claude -p "<prompt>"` with output directed to a temp file.
4. Read temp file, parse as JSON.
5. Validate against schema. Pass: proceed. Fail: log raw output + schema error, halt current item, continue next.
6. Log: prompt file path, prompt version, model, temp file path of raw output.

The Anthropic SDK is not used anywhere. All LLM calls go through `claude -p`.

### SQLite Conventions

- Single file at configurable path (default: `~/Documents/JobApps/pipeline.db`).
- All schema changes via numbered migrations in `/db/migrations/` (`{NNN}_{description}.sql`).
- Server applies pending migrations on startup.
- No ad-hoc `ALTER TABLE` or `CREATE TABLE` in application code.
- All writes wrapped in transactions. Crash must never leave partial records.
- Migration runner is standalone, also callable as CLI.

### Integration Points

- **Extension <-> Server**: HTTP POST/GET to `localhost:{PORT}`. Extension is the only client of the server in Phase 1.
- **Pipeline <-> SQLite**: Direct file access. Pipeline and server both read/write the same SQLite file.
- **Pipeline <-> `claude -p`**: Subprocess invocation. Pipeline is the only caller.
- **Pipeline <-> Filesystem**: Reads from inbox folder (`~/Documents/JobApps/inbox/artifacts/`). Writes only to SQLite and temp files.

### Dependencies and Prerequisites

- macOS with Chrome installed
- Node.js / npm (extension build)
- Python 3.10+ (server + pipeline)
- `claude` CLI installed and authenticated (for `claude -p` subprocess calls)
- Chrome Developer Mode enabled (for loading unpacked extension)

---

## 9. Success Metrics

| Metric | Target | Measurement |
|--------|--------|-------------|
| LinkedIn capture success rate | >95% on current LinkedIn DOM | Manual testing against live LinkedIn; Playwright tests against mock fixture |
| Manual fallback usability | Capture from any website in <30 seconds | Manual testing on Greenhouse, Lever, Workday pages |
| Ingestion resumability | Zero duplicate processing on re-run | pytest: re-running `ingest_artifacts` on already-processed files produces zero new artifact records |
| Schema validation coverage | 100% of LLM outputs validated | Code review: no code path writes LLM output without schema validation |
| Atom provenance completeness | 100% of atoms have valid `evidence_refs` | pytest: every atom in the database has at least one `atom_sources` record with non-empty `quote` |
| Boilerplate filtering effectiveness | Repeated cover letter boilerplate excluded from atom candidates | pytest: fixture cover letters with known boilerplate produce `boilerplate_generic` segments |
| Test suite pass rate from cold clone | 100% | CI: full Playwright + pytest suite passes on fresh clone after `npm install` + `pip install` |
| Error visibility | Zero silent failures | Code review: every catch/except block surfaces a specific error message; Playwright tests verify error UI |
| Transactional integrity | Zero partial writes | pytest: simulated mid-write crash leaves DB unchanged |

---

## 10. Open Questions

| ID | Question | Impact | Suggested Resolution |
|----|----------|--------|---------------------|
| OQ-1 | What similarity threshold should trigger near-duplicate flagging in simhash? | Too low = noise in review queue; too high = missed duplicates | Start with Hamming distance <= 3 (out of 64 bits), tune based on initial ingestion results |
| OQ-2 | What frequency threshold separates `boilerplate_generic` from `boilerplate_reusable` in minhash clustering? | Affects how aggressively boilerplate is filtered | Start with: generic = appears in >50% of documents; reusable = 20-50%; tune after first batch |
| OQ-3 | Should the `strength_score` from the LLM be used as-is or recalibrated? | LLM-assigned scores may not be well-calibrated across runs | Use LLM scores as initial values in Phase 1; add calibration logic in Phase 2 if scores prove inconsistent |
| OQ-4 | How should the pipeline handle very large documents (>50 pages)? | Memory and LLM context limits | Process in page-bounded chunks; segment within chunks; this is likely handled naturally by page-aware extraction but should be validated with a large fixture |
| OQ-5 | Should `review_atoms` support batch operations (accept all, reject all)? | Review efficiency for large ingestion batches | Defer to post-Phase-1 unless initial ingestion produces >100 candidates, in which case add simple batch accept/reject |
