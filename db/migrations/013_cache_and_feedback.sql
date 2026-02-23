-- Migration 013: Cache table for LLM call deduplication and feedback table.
-- Dependency for story 14.3 (content-hash caching) and story 13.3 (feedback).

CREATE TABLE IF NOT EXISTS cache (
    cache_key   TEXT PRIMARY KEY,
    output_json TEXT NOT NULL,
    prompt_file TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
