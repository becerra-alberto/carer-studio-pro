"""Canonical atom type taxonomy — single source of truth.

Referenced by: SQLite CHECK constraint, atomizer prompt, all validation logic.
"""

from enum import StrEnum


class AtomType(StrEnum):
    """The six atom types for structured career evidence."""

    ACHIEVEMENT = "achievement"
    PROJECT = "project"
    RESPONSIBILITY = "responsibility"
    LEADERSHIP = "leadership"
    SKILL_EVIDENCE = "skill_evidence"
    PROCESS_SYSTEM_DESIGN = "process_system_design"
