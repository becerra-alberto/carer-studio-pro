-- 006_runs_and_outputs.sql
-- Creates tables for pipeline run lifecycle tracking and output storage.
-- Introduced by Phase 2 Module F (Deliverer).
--
-- Tables: runs, run_selections, run_outputs
-- Depends on: 001_initial_schema.sql

PRAGMA foreign_keys = ON;

-- End-to-end generation run record. One row per pipeline invocation.
CREATE TABLE IF NOT EXISTS runs (
    run_id             TEXT PRIMARY KEY,
    application_id     TEXT NOT NULL REFERENCES applications(application_id),
    status             TEXT NOT NULL DEFAULT 'in_progress'
                           CHECK (status IN ('in_progress', 'success', 'failed', 'aborted')),
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    ended_at           TEXT,
    prompt_versions    TEXT NOT NULL DEFAULT '{}',
    model_versions     TEXT NOT NULL DEFAULT '{}',
    failure_reason     TEXT,
    hitl_overrides     TEXT NOT NULL DEFAULT '{}',
    timing_breakdown   TEXT NOT NULL DEFAULT '{}'
);

-- Atom selection decisions recorded per run.
CREATE TABLE IF NOT EXISTS run_selections (
    run_id           TEXT NOT NULL REFERENCES runs(run_id),
    atom_id          TEXT NOT NULL REFERENCES atoms(atom_id),
    rank_score       REAL NOT NULL CHECK (rank_score >= 0.0 AND rank_score <= 1.0),
    rank_position    INTEGER NOT NULL CHECK (rank_position >= 1),
    reason_codes     TEXT NOT NULL DEFAULT '[]',
    keywords_covered TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, atom_id)
);

-- Output artifact paths and serialized content produced by a run.
CREATE TABLE IF NOT EXISTS run_outputs (
    run_id                TEXT PRIMARY KEY REFERENCES runs(run_id),
    resume_pdf_path       TEXT,
    cover_letter_pdf_path TEXT,
    resume_json           TEXT,
    cover_letter_json     TEXT,
    lint_report_json      TEXT,
    delivery_directory    TEXT
);

CREATE INDEX IF NOT EXISTS idx_runs_application_id ON runs(application_id);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);
