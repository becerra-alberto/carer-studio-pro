---
id: "16.4"
epic: 16
title: "Retire Atom CLI and Retriever Verification"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: small
depends_on: ["13.2"]
---

# Story 16.4 — Retire Atom CLI and Retriever Verification

## User Story
As a user, I want to retire atoms that are no longer relevant so that they are excluded from retrieval without deleting their provenance or historical run data, and I want confidence that retired atoms never surface in generated documents.

## Technical Context

Atoms become irrelevant over time: a skill may become outdated, an achievement may no longer be impressive, or a responsibility may belong to a role the user no longer pursues. Currently, the only way to remove an atom from retrieval is to reject it in the review queue, but rejection loses the semantic distinction between "bad quality" and "no longer relevant."

This story adds `retire_atom(conn, atom_id, reason=None)` to `pipeline/atom_ops.py` (created in Story 16.2) and adds the `retire-atom` CLI entry point. It also verifies that all retrieval paths correctly exclude retired atoms.

### Retirement vs. Rejection

| Action | `review_status` | `retirement_status` | In retrieval? | Provenance preserved? |
|--------|-----------------|---------------------|---------------|----------------------|
| Reject | `rejected` | NULL | No | Yes |
| Retire | unchanged (usually `accepted`) | `retired` | No | Yes |

Retirement is orthogonal to review status. An accepted atom can be retired, and the atom's historical run selections (`run_selections` table) remain intact for analytics.

### Schema Dependency

Story 13.2 adds the `retirement_status` and `retirement_reason` columns via `db/migrations/012_atom_retirement.sql`:

```sql
ALTER TABLE atoms ADD COLUMN retirement_status TEXT
    CHECK (retirement_status IS NULL OR retirement_status = 'retired');
ALTER TABLE atoms ADD COLUMN retirement_reason TEXT;
```

### Retriever Exclusion Points

Three code paths must exclude retired atoms. **NOTE: These changes are already implemented by Story 13.2** (which adds the `retirement_status` column AND updates all three retriever code paths in the same story). This story (16.4) VERIFIES the exclusion works correctly via `retire_atom` but does NOT need to re-apply the query changes. If Story 13.2 is already complete, the retriever files should already contain the `AND (retirement_status IS NULL)` clauses.

1. **`pipeline/retriever.py` `rank_atoms`** (line 213): `AND (retirement_status IS NULL)` -- added by Story 13.2.

2. **`pipeline/hybrid_retriever.py` `_semantic_candidates`** (line 82): `AND (a.retirement_status IS NULL)` -- added by Story 13.2.

3. **`pipeline/embeddings.py` `build_embeddings`** (line 76): `AND (retirement_status IS NULL)` -- added by Story 13.2.

### Key References

- `db/migrations/012_atom_retirement.sql` -- adds `retirement_status`, `retirement_reason` columns (Story 13.2).
- `pipeline/retriever.py` line 213 -- `rank_atoms` query: `WHERE review_status = 'accepted'`.
- `pipeline/hybrid_retriever.py` line 82 -- `_semantic_candidates` query: `WHERE a.review_status = 'accepted'`.
- `pipeline/embeddings.py` line 76 -- `build_embeddings` query: `WHERE review_status = 'accepted'`.
- `pipeline/atom_ops.py` -- Module created in Story 16.2.
- `pipeline/cli.py` -- existing CLI entry point pattern.
- `pyproject.toml` lines 31-43 -- `[project.scripts]` section.

## Acceptance Criteria

### AC1: `retire_atom` Sets Retirement Status
- **Given** an accepted atom with `atom_id='abc'`
- **When** I call `retire_atom(conn, 'abc')`
- **Then** the atom row has `retirement_status='retired'` and `updated_at` is refreshed

### AC2: Retirement Reason Recorded
- **Given** an accepted atom
- **When** I call `retire_atom(conn, atom_id, reason='Role no longer pursued')`
- **Then** `retirement_reason` is `'Role no longer pursued'` in the DB

### AC3: Retirement Without Reason
- **Given** an accepted atom
- **When** I call `retire_atom(conn, atom_id)` without a reason
- **Then** `retirement_reason` is NULL and `retirement_status='retired'`

### AC4: Atom Not Found Error
- **Given** no atom with `atom_id='nonexistent'`
- **When** I call `retire_atom(conn, 'nonexistent')`
- **Then** a `ValueError` is raised: "Atom not found: nonexistent"

### AC5: Review Status Unchanged
- **Given** an accepted atom
- **When** I call `retire_atom(conn, atom_id)`
- **Then** `review_status` remains `'accepted'` (not changed to `'rejected'`)

### AC6: Retired Atom Excluded From `rank_atoms`
- **Given** 5 accepted atoms, 1 of which is retired
- **When** I call `rank_atoms(conn, analysis_dict)`
- **Then** the result contains only the 4 non-retired atoms

### AC7: Retired Atom Excluded From `expand_candidates`
- **Given** 5 accepted atoms with embeddings, 1 of which is retired
- **When** I call `expand_candidates(conn, analysis_dict)`
- **Then** the result contains only the 4 non-retired atoms

### AC8: Retired Atom Excluded From `build_embeddings`
- **Given** 5 accepted atoms, 1 of which is retired
- **When** I call `build_embeddings(conn)`
- **Then** the summary shows `total_atoms=4` (the retired atom is skipped)

### AC9: CLI Prints Confirmation
- **Given** the package is installed
- **When** I run `retire-atom --atom-id <uuid> --db <test_db>`
- **Then** the command prints "Atom <uuid> retired: <first 80 chars of text_canonical>..." and exits with code 0

### AC10: CLI With Reason
- **Given** the package is installed
- **When** I run `retire-atom --atom-id <uuid> --reason "Outdated technology" --db <test_db>`
- **Then** the atom is retired with the reason recorded

## Test Definition

### Unit Tests

- `test_retire_atom_basic` -- Seed an accepted atom. Call `retire_atom(conn, atom_id)`. Assert `retirement_status='retired'` and `updated_at` is refreshed.

- `test_retire_atom_with_reason` -- Seed an accepted atom. Call `retire_atom(conn, atom_id, reason='No longer relevant')`. Assert `retirement_reason` equals the provided string.

- `test_retire_atom_not_found` -- Call `retire_atom(conn, 'no-such-id')`. Assert raises `ValueError` containing "Atom not found".

- `test_retire_atom_review_status_preserved` -- Seed an accepted atom. Call `retire_atom`. Assert `review_status` is still `'accepted'`.

- `test_retired_atom_excluded_from_rank_atoms` -- Seed 3 accepted atoms. Retire one. Call `rank_atoms(conn, analysis)`. Assert the retired atom is not in the results.

- `test_retired_atom_excluded_from_semantic_candidates` -- Seed 3 accepted atoms with embeddings. Retire one. Call `expand_candidates(conn, analysis)`. Assert the retired atom is not in the results.

- `test_retired_atom_excluded_from_build_embeddings` -- Seed 3 accepted atoms. Retire one. Call `build_embeddings(conn)`. Assert `total_atoms=2` in the summary.

- `test_retire_atom_historical_data_preserved` -- Seed an atom with entries in `run_selections`. Retire the atom. Assert the `run_selections` rows are still intact.

- `test_cli_retire_atom` -- Use `subprocess.run` to invoke `retire-atom --atom-id <uuid> --db <temp_db>`. Assert exit code 0 and stdout contains "retired".

- `test_cli_retire_atom_with_reason` -- Use `subprocess.run` to invoke `retire-atom --atom-id <uuid> --reason "test reason" --db <temp_db>`. Assert exit code 0. Query DB and verify `retirement_reason`.

## Files to Create/Modify
- `pipeline/atom_ops.py` -- Add `retire_atom(conn, atom_id, reason=None)` function (modify)
- `pipeline/retriever.py` -- VERIFY (not modify) that `AND (retirement_status IS NULL)` exists in `rank_atoms` query (already added by Story 13.2)
- `pipeline/hybrid_retriever.py` -- VERIFY (not modify) that `AND (a.retirement_status IS NULL)` exists in `_semantic_candidates` query (already added by Story 13.2)
- `pipeline/embeddings.py` -- VERIFY (not modify) that `AND (retirement_status IS NULL)` exists in `build_embeddings` query (already added by Story 13.2)
- `pipeline/cli.py` -- Add `retire_atom_cli(argv)` entry point (modify)
- `pyproject.toml` -- Add `retire-atom = "pipeline.cli:retire_atom_cli"` to `[project.scripts]` (modify)
- `tests/unit/test_atom_ops.py` -- Add retire_atom unit tests (modify)
