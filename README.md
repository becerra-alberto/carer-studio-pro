# Career Studio Pro

Local-first macOS job application asset pipeline. Ingests career documents (PDF, DOCX, TXT, Markdown), breaks them into structured "atoms" stored in SQLite, captures LinkedIn job descriptions via a Chrome extension, and generates tailored resume and cover letter PDFs for each application.

**Status: Archived.** This project is a portfolio piece and learning artifact. It is not actively maintained, not accepting contributions, and not intended for production use. What follows documents what was built, how far it got, and why it stopped.

![License](https://img.shields.io/badge/license-MIT-blue.svg)

---

## What Was Built

Four phases were completed over approximately one week, primarily using Claude Code with the [Ralph autonomous agent](https://github.com/becerra-alberto/ai-dev-toolkit) pattern for orchestration.

| Phase | Modules | What It Does |
|-------|---------|-------------|
| 1 | A (JD Capture), B (Document Ingestion) | Chrome Manifest V3 side-panel extension extracts LinkedIn job postings. Python pipeline ingests career documents, segments text, detects boilerplate via MinHash/LSH, atomizes content via LLM, deduplicates, and queues atoms for human review. |
| 2 | C (JD Analyzer), D (Retriever v1), E (Composer), F (Linter/Renderer) | Analyzes job descriptions to extract structured requirements. Retrieves and ranks relevant atoms. Composes resume and cover letter drafts with citation audit. Lints, renders to PDF via Playwright, and delivers versioned files. |
| 3 | G (Embedding Index), H (Regression Harness) | Sentence-transformer embeddings for atoms and JDs. Hybrid retrieval combining keyword scoring with vector similarity. Golden-fixture regression runner for reproducible pipeline testing. |
| 4 | I (Speed/Caching), J (Application Intelligence), K (Search Dashboard) | Content-hash LLM output caching. Application status tracking with history. Atom health reporting. Quality feedback capture. |

Phases 4.5 through 5 were planned but never built. PRDs exist in [`_PRDs/`](_PRDs/) for reference.

### What Was Not Built

- **Phase 4.5** (Modules P-S): Atom scoring/enrichment, intelligent composition v2, deep quality gate, modular intelligence provider framework. Code for the provider framework and enrichment pipeline was partially implemented but the phase was not completed end-to-end.
- **Phase 4.6**: GUI foundation (React SPA), backend integration, provenance chain. A [prototype](gh-GAS-Career-Studio-Pro/) exists as a visual spec but was never connected to the real backend.
- **Phase 5** (Modules L-O): Form filler, ATS adapters, outreach assist, feedback loop. Never started.

## Architecture

### The `claude -p` Pattern

The most unusual design decision: **all LLM calls go through `claude -p` as a subprocess**, not the Anthropic SDK. The wrapper lives in [`pipeline/llm.py`](pipeline/llm.py).

The flow for every LLM invocation:

1. Load a versioned prompt template from [`/prompts/`](prompts/) (e.g., `atomizer_v1.md`).
2. Interpolate runtime variables (job description text, atom content, etc.).
3. Shell out to `claude -p "<prompt>"`, capturing output to a temp file.
4. Parse the temp file as JSON.
5. Validate against a Pydantic schema. Pass: proceed. Fail: quarantine the raw output in `failed_atomization`, log the schema error, continue to the next item.

This "fail-closed" rule is enforced everywhere. Bad LLM output is never silently written to the database.

**Why `claude -p`?** The project was built during a period when the Claude CLI was the most convenient local interface. It avoids API key management and leverages whatever Claude model the CLI is configured to use. The tradeoff is subprocess overhead per call, but for a local single-user tool processing dozens (not thousands) of items, this is acceptable.

### Component Overview

```
/extension        Chrome Extension (TypeScript, Manifest V3, Side Panel API)
                  Extracts job postings from LinkedIn, sends to local server.

/server           FastAPI server (Python, port 8099)
                  Receives captures, serves analysis, manages pipeline runs.
                  Applies SQLite migrations on startup.

/pipeline         Python CLI and processing modules
                  Ingestion, atomization, retrieval, composition, rendering.
                  ~20 modules covering the full pipeline.

/prompts          Versioned prompt templates for all LLM calls
                  Immutable once published. New versions get new files.

/db/migrations    Numbered SQLite migrations (001-016)
                  Single-file database at data/pipeline.db.

/tests            pytest (unit), Playwright (e2e), integration (smoke)
                  All tests use isolated temp databases. No real network calls.
```

### Key Design Constraints

- **Local-first.** Everything runs on the local machine. No data leaves except through `claude -p` subprocess calls.
- **Deterministic.** Same inputs produce same outputs. Non-determinism is confined to LLM calls, which are validated before use.
- **Fail-closed.** Bad output is never silently written. Errors are always surfaced.
- **Single-user macOS.** No multi-tenancy, no deployment story, no Windows/Linux support tested.

## Setup

### Prerequisites

- macOS (Apple Silicon or Intel)
- Python 3.11+
- Node.js 18+ (for Playwright tests and extension build)
- [Claude CLI](https://docs.anthropic.com/en/docs/claude-cli) installed and authenticated (`claude -p` must work)
- Chrome or Chromium (for the extension)

### Installation

```bash
git clone https://github.com/becerra-alberto/Carer-Studio-Pro.git
cd Carer-Studio-Pro

# Python environment
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Node dependencies (for Playwright tests)
npm install
npx playwright install chromium

# Extension build
cd extension
npm install
npm run build
cd ..
```

### Configuration

All configuration uses environment variables with sensible defaults:

| Variable | Default | Purpose |
|----------|---------|---------|
| `CAREER_DB_PATH` | `./data/pipeline.db` | SQLite database location |
| `CAREER_SERVER_PORT` | `8099` | FastAPI server port |
| `CAREER_LOG_PATH` | `logs/server.log` | Server log file |
| `CAREER_DEBUG` | `false` | Enable debug logging |

### Quick Start

```bash
# 1. Start the server (applies migrations automatically)
start-server

# 2. Load the Chrome extension
#    Open chrome://extensions, enable Developer Mode,
#    click "Load unpacked", select the /extension directory.

# 3. Ingest your career documents
#    Place PDF/DOCX/TXT/MD files in ./user_docs/
ingest-artifacts --full

# 4. Review atoms interactively
review-atoms

# 5. Capture a job from LinkedIn
#    Navigate to a LinkedIn job posting, click the extension icon
#    to open the side panel, then click "Capture".

# 6. Generate tailored assets
generate-assets
```

## CLI Commands

```bash
# Ingestion
ingest-artifacts              # Process documents from ./user_docs/
ingest-artifacts --full       # Full pipeline: ingest, boilerplate, atomize, dedup
review-atoms                  # Interactive atom review queue

# Generation
analyze-jd                    # Analyze a captured job description
generate-assets               # End-to-end: analyze JD, retrieve atoms, compose, render PDF

# Application tracking
status                        # Application status dashboard
update-status                 # Update application status
insights                      # Analytics: company history, atom usage, lint trends
search                        # Search/filter application history
diff-runs                     # Compare two generation runs

# Atom management
atom-health                   # Database health report
add-atom                      # Manual atom capture
edit-atom                     # Edit atom in $EDITOR
retire-atom                   # Retire atom from retrieval

# Embeddings and regression
build-embeddings              # Build/rebuild atom embeddings
run-regressions               # Run regression test suite
show-regression-report        # Display regression results
diff-regression-reports       # Compare two regression runs

# Server
start-server                  # Start FastAPI server on localhost:8099
```

## Testing

```bash
# Unit tests (pipeline logic)
pytest

# End-to-end tests (extension + server via Playwright)
npm run test:e2e

# With coverage
pytest --cov=pipeline --cov=server
```

All tests run against isolated temporary SQLite databases. No real network requests are made. The `claude -p` subprocess is mocked via a deterministic shim in test fixtures.

## Project Structure Details

The atom type taxonomy (defined in [`pipeline/models/atom_type.py`](pipeline/models/atom_type.py)):

| Type | Description |
|------|-------------|
| `achievement` | Specific accomplishment with measurable outcome |
| `project` | Discrete body of work |
| `responsibility` | Ongoing ownership |
| `leadership` | Influence over people, direction, or culture |
| `skill_evidence` | Proof of a technical or domain capability |
| `process_system_design` | Framework/workflow designed and adopted by others |

## How It Was Built

This project was built almost entirely with AI assistance, using Claude Code sessions orchestrated by the [Ralph autonomous agent pattern](https://github.com/becerra-alberto/ai-dev-toolkit). Each phase was planned with a PRD, decomposed into epics and stories, and executed in isolated git worktrees with dedicated Claude sessions.

The development timeline:
- **Phase 1** (Feb 19, 2026): Foundation -- extension, ingestion, atomization. 36 stories.
- **Phase 1b** (Feb 21, 2026): Testing and hardening. 12 stories.
- **Phase 2** (Feb 22, 2026): Generation pipeline. 30 stories.
- **Phase 3** (Feb 23, 2026): Semantic retrieval and regression. 17 stories.
- **Phase 4** (Feb 23-24, 2026): Speed, intelligence, tracking.

The GUI prototype in [`gh-GAS-Career-Studio-Pro/`](gh-GAS-Career-Studio-Pro/) was built through five rounds of iteration between Claude Code and Google AI Studio, serving as a visual specification for a production GUI that was never built.

## Why It Stopped

The project reached a natural stopping point after Phase 4. The core pipeline works end-to-end: ingest documents, capture jobs, generate tailored PDFs. The remaining phases (enrichment, GUI, form filling, ATS integration) would have expanded scope significantly without proportional personal utility. The project served its purpose as a learning exercise in AI-assisted development and pipeline architecture.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
