-- 008_jd_embedding.sql
-- Adds nullable jd_embedding BLOB column to application_analysis.
-- Stores the float32 query embedding (384 dims = 1536 bytes) for semantic
-- retrieval caching.  NULL for pre-Phase-3 rows; populated lazily at
-- retrieval time.
--
-- Depends on: 005_phase2_tables.sql

ALTER TABLE application_analysis ADD COLUMN jd_embedding BLOB;
