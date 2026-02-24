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
import tempfile
import webbrowser
from pathlib import Path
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

        if choice in ("", "c", "confirm"):
            _confirm(conn, application_id)
            return HITLResult.CONFIRMED

        elif choice in ("a", "abort"):
            out.write("Aborted. Analysis remains as draft.\n")
            return HITLResult.ABORTED

        elif choice in ("e", "edit"):
            _edit_flow(analysis, conn, application_id, inp, out)
            # After any edit attempt, loop back to re-display

        else:
            out.write(f"Invalid choice {choice!r}. Press Enter to confirm, E to edit, or A to abort.\n")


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
    out.write("[Enter=Confirm]  [E]dit  [A]bort > ")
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


# ---------------------------------------------------------------------------
# Gate C: Generation Review
# ---------------------------------------------------------------------------


def display_generation_review(
    lint_result: Any,
    analysis: dict[str, Any],
    selection: list[dict[str, Any]],
    run: dict[str, Any],
    resume_json: dict[str, Any],
    cover_letter_json: dict[str, Any],
    *,
    conn: sqlite3.Connection,
    settings: Any = None,
    skip_hitl: bool = False,
    input_fn: TextIO | None = None,
    output_fn: TextIO | None = None,
) -> str:
    """Gate C: Display generation review for human approval before rendering.

    Displays lint scores, coverage statistics, and generation warnings so
    the operator can preview the HTML output, decide to render and save, or abort.

    Args:
        lint_result: LintResult from pipeline.linter with pass/fail status and scores.
        analysis: application_analysis dict (provides must_haves, keywords).
        selection: List of run_selection row dicts (provides keywords_covered per atom).
        run: runs record dict (provides run_id and application_id for DB lookups).
        resume_json: Composed resume JSON dict (for HTML preview).
        cover_letter_json: Composed cover letter JSON dict (for HTML preview).
        conn: SQLite connection for DB reads/writes.
        settings: Optional Settings instance; defaults to Settings() if None.
        skip_hitl: When True, auto-renders on lint pass or returns 'fail' on failure.
        input_fn: Input stream (default: sys.stdin). For testing.
        output_fn: Output stream (default: sys.stdout). For testing.

    Returns:
        "render" to proceed to rendering, "abort" if user aborted, "fail" if
        skip_hitl=True and lint failed.
    """
    from pipeline.config import Settings as _Settings

    if settings is None:
        settings = _Settings()

    inp = input_fn or sys.stdin
    out = output_fn or sys.stdout
    run_id: str = run.get("run_id", "")

    if skip_hitl:
        if lint_result.pass_:
            return "render"
        return "fail"

    while True:
        _render_gate_c(lint_result, analysis, selection, run, settings, conn, out)

        line = inp.readline()
        if not line:
            _abort_run(conn, run_id)
            return "abort"

        choice = line.strip().lower()

        if choice == "p":
            _preview_html(resume_json, out)
            # Loop back to re-display the prompt

        elif choice in ("", "r"):
            if not lint_result.pass_:
                _log_override(conn, run_id, lint_result.failures)
            return "render"

        elif choice == "a":
            _abort_run(conn, run_id)
            return "abort"

        else:
            out.write(
                f"Invalid choice {choice!r}. Press Enter to render, P to preview, or A to abort.\n"
            )


# ---------------------------------------------------------------------------
# Gate C display renderer
# ---------------------------------------------------------------------------


def _render_gate_c(
    lint_result: Any,
    analysis: dict[str, Any],
    selection: list[dict[str, Any]],
    run: dict[str, Any],
    settings: Any,
    conn: sqlite3.Connection,
    out: TextIO,
) -> None:
    """Render Gate C review in PRD-specified terminal format."""
    application_id = run.get("application_id", "")
    row = conn.execute(
        "SELECT company, job_title FROM applications WHERE application_id = ?",
        (application_id,),
    ).fetchone()
    company = row[0] if row else "Unknown Company"
    role_title = row[1] if row else "Unknown Role"

    scores = lint_result.scores
    kw_pct = round(scores.keyword_coverage * 100)
    kw_threshold_pct = round(settings.keyword_coverage_threshold * 100)
    bullets_pct = round(scores.quantification_rate * 100)
    bullets_threshold_pct = round(settings.quantification_rate_threshold * 100)
    resume_pages = scores.estimated_resume_pages
    cl_pages = scores.estimated_cover_letter_pages
    grade = round(scores.readability_grade, 1)

    lint_status = "PASS" if lint_result.pass_ else "FAIL"

    must_haves = analysis.get("must_haves", [])
    covered, uncovered = _compute_must_have_coverage(must_haves, selection)

    lines: list[str] = [
        f"=== Generation Review: {role_title} at {company} ===",
        "",
        f"Lint:     {lint_status}",
        f"Keywords: {kw_pct}% ({kw_threshold_pct}% required)",
        f"Bullets: {bullets_pct}% quantified ({bullets_threshold_pct}% required)",
        f"Length: Resume ~{resume_pages} pages  /  Cover letter ~{cl_pages} pages",
        f"Grade: {grade}",
    ]

    if lint_result.warnings:
        lines.append("")
        for w in lint_result.warnings:
            lines.append(f"Warning: {w}")

    if lint_result.failures:
        lines.append("")
        for f in lint_result.failures:
            lines.append(f"FAIL: {f}")

    if lint_result.fix_suggestions:
        for suggestion in lint_result.fix_suggestions:
            lines.append(
                f"  Fix [{suggestion.location}]: {suggestion.issue} -> {suggestion.suggestion}"
            )

    # Quality gate section
    lines.append("")
    if lint_result.quality_pass is None:
        lines.append("Quality:  [Quality gate skipped]")
    else:
        quality_status = "PASS" if lint_result.quality_pass else "FAIL"
        overall_score = lint_result.overall_quality_score
        score_str = f"{overall_score:.2f}/5.00" if overall_score is not None else "n/a"
        provider = lint_result.quality_provider or "unknown"
        lines.append(f"Quality:  {quality_status}  (overall={score_str}, provider={provider})")

        if lint_result.quality_warnings:
            for w in lint_result.quality_warnings:
                lines.append(f"  Quality warning: {w}")

        if lint_result.quality_failures:
            for f in lint_result.quality_failures:
                lines.append(f"  Quality FAIL: {f}")

        if lint_result.quality_scores:
            failing_scores = [
                s for s in lint_result.quality_scores
                if isinstance(s, dict) and s.get("overall", 5.0) < 3.0
            ]
            if failing_scores:
                lines.append("  Failing bullets:")
                for s in failing_scores:
                    loc = s.get("location", "unknown")
                    overall = s.get("overall", 0.0)
                    issues = s.get("issues", [])
                    revision = s.get("revision_instruction") or ""
                    issues_str = "; ".join(issues) if issues else "no issues listed"
                    lines.append(f"    [{loc}] score={overall:.1f} — {issues_str}")
                    if revision:
                        lines.append(f"      Revision: {revision}")

    lines.append("")
    lines.append(f"Atoms used:       {len(selection)}")
    lines.append(f"Must-haves:       {len(covered)}/{len(must_haves)} covered")

    if uncovered:
        lines.append(f"Uncovered:        {', '.join(uncovered)}")
    else:
        lines.append("Uncovered:        none")

    lines.append("")

    out.write("\n".join(lines) + "\n")
    out.write("[Enter=Render]  [P]review HTML  [A]bort > ")
    if hasattr(out, "flush"):
        out.flush()


# ---------------------------------------------------------------------------
# Gate C helpers
# ---------------------------------------------------------------------------


def _compute_must_have_coverage(
    must_haves: list[str],
    selection: list[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    """Return (covered, uncovered) lists based on keywords_covered across selection."""
    all_covered_keywords: list[str] = []
    for row in selection:
        kw_covered = row.get("keywords_covered", [])
        if isinstance(kw_covered, str):
            kw_covered = json.loads(kw_covered)
        all_covered_keywords.extend(kw_covered)

    covered: list[str] = []
    uncovered: list[str] = []
    for mh in must_haves:
        mh_lower = mh.lower()
        is_covered = any(
            mh_lower in kw.lower() or kw.lower() in mh_lower
            for kw in all_covered_keywords
        )
        if is_covered:
            covered.append(mh)
        else:
            uncovered.append(mh)

    return covered, uncovered


def _preview_html(resume_json: dict[str, Any], out: TextIO) -> None:
    """Generate resume HTML preview, write to temp file, open in default browser."""
    from pipeline.renderer import populate_template

    html_content = populate_template("resume_v1.html", resume_json)

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".html", delete=False, encoding="utf-8"
    ) as tmp:
        tmp.write(html_content)
        tmp_path = tmp.name

    webbrowser.open(Path(tmp_path).as_uri())


def _abort_run(conn: sqlite3.Connection, run_id: str) -> None:
    """Update runs.status to 'aborted' and set ended_at to current UTC time."""
    if not run_id:
        return
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        "UPDATE runs SET status='aborted', ended_at=? WHERE run_id=?",
        (now, run_id),
    )
    conn.commit()


def _log_override(
    conn: sqlite3.Connection,
    run_id: str,
    failures: list[str],
) -> None:
    """Append a gate_c override entry to runs.hitl_overrides."""
    if not run_id:
        return
    row = conn.execute(
        "SELECT hitl_overrides FROM runs WHERE run_id=?",
        (run_id,),
    ).fetchone()
    if row is None:
        return

    overrides: dict[str, Any] = json.loads(row[0] or "{}")
    overrides["gate_c"] = {
        "gate": "gate_c",
        "action": "override_lint_failure",
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "overridden_failures": list(failures),
    }
    conn.execute(
        "UPDATE runs SET hitl_overrides=? WHERE run_id=?",
        (json.dumps(overrides), run_id),
    )
    conn.commit()
