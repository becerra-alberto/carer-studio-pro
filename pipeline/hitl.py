"""Generic HITL (Human-in-the-Loop) gate module.

Provides a reusable prompt-and-edit loop for interactive review gates.
Gate A (analysis review) is implemented here; Gates B and C extend this module.

I/O injection pattern follows pipeline/review.py: pass input_fn and output_fn
for testability, defaulting to sys.stdin and sys.stdout.
"""

from __future__ import annotations

import datetime
import json
import sqlite3
import sys
from enum import StrEnum
from typing import Any, TextIO


class HITLResult(StrEnum):
    """Result of a HITL gate interaction."""

    CONFIRMED = "confirmed"
    EDITED = "edited"
    ABORTED = "aborted"


# ---------------------------------------------------------------------------
# Gate A: JD Analysis Review
# ---------------------------------------------------------------------------


def display_analysis(
    analysis: dict[str, Any],
    application: dict[str, Any],
    *,
    conn: sqlite3.Connection,
    skip_hitl: bool = False,
    input_fn: TextIO | None = None,
    output_fn: TextIO | None = None,
) -> HITLResult:
    """Gate A: Display JD analysis for human review.

    Formats the analysis record and application metadata into the PRD-specified
    display format. Accepts confirm, edit, or abort actions from the user.

    Args:
        analysis: Dict from analyze_jd() with all analysis fields.
        application: Dict with at least 'job_title' and 'company' keys.
        conn: SQLite connection for persisting edits and confirming status.
        skip_hitl: When True, auto-confirms without any display.
        input_fn: Input stream (default: sys.stdin). For testing.
        output_fn: Output stream (default: sys.stdout). For testing.

    Returns:
        HITLResult indicating the user action (confirmed, edited, aborted).
    """
    inp = input_fn or sys.stdin
    out = output_fn or sys.stdout
    application_id = analysis["application_id"]

    if skip_hitl:
        _confirm(conn, application_id)
        return HITLResult.CONFIRMED

    while True:
        _render(analysis, application, out)

        line = inp.readline()
        if not line:
            return HITLResult.ABORTED

        choice = line.strip().lower()

        if choice in ("c", "confirm"):
            _confirm(conn, application_id)
            return HITLResult.CONFIRMED

        elif choice in ("a", "abort"):
            out.write("Aborted. Analysis remains as draft.\n")
            return HITLResult.ABORTED

        elif choice in ("e", "edit"):
            _edit_flow(analysis, conn, application_id, inp, out)
            # After any edit attempt, loop back to re-display

        else:
            out.write(f"Invalid choice {choice!r}. Enter C to confirm, E to edit, or A to abort.\n")


# ---------------------------------------------------------------------------
# Display renderer
# ---------------------------------------------------------------------------


def _render(analysis: dict[str, Any], application: dict[str, Any], out: TextIO) -> None:
    """Render analysis in PRD-specified terminal format."""
    job_title = application.get("job_title", "Unknown Role")
    company = application.get("company", "Unknown Company")

    lines: list[str] = [
        f"=== JD Analysis: {job_title} at {company} ===",
        "",
        f"Seniority:     {analysis['seniority_level']}",
        f"Archetype:     {analysis['role_archetype']}",
        "",
        "Must-haves:",
    ]

    for i, item in enumerate(analysis.get("must_haves", []), 1):
        lines.append(f"  {i}. {item}")

    lines.append("")
    lines.append("Nice-to-haves:")
    for i, item in enumerate(analysis.get("nice_to_haves", []), 1):
        lines.append(f"  {i}. {item}")

    keywords = analysis.get("keywords", [])
    lines.append("")
    lines.append(f"Top keywords:  {', '.join(keywords)}")

    rubric = analysis.get("rubric", {})
    lines.append("")
    lines.append("Rubric weights:")
    lines.append(f"  Keyword coverage:  {rubric.get('keyword_coverage', 0):.2f}")
    lines.append(f"  Domain fit:        {rubric.get('domain_fit', 0):.2f}")
    lines.append(f"  Impact:            {rubric.get('impact', 0):.2f}")
    lines.append(f"  Leadership:        {rubric.get('leadership', 0):.2f}")

    lines.append("")
    lines.append("Dealbreakers:")
    dealbreakers = analysis.get("dealbreakers", [])
    if dealbreakers:
        for item in dealbreakers:
            lines.append(f"  {item}")
    else:
        lines.append("  none detected")

    lines.append("")

    out.write("\n".join(lines) + "\n")
    out.write("[C]onfirm  [E]dit  [A]bort > ")
    if hasattr(out, "flush"):
        out.flush()


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def _confirm(conn: sqlite3.Connection, application_id: str) -> None:
    """Update application_analysis status to 'confirmed'."""
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        "UPDATE application_analysis SET status='confirmed', updated_at=? WHERE application_id=?",
        (now, application_id),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Edit flow
# ---------------------------------------------------------------------------

_EDITABLE_FIELDS = frozenset({
    "must_haves",
    "nice_to_haves",
    "keywords",
    "rubric",
    "role_archetype",
    "seniority_level",
})


def _edit_flow(
    analysis: dict[str, Any],
    conn: sqlite3.Connection,
    application_id: str,
    inp: TextIO,
    out: TextIO,
) -> None:
    """Prompt user for a field and new value; persist to DB if valid."""
    field_list = "/".join(sorted(_EDITABLE_FIELDS))
    out.write(f"Edit field ({field_list}): ")
    if hasattr(out, "flush"):
        out.flush()

    line = inp.readline()
    if not line:
        return
    field = line.strip().lower()

    if field not in _EDITABLE_FIELDS:
        out.write(f"Unknown field: {field!r}. Valid fields: {field_list}\n")
        return

    current = analysis.get(field)
    out.write(f"Current value: {json.dumps(current)}\n")
    out.write("New value (JSON): ")
    if hasattr(out, "flush"):
        out.flush()

    line = inp.readline()
    if not line:
        return

    try:
        new_value = json.loads(line.strip())
    except json.JSONDecodeError as exc:
        out.write(f"Invalid JSON: {exc}\n")
        return

    if field == "rubric":
        if not isinstance(new_value, dict):
            out.write("Expected a JSON object for rubric.\n")
            return
        try:
            from pipeline.models.analysis import Rubric
            Rubric.model_validate(new_value)
        except Exception as exc:
            out.write(f"Invalid rubric weights: {exc}\n")
            return
        _persist_json_field(conn, application_id, "rubric", new_value)
        analysis["rubric"] = new_value

    elif field in ("must_haves", "nice_to_haves", "keywords"):
        if not isinstance(new_value, list):
            out.write(f"Expected a JSON array for {field}.\n")
            return
        if field == "must_haves" and not new_value:
            out.write("must_haves cannot be empty.\n")
            return
        _persist_json_field(conn, application_id, field, new_value)
        analysis[field] = new_value

    elif field in ("role_archetype", "seniority_level"):
        if not isinstance(new_value, str):
            out.write(f"Expected a JSON string for {field}.\n")
            return
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute(
            f"UPDATE application_analysis SET {field}=?, updated_at=? WHERE application_id=?",
            (new_value, now, application_id),
        )
        conn.commit()
        analysis[field] = new_value


def _persist_json_field(
    conn: sqlite3.Connection,
    application_id: str,
    field: str,
    value: Any,
) -> None:
    """Serialize value to JSON and update the given field in application_analysis."""
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        f"UPDATE application_analysis SET {field}=?, updated_at=? WHERE application_id=?",
        (json.dumps(value), now, application_id),
    )
    conn.commit()
