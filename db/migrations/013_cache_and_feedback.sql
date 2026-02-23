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

-- 2. Application feedback table (PRD FR-18)
CREATE TABLE IF NOT EXISTS application_feedback (
    feedback_id     TEXT PRIMARY KEY,
    application_id  TEXT NOT NULL,
    feedback_text   TEXT NOT NULL,
    feedback_source TEXT NOT NULL
        CHECK (feedback_source IN ('recruiter', 'interviewer', 'rejection_email', 'self_assessment', 'other')),
    recorded_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_feedback_app_id ON application_feedback(application_id);

-- 3. Background tasks expansion: add 'analyze_jd' to task_type CHECK (PRD FR-2)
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
