---
id: "2.5"
epic: 2
title: "Enrichment and Scoring CLI Commands"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: small
depends_on: ["2.2", "2.4"]
---

# Story 2.5 — Enrichment and Scoring CLI Commands

## User Story
As a pipeline operator, I want CLI commands for atom scoring and enrichment so that I can run these operations from the terminal with progress feedback, filter by atom, override providers, and interactively review flagged enrichments.

## Technical Context
Both commands follow the established CLI patterns in `pipeline/cli.py`: standalone functions with argparse, registered as entry points in `pyproject.toml`. Progress output goes to stderr, structured results to stdout.

**`score-atoms` command:**
- Entry point: `score_atoms_cli()` in `pipeline/cli.py`
- Registered in `pyproject.toml` as `score-atoms = "pipeline.cli:score_atoms_cli"`
- Flags:
  - `--atom-id <id>` — score a single atom by ID
  - `--provider <name>` — override the default scoring provider
  - `--model <model_id>` — override the provider's default model (passed through to provider)
- Behavior: opens DB connection, resolves provider from registry (with optional override), calls `score_atoms_batch()` or single `score_atom()`. Displays progress bar (tqdm or simple counter to stderr). Prints summary: total scored, average overall score, top gap labels.

**`enrich-atoms` command:**
- Entry point: `enrich_atoms_cli()` in `pipeline/cli.py`
- Registered in `pyproject.toml` as `enrich-atoms = "pipeline.cli:enrich_atoms_cli"`
- Flags:
  - `--atom-id <id>` — enrich a single atom by ID
  - `--force` — re-enrich all atoms (ignores existing enrichments)
  - `--dry-run` — preview enrichments without writing to DB
  - `--provider <name>` — override the default enrichment provider
  - `--model <model_id>` — override the provider's default model
  - `--review` — enter interactive review mode for flagged enrichments
- Behavior: opens DB connection, resolves provider, calls `enrich_atoms_batch()`. Displays progress bar. Prints summary: total enriched, passed count, flagged count, flagged atom IDs.
- `--review` mode: queries `enriched_atoms` where `review_verdict='flagged'`, displays each flagged enrichment with raw text and enriched text side by side (diff-style), prompts user to `[a]ccept / [r]evert / [s]kip`. Accept sets `review_verdict='accepted'`. Revert sets `review_verdict='reverted'` (the enriched text is preserved in DB for audit but not used downstream).

**Provider/model override pattern:**
- `--provider` overrides the registry lookup for the relevant stage. If specified, the CLI creates the named provider directly instead of going through the registry.
- `--model` is passed as a parameter to the provider constructor (providers accept an optional `model_id` override).
- Both overrides are optional. Without them, the registry default for the stage is used.

## Acceptance Criteria

### AC1: score-atoms Command Registered
- **Given** `pyproject.toml` is updated
- **When** `score-atoms --help` is run
- **Then** it displays usage information with flags: `--atom-id`, `--provider`, `--model`

### AC2: score-atoms Batch Execution
- **Given** a database with 5 accepted, unscored atoms
- **When** `score-atoms` is run without flags
- **Then** all 5 atoms are scored, a progress indicator appears on stderr, and a summary with total scored and average overall score is printed to stdout

### AC3: score-atoms Single Atom
- **Given** a database with atoms
- **When** `score-atoms --atom-id <id>` is run
- **Then** only the specified atom is scored and its score details are printed

### AC4: enrich-atoms Command Registered
- **Given** `pyproject.toml` is updated
- **When** `enrich-atoms --help` is run
- **Then** it displays usage information with flags: `--atom-id`, `--force`, `--dry-run`, `--provider`, `--model`, `--review`

### AC5: enrich-atoms Batch Execution
- **Given** a database with 5 accepted, unenriched atoms
- **When** `enrich-atoms` is run without flags
- **Then** all 5 atoms are enriched and reviewed, a progress indicator appears on stderr, and a summary (total enriched, passed, flagged) is printed to stdout

### AC6: enrich-atoms Dry Run
- **Given** a database with 3 unenriched atoms
- **When** `enrich-atoms --dry-run` is run
- **Then** the enrichment preview is printed but no rows are written to `enriched_atoms`

### AC7: enrich-atoms Force Mode
- **Given** a database with atoms that already have enrichments
- **When** `enrich-atoms --force` is run
- **Then** all accepted atoms are re-enriched regardless of existing enrichment records

### AC8: enrich-atoms Interactive Review
- **Given** a database with 2 flagged enrichments
- **When** `enrich-atoms --review` is run
- **Then** each flagged enrichment is displayed with raw and enriched text side by side, and the user is prompted to accept, revert, or skip. Accept updates `review_verdict='accepted'`, revert updates `review_verdict='reverted'`.

### AC9: Provider Override
- **Given** a registry with default providers configured
- **When** `score-atoms --provider my_provider` or `enrich-atoms --provider my_provider` is run
- **Then** the specified provider is used instead of the registry default

### AC10: Progress to stderr, Results to stdout
- **Given** either command is run
- **When** output is inspected
- **Then** progress bars/counters appear on stderr only, and summary/result data appears on stdout only (allowing `command > results.json 2>/dev/null` to capture clean output)

## Test Definition

### Unit Tests
- Verify `score_atoms_cli` is callable and parses `--atom-id`, `--provider`, `--model` flags correctly
- Verify `enrich_atoms_cli` is callable and parses `--atom-id`, `--force`, `--dry-run`, `--provider`, `--model`, `--review` flags correctly
- Mock `score_atoms_batch` -> verify CLI calls it with correct parameters and prints summary
- Mock `enrich_atoms_batch` -> verify CLI calls it with correct parameters and prints summary
- Mock `enrich_atoms_batch` with `dry_run=True` -> verify CLI passes the flag through
- Verify `--force` flag is passed through to batch function as `force=True`
- Verify provider override: `--provider foo` -> CLI resolves provider named "foo" instead of registry default

### Integration/E2E Tests
- Not applicable (CLI commands are thin wrappers; the underlying modules are tested in Stories 2.2, 2.4, and 2.6)

## Files to Create/Modify
- `pipeline/cli.py` — add `score_atoms_cli()` and `enrich_atoms_cli()` functions (modify)
- `pyproject.toml` — register `score-atoms` and `enrich-atoms` entry points (modify)
