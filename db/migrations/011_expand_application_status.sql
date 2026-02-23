-- 011_expand_application_status.sql
-- Expands the applications.status CHECK constraint to include 'interviewing'.
-- Creates the application_status_history table for tracking status transitions.
-- Prerequisite for Story 15.2 (update-status CLI). Originally specified by Story 13.1 / PRD DD-5.

-- SQLite does not support ALTER COLUMN, so we recreate the table with the expanded CHECK.

BEGIN;

CREATE TABLE IF NOT EXISTS applications_new (
    application_id    TEXT PRIMARY KEY,
    source            TEXT NOT NULL CHECK (source IN ('linkedin', 'manual')),
    source_url        TEXT NOT NULL,
    captured_at       TEXT NOT NULL,
    company           TEXT,
    job_title         TEXT,
    location          TEXT,
    description       TEXT,
    status            TEXT NOT NULL DEFAULT 'captured' CHECK (status IN ('captured', 'drafted', 'applied', 'interviewing', 'rejected', 'offer')),
    notes             TEXT NOT NULL DEFAULT '',
    linkedin_job_id   TEXT,
    work_arrangement  TEXT,
    employment_type   TEXT,
    seniority_level   TEXT
);

INSERT INTO applications_new
SELECT application_id, source, source_url, captured_at, company, job_title, location,
       description, status, notes, linkedin_job_id, work_arrangement, employment_type, seniority_level
FROM applications;

DROP TABLE applications;
ALTER TABLE applications_new RENAME TO applications;

CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);
CREATE INDEX IF NOT EXISTS idx_applications_linkedin_job_id ON applications(linkedin_job_id);

-- Status history table for tracking all transitions
CREATE TABLE IF NOT EXISTS application_status_history (
    history_id     TEXT PRIMARY KEY,
    application_id TEXT NOT NULL REFERENCES applications(application_id),
    old_status     TEXT NOT NULL,
    new_status     TEXT NOT NULL,
    changed_at     TEXT NOT NULL,
    changed_by     TEXT NOT NULL DEFAULT 'user',
    note           TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_status_history_app ON application_status_history(application_id);
CREATE INDEX IF NOT EXISTS idx_status_history_changed_at ON application_status_history(changed_at);

COMMIT;
