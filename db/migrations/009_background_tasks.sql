-- 009_background_tasks.sql
-- Shared infrastructure for async server endpoints (embedding builds, regression runs).
-- Table: background_tasks
-- Depends on: 001_initial_schema.sql (no direct FK, but follows migration sequence)

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS background_tasks (
    task_id        TEXT PRIMARY KEY,
    task_type      TEXT NOT NULL CHECK (task_type IN ('build_embeddings', 'run_regressions')),
    status         TEXT NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    started_at     TEXT,
    completed_at   TEXT,
    result_json    TEXT,
    params_json    TEXT
);
