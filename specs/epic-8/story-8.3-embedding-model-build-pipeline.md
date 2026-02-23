---
id: "8.3"
epic: 8
title: "Embedding Model Wrapper and Build Pipeline"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: critical
estimation: medium
depends_on: ["8.1"]
---

# Story 8.3 — Embedding Model Wrapper and Build Pipeline

## User Story
As a pipeline operator, I want to run `build_embeddings` to compute semantic vectors for all accepted atoms so that the hybrid retriever has precomputed similarity data for candidate expansion.

## Technical Context

This story implements the core embedding infrastructure in a new module `pipeline/embeddings.py` (FR-1, FR-2, FR-3 from the PRD).

### EmbeddingModel Class

A singleton wrapper around `sentence-transformers/all-MiniLM-L6-v2`:
- **Lazy-loaded**: the model is not loaded until first use, avoiding import-time overhead.
- **CPU-only**: no CUDA/Metal/ONNX. The `device="cpu"` parameter is explicit.
- **Deterministic**: all inference runs inside `torch.no_grad()` context.
- **384-dimensional output**: each embedding is a `numpy.float32` array of shape `(384,)`.
- **Model version string**: stored as `"all-MiniLM-L6-v2"` alongside every record.

### build_embeddings Function

`build_embeddings(conn: sqlite3.Connection, rebuild_all: bool = False) -> dict`:

1. Queries all atoms with `review_status = 'accepted'` from the `atoms` table.
2. For each atom, computes `hashlib.sha256(atom["text_canonical"].encode()).hexdigest()`.
3. Checks `atom_embeddings` for an existing row with matching `atom_id` and `text_canonical_hash`.
   - If match found and `rebuild_all=False`: skip (embedding is current).
   - If hash differs: stale -- regenerate.
   - If no row exists: new -- generate.
4. Generates embedding via `EmbeddingModel.encode(text_canonical)`.
5. Stores as BLOB via `numpy.ndarray.tobytes()` in `atom_embeddings` with:
   - `embedding_id`: new UUID
   - `atom_id`: the atom's ID
   - `embedding`: raw float32 bytes
   - `text_canonical_hash`: the SHA-256 hash
   - `model_version`: `"all-MiniLM-L6-v2"`
   - `generated_at`: ISO 8601 timestamp
6. Uses INSERT OR REPLACE to handle both new and stale cases (since `atom_id` has a UNIQUE constraint).
7. Logs each operation: atom_id, model_version, action (new/refresh/skip).
8. Returns a summary dict: `{"total_atoms": N, "new": N, "refreshed": N, "skipped": N}`.

The function wraps all writes in a single transaction. If `rebuild_all=True`, all existing embeddings are regenerated regardless of hash state.

### Key References

- `atoms` table schema: `001_initial_schema.sql` -- `atom_id TEXT PK`, `text_canonical TEXT NOT NULL`, `review_status TEXT`
- `atom_embeddings` table schema: `007_atom_embeddings.sql` (Story 8.1)
- Existing atom query pattern: `pipeline/retriever.py` line 204 -- `SELECT atom_id, atom_type, text_canonical, domain_tags, tool_tags FROM atoms WHERE review_status = 'accepted'`

## Acceptance Criteria

### AC1: Pre-flight -- SentenceTransformer Import Resolves
- **Given** `sentence-transformers` is installed (Story 8.1 dependency)
- **When** I run `python -c "from sentence_transformers import SentenceTransformer"`
- **Then** the import exits 0 with no errors

### AC2: Build Generates Embeddings for Fixture Atoms
- **Given** a temp DB with migrations 001-007 applied and 5 accepted atoms inserted
- **When** I call `build_embeddings(conn)`
- **Then** `atom_embeddings` contains 5 rows, each with a non-empty BLOB of exactly 1536 bytes (384 float32 values), correct `text_canonical_hash`, and `model_version = "all-MiniLM-L6-v2"`

### AC3: Incremental Skip on Unchanged Atoms
- **Given** `build_embeddings(conn)` has been run once, producing 5 embeddings
- **When** I call `build_embeddings(conn)` again without changing any atoms
- **Then** the function returns `{"skipped": 5, "new": 0, "refreshed": 0, ...}` and no rows in `atom_embeddings` are modified (same `generated_at` timestamps)

### AC4: Stale Detection on Changed text_canonical
- **Given** 5 atom embeddings exist, and I UPDATE one atom's `text_canonical` to a new value
- **When** I call `build_embeddings(conn)`
- **Then** exactly 1 embedding is regenerated (returned as `"refreshed": 1`), the other 4 are skipped, and the refreshed row has an updated `text_canonical_hash` matching the new text

### AC5: Rebuild-All Regenerates All Embeddings
- **Given** 5 current (non-stale) atom embeddings exist
- **When** I call `build_embeddings(conn, rebuild_all=True)`
- **Then** all 5 embeddings are regenerated (returned as `"refreshed": 5, "skipped": 0`) with new `generated_at` timestamps

### AC6: BLOB Round-Trip via numpy
- **Given** an embedding stored by `build_embeddings`
- **When** I SELECT the `embedding` BLOB and deserialize via `np.frombuffer(blob, dtype=np.float32)`
- **Then** the result is a 1-D array of shape `(384,)` with finite float values

### AC7: Model Version Recorded
- **Given** `build_embeddings` has been run
- **When** I SELECT `model_version` from `atom_embeddings`
- **Then** every row has `model_version = "all-MiniLM-L6-v2"`

### AC8: Performance -- 100+ Atoms Under 2 Minutes
- **Given** a temp DB with 100 accepted atoms
- **When** I call `build_embeddings(conn)`
- **Then** the function completes in under 120 seconds (typically well under 30s for short texts on CPU)

## Test Definition

### Unit Tests
- `test_build_creates_embeddings` -- Insert 5 fixture atoms (accepted), run `build_embeddings`, assert 5 rows in `atom_embeddings` with correct schema values and 1536-byte BLOBs.
- `test_incremental_skip` -- Run `build_embeddings` twice on unchanged atoms; second run returns all skipped; `generated_at` timestamps unchanged.
- `test_stale_detection` -- After initial build, UPDATE one atom's `text_canonical`, run `build_embeddings`; assert 1 refreshed, 4 skipped; refreshed row has new hash.
- `test_rebuild_all` -- After initial build, run `build_embeddings(conn, rebuild_all=True)`; assert all 5 refreshed with new timestamps.
- `test_blob_roundtrip` -- After build, SELECT a BLOB, deserialize with `np.frombuffer`, assert shape `(384,)` and all values are finite floats.
- `test_model_version_recorded` -- After build, assert all rows have `model_version = "all-MiniLM-L6-v2"`.

### Integration/E2E Tests
- N/A for this story. Integration with the hybrid retriever is covered in later stories (Epic 9).

## Files to Create/Modify
- `pipeline/embeddings.py` -- `EmbeddingModel` class and `build_embeddings()` function (create)
- `tests/unit/test_embeddings.py` -- Unit tests for embedding model and build pipeline (create)
