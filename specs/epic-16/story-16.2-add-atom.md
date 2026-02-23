---
id: "16.2"
epic: 16
title: "Manual Atom Capture CLI"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: medium
depends_on: []
---

# Story 16.2 — Manual Atom Capture CLI

## User Story
As a user, I want to add a new atom directly from the terminal without running a full ingestion cycle, so that I can quickly capture new career achievements and skills with a `manual_entry` source and `review_status = pending`.

## Technical Context

Currently, atoms can only enter the database through the full ingestion pipeline (`ingest-artifacts --full`), which processes career documents end-to-end: extract text, segment, detect boilerplate, atomize via LLM, deduplicate. This is a heavyweight process unsuitable for capturing a single new achievement the user just recalled or performed.

This story creates `pipeline/atom_ops.py` with a public function `add_atom(conn, atom_type, text, role_id=None, tags=None)` and adds the `add-atom` CLI entry point. The new atom enters the review queue like any ingested atom (`review_status='pending'`), preserving the HITL quality gate.

### Atom Record Structure

The new atom record follows the existing `atoms` table schema (`db/migrations/001_initial_schema.sql`, line 47):

| Column | Value |
|--------|-------|
| `atom_id` | New UUID v4 |
| `role_id` | User-provided or NULL |
| `atom_type` | Validated against `AtomType` enum |
| `text_canonical` | User-provided text (non-empty) |
| `text_variants` | `'{}'` (default) |
| `metrics` | NULL |
| `domain_tags` | Parsed from `--tags` if provided, else `'[]'` |
| `tool_tags` | Parsed from `--tags` if provided, else `'[]'` |
| `seniority_signal` | NULL |
| `confidential` | 0 |
| `suggested_merge_target` | NULL |
| `strength_score` | NULL |
| `recency_score` | NULL |
| `evidence_refs` | `[{"source": "manual_entry", "added_at": "<ISO timestamp>"}]` |
| `review_status` | `'pending'` |
| `created_at` | Current UTC ISO timestamp |
| `updated_at` | Current UTC ISO timestamp |

### Tag Parsing

The `--tags` argument accepts a comma-separated string. Each tag is classified as either a domain tag or a tool tag based on a simple heuristic: if the tag matches known tool patterns (programming languages, frameworks, platforms), it goes into `tool_tags`; otherwise it goes into `domain_tags`. For simplicity in Phase 4, all tags go into `domain_tags` by default; the user can refine during review.

### Key References

- `db/migrations/001_initial_schema.sql` lines 47-65 -- `atoms` table schema with all columns and CHECK constraints.
- `pipeline/models/atom_type.py` -- `AtomType` StrEnum with six valid types: achievement, project, responsibility, leadership, skill_evidence, process_system_design.
- `pipeline/review.py` lines 166-179 -- `action_accept` and `action_edit` as examples of atom DB update patterns.
- `pipeline/cli.py` -- existing CLI entry point pattern with argparse, `_add_common_args`, `_configure_logging`, Settings, db path resolution, migrations, connection lifecycle.
- `pyproject.toml` lines 31-43 -- `[project.scripts]` for new CLI entry point.

## Acceptance Criteria

### AC1: `add_atom` Creates a Valid Atom Record
- **Given** a database connection with migrations applied
- **When** I call `add_atom(conn, atom_type='achievement', text='Increased revenue by 40% through new pricing model')`
- **Then** a new row exists in `atoms` with a UUID `atom_id`, `atom_type='achievement'`, the provided `text_canonical`, `review_status='pending'`, and non-null `created_at`/`updated_at` timestamps

### AC2: Evidence Refs Contain Manual Entry Source
- **Given** an atom created via `add_atom`
- **When** I read the atom's `evidence_refs` column
- **Then** it is a JSON array with one entry: `{"source": "manual_entry", "added_at": "<ISO timestamp>"}`

### AC3: Atom Type Validated Against Enum
- **Given** I call `add_atom(conn, atom_type='invalid_type', text='...')`
- **When** the function validates the atom_type
- **Then** a `ValueError` is raised with a message listing valid atom types

### AC4: Role ID Validated Against Roles Table
- **Given** I call `add_atom(conn, atom_type='achievement', text='...', role_id='nonexistent-uuid')`
- **When** the function validates the role_id
- **Then** a `ValueError` is raised: "Role not found: nonexistent-uuid"

### AC5: Valid Role ID Accepted
- **Given** a role with `role_id='abc'` exists in the `roles` table
- **When** I call `add_atom(conn, atom_type='achievement', text='...', role_id='abc')`
- **Then** the atom is created with `role_id='abc'`

### AC6: Tags Parsed Into Domain Tags
- **Given** I call `add_atom(conn, ..., tags='machine learning,data engineering,python')`
- **When** the atom is created
- **Then** `domain_tags` is `'["machine learning", "data engineering", "python"]'`

### AC7: Empty Text Rejected
- **Given** I call `add_atom(conn, atom_type='achievement', text='')`
- **When** the function validates input
- **Then** a `ValueError` is raised: "text_canonical cannot be empty"

### AC8: CLI Entry Point Prints Atom ID
- **Given** the package is installed and migrations are applied
- **When** I run `add-atom --type achievement --text "Led migration to Kubernetes, reducing deploy time by 60%"`
- **Then** the command prints the new atom_id (UUID) and exits with code 0

### AC9: Atom Appears in Review Queue
- **Given** an atom created via `add-atom`
- **When** I run `review-atoms`
- **Then** the manually-added atom appears in the review queue with status `pending`

## Test Definition

### Unit Tests

- `test_add_atom_basic` -- Call `add_atom(conn, 'achievement', 'Shipped feature X')`. Assert row exists in `atoms` with correct atom_type, text_canonical, review_status='pending', and valid UUID atom_id.

- `test_add_atom_evidence_refs` -- Call `add_atom(conn, ...)`. Parse the `evidence_refs` JSON from the DB row. Assert it contains exactly one entry with `"source": "manual_entry"` and a valid ISO timestamp in `"added_at"`.

- `test_add_atom_invalid_type` -- Call `add_atom(conn, 'bogus', 'text')`. Assert raises `ValueError` containing "Invalid atom_type".

- `test_add_atom_all_valid_types` -- For each `AtomType` value, call `add_atom(conn, type_value, 'text')`. Assert all succeed without error.

- `test_add_atom_invalid_role_id` -- Call `add_atom(conn, 'achievement', 'text', role_id='no-such-role')`. Assert raises `ValueError` containing "Role not found".

- `test_add_atom_valid_role_id` -- Insert a role into `roles` table. Call `add_atom(conn, 'achievement', 'text', role_id=role_id)`. Assert atom row has the correct `role_id`.

- `test_add_atom_with_tags` -- Call `add_atom(conn, 'skill_evidence', 'text', tags='aws,terraform,cloud infrastructure')`. Assert `domain_tags` JSON contains all three tags.

- `test_add_atom_empty_text` -- Call `add_atom(conn, 'achievement', '')`. Assert raises `ValueError` containing "cannot be empty".

- `test_add_atom_whitespace_only_text` -- Call `add_atom(conn, 'achievement', '   ')`. Assert raises `ValueError` (whitespace-only treated as empty).

- `test_add_atom_timestamps` -- Call `add_atom(conn, ...)`. Assert `created_at` and `updated_at` are valid ISO timestamps within the last 5 seconds.

- `test_cli_add_atom` -- Use `subprocess.run` to invoke `add-atom --type achievement --text "test" --db <temp_db>`. Assert exit code 0 and stdout contains a UUID.

## Files to Create/Modify
- `pipeline/atom_ops.py` -- New module: `add_atom(conn, atom_type, text, role_id=None, tags=None) -> str` (create)
- `pipeline/cli.py` -- Add `add_atom_cli(argv)` entry point (modify)
- `pyproject.toml` -- Add `add-atom = "pipeline.cli:add_atom_cli"` to `[project.scripts]` (modify)
- `tests/unit/test_atom_ops.py` -- Unit tests for add_atom (create)
