-- 011_atom_retirement.sql
-- Adds retirement_status and retirement_reason columns to atoms table.
-- Required by Story 14.4 (warm embedding index retirement-aware staleness).
-- Full retirement workflow implemented in Story 13.2.

ALTER TABLE atoms ADD COLUMN retirement_status TEXT CHECK (retirement_status IN ('retired'));
ALTER TABLE atoms ADD COLUMN retirement_reason TEXT;
