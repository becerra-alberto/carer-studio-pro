-- 005_phase2_tables.sql
-- Creates Phase 2 tables required for the generation pipeline:
--   application_analysis: structured JD analysis produced by Module C (JD Analyzer)
--
-- Depends on: 001_initial_schema.sql, 003_add_job_metadata_columns.sql,
--             004_allow_null_description.sql

PRAGMA foreign_keys = ON;

-- Structured analysis of a job description produced by the JD analyzer LLM.
-- One record per application. Status starts as 'draft' until HITL confirmation.
CREATE TABLE IF NOT EXISTS application_analysis (
    application_id   TEXT PRIMARY KEY REFERENCES applications(application_id),
    role_archetype   TEXT NOT NULL CHECK (role_archetype IN (
                         'engineering', 'product', 'data', 'design',
                         'operations', 'leadership', 'other')),
    seniority_level  TEXT NOT NULL CHECK (seniority_level IN (
                         'junior', 'mid', 'senior', 'staff', 'principal',
                         'lead', 'manager', 'director', 'vp', 'exec')),
    status           TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'confirmed')),
    rubric           TEXT NOT NULL,  -- JSON object: {keyword_coverage, domain_fit, impact, leadership}
    must_haves       TEXT NOT NULL,  -- JSON array of required qualification strings
    nice_to_haves    TEXT NOT NULL DEFAULT '[]',  -- JSON array of optional qualifications
    keywords         TEXT NOT NULL,  -- JSON array of retrieval keywords
    company_context  TEXT NOT NULL DEFAULT '',
    role_summary     TEXT NOT NULL DEFAULT '',
    analysis_version TEXT NOT NULL,  -- SHA-256 hex of "{prompt_hash}:{model_identifier}"
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_application_analysis_status ON application_analysis(status);
