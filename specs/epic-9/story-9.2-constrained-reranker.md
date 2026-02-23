---
id: "9.2"
epic: 9
title: "Deterministic Constrained Reranker"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: critical
estimation: medium
depends_on: ["9.1"]
batch: 2
---

# Story 9.2 --- Deterministic Constrained Reranker

## User Story
As a pipeline operator, I want the reranker to deterministically select atoms that maximize JD requirement coverage, so that I can trust the selection is optimal and reproducible.

## Technical Context

### Module: `pipeline/hybrid_retriever.py` (extend)

Add the constrained reranker to the existing `pipeline/hybrid_retriever.py` module created in Story 9.1. This implements Stage 2 of hybrid retrieval (FR-6 in the PRD): a greedy set-cover algorithm that selects atoms from the expanded candidate pool to maximize must-have coverage under diversity and type-balance constraints.

### Function Signature

```python
def constrained_rerank(
    candidates: list[ScoredAtom],
    analysis: dict,
    n_select: int,
    rubric_weights: dict[str, float] | None = None,
    *,
    max_per_role: int = 3,
    semantic_weight: float = 0.20,
) -> list[ScoredAtom]:
```

### Composite Score Calculation

For each candidate atom, compute a composite score from weighted components:

1. **keyword_coverage** -- `keyword_coverage_score * rubric["keyword_coverage"]` (from existing `rank_atoms` output)
2. **domain_fit** -- `domain_fit_score * rubric["domain_fit"]`
3. **impact** -- `impact_component * rubric["impact"]`, where `impact_component = atom.strength_score if atom.strength_score is not None else 0.5` (Note: `strength_score` is a NEW field on `ScoredAtom` added in Story 9.1, populated from `atoms.strength_score` column in the DB. Existing `impact_score` on `ScoredAtom` is the already-weighted value from `rank_atoms()`; for the reranker's composite score, use the raw `strength_score` before weighting.)
4. **leadership** -- `leadership_score * rubric["leadership"]`
5. **semantic_similarity** -- `semantic_similarity_score * semantic_weight` (default 0.20)
6. **recency** -- apply `recency_multiplier` as a post-weight multiplier on the total (Note: `recency_multiplier` defaults to 0.5 when not set by `rank_atoms()`. Since `rank_atoms()` currently does not compute recency, all atoms will have the same multiplier of 0.5, which preserves relative ranking. When recency is implemented in a future phase, this multiplier will differentiate atoms.)

The rubric weights from the analysis are used for the keyword/domain/impact/leadership components. The `semantic_weight` (default 0.20) is applied independently. The raw rubric weights are used as-is from the analysis; semantic similarity is an additive sixth signal, not a replacement for any existing weight.

**IMPORTANT:** The `role_id` field on `ScoredAtom` (needed for the diversity constraint below) is populated by Story 9.1's `expand_candidates()` function, which queries it from the `atoms` table. Atoms that come through the keyword path via `rank_atoms()` are enriched with `role_id` by `expand_candidates()` before being passed to this function.

### Greedy Set-Cover Algorithm (DD-5)

The selection algorithm solves a constrained coverage maximization problem:

1. **Initialize**: `selected = []`, `uncovered_must_haves = set(analysis["must_haves"])`, `role_counts = {}`.
2. **Sort candidates** by `(composite_score descending, atom_id ascending)` for deterministic iteration order.
3. **Iterate** until `len(selected) == n_select` or candidates are exhausted:
   a. For each remaining candidate (in sorted order):
      - Check diversity constraint: `role_counts.get(candidate.role_id, 0) < max_per_role`. Skip if violated.
      - Count how many currently-uncovered must-haves this candidate covers (using the same word-boundary matching logic from `pipeline/retriever.py`'s `coverage_checklist`).
   b. Select the candidate that covers the most uncovered must-haves. On ties, select the one with the highest composite score. On further ties, select the one with the lexicographically smallest `atom_id` (deterministic tiebreaker).
   c. Add selected candidate to `selected`, update `uncovered_must_haves`, increment `role_counts[candidate.role_id]`.
   d. Remove the selected candidate from the remaining pool.
4. **Type balance (soft constraint)**: After selection, if no `achievement` atom is in the selected set and at least one `achievement` atom exists in the remaining candidates, expand the selection by one (to `n_select + 1`) to include the highest-scoring remaining `achievement` atom (subject to diversity constraint).
5. **Return** `selected` in final rank order (the order they were selected by the greedy algorithm).

### Determinism Guarantee

The algorithm is fully deterministic: given the same `candidates`, `analysis`, `n_select`, `rubric_weights`, `max_per_role`, and `semantic_weight`, it always produces the same output. This is enforced by:
- Sorting candidates by `(composite_score desc, atom_id asc)` before each greedy iteration.
- Using a stable tiebreaker (`atom_id` ascending) at every decision point.
- No randomness, no floating-point non-determinism (scores are rounded to 4 decimal places before comparison).

### Coverage Matching

Must-have coverage matching reuses the word-boundary token matching from `pipeline/retriever.py`'s `_tokenize_must_have()` and the searchable text construction (`text_canonical + domain_tags + tool_tags`). This ensures consistency between coverage checking in the reranker and coverage checking in `coverage_checklist()`.

## Acceptance Criteria

### AC1: Pre-flight Check
- **Given** a fresh clone with dependencies installed
- **When** `python -c "from pipeline.hybrid_retriever import constrained_rerank"` is run
- **Then** the import succeeds without error

### AC2: Determinism -- 100 Identical Runs
- **Given** a fixed set of 40 candidate atoms with known scores and a fixed analysis
- **When** `constrained_rerank()` is called 100 times with identical inputs
- **Then** all 100 outputs are byte-for-byte identical (same atom_ids in same order with same scores)

### AC3: Coverage Maximization Over Raw Score
- **Given** atom A covers 2 uncovered must-haves with composite score 0.60, and atom B covers 1 uncovered must-have with composite score 0.85
- **When** `constrained_rerank()` selects between them
- **Then** atom A is selected first because it covers more must-haves, despite atom B having a higher raw score

### AC4: Diversity Constraint Enforced
- **Given** 6 candidate atoms from the same `role_id` and `max_per_role=3`
- **When** `constrained_rerank()` runs
- **Then** at most 3 atoms from that `role_id` appear in the selected set, and additional atoms from other roles fill remaining slots

### AC5: Type Balance Triggers Expansion
- **Given** the top `n_select` candidates contain no `achievement` atoms, but an `achievement` atom exists in the remaining candidates
- **When** `constrained_rerank()` completes
- **Then** the selected set contains `n_select + 1` atoms, with the extra being the highest-scoring `achievement` atom

### AC6: Composite Score Calculation Is Correct
- **Given** a candidate with known component scores and known rubric weights
- **When** the composite score is computed
- **Then** the result matches `(kw * w_kw + domain * w_domain + impact * w_impact + leadership * w_leadership + semantic * semantic_weight) * recency_multiplier`, rounded to 4 decimal places

### AC7: Tiebreaker Works Deterministically
- **Given** two candidates with identical composite scores and identical must-have coverage counts
- **When** `constrained_rerank()` selects between them
- **Then** the candidate with the lexicographically smaller `atom_id` is selected first

## Test Definition

### Unit Tests
- `test_determinism_100_runs`: Build a candidate pool of 40 atoms with varied scores. Run `constrained_rerank()` 100 times. Assert all outputs are identical (same atom_id list in same order).
- `test_coverage_maximization`: Create atom A covering must-haves {"Python", "SQL"} with score 0.60, and atom B covering {"Python"} with score 0.85. Assert A is selected before B because it covers 2 vs 1 uncovered must-haves.
- `test_diversity_constraint`: Create 6 atoms from role_id "role-1" and 4 atoms from role_id "role-2". Call with `max_per_role=3`. Assert at most 3 atoms from "role-1" in the selected set.
- `test_type_balance_achievement`: Create a candidate pool where all top-scoring atoms are `project` or `responsibility` type. Include one `achievement` atom ranked lower. Assert the output set includes the `achievement` atom as an expansion beyond `n_select`.
- `test_tiebreaker`: Create two atoms with identical composite scores and identical coverage counts but different `atom_id` values. Assert the one with the lexicographically smaller `atom_id` is selected first.
- `test_composite_score_calculation`: Create an atom with known component scores and rubric weights. Assert the computed composite score matches the expected formula result exactly.

## Files to Create/Modify
- `pipeline/hybrid_retriever.py` --- Add `constrained_rerank()` function with composite scoring, greedy set-cover, diversity constraint, type balance, and deterministic tiebreaker (modify)
- `tests/unit/test_hybrid_retriever.py` --- Add unit tests for reranker: determinism, coverage maximization, diversity, type balance, tiebreaker, composite score (modify)
