---
id: "9.4"
epic: 9
title: "Enrichment Version in Selections"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: medium
estimation: small
depends_on: ["6.6"]
---

# Story 9.4 — Enrichment Version in Selections

## User Story
As a pipeline user, I want each run selection to record which enrichment version was used for each selected atom so that I can reproduce a run exactly, audit which enrichment version a bullet was composed from, and see "enriched v2" badges in the GUI.

## Technical Context

Migration 018 (created by Story 6.6) adds an `enrichment_version INTEGER` column to the `run_selections` table. This story populates that column when recording run selections.

### Current Code

The `_save_selection()` function in `pipeline/generate.py` records each selected atom's rank score, position, reason codes, and keywords covered:

```python
def _save_selection(
    conn: sqlite3.Connection,
    run_id: str,
    scored_atoms: list[ScoredAtom],
) -> None:
    for pos, atom in enumerate(scored_atoms, 1):
        conn.execute(
            """INSERT INTO run_selections
                (run_id, atom_id, rank_score, rank_position,
                 reason_codes, keywords_covered)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (run_id, atom.atom_id, atom.final_score, pos, ...),
        )
```

### Required Change

Before inserting each row, look up the current enrichment version for the atom from the `enriched_atoms` table. The enrichment version is computed by `pipeline/enricher._compute_enrichment_version()` and stored in the `enrichment_version` column of `enriched_atoms`.

```python
def _save_selection(
    conn: sqlite3.Connection,
    run_id: str,
    scored_atoms: list[ScoredAtom],
) -> None:
    # Build enrichment version lookup for all selected atoms
    atom_ids = [a.atom_id for a in scored_atoms]
    enrichment_versions = _lookup_enrichment_versions(conn, atom_ids)

    for pos, atom in enumerate(scored_atoms, 1):
        ev = enrichment_versions.get(atom.atom_id)
        conn.execute(
            """INSERT INTO run_selections
                (run_id, atom_id, rank_score, rank_position,
                 reason_codes, keywords_covered, enrichment_version)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (run_id, atom.atom_id, atom.final_score, pos, ..., ev),
        )
```

### Enrichment Version Lookup Helper

```python
def _lookup_enrichment_versions(
    conn: sqlite3.Connection,
    atom_ids: list[str],
) -> dict[str, int | None]:
    """Look up the most recent enrichment_version for each atom_id.

    Returns a dict mapping atom_id -> enrichment_version (as stored in
    the enriched_atoms table). Atoms without enrichments map to None.

    The enrichment_version in enriched_atoms is a string like
    "enricher:abc123..." but the run_selections column is INTEGER.
    We store the version as a hash-derived integer for compact storage
    and fast comparison.
    """
```

**Important note on type mapping:** The `enrichment_version` in `enriched_atoms` is a string (e.g., `"enricher:abc1234567890123"`). The `run_selections.enrichment_version` column from migration 018 is `INTEGER`. The lookup helper must convert between these: either store a numeric hash or change the migration to use `TEXT`. Given that migration 018 from Story 6.6 specifies `INTEGER`, we should store a numeric representation. The simplest approach: extract the hex suffix from the enrichment version string and convert the first 8 hex characters to an integer.

Alternative: if the migration has not yet been applied, the implementation may choose to change the column type to `TEXT` in migration 018 for simpler round-tripping. This decision should be made at implementation time based on the actual migration state.

### Backward Compatibility

Existing `run_selections` rows (pre-4.6 runs) have `enrichment_version = NULL`. This is correct — those runs were composed before enrichment versioning existed.

## Acceptance Criteria

### AC1: Enriched atom has version recorded
- **Given** an accepted atom with an enrichment at version V in the `enriched_atoms` table
- **When** `_save_selection()` records this atom as a run selection
- **Then** the `run_selections` row for this atom has `enrichment_version` matching V

### AC2: Non-enriched atom has NULL version
- **Given** an accepted atom with no enrichment record
- **When** `_save_selection()` records this atom as a run selection
- **Then** the `run_selections` row for this atom has `enrichment_version = NULL`

### AC3: Multiple atoms with different versions
- **Given** 3 selected atoms: atom A enriched at v1, atom B enriched at v2, atom C not enriched
- **When** `_save_selection()` records all three
- **Then** atom A's row has version matching v1, atom B's row has version matching v2, atom C's row has `enrichment_version = NULL`

### AC4: Version matches enriched_atoms table
- **Given** an atom enriched twice (versions v1 and v2)
- **When** `_save_selection()` records this atom
- **Then** the stored version corresponds to the most recent enrichment (v2)

### AC5: Graceful fallback when table missing
- **Given** a database without the `enriched_atoms` table
- **When** `_save_selection()` is called
- **Then** all `enrichment_version` values are NULL (no exception raised)

## Test Definition

### Unit Tests
- `test_save_selection_with_enriched_atom` — Create atom + enriched_atoms row, call `_save_selection()`, verify `enrichment_version` is populated in `run_selections`
- `test_save_selection_without_enrichment` — Create atom without enrichment, verify `enrichment_version` is NULL
- `test_save_selection_mixed_versions` — 3 atoms with different enrichment states, verify each row has the correct version
- `test_save_selection_most_recent_enrichment` — Atom enriched twice, verify most recent version used
- `test_save_selection_no_enriched_atoms_table` — Database missing `enriched_atoms` table, verify NULL versions and no crash
- `test_lookup_enrichment_versions_empty` — No atom_ids provided, verify empty dict returned

### Integration/E2E Tests
- Covered by Story 9.5 (auto-orchestration E2E tests)

## Files to Create/Modify
- `pipeline/generate.py` — Modify `_save_selection()` to look up and store `enrichment_version` for each selected atom; add `_lookup_enrichment_versions()` helper (modify)
