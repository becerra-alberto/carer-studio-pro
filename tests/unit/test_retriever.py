"""Unit tests for pipeline/retriever.py — coverage checklist (Story 3.2)
and rank_atoms retirement exclusion (Story 13.2).

Tests cover: full coverage, uncovered must-haves, partial token matching,
tag-based coverage, stop word filtering, case insensitivity, multiple
covering atoms, empty input, determinism, word-boundary enforcement,
and retirement exclusion from rank_atoms.
"""

from __future__ import annotations

import json
import sqlite3
import uuid

from pipeline.retriever import CoverageItem, ScoredAtom, coverage_checklist, rank_atoms


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_atom(
    atom_id: str,
    text_canonical: str = "",
    domain_tags: list[str] | None = None,
    tool_tags: list[str] | None = None,
    atom_type: str = "achievement",
) -> ScoredAtom:
    """Construct a ScoredAtom with sensible defaults for coverage tests."""
    return ScoredAtom(
        atom_id=atom_id,
        atom_type=atom_type,
        text_canonical=text_canonical,
        domain_tags=domain_tags or [],
        tool_tags=tool_tags or [],
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_coverage_fully_covered():
    """AC1: Must-have fully covered by atom text_canonical."""
    atom = _make_atom(
        atom_id="atom-1",
        text_canonical="5 years of Python programming across multiple projects",
    )
    # Use "Python programming" (2 meaningful tokens: python, programming)
    result = coverage_checklist(["Python programming"], [atom])

    assert len(result) == 1
    item = result[0]
    assert item.covered is True
    assert "atom-1" in item.covering_atom_ids
    assert "python" in item.matched_tokens
    assert "programming" in item.matched_tokens
    assert item.unmatched_tokens == []


def test_coverage_uncovered():
    """AC2: Must-have with no matching atoms — covered=False, empty atom list."""
    atom = _make_atom(
        atom_id="atom-1",
        text_canonical="Designed REST APIs using Java and Spring Boot",
        domain_tags=["java", "spring"],
    )
    result = coverage_checklist(["Kubernetes cluster management"], [atom])

    assert len(result) == 1
    item = result[0]
    assert item.covered is False
    assert item.covering_atom_ids == []
    assert "kubernetes" in item.unmatched_tokens
    assert "cluster" in item.unmatched_tokens
    assert "management" in item.unmatched_tokens


def test_coverage_partial_tokens():
    """AC3: One token matched, others unmatched — covered=False with correct token lists."""
    atom = _make_atom(
        atom_id="atom-1",
        text_canonical="Worked with stakeholder requirements and product teams",
    )
    # must_have tokens (stop words removed): stakeholder, management, experience
    result = coverage_checklist(["Stakeholder management experience"], [atom])

    assert len(result) == 1
    item = result[0]
    assert item.covered is False
    assert "stakeholder" in item.matched_tokens
    assert "management" in item.unmatched_tokens
    assert "experience" in item.unmatched_tokens
    assert "atom-1" in item.covering_atom_ids


def test_coverage_via_tags():
    """AC4: Must-have covered exclusively through domain_tags and tool_tags."""
    atom = _make_atom(
        atom_id="atom-1",
        text_canonical="Built data pipelines",
        domain_tags=["aws", "cloud", "infrastructure"],
    )
    result = coverage_checklist(["AWS cloud infrastructure"], [atom])

    assert len(result) == 1
    item = result[0]
    assert item.covered is True
    assert "atom-1" in item.covering_atom_ids
    # Verify matching happened via tags (text_canonical alone wouldn't match)
    assert "aws" in item.matched_tokens
    assert "cloud" in item.matched_tokens
    assert "infrastructure" in item.matched_tokens


def test_coverage_stop_word_filtering():
    """AC5: Stop words are excluded from token matching."""
    atom = _make_atom(
        atom_id="atom-1",
        text_canonical="experience data engineering ETL pipelines",
    )
    # Stop words: "with", "and" — should be ignored
    result = coverage_checklist(["Experience with data engineering and ETL"], [atom])

    assert len(result) == 1
    item = result[0]
    assert item.covered is True
    # Only non-stop-word tokens should appear
    assert "with" not in item.matched_tokens
    assert "and" not in item.matched_tokens
    assert "with" not in item.unmatched_tokens
    assert "and" not in item.unmatched_tokens
    assert "experience" in item.matched_tokens
    assert "data" in item.matched_tokens
    assert "engineering" in item.matched_tokens
    assert "etl" in item.matched_tokens


def test_coverage_case_insensitive():
    """AC6: Matching is case-insensitive across must-have and atom tags."""
    atom = _make_atom(
        atom_id="atom-1",
        text_canonical="",
        tool_tags=["react.js"],
    )
    # must_have in all-caps; tag is lowercase
    result = coverage_checklist(["REACT.JS"], [atom])

    assert len(result) == 1
    item = result[0]
    assert item.covered is True
    assert "atom-1" in item.covering_atom_ids


def test_coverage_multiple_covering_atoms():
    """AC7: All atoms that match a keyword appear in covering_atom_ids."""
    atoms = [
        _make_atom("atom-1", text_canonical="Python developer with 3 years experience"),
        _make_atom("atom-2", text_canonical="Implemented Python microservices"),
        _make_atom("atom-3", text_canonical="Python scripting for automation tasks"),
    ]
    result = coverage_checklist(["Python"], atoms)

    assert len(result) == 1
    item = result[0]
    assert item.covered is True
    assert "atom-1" in item.covering_atom_ids
    assert "atom-2" in item.covering_atom_ids
    assert "atom-3" in item.covering_atom_ids
    assert len(item.covering_atom_ids) == 3


def test_coverage_empty_must_haves():
    """AC8: Empty must_haves list returns empty result."""
    atom = _make_atom("atom-1", text_canonical="Python developer")
    result = coverage_checklist([], [atom])

    assert result == []


def test_coverage_deterministic():
    """AC9: Two calls with identical inputs return identical results."""
    atoms = [
        _make_atom("atom-A", text_canonical="Python and AWS experience"),
        _make_atom("atom-B", text_canonical="Kubernetes cluster management"),
        _make_atom("atom-C", text_canonical="Leadership and team management"),
    ]
    must_haves = [
        "Python programming",
        "Kubernetes management",
        "Team leadership",
    ]

    result_1 = coverage_checklist(must_haves, atoms)
    result_2 = coverage_checklist(must_haves, atoms)

    assert len(result_1) == len(result_2)
    for item_1, item_2 in zip(result_1, result_2):
        assert item_1.must_have == item_2.must_have
        assert item_1.covered == item_2.covered
        assert item_1.covering_atom_ids == item_2.covering_atom_ids
        assert item_1.matched_tokens == item_2.matched_tokens
        assert item_1.unmatched_tokens == item_2.unmatched_tokens


def test_coverage_word_boundary():
    """AC1 (word boundary): 'data' must not match 'database'."""
    atom = _make_atom(
        atom_id="atom-1",
        text_canonical="database management and relational schemas",
    )
    result = coverage_checklist(["data"], [atom])

    assert len(result) == 1
    item = result[0]
    assert item.covered is False
    assert "data" in item.unmatched_tokens
    assert item.covering_atom_ids == []


# ---------------------------------------------------------------------------
# Helpers — rank_atoms DB tests (Story 13.2)
# ---------------------------------------------------------------------------

NOW = "2026-02-23T10:00:00+00:00"


def _uuid() -> str:
    return str(uuid.uuid4())


def _insert_atom_db(
    conn: sqlite3.Connection,
    atom_id: str | None = None,
    *,
    text_canonical: str = "Sample career claim",
    domain_tags: list[str] | None = None,
    tool_tags: list[str] | None = None,
    review_status: str = "accepted",
    retirement_status: str | None = None,
) -> str:
    """Insert a minimal atom row. Returns atom_id."""
    aid = atom_id or _uuid()
    conn.execute(
        """INSERT INTO atoms
           (atom_id, atom_type, text_canonical, domain_tags, tool_tags,
            review_status, retirement_status, created_at, updated_at)
           VALUES (?, 'achievement', ?, ?, ?, ?, ?, ?, ?)""",
        (
            aid,
            text_canonical,
            json.dumps(domain_tags or []),
            json.dumps(tool_tags or []),
            review_status,
            retirement_status,
            NOW,
            NOW,
        ),
    )
    conn.commit()
    return aid


# ---------------------------------------------------------------------------
# Tests — rank_atoms retirement exclusion (Story 13.2)
# ---------------------------------------------------------------------------


def test_rank_atoms_excludes_retired(temp_db):
    """AC4: Retired atoms are excluded from rank_atoms results."""
    analysis = {
        "keywords": ["python", "aws"],
        "rubric": {
            "keyword_coverage": 0.4,
            "domain_fit": 0.2,
            "impact": 0.3,
            "leadership": 0.1,
        },
    }

    # Insert 5 accepted atoms
    atom_ids = []
    for i in range(5):
        aid = _insert_atom_db(
            temp_db,
            text_canonical=f"Python aws developer experience {i}",
        )
        atom_ids.append(aid)

    # Retire one atom
    retired_id = atom_ids[2]
    temp_db.execute(
        "UPDATE atoms SET retirement_status = 'retired' WHERE atom_id = ?",
        (retired_id,),
    )
    temp_db.commit()

    result = rank_atoms(temp_db, analysis)

    result_ids = {a.atom_id for a in result}
    assert len(result) == 4
    assert retired_id not in result_ids


def test_rank_atoms_includes_null_retirement(temp_db):
    """AC7: All non-retired accepted atoms are included (backward compatibility)."""
    analysis = {
        "keywords": ["python"],
        "rubric": {
            "keyword_coverage": 0.4,
            "domain_fit": 0.2,
            "impact": 0.3,
            "leadership": 0.1,
        },
    }

    # Insert 3 accepted atoms, all with retirement_status IS NULL
    atom_ids = []
    for i in range(3):
        aid = _insert_atom_db(
            temp_db,
            text_canonical=f"Python developer {i}",
        )
        atom_ids.append(aid)

    result = rank_atoms(temp_db, analysis)

    result_ids = {a.atom_id for a in result}
    assert len(result) == 3
    for aid in atom_ids:
        assert aid in result_ids
