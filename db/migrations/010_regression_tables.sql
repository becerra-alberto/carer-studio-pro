-- 010_regression_tables.sql
-- Regression harness persistence: run-level metadata and per-fixture results.
-- Tables: regression_runs, regression_fixture_results
-- Depends on: 009_background_tasks.sql (sequence only, no FK dependency)

PRAGMA foreign_keys = ON;

-- One row per regression run invocation.
CREATE TABLE IF NOT EXISTS regression_runs (
    regression_run_id  TEXT PRIMARY KEY,
    started_at         TEXT NOT NULL,
    ended_at           TEXT,
    prompt_versions    TEXT NOT NULL DEFAULT '{}',
    fixture_names      TEXT NOT NULL DEFAULT '[]',
    overall_status     TEXT NOT NULL CHECK (overall_status IN ('pass', 'warn', 'fail')),
    report_json        TEXT,
    mode               TEXT NOT NULL CHECK (mode IN ('mock', 'live'))
);

-- One row per fixture per regression run.
CREATE TABLE IF NOT EXISTS regression_fixture_results (
    regression_run_id      TEXT NOT NULL REFERENCES regression_runs(regression_run_id),
    fixture_name           TEXT NOT NULL,
    analysis_status        TEXT NOT NULL CHECK (analysis_status IN ('pass', 'warn', 'fail')),
    selection_status       TEXT NOT NULL CHECK (selection_status IN ('pass', 'warn', 'fail')),
    lint_status            TEXT NOT NULL CHECK (lint_status IN ('pass', 'warn', 'fail')),
    overall_status         TEXT NOT NULL CHECK (overall_status IN ('pass', 'warn', 'fail')),
    analysis_diffs         TEXT,
    selection_diffs        TEXT,
    lint_scores            TEXT,
    lint_threshold_results TEXT,
    PRIMARY KEY (regression_run_id, fixture_name)
);
