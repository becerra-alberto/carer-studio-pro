---
id: "3.5"
epic: 3
title: "Module D Unit Tests"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["3.1", "3.2", "3.4"]
batch: 5
---

# Story 3.5 — Module D Unit Tests

## User Story

As a developer maintaining the retrieval module, I want a comprehensive test suite with realistic fixtures that verifies deterministic ranking, diversity penalties, coverage checklist correctness, eligibility filtering, and HITL Gate B operations so that any regression in Module D is caught immediately.

## Technical Context

This story consolidates and extends the test coverage for Module D (stories 3.1-3.4) with realistic fixture data and cross-cutting integration-level unit tests. While stories 3.1-3.4 each define focused unit tests for their respective functions, this story adds:

1. **Fixture files** with realistic atom and analysis data that exercise edge cases across the full retrieval pipeline.
2. **Cross-function tests** that validate the end-to-end retrieval flow: scoring -> ranking -> coverage -> HITL -> run_selection persistence.
3. **Regression tests** for determinism guarantees across multiple runs.

**Fixture files:**

`tests/fixtures/retriever_atoms.json` -- A set of 15+ atoms representing a realistic knowledge base with:
- Atoms across all 6 atom types (achievement, project, responsibility, leadership, skill_evidence, process_system_design)
- Atoms from 4 different roles (3-4 atoms per role) to test diversity penalty
- Atoms with `review_status` values: accepted (12+), pending (2), rejected (1)
- One atom with `confidential=1` (to test exclusion)
- Atoms with NULL `strength_score` and NULL `recency_score` (to test defaults)
- Atoms with NULL `role_id` (to test diversity penalty null handling)
- Varied `domain_tags` and `tool_tags` covering common tech keywords
- `text_canonical` fields of realistic length (50-200 chars) with embedded keywords

`tests/fixtures/retriever_analysis.json` -- A confirmed `application_analysis` record with:
- 6 must-haves (mix of single-word and multi-word requirements)
- 4 nice-to-haves
- 15 keywords spanning the atom fixture data
- Rubric weights: `{"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1}`
- `role_archetype: "engineering"`, `seniority_level: "senior"`
- Company: "Acme Corp", role: "Senior Data Engineer"

**Test helpers:**

A `_seed_test_db()` helper function loads the fixture atoms into an in-memory SQLite database with all migrations applied. This avoids duplicating atom insertion logic across tests. The helper also inserts a matching `applications` record so that `create_run()` can reference it.

```python
def _seed_test_db() -> tuple[sqlite3.Connection, dict]:
    """Create an in-memory DB, apply migrations, load fixture atoms and analysis.

    Returns (connection, analysis_dict).
    """
```

**Key testing patterns:**
- All tests use in-memory SQLite databases (`:memory:`) or temp files (`tempfile.NamedTemporaryFile`).
- No real `claude -p` calls -- Module D is entirely deterministic with no LLM involvement.
- Floating point comparisons use `pytest.approx()` with `abs=1e-9`.
- HITL tests use `io.StringIO` for `input_fn` and `output_fn` (same pattern as `pipeline/review.py` tests).

## Acceptance Criteria

### AC1: Deterministic Ranking Across Runs
- **Given** the fixture atom set and analysis loaded into a fresh database
- **When** `rank_atoms()` is called 3 times in sequence
- **Then** all 3 calls return identical atom_id ordering and identical scores (floating point exact match)

### AC2: Diversity Penalty Effect on Ranking
- **Given** fixture atoms where role-A has 4 atoms that would all rank in the top 5 without diversity penalty
- **When** `rank_atoms()` is called with diversity penalty enabled
- **Then** at least 2 different role_ids appear in the top 5 (diversity forces in atoms from other roles)

### AC3: Coverage Checklist Correctness
- **Given** the fixture must-haves and a selection from `rank_atoms()`
- **When** `coverage_checklist()` is called
- **Then** must-haves with keyword matches in the selection are marked `covered=True`, those without matches are marked `covered=False`, and the `covering_atom_ids` are correct for each

### AC4: Top N Limits
- **Given** 12+ eligible atoms and `top_n=5`
- **When** `rank_atoms(top_n=5)` is called
- **Then** exactly 5 atoms are returned
- **And** all 5 are the highest-scoring atoms after diversity penalty application

### AC5: Exclusion of Non-Accepted Atoms
- **Given** fixture atoms including 2 with `review_status='pending'` and 1 with `review_status='rejected'`
- **When** `rank_atoms()` is called
- **Then** those 3 atoms do not appear in the results regardless of how high their base score would be

### AC6: Exclusion of Confidential Atoms
- **Given** a fixture atom with `confidential=1` and `review_status='accepted'`
- **When** `rank_atoms()` is called
- **Then** that atom does not appear in the results

### AC7: HITL Gate B End-to-End
- **Given** a seeded database with fixture atoms and a run created via `create_run()`
- **When** `gate_b_selection_review()` is called with `skip_hitl=True`
- **Then** rows are written to `run_selection` matching the top-N selection, and the function returns the selection list

### AC8: HITL Gate B Swap Preserves Determinism
- **Given** a seeded database and a Gate B session
- **When** the user swaps atom at position 1 with the next candidate and confirms
- **Then** the saved `run_selection` reflects the swap (new atom at position 1, original atom absent)

### AC9: Full Pipeline Flow Consistency
- **Given** a seeded database
- **When** `rank_atoms()` -> `coverage_checklist()` -> `gate_b_selection_review(skip_hitl=True)` -> `get_run()` is executed
- **Then** the run record has `status='in_progress'` (not yet marked success -- that happens after composition), and `run_selection` contains the correct atom_ids with correct scores

### AC10: Fixture Validity
- **Given** the fixture files `retriever_atoms.json` and `retriever_analysis.json`
- **When** loaded and parsed
- **Then** all atom_ids are unique, all atom_types are valid `AtomType` enum values, rubric weights sum to 1.0 (within 0.001 tolerance), and all referenced role_ids in atoms are either NULL or present in a roles fixture

## Test Definition

### Unit Tests

File: `tests/unit/test_retriever.py` (extended)

- `test_fixture_atoms_valid` -- Load `retriever_atoms.json`, assert all atom_ids unique, all atom_types valid, all required fields present. **(AC10)**
- `test_fixture_analysis_valid` -- Load `retriever_analysis.json`, assert rubric weights sum to 1.0, must_haves non-empty, keywords non-empty. **(AC10)**
- `test_deterministic_ranking_three_runs` -- Seed DB, call `rank_atoms()` 3 times, assert identical results. **(AC1)**
- `test_diversity_forces_multiple_roles_in_top_5` -- Seed DB with role-heavy fixture, call `rank_atoms(top_n=5)`, assert `len(set(a.role_id for a in result if a.role_id)) >= 2`. **(AC2)**
- `test_coverage_checklist_on_fixture_selection` -- Run `rank_atoms()` then `coverage_checklist()`. Assert each must-have's `covered` status matches expected (pre-computed from fixture data). **(AC3)**
- `test_top_n_exact_count` -- `rank_atoms(top_n=5)` returns exactly 5. **(AC4)**
- `test_top_n_are_highest_scoring` -- Get full ranked list and top-5. Assert top-5 final_scores >= all non-selected scores. **(AC4)**
- `test_pending_atoms_excluded` -- Assert fixture atoms with `review_status='pending'` absent from results. **(AC5)**
- `test_rejected_atoms_excluded` -- Assert fixture atoms with `review_status='rejected'` absent from results. **(AC5)**
- `test_confidential_atoms_excluded` -- Assert fixture atom with `confidential=1` absent from results. **(AC6)**
- `test_gate_b_skip_hitl_writes_run_selection` -- Seed DB, create run, call `gate_b_selection_review(skip_hitl=True)`. Query `run_selection`, assert correct row count and data. **(AC7)**
- `test_gate_b_swap_updates_run_selection` -- Seed DB, create run, simulate swap via StringIO input, confirm. Assert `run_selection` reflects the swapped atom. **(AC8)**
- `test_full_pipeline_flow` -- Seed DB, execute full retrieval pipeline flow (rank -> coverage -> gate_b -> verify run). Assert run_selection populated and consistent. **(AC9)**
- `test_null_strength_score_defaults` -- Fixture atom with NULL strength_score gets impact_score=0.0. **(AC1, supplementary)**
- `test_null_recency_score_defaults` -- Fixture atom with NULL recency_score gets recency_multiplier=0.5. **(AC1, supplementary)**
- `test_null_role_id_no_diversity_penalty` -- Fixture atoms with NULL role_id each get diversity_penalty=1.0. **(AC2, supplementary)**

### Fixture Files

- `tests/fixtures/retriever_atoms.json` -- 15+ atom records with diverse types, roles, statuses, and tag coverage
- `tests/fixtures/retriever_analysis.json` -- Confirmed application analysis with must-haves, keywords, and rubric weights

## Files to Create/Modify

- `tests/fixtures/retriever_atoms.json` -- New fixture file: 15+ realistic atom records covering all atom types, multiple roles, varied review statuses, confidentiality flags, and NULL score fields (create)
- `tests/fixtures/retriever_analysis.json` -- New fixture file: confirmed application analysis with 6 must-haves, 15 keywords, rubric weights summing to 1.0 (create)
- `tests/unit/test_retriever.py` -- Extend with 16 additional tests using fixture data, cross-function validation, and end-to-end pipeline flow tests. Add `_seed_test_db()` helper (modify)
- `tests/unit/test_hitl.py` -- Extend with 2 tests for Gate B skip-hitl and swap persistence using fixture data (modify)
