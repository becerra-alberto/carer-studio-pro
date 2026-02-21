-- 003_add_job_metadata_columns.sql
-- Adds enhanced job metadata columns to the applications table:
-- linkedin_job_id, work_arrangement, employment_type, seniority_level.
-- Also renames role_title -> job_title and jd_text -> description for consistency
-- with the Chrome extension payload format.

-- SQLite doesn't support RENAME COLUMN before 3.25.0 (2018), but macOS ships
-- with a recent enough version. However, to safely handle the rename + add columns,
-- we recreate the table.

PRAGMA foreign_keys = OFF;

CREATE TABLE IF NOT EXISTS applications_new (
    application_id    TEXT PRIMARY KEY,
    source            TEXT NOT NULL CHECK (source IN ('linkedin', 'manual')),
    source_url        TEXT NOT NULL,
    captured_at       TEXT NOT NULL,
    company           TEXT NOT NULL,
    job_title         TEXT NOT NULL,
    location          TEXT NOT NULL DEFAULT '',
    description       TEXT NOT NULL,
    linkedin_job_id   TEXT,
    work_arrangement  TEXT CHECK (work_arrangement IN ('Remote', 'On-site', 'Hybrid') OR work_arrangement IS NULL),
    employment_type   TEXT CHECK (employment_type IN ('Full-time', 'Part-time', 'Contract', 'Temporary', 'Internship', 'Volunteer', 'Other') OR employment_type IS NULL),
    seniority_level   TEXT CHECK (seniority_level IN ('Internship', 'Entry level', 'Associate', 'Mid-Senior level', 'Director', 'Executive') OR seniority_level IS NULL),
    status            TEXT NOT NULL DEFAULT 'captured' CHECK (status IN ('captured', 'drafted', 'applied', 'rejected', 'offer')),
    notes             TEXT NOT NULL DEFAULT ''
);

INSERT INTO applications_new (application_id, source, source_url, captured_at, company, job_title, location, description, status, notes)
SELECT application_id, source, source_url, captured_at, company, role_title, location, jd_text, status, notes
FROM applications;

DROP TABLE applications;

ALTER TABLE applications_new RENAME TO applications;

CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);
CREATE INDEX IF NOT EXISTS idx_applications_linkedin_job_id ON applications(linkedin_job_id);

PRAGMA foreign_keys = ON;
