"""Atom operations module (Module K).

Provides functions for manual atom management: add, edit, retire,
and atom health reporting.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from pipeline.models.atom_type import AtomType

logger = logging.getLogger(__name__)


def add_atom(
    conn: sqlite3.Connection,
    atom_type: str,
    text: str,
    role_id: str | None = None,
    tags: str | None = None,
    context: str | None = None,
) -> str:
    """Create a new atom with manual_entry source and pending review status.

    Args:
        conn: Open SQLite connection.
        atom_type: Must be a valid AtomType enum value.
        text: Canonical text for the atom (must be non-empty).
        role_id: Optional role to associate the atom with.
        tags: Optional comma-separated tag string (stored as domain_tags).
        context: Optional context string added to evidence_refs entry.

    Returns:
        The atom_id (UUID) of the created atom.

    Raises:
        ValueError: If atom_type is invalid, text is empty, or role_id not found.
    """
    # Validate text
    if not text or not text.strip():
        raise ValueError("text_canonical cannot be empty")
    text = text.strip()

    # Validate atom_type
    valid_types = [t.value for t in AtomType]
    if atom_type not in valid_types:
        raise ValueError(
            f"Invalid atom_type '{atom_type}'. Valid types: {', '.join(valid_types)}"
        )

    # Validate role_id if provided
    if role_id is not None:
        row = conn.execute(
            "SELECT role_id FROM roles WHERE role_id = ?", (role_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Role not found: {role_id}")

    # Parse tags
    domain_tags: list[str] = []
    if tags:
        domain_tags = [t.strip() for t in tags.split(",") if t.strip()]

    # Build evidence_refs
    now = datetime.now(timezone.utc).isoformat()
    evidence_entry: dict[str, str] = {
        "source": "manual_entry",
        "added_at": now,
    }
    if context is not None:
        evidence_entry["context"] = context

    atom_id = str(uuid.uuid4())

    conn.execute(
        """
        INSERT INTO atoms
            (atom_id, role_id, atom_type, text_canonical, text_variants,
             metrics, domain_tags, tool_tags, seniority_signal, confidential,
             suggested_merge_target, strength_score, recency_score,
             evidence_refs, review_status, created_at, updated_at)
        VALUES (?, ?, ?, ?, '{}', NULL, ?, '[]', NULL, 0, NULL, NULL, NULL, ?, 'pending', ?, ?)
        """,
        (
            atom_id,
            role_id,
            atom_type,
            text,
            json.dumps(domain_tags),
            json.dumps([evidence_entry]),
            now,
            now,
        ),
    )
    conn.commit()
    return atom_id


def edit_atom(
    conn: sqlite3.Connection,
    atom_id: str,
    changes: dict[str, Any],
) -> bool:
    """Edit an existing atom's fields programmatically.

    Args:
        conn: Open SQLite connection.
        atom_id: UUID of the atom to edit.
        changes: Dict of field names to new values. Supported fields:
            text_canonical, atom_type, metrics, domain_tags, tool_tags.

    Returns:
        True if the atom was updated, False if no changes were made.

    Raises:
        ValueError: If atom_id not found or validation fails.
    """
    row = conn.execute(
        "SELECT atom_id, text_canonical FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Atom not found: {atom_id}")

    if not changes:
        return False

    valid_fields = {"text_canonical", "atom_type", "metrics", "domain_tags", "tool_tags"}
    for key in changes:
        if key not in valid_fields:
            raise ValueError(
                f"Invalid field: {key}. Valid fields: {', '.join(sorted(valid_fields))}"
            )

    # Validate atom_type if changed
    if "atom_type" in changes:
        valid_types = [t.value for t in AtomType]
        if changes["atom_type"] not in valid_types:
            raise ValueError(
                f"Invalid atom_type '{changes['atom_type']}'. "
                f"Valid types: {', '.join(valid_types)}"
            )

    # Validate text_canonical if changed
    if "text_canonical" in changes:
        new_text = changes["text_canonical"]
        if not new_text or not str(new_text).strip():
            raise ValueError("text_canonical cannot be empty")

    now = datetime.now(timezone.utc).isoformat()
    old_text = row[1]

    # Build SET clause
    set_parts: list[str] = []
    params: list[Any] = []
    for field_name, value in changes.items():
        if field_name in ("domain_tags", "tool_tags"):
            set_parts.append(f"{field_name} = ?")
            params.append(json.dumps(value))
        elif field_name == "metrics":
            set_parts.append(f"{field_name} = ?")
            params.append(json.dumps(value) if value is not None else None)
        else:
            set_parts.append(f"{field_name} = ?")
            params.append(value)

    set_parts.append("updated_at = ?")
    params.append(now)
    params.append(atom_id)

    conn.execute(
        f"UPDATE atoms SET {', '.join(set_parts)} WHERE atom_id = ?",
        params,
    )

    # If text_canonical changed, delete stale embedding
    if "text_canonical" in changes and changes["text_canonical"] != old_text:
        try:
            conn.execute(
                "DELETE FROM atom_embeddings WHERE atom_id = ?", (atom_id,)
            )
        except sqlite3.OperationalError:
            pass  # atom_embeddings table may not exist

    conn.commit()
    return True


def retire_atom(
    conn: sqlite3.Connection,
    atom_id: str,
    reason: str | None = None,
) -> None:
    """Retire an atom, excluding it from future retrieval.

    Args:
        conn: Open SQLite connection.
        atom_id: UUID of the atom to retire.
        reason: Optional human-readable retirement reason.

    Raises:
        ValueError: If atom_id not found.
    """
    row = conn.execute(
        "SELECT atom_id FROM atoms WHERE atom_id = ?", (atom_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"Atom not found: {atom_id}")

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """UPDATE atoms
        SET retirement_status = 'retired', retirement_reason = ?, updated_at = ?
        WHERE atom_id = ?""",
        (reason, now, atom_id),
    )
    conn.commit()


def atom_health_report(conn: sqlite3.Connection) -> dict[str, Any]:
    """Generate a health report for the atom database.

    Returns a dict with keys: last_created_at, last_updated_at, pending_count,
    unquantified_count, retired_count, zero_selection_count.
    """
    row = conn.execute(
        "SELECT MAX(created_at), MAX(updated_at) FROM atoms"
    ).fetchone()
    last_created_at = row[0]
    last_updated_at = row[1]

    pending_count = conn.execute(
        "SELECT COUNT(*) FROM atoms WHERE review_status = 'pending'"
    ).fetchone()[0]

    unquantified_count = conn.execute(
        "SELECT COUNT(*) FROM atoms WHERE review_status = 'accepted'"
        " AND (metrics IS NULL OR metrics = '' OR metrics = '{}')"
    ).fetchone()[0]

    # Retired count — handle missing retirement_status column gracefully
    try:
        retired_count = conn.execute(
            "SELECT COUNT(*) FROM atoms WHERE retirement_status = 'retired'"
        ).fetchone()[0]
    except sqlite3.OperationalError:
        retired_count = 0

    # Zero-selection count (accepted, non-retired atoms never selected)
    try:
        zero_selection_count = conn.execute(
            """
            SELECT COUNT(*) FROM atoms a
            LEFT JOIN run_selections rs ON a.atom_id = rs.atom_id
            WHERE a.review_status = 'accepted'
              AND (a.retirement_status IS NULL)
              AND rs.atom_id IS NULL
            """
        ).fetchone()[0]
    except sqlite3.OperationalError:
        zero_selection_count = conn.execute(
            """
            SELECT COUNT(*) FROM atoms a
            LEFT JOIN run_selections rs ON a.atom_id = rs.atom_id
            WHERE a.review_status = 'accepted'
              AND rs.atom_id IS NULL
            """
        ).fetchone()[0]

    return {
        "last_created_at": last_created_at,
        "last_updated_at": last_updated_at,
        "pending_count": pending_count,
        "unquantified_count": unquantified_count,
        "retired_count": retired_count,
        "zero_selection_count": zero_selection_count,
    }
