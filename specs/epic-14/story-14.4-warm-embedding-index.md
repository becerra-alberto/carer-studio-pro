---
id: "14.4"
epic: 14
title: "Warm Embedding Index — Session-Persistent Model Loading"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["13.2"]
---

# Story 14.4 — Warm Embedding Index — Session-Persistent Model Loading

## User Story
As a user, I want the embedding index to stay warm between runs in the same session, so the first retrieval is fast and subsequent ones are near-instant.

## Technical Context

### Current cold-load behavior

`pipeline/hybrid_retriever.py` `_build_query_embedding()` (line 46) instantiates a new `SentenceTransformer("all-MiniLM-L6-v2")` model on every call:

```python
def _build_query_embedding(analysis: dict) -> np.ndarray:
    from sentence_transformers import SentenceTransformer

    must_haves = analysis.get("must_haves", [])
    keywords = analysis.get("keywords", [])
    query_text = " ".join(must_haves) + " " + " ".join(keywords)
    query_text = query_text.strip()

    model = SentenceTransformer("all-MiniLM-L6-v2")
    embedding = model.encode(query_text, convert_to_numpy=True)
    return embedding.astype(np.float32)
```

Model loading takes 2--5 seconds (downloading from cache, initializing PyTorch). This happens on every retrieval call, even if the model has not changed.

Similarly, `_semantic_candidates()` (line 65) reads all embeddings from the `atom_embeddings` table on every call (line 75):

```python
rows = conn.execute(
    """
    SELECT ae.atom_id, ae.embedding,
           a.atom_type, a.text_canonical, a.domain_tags, a.tool_tags,
           a.role_id, a.strength_score
    FROM atom_embeddings ae
    JOIN atoms a ON ae.atom_id = a.atom_id
    WHERE a.review_status = 'accepted'
    """
).fetchall()
```

This queries all accepted atoms and their embeddings every time, parsing blob data into numpy arrays in a loop (line 91).

### Warm index design (per FR-4)

Create a module-level singleton in `hybrid_retriever.py` that caches:
1. The `SentenceTransformer` model instance.
2. A pre-built numpy matrix of all atom embeddings (shape: `[N, 384]`), keyed by atom_id.
3. A generation counter: the `MAX(generated_at)` value from `atom_embeddings`, used to detect staleness.

On first retrieval call within a session:
- Load the model once and store on the singleton.
- Query all embeddings for accepted, **non-retired** atoms (the query must include `AND (a.retirement_status IS NULL)` to match the filter in `_semantic_candidates()`), build the numpy matrix, store on the singleton.
- Record `MAX(generated_at)` as the generation marker.

On subsequent calls:
- Check current `MAX(generated_at)` against the stored marker.
- If unchanged: reuse cached model and matrix (no DB query, no model init).
- If changed: invalidate and reload everything.

### Environment variable

`CARER_WARM_INDEX` (default `1`). Set to `0` to disable warm indexing (cold load on every call). This is useful for testing to ensure no cross-test state leakage.

## Acceptance Criteria

### AC1: First retrieval loads and caches model + matrix
- **Given** no warm index is cached (fresh process start)
- **When** `expand_candidates()` is called
- **Then** the `SentenceTransformer` model is loaded once
- **And** all atom embeddings are read from DB and stored as a numpy matrix on the module-level singleton
- **And** `MAX(generated_at)` is recorded as the generation marker

### AC2: Subsequent retrieval reuses cached state
- **Given** the warm index is cached from a previous call
- **When** `expand_candidates()` is called again within the same session
- **And** no atom embeddings have been modified (same `MAX(generated_at)`)
- **Then** the cached model and matrix are reused without any model loading or DB reads of embedding blobs
- **And** only a single `SELECT MAX(generated_at) FROM atom_embeddings` query is executed (for staleness check)

### AC3: Staleness detection triggers reload
- **Given** the warm index is cached
- **When** `atom_embeddings` has been updated (e.g., new embeddings built) and `MAX(generated_at)` has changed
- **Then** the warm index is invalidated and reloaded (new model load + full embedding matrix rebuild)

### AC3a: Retirement triggers staleness
- **Given** the warm index is cached with atom X included
- **When** atom X is retired (its `retirement_status` is set to `'retired'`)
- **Then** on the next `expand_candidates()` call, the warm index must detect the change and rebuild
- **Implementation note:** Since `MAX(generated_at)` in `atom_embeddings` does not change when an atom is retired (retirement only updates the `atoms` table), the staleness check must ALSO consider the atom count. Compare `COUNT(*)` of non-retired accepted atoms with the cached matrix dimension. If they differ, invalidate. Alternatively, track `MAX(atoms.updated_at) WHERE review_status = 'accepted' AND retirement_status IS NULL` as an additional staleness marker.

### AC4: CARER_WARM_INDEX=0 disables caching
- **Given** `CARER_WARM_INDEX` environment variable is set to `0`
- **When** `expand_candidates()` is called
- **Then** the model is loaded from scratch on every call (cold load)
- **And** all embeddings are read from DB on every call
- **And** no module-level state is retained between calls

### AC5: Public API unchanged
- **Given** the warm index is in use
- **When** `expand_candidates(conn, analysis)` is called
- **Then** the function signature, return type, and behavior are unchanged from the caller's perspective
- **And** `constrained_rerank()` receives the same candidates it would without warm indexing

### AC6: Thread safety
- **Given** parallel composition (from Story 14.1) calls retrieval
- **When** multiple threads access the warm index singleton
- **Then** no race conditions or data corruption occurs (the singleton is read-only after initialization)

## Test Definition

### Unit Tests

- `test_warm_index_first_load` — Call `expand_candidates()` with `CARER_WARM_INDEX=1`. Verify the model is loaded and the embedding matrix is built. Verify the generation marker is set.
- `test_warm_index_reuse` — Call `expand_candidates()` twice without modifying `atom_embeddings`. Patch `SentenceTransformer.__init__` to count calls. Verify it is called exactly once (the second call reuses).
- `test_warm_index_invalidation` — Call `expand_candidates()`, then modify `atom_embeddings` (insert a new embedding with a newer `generated_at`), then call `expand_candidates()` again. Verify the model is reloaded.
- `test_warm_index_disabled` — Set `CARER_WARM_INDEX=0`. Call `expand_candidates()` twice. Verify the model is loaded both times (no caching).
- `test_warm_index_staleness_check_query` — Verify that on a warm hit, only a single `SELECT MAX(generated_at)` query is executed (mock the DB connection and check call count).
- `test_warm_index_empty_embeddings` — Call `expand_candidates()` when `atom_embeddings` is empty. Verify graceful behavior (no crash, returns keyword-only candidates).
- `test_warm_index_excludes_retired_atoms` — Seed DB with 3 accepted atoms with embeddings. Warm the index. Retire one atom. Call `expand_candidates()` again. Verify the warm index is rebuilt without the retired atom (matrix has 2 rows, not 3).
- `test_warm_index_retirement_staleness` — Seed DB with 3 accepted atoms with embeddings. Warm the index. Retire one atom (without rebuilding embeddings). Call `expand_candidates()`. Verify staleness is detected and the matrix is rebuilt.

## Files to Create/Modify

- `pipeline/hybrid_retriever.py` — Add module-level `_WarmIndex` singleton class; modify `_build_query_embedding()` to use cached model; modify `_semantic_candidates()` to use cached embedding matrix; add staleness check via `MAX(generated_at)` AND atom count (to detect retirements); embedding matrix query MUST include `AND (a.retirement_status IS NULL)` filter; add `CARER_WARM_INDEX` env var check (modify)
- `pipeline/config.py` — Add `warm_index` field backed by `CARER_WARM_INDEX` env var (default `True`) (modify)
- `tests/unit/test_hybrid_retriever.py` — Add unit tests for warm index load, reuse, invalidation, and disabled mode (modify)
