-- 007_atom_embeddings.sql
-- Creates the atom_embeddings table for Phase 3 semantic retrieval.
-- Stores pre-computed embedding vectors (float32 BLOBs) for accepted atoms,
-- enabling cosine similarity searches by the hybrid retriever.
--
-- Depends on: 001_initial_schema.sql (atoms table)

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS atom_embeddings (
    embedding_id       TEXT PRIMARY KEY,
    atom_id            TEXT NOT NULL UNIQUE REFERENCES atoms(atom_id),
    embedding          BLOB NOT NULL,
    text_canonical_hash TEXT NOT NULL,
    model_version      TEXT NOT NULL,
    generated_at       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_atom_embeddings_atom_id ON atom_embeddings(atom_id);
CREATE INDEX IF NOT EXISTS idx_atom_embeddings_model_version ON atom_embeddings(model_version);
