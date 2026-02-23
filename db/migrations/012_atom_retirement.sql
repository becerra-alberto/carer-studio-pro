-- 012_atom_retirement.sql
-- Adds retirement columns to the atoms table.
-- Allows atoms to be marked as retired with a reason, so they are
-- excluded from active selection while preserved for audit.
-- Depends on: 001_initial_schema.sql

ALTER TABLE atoms ADD COLUMN retirement_status TEXT DEFAULT NULL
    CHECK (retirement_status IS NULL OR retirement_status IN ('retired', 'candidate'));

ALTER TABLE atoms ADD COLUMN retirement_reason TEXT DEFAULT NULL;
