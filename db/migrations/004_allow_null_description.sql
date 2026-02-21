-- Migration 004: Allow NULL description in applications table.
--
-- Background tabs on LinkedIn's direct job URL layout may not have their
-- description section rendered yet when the extension captures the job.
-- Title, company, and work arrangement are always available; description
-- is populated later if the user views the tab or the page fully renders.
--
-- SQLite does not support DROP NOT NULL via ALTER TABLE, so we rebuild
-- the table using the same rename pattern as migration 003.

BEGIN;

CREATE TABLE IF NOT EXISTS applications_new (
    application_id    TEXT PRIMARY KEY,
    source            TEXT NOT NULL CHECK (source IN ('linkedin', 'manual')),
    source_url        TEXT NOT NULL,
    captured_at       TEXT NOT NULL,
    company           TEXT,
    job_title         TEXT,
    location          TEXT,
    description       TEXT,          -- nullable: may be absent for background tabs
    status            TEXT NOT NULL DEFAULT 'new',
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

COMMIT;
