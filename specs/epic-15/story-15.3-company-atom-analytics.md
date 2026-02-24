---
id: "15.3"
epic: 15
title: "Company History + Atom Usage Analytics"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["15.1"]
---

# Story 15.3 --- Company History + Atom Usage Analytics

## User Story
As a user, I want to see which companies I have applied to before and which atoms I use most and least across all applications, so that I can identify over-relied patterns and neglected strengths in my job search.

## Technical Context

Story 15.1 creates `pipeline/dashboard.py` with the `dashboard_summary()` function and the `status` CLI command. This story extends the analytics surface by adding two new query functions to `pipeline/dashboard.py` and wiring them into the `insights` CLI command (which will be fully assembled in Story 15.5).

**Company history** queries the `applications` table (`db/migrations/001_initial_schema.sql` lines 79--90). The query groups by `company`, counts applications per company, finds the most recent `captured_at`, and lists the current `status` of each application. Companies with multiple applications are highlighted in the output.

**Atom usage** joins `atoms` (`001_initial_schema.sql` lines 47--65) with `run_selections` (`006_runs_pipeline.sql` lines 34--44) through `atom_id`. The `run_selections` table records which atoms were selected in each generation run, with a composite primary key `(run_id, atom_id)`. The new index `idx_run_selections_atom_id` (created by migration 012, Story 13.2) enables efficient GROUP BY on `atom_id` for usage counting. Atoms with zero selections (no matching rows in `run_selections`) are flagged as "dead weight" per PRD FR-8.

The PRD also specifies an **atom-company matrix** showing which atoms were used for which companies. This requires joining `run_selections` -> `runs` -> `applications` to get the company for each run, then cross-tabulating with `atoms`. Given the typical scale (<100 applications, <200 atoms), this can be computed in Python from the raw joins.

### Key References

- `pipeline/dashboard.py` -- module created by Story 15.1; add `company_history()` and `atom_usage()` here.
- `db/migrations/001_initial_schema.sql` lines 79--90 -- `applications` table (company, captured_at, status).
- `db/migrations/001_initial_schema.sql` lines 47--65 -- `atoms` table (atom_id, atom_type, text_canonical, review_status).
- `db/migrations/006_runs_pipeline.sql` lines 34--44 -- `run_selections` table (run_id, atom_id, rank_score).
- `db/migrations/006_runs_pipeline.sql` lines 12--27 -- `runs` table (run_id, application_id).
- `db/migrations/012_atom_retirement.sql` -- `idx_run_selections_atom_id` index (Story 13.2).
- PRD FR-8 -- full specification of company history and atom usage analytics.
- PRD DD-6 -- rationale for using materialized CTEs and the new `idx_run_selections_atom_id` index.

## Acceptance Criteria

### AC1: Company History Returns Correct Data
- **Given** a database with 3 applications to "Acme Corp" and 1 to "Beta Inc"
- **When** I call `company_history(conn)`
- **Then** the result includes `{"company": "Acme Corp", "count": 3, "last_applied": "<date>", "statuses": [...]}` and `{"company": "Beta Inc", "count": 1, ...}`

### AC2: Companies Sorted by Count Descending
- **Given** companies with 3, 1, and 2 applications
- **When** I call `company_history(conn)`
- **Then** the results are ordered: 3, 2, 1

### AC3: Multiple Applications Highlighted
- **Given** "Acme Corp" with 3 applications
- **When** the output is formatted
- **Then** the entry for "Acme Corp" is marked as a repeat applicant (e.g., asterisk or label)

### AC4: Atom Usage Ranked by Selection Count
- **Given** atom A selected in 5 runs, atom B in 2 runs, atom C in 0 runs
- **When** I call `atom_usage(conn)`
- **Then** the results are ordered: atom A (5), atom B (2), atom C (0)
- **And** atom C is flagged as "dead weight"

### AC5: Only Accepted Atoms Counted
- **Given** an atom with `review_status = 'rejected'` that has run selections
- **When** I call `atom_usage(conn)`
- **Then** the rejected atom is excluded from the results

### AC6: Atom-Company Matrix
- **Given** atom A used for "Acme Corp" (2 runs) and "Beta Inc" (1 run), atom B used only for "Acme Corp"
- **When** I call `atom_company_matrix(conn)`
- **Then** the result shows atom A mapped to both companies with counts, and atom B mapped only to "Acme Corp"

### AC7: Empty Database
- **Given** a freshly migrated database with no applications or atoms
- **When** I call `company_history(conn)` and `atom_usage(conn)`
- **Then** both return empty lists without errors

## Test Definition

### Unit Tests (`tests/unit/test_dashboard.py` -- modify)

- `test_company_history_counts` -- Seed 3 applications for "Acme Corp" and 1 for "Beta Inc". Call `company_history(conn)`. Assert counts are 3 and 1 respectively, and results are ordered by count descending.

- `test_company_history_last_applied` -- Seed 2 applications for "Acme Corp" with different `captured_at`. Assert `last_applied` matches the more recent timestamp.

- `test_atom_usage_ranking` -- Seed 3 accepted atoms. Seed runs with `run_selections`: atom A in 5 runs, atom B in 2, atom C in 0. Call `atom_usage(conn)`. Assert ordering and counts. Assert atom C is flagged as dead weight.

- `test_atom_usage_excludes_rejected` -- Seed 1 accepted atom and 1 rejected atom, both with run selections. Call `atom_usage(conn)`. Assert only the accepted atom appears.

- `test_atom_company_matrix` -- Seed atoms and applications with known run_selection mappings. Call `atom_company_matrix(conn)`. Assert the correct atom-to-company-to-count mapping.

- `test_company_history_empty_db` -- Call `company_history(conn)` on an empty DB. Assert empty list.

- `test_atom_usage_empty_db` -- Call `atom_usage(conn)` on an empty DB. Assert empty list.

## Files to Create/Modify
- `pipeline/dashboard.py` -- Add `company_history(conn) -> list[dict]`, `atom_usage(conn) -> list[dict]`, `atom_company_matrix(conn) -> list[dict]` functions (modify)
- `tests/unit/test_dashboard.py` -- Add tests for company history and atom usage queries (modify)
