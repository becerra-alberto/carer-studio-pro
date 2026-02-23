"""Dashboard analytics queries for the pipeline.

Provides summary analytics over the pipeline database:
- company_history: Application counts and status per company.
- atom_usage: Atom selection frequency across generation runs.
- atom_company_matrix: Which atoms were used for which companies.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict


def company_history(conn: sqlite3.Connection) -> list[dict]:
    """Return application history grouped by company.

    Each entry contains:
        company: str
        count: int — number of applications
        last_applied: str — most recent captured_at timestamp
        statuses: list[str] — status of each application
        repeat: bool — True if count > 1

    Results are ordered by count descending, then company name ascending.
    """
    rows = conn.execute(
        """
        SELECT company, COUNT(*) AS cnt, MAX(captured_at) AS last_applied
        FROM applications
        GROUP BY company
        ORDER BY cnt DESC, company ASC
        """
    ).fetchall()

    if not rows:
        return []

    result = []
    for company, count, last_applied in rows:
        statuses_rows = conn.execute(
            "SELECT status FROM applications WHERE company = ? ORDER BY captured_at DESC",
            (company,),
        ).fetchall()
        statuses = [r[0] for r in statuses_rows]

        result.append(
            {
                "company": company,
                "count": count,
                "last_applied": last_applied,
                "statuses": statuses,
                "repeat": count > 1,
            }
        )

    return result


def atom_usage(conn: sqlite3.Connection) -> list[dict]:
    """Return atom usage statistics across generation runs.

    Only atoms with review_status = 'accepted' are included.

    Each entry contains:
        atom_id: str
        atom_type: str
        text_canonical: str
        selection_count: int — number of runs that selected this atom
        dead_weight: bool — True if selection_count == 0

    Results are ordered by selection_count descending, then atom_id ascending.
    """
    rows = conn.execute(
        """
        SELECT
            a.atom_id,
            a.atom_type,
            a.text_canonical,
            COUNT(rs.run_id) AS selection_count
        FROM atoms a
        LEFT JOIN run_selections rs ON a.atom_id = rs.atom_id
        WHERE a.review_status = 'accepted'
        GROUP BY a.atom_id
        ORDER BY selection_count DESC, a.atom_id ASC
        """
    ).fetchall()

    return [
        {
            "atom_id": atom_id,
            "atom_type": atom_type,
            "text_canonical": text_canonical,
            "selection_count": selection_count,
            "dead_weight": selection_count == 0,
        }
        for atom_id, atom_type, text_canonical, selection_count in rows
    ]


def atom_company_matrix(conn: sqlite3.Connection) -> list[dict]:
    """Return a matrix of atom usage per company.

    Joins run_selections -> runs -> applications to determine which atoms
    were used for which companies and how many times.

    Only atoms with review_status = 'accepted' are included.

    Each entry contains:
        atom_id: str
        atom_type: str
        text_canonical: str
        companies: dict[str, int] — company name -> selection count

    Results are ordered by total usage descending, then atom_id ascending.
    """
    rows = conn.execute(
        """
        SELECT
            a.atom_id,
            a.atom_type,
            a.text_canonical,
            app.company,
            COUNT(*) AS usage_count
        FROM atoms a
        JOIN run_selections rs ON a.atom_id = rs.atom_id
        JOIN runs r ON rs.run_id = r.run_id
        JOIN applications app ON r.application_id = app.application_id
        WHERE a.review_status = 'accepted'
        GROUP BY a.atom_id, app.company
        ORDER BY a.atom_id, app.company
        """
    ).fetchall()

    if not rows:
        return []

    # Aggregate into per-atom entries
    atoms: dict[str, dict] = {}
    for atom_id, atom_type, text_canonical, company, usage_count in rows:
        if atom_id not in atoms:
            atoms[atom_id] = {
                "atom_id": atom_id,
                "atom_type": atom_type,
                "text_canonical": text_canonical,
                "companies": {},
                "_total": 0,
            }
        atoms[atom_id]["companies"][company] = usage_count
        atoms[atom_id]["_total"] += usage_count

    # Sort by total usage descending, then atom_id ascending
    sorted_atoms = sorted(
        atoms.values(), key=lambda x: (-x["_total"], x["atom_id"])
    )

    # Remove internal _total key
    for entry in sorted_atoms:
        del entry["_total"]

    return sorted_atoms
