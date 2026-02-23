"""Interactive HITL atom review CLI.

Presents pending atoms one at a time for human review. Supports accept, edit,
reject, confidential, merge, and skip actions. Progress persists after every
action so sessions can be resumed.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from typing import Any, TextIO


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

_REVIEW_META_TABLE = """
CREATE TABLE IF NOT EXISTS _review_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
)
"""


def _ensure_review_meta(conn: sqlite3.Connection) -> None:
    conn.execute(_REVIEW_META_TABLE)
    conn.commit()


def _get_last_reviewed_id(conn: sqlite3.Connection) -> str | None:
    row = conn.execute(
        "SELECT value FROM _review_meta WHERE key = 'last_reviewed_atom_id'"
    ).fetchone()
    return row[0] if row else None


def _set_last_reviewed_id(conn: sqlite3.Connection, atom_id: str) -> None:
    conn.execute(
        """INSERT INTO _review_meta (key, value) VALUES ('last_reviewed_atom_id', ?)
           ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
        (atom_id,),
    )
    conn.commit()


def _fetch_pending_atoms(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Fetch atoms needing review (pending + near_duplicate), ordered by rowid.

    Near-duplicate atoms have suggested_merge_target set and are offered the
    merge action during review.
    """
    rows = conn.execute(
        """SELECT atom_id, atom_type, text_canonical, domain_tags, tool_tags,
                  strength_score, evidence_refs, review_status, confidential,
                  suggested_merge_target
           FROM atoms
           WHERE review_status IN ('pending', 'near_duplicate')
           ORDER BY rowid"""
    ).fetchall()
    columns = [
        "atom_id", "atom_type", "text_canonical", "domain_tags", "tool_tags",
        "strength_score", "evidence_refs", "review_status", "confidential",
        "suggested_merge_target",
    ]
    return [dict(zip(columns, row)) for row in rows]


def _fetch_source_info(conn: sqlite3.Connection, atom_id: str) -> list[dict[str, Any]]:
    """Fetch source segment and artifact info for an atom."""
    rows = conn.execute(
        """SELECT s.segment_text, a.source_path,
                  asrc.start_offset, asrc.end_offset, asrc.quote
           FROM atom_sources asrc
           JOIN segments s ON asrc.segment_id = s.segment_id
           JOIN artifacts a ON asrc.artifact_id = a.artifact_id
           WHERE asrc.atom_id = ?""",
        (atom_id,),
    ).fetchall()
    columns = ["segment_text", "source_path", "start_offset", "end_offset", "quote"]
    return [dict(zip(columns, row)) for row in rows]


def _fetch_atom_by_id(conn: sqlite3.Connection, atom_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """SELECT atom_id, atom_type, text_canonical, domain_tags, tool_tags,
                  strength_score, evidence_refs, review_status, confidential,
                  suggested_merge_target
           FROM atoms WHERE atom_id = ?""",
        (atom_id,),
    ).fetchone()
    if not row:
        return None
    columns = [
        "atom_id", "atom_type", "text_canonical", "domain_tags", "tool_tags",
        "strength_score", "evidence_refs", "review_status", "confidential",
        "suggested_merge_target",
    ]
    return dict(zip(columns, row))


# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------

def _parse_json_field(value: str | None) -> Any:
    if value is None:
        return []
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return value


def format_atom_display(
    atom: dict[str, Any],
    sources: list[dict[str, Any]],
    merge_target: dict[str, Any] | None = None,
) -> str:
    """Format a single atom for terminal display."""
    lines: list[str] = []
    lines.append("=" * 60)
    lines.append(f"Atom: {atom['atom_id']}")
    lines.append(f"Type: {atom['atom_type']}")
    lines.append(f"Status: {atom['review_status']}")
    lines.append("-" * 60)
    lines.append(f"Text: {atom['text_canonical']}")
    lines.append(f"Strength: {atom['strength_score']}")

    domain_tags = _parse_json_field(atom.get("domain_tags"))
    tool_tags = _parse_json_field(atom.get("tool_tags"))
    lines.append(f"Domain tags: {domain_tags}")
    lines.append(f"Tool tags: {tool_tags}")

    if sources:
        lines.append("-" * 60)
        lines.append("Source(s):")
        for src in sources:
            import os
            filename = os.path.basename(src["source_path"])
            lines.append(f"  File: {filename}")
            lines.append(f"  Offsets: {src['start_offset']}-{src['end_offset']}")
            lines.append(f"  Segment: {src['segment_text']}")

    if merge_target:
        lines.append("-" * 60)
        lines.append("Suggested merge target:")
        lines.append(f"  ID: {merge_target['atom_id']}")
        lines.append(f"  Text: {merge_target['text_canonical']}")

    lines.append("=" * 60)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def action_accept(conn: sqlite3.Connection, atom_id: str) -> None:
    conn.execute(
        "UPDATE atoms SET review_status = 'accepted', updated_at = ? WHERE atom_id = ?",
        (_now_iso(), atom_id),
    )
    conn.commit()


def action_edit(conn: sqlite3.Connection, atom_id: str, new_text: str) -> None:
    conn.execute(
        "UPDATE atoms SET text_canonical = ?, review_status = 'accepted', updated_at = ? WHERE atom_id = ?",
        (new_text, _now_iso(), atom_id),
    )
    conn.commit()


def action_reject(conn: sqlite3.Connection, atom_id: str) -> None:
    conn.execute(
        "UPDATE atoms SET review_status = 'rejected', updated_at = ? WHERE atom_id = ?",
        (_now_iso(), atom_id),
    )
    conn.commit()


def action_confidential(conn: sqlite3.Connection, atom_id: str) -> None:
    conn.execute(
        "UPDATE atoms SET review_status = 'accepted', confidential = 1, updated_at = ? WHERE atom_id = ?",
        (_now_iso(), atom_id),
    )
    conn.commit()


def action_merge(
    conn: sqlite3.Connection,
    canonical_id: str,
    rejected_id: str,
) -> None:
    """Merge two near-duplicate atoms. The canonical atom absorbs evidence_refs from both."""
    # Fetch both atoms' evidence_refs
    row_c = conn.execute(
        "SELECT evidence_refs FROM atoms WHERE atom_id = ?", (canonical_id,)
    ).fetchone()
    row_r = conn.execute(
        "SELECT evidence_refs FROM atoms WHERE atom_id = ?", (rejected_id,)
    ).fetchone()

    refs_c = json.loads(row_c[0]) if row_c and row_c[0] else []
    refs_r = json.loads(row_r[0]) if row_r and row_r[0] else []

    # Union evidence_refs (deduplicate by segment_id)
    seen = set()
    merged: list[dict] = []
    for ref in refs_c + refs_r:
        key = ref.get("segment_id", id(ref))
        if key not in seen:
            seen.add(key)
            merged.append(ref)

    now = _now_iso()
    conn.execute(
        "UPDATE atoms SET evidence_refs = ?, review_status = 'accepted', updated_at = ? WHERE atom_id = ?",
        (json.dumps(merged), now, canonical_id),
    )
    conn.execute(
        "UPDATE atoms SET review_status = 'rejected', updated_at = ? WHERE atom_id = ?",
        (now, rejected_id),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Main review loop
# ---------------------------------------------------------------------------

def run_review(
    conn: sqlite3.Connection,
    *,
    input_fn: TextIO | None = None,
    output_fn: TextIO | None = None,
) -> None:
    """Run the interactive review loop.

    Args:
        conn: SQLite connection with migrations applied.
        input_fn: Input stream (default: sys.stdin). For testing.
        output_fn: Output stream (default: sys.stdout). For testing.
    """
    inp = input_fn or sys.stdin
    out = output_fn or sys.stdout

    _ensure_review_meta(conn)

    atoms = _fetch_pending_atoms(conn)
    if not atoms:
        out.write("No atoms to review.\n")
        return

    # Resume support: skip atoms up to last_reviewed_id
    last_id = _get_last_reviewed_id(conn)
    start_index = 0
    if last_id:
        for i, atom in enumerate(atoms):
            if atom["atom_id"] == last_id:
                start_index = i + 1
                break

    remaining = atoms[start_index:]
    out.write(f"{len(remaining)} atoms remaining for review.\n\n")

    if not remaining:
        out.write("All atoms have been reviewed in this session.\n")
        return

    for atom in remaining:
        sources = _fetch_source_info(conn, atom["atom_id"])

        # Load merge target if suggested_merge_target is set
        merge_target = None
        if atom.get("suggested_merge_target"):
            merge_target = _fetch_atom_by_id(conn, atom["suggested_merge_target"])

        display = format_atom_display(atom, sources, merge_target)
        out.write(display + "\n")

        if merge_target:
            out.write("[a]ccept  [e]dit  [r]eject  [c]onfidential  [m]erge  [s]kip: ")
        else:
            out.write("[a]ccept  [e]dit  [r]eject  [c]onfidential  [s]kip: ")
        out.flush()

        try:
            choice = inp.readline().strip().lower()
        except (EOFError, KeyboardInterrupt):
            out.write("\nReview session ended.\n")
            return

        if not choice:
            out.write("No input received. Ending session.\n")
            return

        if choice == "a":
            action_accept(conn, atom["atom_id"])
            out.write("Accepted.\n\n")
        elif choice == "e":
            out.write("Enter new text: ")
            out.flush()
            try:
                new_text = inp.readline().strip()
            except (EOFError, KeyboardInterrupt):
                out.write("\nReview session ended.\n")
                return
            if new_text:
                action_edit(conn, atom["atom_id"], new_text)
                out.write("Edited and accepted.\n\n")
            else:
                out.write("Empty text, skipping edit.\n\n")
                continue
        elif choice == "r":
            action_reject(conn, atom["atom_id"])
            out.write("Rejected.\n\n")
        elif choice == "c":
            action_confidential(conn, atom["atom_id"])
            out.write("Accepted as confidential.\n\n")
        elif choice == "m" and merge_target:
            out.write(f"Keep [1] current or [2] merge target? ")
            out.flush()
            try:
                merge_choice = inp.readline().strip()
            except (EOFError, KeyboardInterrupt):
                out.write("\nReview session ended.\n")
                return
            if merge_choice == "1":
                action_merge(conn, atom["atom_id"], merge_target["atom_id"])
                out.write("Merged (current kept as canonical).\n\n")
            elif merge_choice == "2":
                action_merge(conn, merge_target["atom_id"], atom["atom_id"])
                out.write("Merged (target kept as canonical).\n\n")
            else:
                out.write("Invalid merge choice, skipping.\n\n")
                continue
        elif choice == "s":
            out.write("Skipped.\n\n")
            # Don't update anything, but still track position
        else:
            out.write(f"Unknown action '{choice}', skipping.\n\n")
            continue

        # Persist progress after every action (including skip)
        _set_last_reviewed_id(conn, atom["atom_id"])
