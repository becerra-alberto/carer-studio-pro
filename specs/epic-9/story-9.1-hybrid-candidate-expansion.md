---
id: "9.1"
epic: 9
title: "Hybrid Retrieval Stage 1 Candidate Expansion"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: critical
estimation: medium
depends_on: ["8.3", "8.4"]
batch: 2
---

# Story 9.1 --- Hybrid Retrieval Stage 1 Candidate Expansion

## User Story
As a pipeline operator, I want the retriever to find semantically relevant atoms even when they don't share exact keywords with the JD, so that must-have coverage improves without manual atom hunting.

## Technical Context

### Module: `pipeline/hybrid_retriever.py`

Create `pipeline/hybrid_retriever.py` with the primary function `expand_candidates()`. This implements Stage 1 of hybrid retrieval (FR-5 in the PRD): two-path candidate expansion that unions semantic and keyword results into an expanded candidate pool.

### Function Signature

```python
def expand_candidates(
    conn: sqlite3.Connection,
    analysis: dict,
    *,
    top_k: int = 40,
) -> list[ScoredAtom]:
```

### Two-Path Expansion

**Semantic path:**
1. Build a query string by concatenating `analysis["must_haves"]` and `analysis["keywords"]` into a single text.
2. Generate a query embedding using the same embedding model (`all-MiniLM-L6-v2`) used by `build_embeddings`.
3. Load all atom embeddings from the `atom_embeddings` table (only atoms with `review_status = 'accepted'`).
4. Compute cosine similarity between the query embedding and each atom embedding using `cosine_similarity(vec_a, vec_b)`.
5. Return the top K atoms sorted by cosine similarity descending.

**Keyword path:**
Reuse the existing `rank_atoms(conn, analysis)` function from `pipeline/retriever.py`. This returns all accepted atoms scored by keyword coverage, domain fit, impact, and leadership. Include all atoms with a `final_score > 0`.

**Union:**
Merge both sets, deduplicating by `atom_id`. When an atom appears in both sets, preserve both the keyword-path `ScoredAtom` fields and annotate with the semantic similarity score. Atoms appearing only in the semantic path get keyword scores of zero. Atoms appearing only in the keyword path get a semantic similarity score of zero.

### Helper Function

```python
def cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
```

Computes cosine similarity between two numpy float32 vectors. Returns 0.0 if either vector has zero magnitude (avoids division by zero). Uses `numpy` dot product and norms -- no external vector library needed.

### Embedding Deserialization

Atom embeddings are stored as raw float32 BLOBs in `atom_embeddings.embedding`. Deserialize with `np.frombuffer(blob, dtype=np.float32)`. The query embedding is generated at retrieval time using `sentence-transformers` and is not persisted (FR-4 stores JD embeddings separately; this story generates a transient query vector).

### Populating role_id and strength_score on ScoredAtom

The existing `rank_atoms()` function does not query `role_id` or `strength_score` from the `atoms` table. Both fields are required by the constrained reranker (Story 9.2):
- `role_id` is used for the diversity constraint (`max_per_role`).
- `strength_score` is used for impact scoring (replaces the hardcoded 0.5 baseline).

The `expand_candidates()` function MUST populate these fields when constructing `ScoredAtom` instances for the semantic path. For the keyword path (which delegates to `rank_atoms()`), the function must enrich the returned `ScoredAtom` instances by querying `role_id` and `strength_score` from the `atoms` table and creating new `ScoredAtom` instances with these fields set.

Additionally, the `ScoredAtom` dataclass in `pipeline/retriever.py` must be extended with two new fields:
```python
strength_score: float | None = None  # NEW: from atoms.strength_score column
semantic_similarity_score: float = 0.0  # NEW: cosine similarity (0.0-1.0), populated by expand_candidates() for semantic-path atoms
```

The `semantic_similarity_score` field is added here (not in Story 9.3) because Story 9.2's `constrained_rerank()` uses it in the composite score formula, and 9.2 depends on 9.1. The field defaults to `0.0` so all existing code that constructs `ScoredAtom` without semantic data continues to work. Story 9.3 then uses this field for HITL Gate B display.

And `rank_atoms()` must be updated to query `role_id` and `strength_score` from the atoms table and populate them on the returned `ScoredAtom` instances. The `semantic_similarity_score` remains at its default `0.0` for keyword-path atoms.

### Import Dependencies

- `pipeline.retriever.rank_atoms` and `pipeline.retriever.ScoredAtom` -- reuse existing keyword scoring.
- `numpy` -- vector math and BLOB deserialization.
- `sentence_transformers.SentenceTransformer` -- query embedding generation (lazy-loaded to avoid import cost when not needed).

### No Database Writes

This function is read-only. It queries `atoms`, `atom_embeddings`, and `application_analysis` but writes nothing. The expanded candidate pool is returned as a list and consumed by the constrained reranker (Story 9.2).

## Acceptance Criteria

### AC1: Pre-flight Check
- **Given** a fresh clone with dependencies installed
- **When** `python -c "from pipeline.hybrid_retriever import expand_candidates, cosine_similarity"` is run
- **Then** the import succeeds without error

### AC2: Semantic Path Returns Top-K by Cosine Similarity
- **Given** a database with 20 accepted atoms, each with a pre-computed embedding in `atom_embeddings`, and a JD analysis with must_haves and keywords
- **When** `expand_candidates(conn, analysis, top_k=5)` is called
- **Then** the semantic path contributes exactly 5 atoms, sorted by descending cosine similarity to the query embedding

### AC3: Keyword Path Returns All Non-Zero Scoring Atoms
- **Given** a database with 20 accepted atoms and a JD analysis with keywords that match 8 atoms
- **When** `expand_candidates(conn, analysis)` is called
- **Then** the keyword path contributes all 8 atoms with `final_score > 0`, preserving the scoring from `rank_atoms()`

### AC4: Union Is Deduplicated by atom_id
- **Given** the semantic path returns atoms {A, B, C, D, E} and the keyword path returns atoms {C, D, E, F, G}
- **When** the union is computed
- **Then** the result contains exactly {A, B, C, D, E, F, G} with no duplicates

### AC5: Semantic-Only and Keyword-Only Atoms Included
- **Given** atom X appears only in the semantic path (keyword score zero) and atom Y appears only in the keyword path (no embedding match in top-K)
- **When** the union is computed
- **Then** both atom X and atom Y appear in the expanded candidate pool

### AC6: Validation -- top_k Is Configurable
- **Given** a database with 50 atoms with embeddings
- **When** `expand_candidates(conn, analysis, top_k=10)` is called
- **Then** the semantic path contributes at most 10 atoms (fewer if the database has fewer than 10 embedded atoms)

## Test Definition

### Unit Tests
- `test_semantic_candidates`: Create 20 atoms with pre-computed embeddings. Call `expand_candidates` with `top_k=5`. Assert the semantic path returns exactly 5 atoms sorted by cosine similarity descending. Verify the returned atoms are the 5 closest to the query embedding.
- `test_keyword_candidates`: Create 20 atoms where 8 have keyword overlap with the analysis. Assert the keyword path returns exactly those 8 atoms with `final_score > 0`.
- `test_union_deduplication`: Arrange semantic and keyword paths to return overlapping sets. Assert the union has no duplicate `atom_id` values and the total count equals the number of unique atoms across both sets.
- `test_semantic_only_atom_included`: Create an atom that matches semantically (high cosine similarity) but has zero keyword overlap. Assert it appears in the expanded pool with `keyword_coverage_score = 0`.
- `test_keyword_only_atom_included`: Create an atom that matches keywords but has low semantic similarity (not in top-K). Assert it appears in the expanded pool with `semantic_similarity_score = 0` (or equivalent default).
- `test_top_k_configurable`: Call with `top_k=3` and `top_k=10` on the same dataset. Assert the semantic path returns at most 3 and at most 10 atoms respectively.

## Files to Create/Modify
- `pipeline/hybrid_retriever.py` --- Hybrid retrieval module with `expand_candidates()`, `cosine_similarity()`, semantic path, keyword path, and union logic (create)
- `pipeline/retriever.py` --- Add `strength_score: float | None = None` and `semantic_similarity_score: float = 0.0` fields to `ScoredAtom` dataclass; update `rank_atoms()` to query `role_id` and `strength_score` from the `atoms` table and populate them on returned `ScoredAtom` instances (modify)
- `tests/unit/test_hybrid_retriever.py` --- Unit tests for candidate expansion: semantic, keyword, union, dedup, configurability (create)
