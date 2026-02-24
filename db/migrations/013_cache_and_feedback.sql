-- 013_cache_and_feedback.sql
-- Content-hash cache for LLM outputs, application feedback tracking,
-- and background_tasks expansion to support analyze_jd task type.
-- Depends on: 009_background_tasks.sql (background_tasks table)

-- 1. Cache table (PRD FR-3, DD-4)
-- Key = sha256(jd_text + prompt_version + model_identifier)
CREATE TABLE IF NOT EXISTS cache (
    cache_key   TEXT PRIMARY KEY,
    output_json TEXT NOT NULL,
    prompt_file TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

-- 2. Background tasks expansion: add 'analyze_jd' to task_type CHECK (PRD FR-2)
-- Note: application_feedback table created in 014_application_feedback.sql (story 17.1)
-- SQLite cannot ALTER CHECK constraints, so use CREATE-INSERT-DROP-RENAME pattern.
PRAGMA foreign_keys = OFF;

CREATE TABLE background_tasks_new (
    task_id        TEXT PRIMARY KEY,
    task_type      TEXT NOT NULL CHECK (task_type IN ('build_embeddings', 'run_regressions', 'analyze_jd')),
    status         TEXT NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    started_at     TEXT,
    completed_at   TEXT,
    result_json    TEXT,
    params_json    TEXT
);

INSERT INTO background_tasks_new SELECT * FROM background_tasks;
DROP TABLE background_tasks;
ALTER TABLE background_tasks_new RENAME TO background_tasks;

PRAGMA foreign_keys = ON;
