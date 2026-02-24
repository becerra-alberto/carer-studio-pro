-- 014_application_feedback.sql
-- Creates the application_feedback table for recording recruiter/interviewer feedback
-- on status transitions.
--
-- Implements FR-18: Application Outcome Recording + Feedback Capture.
-- This table was originally planned for 013_cache_and_feedback.sql (Story 13.3)
-- but was not created there. Story 17.1 introduces this prerequisite.

CREATE TABLE IF NOT EXISTS application_feedback (
    feedback_id     TEXT PRIMARY KEY,
    application_id  TEXT NOT NULL REFERENCES applications(application_id),
    feedback_text   TEXT NOT NULL,
    feedback_source TEXT NOT NULL DEFAULT 'other'
                        CHECK (feedback_source IN (
                            'recruiter', 'interviewer', 'rejection_email',
                            'self_assessment', 'other')),
    recorded_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_feedback_application_id ON application_feedback(application_id);
