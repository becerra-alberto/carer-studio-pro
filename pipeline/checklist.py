"""Pre-application checklist for the generation pipeline (Story 15.7).

Runs diagnostic checks before asset generation and displays advisory warnings
to the user. Checks include: stale atom database, pending review queue,
stale JD, and dealbreakers (when the field exists).

All warnings are advisory (non-blocking). The user can proceed or abort.
"""

from __future__ import annotations

import logging
import sqlite3
import sys
from datetime import datetime, timezone
from typing import TextIO

from pipeline.config import Settings

logger = logging.getLogger(__name__)

# Thresholds
STALE_DB_DAYS = 60
PENDING_REVIEW_THRESHOLD = 10
STALE_JD_DAYS = 14


def run_pre_application_checklist(
    conn: sqlite3.Connection,
    application_id: str,
    settings: Settings,
    skip_hitl: bool,
    skip_checklist: bool,
    input_fn: TextIO | None = None,
    output_fn: TextIO | None = None,
) -> bool:
    """Run pre-application diagnostic checks and prompt user.

    Returns True to proceed with generation, False to abort.
    Skipped entirely when skip_hitl or skip_checklist is True.
    """
    if skip_checklist or skip_hitl:
        return True

    out = output_fn or sys.stdout
    inp = input_fn or sys.stdin
    now = datetime.now(timezone.utc)

    warnings: list[str] = []

    # Check 1: Stale atom database
    row = conn.execute(
        "SELECT MAX(COALESCE(updated_at, created_at)) FROM atoms WHERE review_status = 'accepted'"
    ).fetchone()
    if row and row[0]:
        latest = datetime.fromisoformat(row[0])
        if latest.tzinfo is None:
            latest = latest.replace(tzinfo=timezone.utc)
        days_old = (now - latest).days
        if days_old > STALE_DB_DAYS:
            warnings.append(
                f"Atom database has not been updated in {days_old} days. "
                "Consider running `ingest-artifacts` or `add-atom`."
            )

    # Check 2: Pending review queue
    row = conn.execute(
        "SELECT COUNT(*) FROM atoms WHERE review_status = 'pending'"
    ).fetchone()
    if row and row[0] > PENDING_REVIEW_THRESHOLD:
        count = row[0]
        warnings.append(
            f"{count} atoms are pending review. Run `review-atoms` to process them."
        )

    # Check 3: Stale JD
    row = conn.execute(
        "SELECT captured_at FROM applications WHERE application_id = ?",
        (application_id,),
    ).fetchone()
    if row and row[0]:
        captured = datetime.fromisoformat(row[0])
        if captured.tzinfo is None:
            captured = captured.replace(tzinfo=timezone.utc)
        jd_days = (now - captured).days
        if jd_days > STALE_JD_DAYS:
            warnings.append(
                f"This JD was captured {jd_days} days ago. It may no longer be active."
            )

    # Check 4: Dealbreaker check (activates only when the field exists)
    try:
        row = conn.execute(
            "SELECT rubric FROM application_analysis WHERE application_id = ?",
            (application_id,),
        ).fetchone()
        if row and row[0]:
            import json

            try:
                rubric = json.loads(row[0])
                if isinstance(rubric, dict) and rubric.get("dealbreakers"):
                    dealbreakers = rubric["dealbreakers"]
                    if isinstance(dealbreakers, list) and len(dealbreakers) > 0:
                        warnings.append(
                            f"Analysis contains {len(dealbreakers)} dealbreaker(s): "
                            + "; ".join(str(d) for d in dealbreakers)
                        )
            except (json.JSONDecodeError, TypeError):
                pass
    except sqlite3.OperationalError:
        pass

    if not warnings:
        return True

    out.write("\n=== Pre-Application Checklist ===\n\n")
    for warning in warnings:
        out.write(f"  WARNING: {warning}\n")
    out.write("\nPress Enter to proceed, or 'a' to abort: ")
    if hasattr(out, "flush"):
        out.flush()

    line = inp.readline()
    if not line:
        return False

    choice = line.strip().lower()
    if choice == "a":
        return False

    return True
