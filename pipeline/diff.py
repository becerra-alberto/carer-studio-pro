"""Cross-run diff for real application runs.

Compares two pipeline runs for the same application, reporting atom selection
changes, rank position changes, lint score deltas, and must-have coverage
differences. Mirrors the diff_regression_reports pattern from regression.py.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

# Metric direction: True means higher is better, False means lower is better.
# Mirrors _METRIC_HIGHER_IS_BETTER in pipeline/regression.py.
_METRIC_HIGHER_IS_BETTER: dict[str, bool] = {
    "keyword_coverage": True,
    "quantification_rate": True,
    "repetition_count": False,
    "estimated_resume_pages": False,
    "estimated_cover_letter_pages": False,
    "readability_grade": False,
}

_DIFF_METRICS = list(_METRIC_HIGHER_IS_BETTER.keys())


def diff_runs(
    conn: sqlite3.Connection,
    baseline_run_id: str,
    current_run_id: str,
) -> dict[str, Any]:
    """Compare two pipeline runs for the same application.

    Args:
        conn: SQLite connection to the database.
        baseline_run_id: Run ID to use as the baseline.
        current_run_id: Run ID to compare against the baseline.

    Returns:
        Structured dict with atom selection changes, rank position changes,
        lint score changes, must-have coverage changes, and a summary.

    Raises:
        ValueError: If either run is not found, runs belong to different
            applications, or either run does not have status 'success'.
    """
    # 1. Load both run rows
    baseline_row = conn.execute(
        "SELECT application_id, status FROM runs WHERE run_id = ?",
        (baseline_run_id,),
    ).fetchone()
    if baseline_row is None:
        raise ValueError(f"Run not found: {baseline_run_id}")

    current_row = conn.execute(
        "SELECT application_id, status FROM runs WHERE run_id = ?",
        (current_run_id,),
    ).fetchone()
    if current_row is None:
        raise ValueError(f"Run not found: {current_run_id}")

    baseline_app_id, baseline_status = baseline_row
    current_app_id, current_status = current_row

    # 2. Validate same application
    if baseline_app_id != current_app_id:
        raise ValueError(
            f"Runs belong to different applications: {baseline_app_id} vs {current_app_id}"
        )

    # 3. Validate both runs succeeded
    if baseline_status != "success":
        raise ValueError(
            f"Run {baseline_run_id} has status '{baseline_status}' (expected 'success')"
        )
    if current_status != "success":
        raise ValueError(
            f"Run {current_run_id} has status '{current_status}' (expected 'success')"
        )

    # 4. Load selections for both runs: {atom_id: rank_position}
    baseline_selections = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT atom_id, rank_position FROM run_selections WHERE run_id = ? ORDER BY rank_position",
            (baseline_run_id,),
        ).fetchall()
    }
    current_selections = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT atom_id, rank_position FROM run_selections WHERE run_id = ? ORDER BY rank_position",
            (current_run_id,),
        ).fetchall()
    }

    baseline_set = set(baseline_selections)
    current_set = set(current_selections)

    atoms_added = sorted(current_set - baseline_set)
    atoms_removed = sorted(baseline_set - current_set)

    rank_changes: list[dict[str, Any]] = []
    for atom_id in sorted(baseline_set & current_set):
        b_rank = baseline_selections[atom_id]
        c_rank = current_selections[atom_id]
        if b_rank != c_rank:
            rank_changes.append({
                "atom_id": atom_id,
                "baseline_rank": b_rank,
                "current_rank": c_rank,
            })

    # 5. Load lint reports from run_outputs
    baseline_output_row = conn.execute(
        "SELECT lint_report_json FROM run_outputs WHERE run_id = ?",
        (baseline_run_id,),
    ).fetchone()
    current_output_row = conn.execute(
        "SELECT lint_report_json FROM run_outputs WHERE run_id = ?",
        (current_run_id,),
    ).fetchone()

    baseline_lint: dict[str, Any] = {}
    current_lint: dict[str, Any] = {}

    if baseline_output_row and baseline_output_row[0]:
        try:
            baseline_lint = json.loads(baseline_output_row[0])
        except (ValueError, TypeError):
            pass

    if current_output_row and current_output_row[0]:
        try:
            current_lint = json.loads(current_output_row[0])
        except (ValueError, TypeError):
            pass

    baseline_scores: dict[str, Any] = baseline_lint.get("scores", {})
    current_scores: dict[str, Any] = current_lint.get("scores", {})

    # 6. Compute metric changes
    metric_changes: dict[str, Any] = {}
    for metric in _DIFF_METRICS:
        baseline_val = baseline_scores.get(metric)
        current_val = current_scores.get(metric)
        if baseline_val is None or current_val is None:
            continue

        delta = current_val - baseline_val

        if abs(delta) < 0.001:
            direction = "unchanged"
        elif _METRIC_HIGHER_IS_BETTER[metric]:
            direction = "improved" if delta > 0 else "regressed"
        else:
            direction = "improved" if delta < 0 else "regressed"

        metric_changes[metric] = {
            "baseline": baseline_val,
            "current": current_val,
            "delta": round(delta, 6),
            "direction": direction,
        }

    # 7. Must-have coverage changes
    baseline_must_haves = baseline_lint.get("must_have_coverage", {})
    current_must_haves = current_lint.get("must_have_coverage", {})

    # must_have_coverage can be a dict {item: bool} or a list of covered items
    def _covered_items(mh: Any) -> set[str]:
        if isinstance(mh, dict):
            return {k for k, v in mh.items() if v}
        if isinstance(mh, list):
            return set(mh)
        return set()

    baseline_covered = _covered_items(baseline_must_haves)
    current_covered = _covered_items(current_must_haves)

    must_haves_gained = sorted(current_covered - baseline_covered)
    must_haves_lost = sorted(baseline_covered - current_covered)

    # 8. Net summary
    directions = [mc["direction"] for mc in metric_changes.values()]
    if any(d == "regressed" for d in directions):
        overall_direction = "regressed"
    elif directions and all(d == "unchanged" for d in directions):
        overall_direction = "unchanged"
    elif any(d == "improved" for d in directions):
        overall_direction = "improved"
    else:
        overall_direction = "unchanged"

    metrics_improved = sum(1 for d in directions if d == "improved")
    metrics_regressed = sum(1 for d in directions if d == "regressed")
    metrics_unchanged = sum(1 for d in directions if d == "unchanged")

    return {
        "baseline_id": baseline_run_id,
        "current_id": current_run_id,
        "application_id": baseline_app_id,
        "atoms_added": atoms_added,
        "atoms_removed": atoms_removed,
        "rank_changes": rank_changes,
        "metric_changes": metric_changes,
        "must_haves_gained": must_haves_gained,
        "must_haves_lost": must_haves_lost,
        "summary": {
            "atoms_added": len(atoms_added),
            "atoms_removed": len(atoms_removed),
            "rank_changes": len(rank_changes),
            "metrics_improved": metrics_improved,
            "metrics_regressed": metrics_regressed,
            "metrics_unchanged": metrics_unchanged,
            "overall_direction": overall_direction,
        },
    }


def format_run_diff(diff: dict[str, Any]) -> str:
    """Format a run diff result into terminal output.

    Mirrors the style of _format_diff_report in pipeline/regression.py.
    """
    lines: list[str] = []
    lines.append(f"=== Run Diff: {diff['baseline_id']} -> {diff['current_id']} ===")
    lines.append("")

    lines.append(f"Application: {diff['application_id']}")
    lines.append("")

    # Selection changes
    lines.append("Selection Changes:")
    if diff["atoms_added"] or diff["atoms_removed"]:
        for atom_id in diff["atoms_added"]:
            lines.append(f"  + {atom_id[:8]} added")
        for atom_id in diff["atoms_removed"]:
            lines.append(f"  - {atom_id[:8]} removed")
    else:
        lines.append("  no change")

    if diff["rank_changes"]:
        lines.append("")
        lines.append("Rank Position Changes:")
        for rc in diff["rank_changes"]:
            lines.append(
                f"  {rc['atom_id'][:8]}  rank {rc['baseline_rank']} -> {rc['current_rank']}"
            )

    lines.append("")

    # Metric changes
    lines.append("Metric Changes:")
    if diff["metric_changes"]:
        for metric, mc in diff["metric_changes"].items():
            delta_sign = "+" if mc["delta"] >= 0 else ""
            lines.append(
                f"  {metric + ':':30s} {mc['baseline']:.3f} -> {mc['current']:.3f}  "
                f"({delta_sign}{mc['delta']:.3f}) {mc['direction']}"
            )
    else:
        lines.append("  no metrics available")

    lines.append("")

    # Must-have coverage
    if diff["must_haves_gained"] or diff["must_haves_lost"]:
        lines.append("Must-Have Coverage Changes:")
        for item in diff["must_haves_gained"]:
            lines.append(f"  + {item}")
        for item in diff["must_haves_lost"]:
            lines.append(f"  - {item}")
        lines.append("")

    # Summary
    s = diff["summary"]
    lines.append(
        f"Summary: {s['atoms_added']} atom(s) added, {s['atoms_removed']} removed, "
        f"{s['rank_changes']} rank change(s), "
        f"{s['metrics_improved']} metric(s) improved, {s['metrics_regressed']} regressed, "
        f"{s['metrics_unchanged']} unchanged  [{s['overall_direction']}]"
    )

    return "\n".join(lines)
