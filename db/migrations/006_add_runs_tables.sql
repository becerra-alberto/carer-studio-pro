-- 006_add_runs_tables.sql
-- Creates Phase 2 run tracking tables required for the generation pipeline:
--   runs: pipeline run records with lifecycle, status, and override tracking
--   run_selection: atoms selected for a run with scoring and coverage data
--
-- Depends on: 001_initial_schema.sql, 005_phase2_tables.sql

PRAGMA foreign_keys = ON;

-- Pipeline run records. One per generation attempt for an application.
CREATE TABLE IF NOT EXISTS runs (
    run_id            TEXT PRIMARY KEY,
    application_id    TEXT NOT NULL REFERENCES applications(application_id),
    started_at        TEXT NOT NULL,
    ended_at          TEXT,
    pipeline_version  TEXT NOT NULL,
    template_versions TEXT NOT NULL DEFAULT '{}',
    prompt_versions   TEXT NOT NULL DEFAULT '{}',
    model_versions    TEXT NOT NULL DEFAULT '{}',
    status            TEXT NOT NULL DEFAULT 'in_progress'
                      CHECK (status IN ('in_progress', 'success', 'failed', 'aborted')),
    failure_reason    TEXT,
    hitl_overrides    TEXT NOT NULL DEFAULT '{}',
    timing_breakdown  TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_runs_application_id ON runs(application_id);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);

-- Atoms confirmed for inclusion in a specific run.
CREATE TABLE IF NOT EXISTS run_selection (
    run_id           TEXT NOT NULL REFERENCES runs(run_id),
    atom_id          TEXT NOT NULL REFERENCES atoms(atom_id),
    rank_score       REAL NOT NULL,
    rank_position    INTEGER NOT NULL,
    reason_codes     TEXT NOT NULL DEFAULT '[]',
    keywords_covered TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, atom_id)
);

CREATE INDEX IF NOT EXISTS idx_run_selection_run_id ON run_selection(run_id);
