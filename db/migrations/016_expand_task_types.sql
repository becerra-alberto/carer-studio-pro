-- 016_expand_task_types.sql
-- Expand background_tasks task_type CHECK constraint to include Phase 4.5
-- batch endpoint task types: 'enrich_atoms' and 'score_atoms'.
--
-- Required for POST /atoms/enrich and POST /atoms/score (Story 5.1).
-- Uses CREATE-INSERT-DROP-RENAME pattern (SQLite cannot ALTER CHECK constraints).
-- Depends on: 013_cache_and_feedback.sql

PRAGMA foreign_keys = OFF;

CREATE TABLE background_tasks_new (
    task_id        TEXT PRIMARY KEY,
    task_type      TEXT NOT NULL CHECK (task_type IN (
                       'build_embeddings', 'run_regressions', 'analyze_jd',
                       'enrich_atoms', 'score_atoms'
                   )),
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
