---
id: "9.3"
epic: 9
title: "Pass Enrichments to Quality Gate"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: small
depends_on: []
---

# Story 9.3 — Pass Enrichments to Quality Gate

## User Story
As a pipeline developer, I want the quality gate to receive enriched atom data so that it can cross-reference enriched text against composed bullets and catch cases where composition lost the enrichment's precision or introduced claims not present in the enriched version.

## Technical Context

In `pipeline/generate.py`, the quality gate call at Stage 7b currently passes `enriched_atoms=None` in both the initial evaluation and the post-repair re-evaluation:

```python
# Line ~768-773 — current code
quality_result = evaluate_quality(
    resume_dict, cl_dict, analysis_dict,
    enriched_atoms=None,  # BUG: always None
)
```

The `evaluate_quality()` function in `pipeline/quality_gate.py` already accepts an `enriched_atoms` parameter and incorporates it into the quality evaluator prompt when provided. The parameter just is never populated by the caller.

### Fix

Before calling `evaluate_quality()`, query the `enriched_atoms` table for the atoms used in this run. The selected atoms are recorded in `run_selections` by `_save_selection()` at Gate B.

Create a helper function `load_enrichments_for_run()`:

```python
def load_enrichments_for_run(
    conn: sqlite3.Connection,
    run_id: str,
) -> list[dict[str, Any]] | None:
    """Load enriched atom data for atoms selected in a run.

    Joins run_selections with enriched_atoms to get the most recent
    enrichment for each selected atom.

    Returns:
        List of enrichment dicts with keys: atom_id, enriched_text,
        quality_score, gap_labels. Returns None if no enrichments exist
        (enables the quality gate to distinguish "no enrichments available"
        from "enrichments checked, none found").
    """
```

The function queries:
```sql
SELECT ea.atom_id, ea.enriched_text, ea.score_overall, ea.gap_labels
FROM run_selections rs
JOIN enriched_atoms ea ON ea.atom_id = rs.atom_id
WHERE rs.run_id = ?
ORDER BY ea.created_at DESC
```

Then deduplicates by `atom_id` (keeping the most recent enrichment) and returns the list. Returns `None` if the `enriched_atoms` table does not exist (pre-Phase 4.5) or if no enrichments are found for the selected atoms.

### Updated Code in `generate.py`

```python
# Stage 7b: Quality gate
enriched = load_enrichments_for_run(conn, run_id)
quality_result = evaluate_quality(
    resume_dict, cl_dict, analysis_dict,
    enriched_atoms=enriched,
)
```

Both calls to `evaluate_quality()` in the quality gate block must be updated: the initial evaluation and the post-repair re-evaluation.

### Placement of Helper

The `load_enrichments_for_run()` function belongs in `pipeline/orchestration.py` (created by Story 9.1) since it is orchestration-level data loading. If Story 9.1 has not been implemented yet, place it directly in `pipeline/generate.py` as a module-level helper prefixed with `_`.

## Acceptance Criteria

### AC1: Quality gate receives enrichment data
- **Given** a run with 5 selected atoms, 3 of which have enrichments in the `enriched_atoms` table
- **When** `evaluate_quality()` is called in Stage 7b
- **Then** the `enriched_atoms` parameter is a list of 3 dicts (not None)

### AC2: Correct atoms loaded for run
- **Given** two runs exist with different atom selections
- **When** `load_enrichments_for_run(conn, run_id_1)` is called
- **Then** only enrichments for atoms selected in `run_id_1` are returned (not atoms from `run_id_2`)

### AC3: Empty enrichments when no enriched atoms
- **Given** a run with selected atoms, none of which have enrichments
- **When** `load_enrichments_for_run()` is called
- **Then** it returns `None` (not an empty list)

### AC4: Post-repair re-evaluation also receives enrichments
- **Given** the quality gate fails and repair is attempted
- **When** `evaluate_quality()` is called after repair
- **Then** the `enriched_atoms` parameter is the same enrichment data (not None)

### AC5: Graceful fallback when table missing
- **Given** a database without the `enriched_atoms` table (pre-Phase 4.5)
- **When** `load_enrichments_for_run()` is called
- **Then** it returns `None` without raising an exception

## Test Definition

### Unit Tests
- `test_load_enrichments_for_run_returns_enrichments` — Create run_selections + enriched_atoms rows, verify correct enrichment dicts returned with expected keys
- `test_load_enrichments_for_run_correct_run` — Create two runs with overlapping atom selections, verify only atoms from the specified run_id are returned
- `test_load_enrichments_for_run_no_enrichments` — Create run_selections but no enriched_atoms, verify `None` returned
- `test_load_enrichments_for_run_table_missing` — Database has no `enriched_atoms` table, verify `None` returned (no exception)
- `test_load_enrichments_dedup_most_recent` — One atom has two enrichment records, verify only the most recent is returned
- `test_quality_gate_receives_enrichments` — Mock `evaluate_quality`, run the quality gate stage, verify `enriched_atoms` argument is not None
- `test_quality_gate_post_repair_receives_enrichments` — Mock failing quality gate + repair path, verify the re-evaluation call also passes `enriched_atoms`

### Integration/E2E Tests
- Covered by Story 9.5 (auto-orchestration E2E tests)

## Files to Create/Modify
- `pipeline/generate.py` — Update both `evaluate_quality()` calls to pass enrichment data from `load_enrichments_for_run()`; add `load_enrichments_for_run()` helper or import from `pipeline/orchestration.py` (modify)
