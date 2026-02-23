-- 013_cache_and_feedback.sql
-- Expand background_tasks.task_type CHECK constraint to include 'analyze_jd'.
-- Requires table recreation since SQLite does not support ALTER CHECK.
-- Depends on: 009_background_tasks.sql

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
