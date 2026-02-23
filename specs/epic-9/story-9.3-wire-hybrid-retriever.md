---
id: "9.3"
epic: 9
title: "Wire Hybrid Retriever into Generate Pipeline and Update HITL Gate B"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: high
estimation: medium
depends_on: ["9.2"]
batch: 3
---

# Story 9.3 --- Wire Hybrid Retriever into Generate Pipeline and Update HITL Gate B

## User Story
As a pipeline operator, I want the generation pipeline to use hybrid retrieval when embeddings are available and to see semantic similarity scores in the HITL Gate B display, so that I benefit from improved retrieval quality while retaining full visibility into how atoms were selected.

## Technical Context

### Integration Points

This story wires the hybrid retriever (Stories 9.1 and 9.2) into the existing generation pipeline and updates the HITL Gate B display. It touches three existing modules:

1. **`pipeline/generate.py`** -- Replace the direct call to `rank_atoms(conn, analysis_dict)` at Stage 3 ("Retrieve and rank atoms", line 422) with a routing function that chooses between hybrid retrieval and keyword-only fallback.

2. **`pipeline/generate.py`** -- Update the Gate B display (`_display_gate_b()` function at lines 188-211, and `_gate_b()` at lines 214-258) to show a `Sim` column for semantic similarity and a retrieval method header.

3. **`pipeline/retriever.py`** -- The `semantic_similarity_score` field already exists on `ScoredAtom` (added in Story 9.1). No modification needed here; this story only uses the field for Gate B display.

### Routing Logic in `pipeline/generate.py`

Replace Stage 3 in `run_generation_pipeline()`:

```python
# Current (Phase 2):
ranked_atoms = rank_atoms(conn, analysis_dict)

# New (Phase 3):
from pipeline.hybrid_retriever import expand_candidates, constrained_rerank

# Check if any embeddings exist
has_embeddings = conn.execute(
    "SELECT COUNT(*) FROM atom_embeddings"
).fetchone()[0] > 0

if has_embeddings:
    expanded = expand_candidates(conn, analysis_dict)
    ranked_atoms = constrained_rerank(
        expanded,
        analysis_dict,
        n_select=RESUME_ATOM_COUNT,
    )
    retrieval_method = "hybrid"
else:
    ranked_atoms = rank_atoms(conn, analysis_dict)
    retrieval_method = "keyword"
```

The `retrieval_method` string is passed to the Gate B display function so the header can indicate which retrieval path was used.

### Fallback Behavior

When no embeddings exist in `atom_embeddings` (the table is empty or doesn't exist), the pipeline falls back to the Phase 2 keyword-only path (`rank_atoms()`). This ensures backward compatibility:
- Existing Phase 2 installations that haven't run `build_embeddings` continue to work.
- The `atom_embeddings` table may not exist if migrations 007+ haven't been applied yet; the code handles `sqlite3.OperationalError` gracefully by falling back to keyword-only.

### ScoredAtom `semantic_similarity_score` Field (already added in Story 9.1)

The `ScoredAtom` dataclass already has a `semantic_similarity_score: float = 0.0` field, added in Story 9.1 (required because Story 9.2's `constrained_rerank()` uses it in the composite score formula). This field defaults to `0.0` so keyword-only atoms display `sim=0.00`. The hybrid retriever (`expand_candidates()`) populates this field for atoms that came through the semantic path. **No modification to `pipeline/retriever.py` is needed in this story.**

### HITL Gate B Display Update in `pipeline/generate.py`

The Gate B display is rendered by `_display_gate_b()` in `pipeline/generate.py` (lines 188-211). Update this function to:

1. **Header**: Show retrieval method and pool size:
   - Hybrid: `=== HITL Gate B: Atom Selection (12 selected from 47 candidates, hybrid) ===`
   - Keyword-only: `=== HITL Gate B: Atom Selection (12 candidates) ===` (unchanged from Phase 2)

2. **Sim column**: Add semantic similarity score to each atom row:
   ```
     1. [achievement          ] score=0.342 sim=0.78 | Built real-time data pipeline...
     2. [project              ] score=0.318 sim=0.65 | Designed and deployed microser...
     3. [responsibility       ] score=0.301 sim=0.00 | Owned end-to-end delivery of...
   ```
   Format: `sim={score:.2f}`. When `semantic_similarity_score` is 0.0 (keyword-only atom), display `sim=0.00`.

3. **Coverage section**: Unchanged from Phase 2. The `coverage_checklist()` function in `pipeline/retriever.py` is still called on the final selected atoms.

4. **Actions**: All existing actions remain unchanged: `[C]onfirm  [A]bort >`.

### Function Signature Update for `_display_gate_b`

```python
def _display_gate_b(
    ranked_atoms: list[ScoredAtom],
    coverage: list[Any],
    out: TextIO,
    *,
    retrieval_method: str = "keyword",
    pool_size: int | None = None,
) -> None:
```

The `retrieval_method` and `pool_size` parameters are optional keyword arguments with backward-compatible defaults (the Phase 2 behavior is the default).

### `_gate_b` Signature Update

The `_gate_b()` function in `generate.py` (lines 214-258) passes through the new parameters to `_display_gate_b()`. Its signature gains the same optional keyword arguments.

## Acceptance Criteria

### AC1: Pre-flight Check
- **Given** a fresh clone with dependencies installed and migrations applied
- **When** `run_generation_pipeline()` is called with `skip_hitl=True` on a database with accepted atoms (no embeddings)
- **Then** the pipeline completes successfully using the keyword-only retrieval path

### AC2: Pipeline Uses Hybrid When Embeddings Exist
- **Given** a database with accepted atoms and pre-computed embeddings in `atom_embeddings`
- **When** `run_generation_pipeline()` is called
- **Then** the pipeline calls `expand_candidates()` and `constrained_rerank()` instead of `rank_atoms()` directly

### AC3: Pipeline Falls Back to Keyword-Only When No Embeddings Exist
- **Given** a database with accepted atoms but an empty `atom_embeddings` table (or the table does not exist)
- **When** `run_generation_pipeline()` is called
- **Then** the pipeline calls `rank_atoms()` exactly as in Phase 2, and the run completes successfully

### AC4: HITL Gate B Shows Sim Column
- **Given** the pipeline is using hybrid retrieval and reaches Gate B
- **When** the Gate B display is rendered
- **Then** each atom row includes a `sim=X.XX` column showing the semantic similarity score

### AC5: HITL Gate B Shows Hybrid Header
- **Given** the pipeline is using hybrid retrieval with a candidate pool of 47 atoms and 12 selected
- **When** the Gate B display is rendered
- **Then** the header reads `=== HITL Gate B: Atom Selection (12 selected from 47 candidates, hybrid) ===`

### AC6: ScoredAtom semantic_similarity_score Field Accessible (added in 9.1)
- **Given** the `ScoredAtom` dataclass in `pipeline/retriever.py` (with `semantic_similarity_score` added in Story 9.1)
- **When** a `ScoredAtom` is constructed without specifying `semantic_similarity_score`
- **Then** the field exists with a default value of `0.0`

### AC7: Existing HITL Actions Unchanged
- **Given** the updated Gate B display
- **When** the user enters `C` (confirm) or `A` (abort)
- **Then** the behavior is identical to Phase 2: confirm persists selections to `run_selections`, abort marks run as aborted

## Test Definition

### Unit Tests
- `test_hybrid_path_with_embeddings`: Set up a database with accepted atoms and pre-computed embeddings in `atom_embeddings`. Mock `expand_candidates` and `constrained_rerank`. Call `run_generation_pipeline(skip_hitl=True)`. Assert `expand_candidates` was called and `rank_atoms` was not called directly for the primary retrieval path.
- `test_keyword_fallback_no_embeddings`: Set up a database with accepted atoms but no rows in `atom_embeddings`. Call `run_generation_pipeline(skip_hitl=True)`. Assert `rank_atoms` was called and no hybrid retriever functions were invoked.
- `test_hitl_gate_b_sim_column`: Create `ScoredAtom` instances with `semantic_similarity_score` values of 0.78, 0.65, and 0.00. Call `_display_gate_b()` with these atoms. Assert the output contains `sim=0.78`, `sim=0.65`, and `sim=0.00`.
- `test_hitl_gate_b_hybrid_header`: Call `_display_gate_b()` with `retrieval_method="hybrid"` and `pool_size=47`. Assert the output header contains "hybrid" and "47 candidates".
- `test_scored_atom_semantic_field`: Construct a `ScoredAtom` without `semantic_similarity_score`. Assert `atom.semantic_similarity_score == 0.0`. Construct one with `semantic_similarity_score=0.85`. Assert the value is preserved.
- `test_existing_hitl_actions_unchanged`: Simulate Gate B with mock input providing "c\n" (confirm). Assert run_selections are persisted. Simulate with "a\n" (abort). Assert run is marked aborted. Verify both paths produce the same behavior as Phase 2.

## Files to Create/Modify
- `pipeline/generate.py` --- Update Stage 3 retrieval routing, `_display_gate_b()`, and `_gate_b()` for hybrid retrieval, Sim column, and retrieval_method/pool_size params (modify)
- `tests/unit/test_generate.py` --- Add tests for hybrid routing, keyword fallback, Gate B display updates (modify)
- `tests/unit/test_hitl.py` --- Verify existing HITL actions unchanged after Gate B display update (modify)
NOTE: `pipeline/retriever.py` is NOT modified in this story. The `semantic_similarity_score` field was already added in Story 9.1.
