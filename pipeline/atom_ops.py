"""Atom operations module — editing and management of individual atoms.

Provides edit_atom() for $EDITOR-based editing of atom fields, with
validation, DB persistence, and embedding staleness handling.
"""

from __future__ import annotations

import datetime
import json
import os
import sqlite3
import subprocess
import tempfile

from pipeline.models.atom_type import AtomType

_EDITABLE_FIELDS = ("text_canonical", "atom_type", "metrics", "domain_tags", "tool_tags")

_VALID_ATOM_TYPES = {member.value for member in AtomType}


def edit_atom(conn: sqlite3.Connection, atom_id: str) -> None:
    """Open an atom's editable fields in $EDITOR for interactive editing.

    Loads the atom from DB, writes editable fields to a temp JSON file,
    opens $EDITOR, and on save validates + persists the changes. If
    text_canonical changes, the atom_embeddings row (if any) is deleted
    to flag the embedding as stale.

    Args:
        conn: SQLite connection.
        atom_id: UUID of the atom to edit.

    Raises:
        ValueError: If the atom is not found.
    """
    row = conn.execute(
        "SELECT text_canonical, atom_type, metrics, domain_tags, tool_tags "
        "FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()

    if row is None:
        raise ValueError(f"Atom not found: {atom_id}")

    text_canonical, atom_type, metrics_raw, domain_tags_raw, tool_tags_raw = row

    # Parse JSON columns
    metrics = json.loads(metrics_raw) if metrics_raw else None
    domain_tags = json.loads(domain_tags_raw) if domain_tags_raw else []
    tool_tags = json.loads(tool_tags_raw) if tool_tags_raw else []

    editable = {
        "text_canonical": text_canonical,
        "atom_type": atom_type,
        "metrics": metrics,
        "domain_tags": domain_tags,
        "tool_tags": tool_tags,
    }

    # Write to temp file
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, encoding="utf-8"
    ) as tmp:
        json.dump(editable, tmp, indent=2)
        tmp.write("\n")
        tmp_path = tmp.name

    try:
        # Record mtime before opening editor
        mtime_before = os.path.getmtime(tmp_path)

        editor = os.environ.get("EDITOR", "vi")
        subprocess.run([editor, tmp_path], check=False)

        # Check if file was modified
        mtime_after = os.path.getmtime(tmp_path)
        if mtime_after == mtime_before:
            return  # No-op: file unchanged

        # Read and parse the edited file
        with open(tmp_path, encoding="utf-8") as f:
            content = f.read().strip()

        if not content:
            return  # No-op: empty file

        try:
            edited = json.loads(content)
        except json.JSONDecodeError as exc:
            print(f"Error: Invalid JSON: {exc}")
            return

        # Validate
        errors = _validate_edit(edited)
        if errors:
            for err in errors:
                print(f"Error: {err}")
            return

        # Determine if text_canonical changed
        old_text = text_canonical
        new_text = edited["text_canonical"]
        text_changed = old_text != new_text

        # Update DB
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute(
            "UPDATE atoms SET "
            "text_canonical = ?, atom_type = ?, metrics = ?, "
            "domain_tags = ?, tool_tags = ?, updated_at = ? "
            "WHERE atom_id = ?",
            (
                edited["text_canonical"],
                edited["atom_type"],
                json.dumps(edited["metrics"]) if edited["metrics"] is not None else None,
                json.dumps(edited["domain_tags"]),
                json.dumps(edited["tool_tags"]),
                now,
                atom_id,
            ),
        )
        conn.commit()

        # Handle embedding staleness
        if text_changed:
            _delete_embedding(conn, atom_id)

    finally:
        # Clean up temp file
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _validate_edit(edited: dict) -> list[str]:
    """Validate the edited atom fields. Returns a list of error messages."""
    errors: list[str] = []

    # text_canonical: non-empty string
    tc = edited.get("text_canonical")
    if not isinstance(tc, str) or not tc.strip():
        errors.append("text_canonical must be a non-empty string.")

    # atom_type: valid enum value
    at = edited.get("atom_type")
    if at not in _VALID_ATOM_TYPES:
        valid_list = ", ".join(sorted(_VALID_ATOM_TYPES))
        errors.append(f"Invalid atom_type: {at!r}. Valid types: {valid_list}")

    # metrics: null or dict
    m = edited.get("metrics")
    if m is not None and not isinstance(m, dict):
        errors.append("metrics must be null or a JSON object.")

    # domain_tags: list of strings
    dt = edited.get("domain_tags")
    if not isinstance(dt, list) or not all(isinstance(t, str) for t in dt):
        errors.append("domain_tags must be a JSON array of strings.")

    # tool_tags: list of strings
    tt = edited.get("tool_tags")
    if not isinstance(tt, list) or not all(isinstance(t, str) for t in tt):
        errors.append("tool_tags must be a JSON array of strings.")

    return errors


def _delete_embedding(conn: sqlite3.Connection, atom_id: str) -> None:
    """Delete the atom's embedding row if the table exists. Best-effort."""
    try:
        conn.execute("DELETE FROM atom_embeddings WHERE atom_id = ?", (atom_id,))
        conn.commit()
    except sqlite3.OperationalError:
        # Table may not exist — silently skip
        pass
