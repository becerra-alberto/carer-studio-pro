-- 011_atom_retirement.sql
-- Adds retirement columns to the atoms table.
-- Retirement is orthogonal to review_status: an accepted atom can be retired.
-- Retired atoms are excluded from retrieval but their provenance is preserved.
--
-- Depends on: 001_initial_schema.sql (atoms table)

ALTER TABLE atoms ADD COLUMN retirement_status TEXT
    CHECK (retirement_status IS NULL OR retirement_status = 'retired');

ALTER TABLE atoms ADD COLUMN retirement_reason TEXT;
