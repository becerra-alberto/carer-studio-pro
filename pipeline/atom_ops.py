"""Atom CRUD operations for manual entry and future programmatic use."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from pipeline.models.atom_type import AtomType


def add_atom(
    conn: sqlite3.Connection,
    atom_type: str,
    text: str,
    role_id: str | None = None,
    tags: str | None = None,
) -> str:
    """Insert a manually-entered atom into the atoms table.

    Args:
        conn: Open SQLite connection with migrations applied.
        atom_type: One of the six valid AtomType values.
        text: The canonical text for the atom (must be non-empty).
        role_id: Optional UUID of an existing role in the roles table.
        tags: Optional comma-separated tag string (stored in domain_tags).

    Returns:
        The new atom_id (UUID string).

    Raises:
        ValueError: If atom_type is invalid, text is empty/whitespace, or
                     role_id doesn't exist in the roles table.
    """
    # Validate text
    if not text or not text.strip():
        raise ValueError("text_canonical cannot be empty")

    # Validate atom_type
    valid_types = [t.value for t in AtomType]
    if atom_type not in valid_types:
        raise ValueError(
            f"Invalid atom_type '{atom_type}'. Valid types: {', '.join(valid_types)}"
        )

    # Validate role_id if provided
    if role_id is not None:
        row = conn.execute(
            "SELECT 1 FROM roles WHERE role_id = ?", (role_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Role not found: {role_id}")

    # Parse tags into domain_tags
    if tags:
        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        domain_tags = json.dumps(tag_list)
    else:
        domain_tags = "[]"

    now = datetime.now(timezone.utc).isoformat()
    atom_id = str(uuid.uuid4())
    evidence_refs = json.dumps([{"source": "manual_entry", "added_at": now}])

    conn.execute(
        """
        INSERT INTO atoms (
            atom_id, role_id, atom_type, text_canonical, text_variants,
            metrics, domain_tags, tool_tags, seniority_signal, confidential,
            suggested_merge_target, strength_score, recency_score,
            evidence_refs, review_status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, '{}', NULL, ?, '[]', NULL, 0, NULL, NULL, NULL, ?, 'pending', ?, ?)
        """,
        (atom_id, role_id, atom_type, text, domain_tags, evidence_refs, now, now),
    )
    conn.commit()

    return atom_id
