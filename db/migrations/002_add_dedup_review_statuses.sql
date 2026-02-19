-- 002_add_dedup_review_statuses.sql
-- Adds 'duplicate' and 'near_duplicate' to atoms.review_status CHECK constraint.
-- SQLite requires table recreation to modify CHECK constraints.

PRAGMA foreign_keys = OFF;

CREATE TABLE atoms_new (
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
    review_status          TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending', 'accepted', 'rejected', 'merged', 'duplicate', 'near_duplicate')),
    created_at             TEXT NOT NULL,
    updated_at             TEXT NOT NULL
);

INSERT INTO atoms_new SELECT * FROM atoms;

DROP TABLE atoms;

ALTER TABLE atoms_new RENAME TO atoms;

-- Recreate indexes
CREATE INDEX IF NOT EXISTS idx_atoms_atom_type ON atoms(atom_type);

PRAGMA foreign_keys = ON;
