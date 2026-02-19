-- 001_initial_schema.sql
-- Creates the foundational Phase 1 tables for the Job Application Asset Pipeline.
-- Tables: artifacts, segments, roles, atoms, atom_sources, applications, failed_atomization

PRAGMA foreign_keys = ON;

-- Career documents ingested into the pipeline
CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id   TEXT PRIMARY KEY,
    artifact_type TEXT NOT NULL CHECK (artifact_type IN ('resume', 'cover_letter', 'perf_review', 'other')),
    source_path   TEXT NOT NULL,
    imported_at   TEXT NOT NULL,
    text_raw      TEXT NOT NULL,
    text_clean    TEXT NOT NULL,
    parse_meta    TEXT NOT NULL DEFAULT '{}',
    file_hash     TEXT NOT NULL,
    notes         TEXT NOT NULL DEFAULT ''
);

-- Deterministic text segments extracted from artifacts
CREATE TABLE IF NOT EXISTS segments (
    segment_id             TEXT PRIMARY KEY,
    artifact_id            TEXT NOT NULL REFERENCES artifacts(artifact_id),
    segment_text           TEXT NOT NULL,
    segment_type           TEXT NOT NULL CHECK (segment_type IN ('bullet', 'paragraph', 'header', 'contact_block', 'signature', 'boilerplate_candidate')),
    boilerplate_status     TEXT NOT NULL DEFAULT 'unclassified' CHECK (boilerplate_status IN ('unique_claim', 'boilerplate_reusable', 'boilerplate_generic', 'unclassified')),
    boilerplate_reclassified INTEGER NOT NULL DEFAULT 0,
    start_offset           INTEGER NOT NULL,
    end_offset             INTEGER NOT NULL,
    similarity_group_id    TEXT,
    quality_score          REAL
);

-- Company/title/date records for atom association
CREATE TABLE IF NOT EXISTS roles (
    role_id      TEXT PRIMARY KEY,
    company      TEXT NOT NULL,
    title        TEXT NOT NULL,
    start_date   TEXT,
    end_date     TEXT,
    location     TEXT,
    domain_tags  TEXT NOT NULL DEFAULT '[]',
    tool_tags    TEXT NOT NULL DEFAULT '[]'
);

-- Structured career claims extracted from segments via LLM
CREATE TABLE IF NOT EXISTS atoms (
    atom_id                TEXT PRIMARY KEY,
    role_id                TEXT REFERENCES roles(role_id),
    atom_type              TEXT NOT NULL CHECK (atom_type IN ('achievement', 'project', 'responsibility', 'leadership', 'skill_evidence', 'process_system_design')),
    text_canonical         TEXT NOT NULL,
    text_variants          TEXT NOT NULL DEFAULT '{}',
    metrics                TEXT,
    domain_tags            TEXT NOT NULL DEFAULT '[]',
    tool_tags              TEXT NOT NULL DEFAULT '[]',
    seniority_signal       REAL,
    confidential           INTEGER NOT NULL DEFAULT 0,
    suggested_merge_target TEXT,
    strength_score         REAL,
    recency_score          REAL,
    evidence_refs          TEXT NOT NULL DEFAULT '[]',
    review_status          TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending', 'accepted', 'rejected', 'merged')),
    created_at             TEXT NOT NULL,
    updated_at             TEXT NOT NULL
);

-- Join table linking atoms to their source segments with verbatim quotes
CREATE TABLE IF NOT EXISTS atom_sources (
    atom_id      TEXT NOT NULL REFERENCES atoms(atom_id),
    segment_id   TEXT NOT NULL REFERENCES segments(segment_id),
    artifact_id  TEXT NOT NULL REFERENCES artifacts(artifact_id),
    start_offset INTEGER NOT NULL,
    end_offset   INTEGER NOT NULL,
    quote        TEXT NOT NULL,
    PRIMARY KEY (atom_id, segment_id)
);

-- Captured job descriptions from the Chrome extension
CREATE TABLE IF NOT EXISTS applications (
    application_id TEXT PRIMARY KEY,
    source         TEXT NOT NULL CHECK (source IN ('linkedin', 'manual')),
    source_url     TEXT NOT NULL,
    captured_at    TEXT NOT NULL,
    company        TEXT NOT NULL,
    role_title     TEXT NOT NULL,
    location       TEXT NOT NULL DEFAULT '',
    jd_text        TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'captured' CHECK (status IN ('captured', 'drafted', 'applied', 'rejected', 'offer')),
    notes          TEXT NOT NULL DEFAULT ''
);

-- Quarantined LLM outputs that failed schema validation
CREATE TABLE IF NOT EXISTS failed_atomization (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    segment_id    TEXT NOT NULL REFERENCES segments(segment_id),
    artifact_id   TEXT NOT NULL REFERENCES artifacts(artifact_id),
    prompt_file   TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    raw_output    TEXT NOT NULL,
    schema_error  TEXT NOT NULL,
    failed_at     TEXT NOT NULL
);

-- Indexes on frequently queried columns
CREATE INDEX IF NOT EXISTS idx_artifacts_file_hash ON artifacts(file_hash);
CREATE INDEX IF NOT EXISTS idx_atoms_atom_type ON atoms(atom_type);
CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);
CREATE INDEX IF NOT EXISTS idx_atom_sources_atom_id ON atom_sources(atom_id);
