---
id: "8.4"
epic: 8
title: "build_embeddings CLI and JD Query Embedding"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: high
estimation: small
depends_on: ["8.3", "8.2"]
---

# Story 8.4 — build_embeddings CLI and JD Query Embedding

## User Story
As a pipeline operator, I want a `build-embeddings` CLI command and a `embed_query` function so that I can compute atom embeddings from the terminal and generate JD query vectors for semantic retrieval.

## Technical Context

This story wires the `build_embeddings` function (Story 8.3) into the existing CLI framework and adds query embedding support for JD texts (FR-2, FR-4 from the PRD).

### CLI Entry Point

Following the pattern established in `pipeline/cli.py` (e.g., `ingest_artifacts`, `review_atoms`), add a `build_embeddings_cli` function that:

1. Accepts `--db`, `--debug`, and `--rebuild-all` flags.
2. Resolves the database path via `pipeline.config.Settings` (same pattern as line 58 in `cli.py`).
3. Calls `run_migrations(str(db_path))` then `get_connection(str(db_path))` (same pattern as lines 108-111 in `cli.py`).
4. Delegates to `pipeline.embeddings.build_embeddings(conn, rebuild_all=args.rebuild_all)`.
5. Prints a summary report (total atoms, new, refreshed, skipped).
6. Registers as `build-embeddings` in `pyproject.toml` `[project.scripts]`.

### embed_query Function

Add `embed_query(text: str) -> numpy.ndarray` to `pipeline/embeddings.py`:

- Accepts a text string (typically the concatenation of `must_haves` + `keywords` from `application_analysis`).
- Uses the same `EmbeddingModel` singleton to encode the text.
- Returns a 384-dimensional float32 numpy array.
- Does NOT write to the database -- the caller is responsible for storage.

### Lazy JD Embedding

At retrieval time, the hybrid retriever (future Epic 9) will check `application_analysis.jd_embedding`:
- If NULL: call `embed_query(must_haves_text + keywords_text)`, store the result in `application_analysis.jd_embedding`, then use it.
- If non-NULL: deserialize and use directly.

This story implements the helper for generating and storing the JD embedding:

`compute_and_store_jd_embedding(conn: sqlite3.Connection, application_id: str) -> numpy.ndarray`:
1. SELECT `must_haves`, `keywords`, `jd_embedding` FROM `application_analysis` WHERE `application_id = ?`.
2. If `jd_embedding` is non-NULL: deserialize via `np.frombuffer(blob, dtype=np.float32)` and return.
3. If NULL: concatenate `must_haves` (JSON array joined with spaces) and `keywords` (JSON array joined with spaces), call `embed_query()`, store the result via UPDATE, return the array.

### Key References

- CLI pattern: `pipeline/cli.py` -- `_add_common_args()`, `_configure_logging()`, `Settings()`, `run_migrations()`, `get_connection()`
- `[project.scripts]` in `pyproject.toml` -- existing entries like `ingest-artifacts = "pipeline.cli:ingest_artifacts"`
- `application_analysis` table: `005_phase2_tables.sql` -- `must_haves TEXT NOT NULL` (JSON array), `keywords TEXT NOT NULL` (JSON array)
- `jd_embedding` column: `008_jd_embedding.sql` (Story 8.2) -- nullable BLOB on `application_analysis`

## Acceptance Criteria

### AC1: Pre-flight -- CLI Module Importable
- **Given** the updated `pipeline/cli.py` and `pipeline/embeddings.py`
- **When** I run `python -c "from pipeline.cli import build_embeddings_cli"`
- **Then** the import exits 0 with no errors

### AC2: CLI --help Works
- **Given** the `build-embeddings` script is registered in `pyproject.toml`
- **When** I run `build-embeddings --help`
- **Then** the output shows usage with `--db`, `--debug`, and `--rebuild-all` options

### AC3: CLI Invokes Build Pipeline
- **Given** a temp DB with migrations 001-008 applied and 3 accepted atoms
- **When** I invoke `build_embeddings_cli(["--db", str(tmp_db)])` programmatically
- **Then** 3 embeddings are generated and the function prints a summary with `new: 3`

### AC4: CLI --rebuild-all Flag Works
- **Given** 3 embeddings already exist in the DB
- **When** I invoke `build_embeddings_cli(["--db", str(tmp_db), "--rebuild-all"])` programmatically
- **Then** all 3 embeddings are regenerated and the summary shows `refreshed: 3`

### AC5: embed_query Returns 384-dim Vector
- **Given** the `EmbeddingModel` is available
- **When** I call `embed_query("data engineering ETL pipelines Python SQL")`
- **Then** the result is a numpy array of shape `(384,)` with dtype `float32`

### AC6: JD Embedding Lazy Storage
- **Given** an `application_analysis` row with `jd_embedding = NULL`, `must_haves = '["Python", "ETL"]'`, and `keywords = '["data", "pipeline"]'`
- **When** I call `compute_and_store_jd_embedding(conn, application_id)`
- **Then** the function returns a 384-dim array AND the `application_analysis.jd_embedding` column is updated to a non-NULL BLOB

### AC7: JD Embedding Cache Hit
- **Given** an `application_analysis` row with a previously stored `jd_embedding` BLOB
- **When** I call `compute_and_store_jd_embedding(conn, application_id)`
- **Then** the function returns the cached embedding without calling `embed_query` (no model invocation)

## Test Definition

### Unit Tests
- `test_cli_help` -- Call `build_embeddings_cli(["--help"])` and capture output; assert `--rebuild-all` appears in the help text. (Expect `SystemExit(0)`.)
- `test_cli_builds_embeddings` -- Set up temp DB with 3 accepted atoms, call `build_embeddings_cli(["--db", str(tmp_db)])`, assert `atom_embeddings` has 3 rows.
- `test_cli_rebuild_all_flag` -- Build once, then call with `--rebuild-all`, assert summary shows all refreshed.
- `test_embed_query_shape` -- Call `embed_query("test text")`, assert result shape is `(384,)` and dtype is `np.float32`.
- `test_jd_embedding_storage` -- Insert an `application_analysis` row with `jd_embedding = NULL`, call `compute_and_store_jd_embedding`, assert DB column is now non-NULL and the returned array has shape `(384,)`.
- `test_jd_embedding_cache_hit` -- Store a known BLOB in `jd_embedding`, call `compute_and_store_jd_embedding`, assert the returned array matches the stored BLOB byte-for-byte (no recomputation).
- `test_pyproject_script_entry` -- Parse `pyproject.toml` and assert `build-embeddings` key exists in `[project.scripts]` pointing to `pipeline.cli:build_embeddings_cli`.

### Integration/E2E Tests
- N/A for this story. Full hybrid retrieval integration is covered in Epic 9.

## Files to Create/Modify
- `pipeline/cli.py` -- Add `build_embeddings_cli()` function following existing CLI patterns (modify)
- `pipeline/embeddings.py` -- Add `embed_query()` and `compute_and_store_jd_embedding()` functions (modify)
- `pyproject.toml` -- Add `build-embeddings = "pipeline.cli:build_embeddings_cli"` to `[project.scripts]` (modify)
- `tests/unit/test_embeddings.py` -- Add tests for `embed_query`, `compute_and_store_jd_embedding`, and CLI entry point (modify)
