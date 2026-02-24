-- 011_expand_application_status.sql
-- Expands the applications.status CHECK constraint to include 'interviewing'.
-- Creates the application_status_history table for tracking status transitions.
--
-- Uses CREATE-INSERT-DROP-RENAME pattern because SQLite cannot ALTER CHECK constraints.
-- PRAGMA foreign_keys = OFF is required because other tables (application_analysis, runs)
-- reference applications(application_id) via foreign keys.
-- Prerequisite for Story 15.2 (update-status CLI). Originally specified by Story 13.1 / PRD DD-5.

PRAGMA foreign_keys = OFF;

-- 1. Create new applications table with expanded status CHECK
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

-- 2. Copy all existing rows
INSERT INTO applications_new (
    application_id, source, source_url, captured_at, company, job_title, location,
    description, status, notes, linkedin_job_id, work_arrangement, employment_type,
    seniority_level
)
SELECT
    application_id, source, source_url, captured_at, company, job_title, location,
    description, status, notes, linkedin_job_id, work_arrangement, employment_type,
    seniority_level
FROM applications;

-- 3. Drop old table and rename new one
DROP TABLE applications;
ALTER TABLE applications_new RENAME TO applications;

-- 4. Recreate indexes lost during table swap
CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);
CREATE INDEX IF NOT EXISTS idx_applications_linkedin_job_id ON applications(linkedin_job_id);

-- 5. Create application_status_history table
CREATE TABLE IF NOT EXISTS application_status_history (
    history_id      TEXT PRIMARY KEY,
    application_id  TEXT NOT NULL REFERENCES applications(application_id),
    old_status      TEXT NOT NULL,
    new_status      TEXT NOT NULL,
    changed_at      TEXT NOT NULL,
    changed_by      TEXT NOT NULL DEFAULT 'user',
    note            TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_status_history_app_id ON application_status_history(application_id);
CREATE INDEX IF NOT EXISTS idx_status_history_changed_at ON application_status_history(changed_at);

-- 6. Re-enable foreign keys
PRAGMA foreign_keys = ON;
