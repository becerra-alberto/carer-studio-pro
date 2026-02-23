-- 006_runs_pipeline.sql
-- Canonical Phase 2 run-tracking schema.
-- Consolidates the previous 006_add_runs_tables / 006_runs_and_outputs /
-- 006_runs_table files into one authoritative migration.
--
-- Tables: runs, run_selections, run_outputs
-- Depends on: 001_initial_schema.sql, 005_phase2_tables.sql

PRAGMA foreign_keys = ON;

-- Pipeline run records. One row per generation attempt for an application.
CREATE TABLE IF NOT EXISTS runs (
    run_id             TEXT PRIMARY KEY,
    application_id     TEXT NOT NULL REFERENCES applications(application_id),
    status             TEXT NOT NULL DEFAULT 'in_progress'
                           CHECK (status IN ('in_progress', 'success', 'failed', 'aborted')),
    started_at         TEXT NOT NULL,
    updated_at         TEXT,
    ended_at           TEXT,
    pipeline_version   TEXT NOT NULL DEFAULT '',
    template_versions  TEXT NOT NULL DEFAULT '{}',
    prompt_versions    TEXT NOT NULL DEFAULT '{}',
    model_versions     TEXT NOT NULL DEFAULT '{}',
    failure_reason     TEXT,
    hitl_overrides     TEXT NOT NULL DEFAULT '{}',
    timing_breakdown   TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_runs_application_id ON runs(application_id);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);
CREATE INDEX IF NOT EXISTS idx_runs_started_at ON runs(started_at);

-- Atom selection decisions recorded per run.
CREATE TABLE IF NOT EXISTS run_selections (
    run_id           TEXT NOT NULL REFERENCES runs(run_id),
    atom_id          TEXT NOT NULL,
    rank_score       REAL NOT NULL,
    rank_position    INTEGER NOT NULL,
    reason_codes     TEXT NOT NULL DEFAULT '[]',
    keywords_covered TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, atom_id)
);

CREATE INDEX IF NOT EXISTS idx_run_selections_run_id ON run_selections(run_id);

-- Output artifact paths and serialised content produced by a run.
CREATE TABLE IF NOT EXISTS run_outputs (
    run_id                TEXT PRIMARY KEY REFERENCES runs(run_id),
    resume_pdf_path       TEXT,
    cover_letter_pdf_path TEXT,
    resume_json           TEXT,
    cover_letter_json     TEXT,
    lint_report_json      TEXT,
    delivery_directory    TEXT
);
