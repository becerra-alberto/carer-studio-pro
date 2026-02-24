-- 015_enrichment_and_scores.sql
-- Creates enriched_atoms and atom_scores tables for Phase 4.5 Atom Scoring & Enrichment.
--
-- enriched_atoms: one record per (atom_id, enrichment_version) — full enrichment history.
-- atom_scores:    one record per (atom_id, scorer_version)    — baseline quality scores.
--
-- Both tables reference atoms(atom_id) as FK. No cascading deletes — retired atom
-- enrichments and scores remain for audit.

CREATE TABLE IF NOT EXISTS enriched_atoms (
    enrichment_id           TEXT PRIMARY KEY,
    atom_id                 TEXT NOT NULL REFERENCES atoms(atom_id),
    enriched_text           TEXT NOT NULL,
    enrichment_version      TEXT NOT NULL,
    provider_name           TEXT NOT NULL,
    model_id                TEXT NOT NULL,
    score_technical_depth   REAL NOT NULL DEFAULT 0.0,
    score_commercial_relevance REAL NOT NULL DEFAULT 0.0,
    score_seniority_signal  REAL NOT NULL DEFAULT 0.0,
    score_evidence_quality  REAL NOT NULL DEFAULT 0.0,
    score_clarity           REAL NOT NULL DEFAULT 0.0,
    score_overall           REAL NOT NULL DEFAULT 0.0,
    gap_labels              TEXT NOT NULL DEFAULT '[]',
    transformations_applied TEXT NOT NULL DEFAULT '[]',
    support_flags           TEXT NOT NULL DEFAULT '[]',
    metric_placeholders     TEXT NOT NULL DEFAULT '[]',
    review_verdict          TEXT NOT NULL DEFAULT 'pending_review'
                                CHECK (review_verdict IN (
                                    'pending_review', 'passed', 'flagged',
                                    'accepted', 'reverted')),
    review_reasons          TEXT NOT NULL DEFAULT '[]',
    reviewer_provider       TEXT,
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL,
    UNIQUE (atom_id, enrichment_version)
);

CREATE INDEX IF NOT EXISTS idx_enriched_atoms_atom_id ON enriched_atoms(atom_id);
CREATE INDEX IF NOT EXISTS idx_enriched_atoms_review_verdict ON enriched_atoms(review_verdict);

CREATE TABLE IF NOT EXISTS atom_scores (
    score_id            TEXT PRIMARY KEY,
    atom_id             TEXT NOT NULL REFERENCES atoms(atom_id),
    scorer_version      TEXT NOT NULL,
    provider_name       TEXT NOT NULL,
    model_id            TEXT NOT NULL,
    technical_depth     REAL NOT NULL DEFAULT 0.0,
    commercial_relevance REAL NOT NULL DEFAULT 0.0,
    seniority_signal    REAL NOT NULL DEFAULT 0.0,
    evidence_quality    REAL NOT NULL DEFAULT 0.0,
    clarity             REAL NOT NULL DEFAULT 0.0,
    overall             REAL NOT NULL DEFAULT 0.0,
    gap_labels          TEXT NOT NULL DEFAULT '[]',
    rationale           TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    UNIQUE (atom_id, scorer_version)
);

CREATE INDEX IF NOT EXISTS idx_atom_scores_atom_id ON atom_scores(atom_id);
