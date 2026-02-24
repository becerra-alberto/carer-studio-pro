-- 012_atom_retirement.sql
-- Adds retirement columns to atoms table and index on run_selections(atom_id).
--
-- retirement_status: NULL = active (default), 'retired' or 'candidate' = excluded from retrieval.
-- retirement_reason: Optional human-readable reason for retirement.
-- idx_run_selections_atom_id: Supports atom-usage analytics (Module J, PRD DD-6).
--
-- Depends on: 001_initial_schema.sql (atoms), 006_runs_pipeline.sql (run_selections)

ALTER TABLE atoms ADD COLUMN retirement_status TEXT DEFAULT NULL
    CHECK (retirement_status IS NULL OR retirement_status IN ('retired', 'candidate'));

ALTER TABLE atoms ADD COLUMN retirement_reason TEXT DEFAULT NULL;

CREATE INDEX IF NOT EXISTS idx_run_selections_atom_id ON run_selections(atom_id);
