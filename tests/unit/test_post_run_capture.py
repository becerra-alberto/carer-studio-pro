"""Unit tests for post-run atom capture prompt (Story 16.5).

Tests cover: prompt display with uncovered must-haves, user accept/decline,
skip-hitl bypass, evidence_refs context field, summary output, and
KeyboardInterrupt safety.
"""

from __future__ import annotations

import io
import json
from unittest.mock import MagicMock

import pytest

from pipeline.generate import _post_run_atom_capture
from pipeline.retriever import CoverageItem


def _make_coverage(must_haves_covered: dict[str, bool]) -> list[CoverageItem]:
    """Build CoverageItem list from {must_have_text: covered} dict."""
    return [
        CoverageItem(
            must_have=text,
            covered=covered,
            covering_atom_ids=[],
            matched_tokens=[],
            unmatched_tokens=[],
        )
        for text, covered in must_haves_covered.items()
    ]


# ---------------------------------------------------------------------------
# test_post_run_prompt_uncovered
# ---------------------------------------------------------------------------


def test_post_run_prompt_uncovered(temp_db):
    """AC1+AC2: 2 uncovered must-haves shown; user accepts first, skips second."""
    coverage = _make_coverage({
        "Python experience": True,
        "Cloud infrastructure": False,
        "Team leadership": False,
    })
    input_buf = io.StringIO("y\nBuilt AWS infra at scale\n\n")
    output_buf = io.StringIO()

    _post_run_atom_capture(
        temp_db,
        coverage,
        skip_hitl=False,
        input_fn=input_buf,
        output_fn=output_buf,
    )

    # 1 atom created (second was skipped with empty input)
    count = temp_db.execute(
        "SELECT COUNT(*) FROM atoms WHERE review_status='pending'"
    ).fetchone()[0]
    assert count == 1

    # Evidence refs have context for the first uncovered must-have
    row = temp_db.execute(
        "SELECT evidence_refs FROM atoms WHERE review_status='pending'"
    ).fetchone()
    refs = json.loads(row[0])
    assert len(refs) == 1
    assert refs[0]["source"] == "manual_entry"
    assert refs[0]["context"] == "must_have: Cloud infrastructure"
    assert "added_at" in refs[0]

    # Output shows prompt with correct count
    output = output_buf.getvalue()
    assert "2 must-haves were uncovered" in output
    assert "Would you like to add atoms for them now? [y/N]" in output


# ---------------------------------------------------------------------------
# test_post_run_prompt_all_covered
# ---------------------------------------------------------------------------


def test_post_run_prompt_all_covered(temp_db):
    """AC5: No prompt when all must-haves are covered."""
    coverage = _make_coverage({
        "Python experience": True,
        "Cloud infrastructure": True,
    })
    output_buf = io.StringIO()

    result = _post_run_atom_capture(
        temp_db,
        coverage,
        skip_hitl=False,
        output_fn=output_buf,
    )

    assert result == 0
    assert output_buf.getvalue() == ""
    count = temp_db.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
    assert count == 0


# ---------------------------------------------------------------------------
# test_post_run_prompt_skipped_skip_hitl
# ---------------------------------------------------------------------------


def test_post_run_prompt_skipped_skip_hitl(temp_db):
    """AC6: Prompt skipped entirely when skip_hitl=True."""
    coverage = _make_coverage({
        "Cloud infrastructure": False,
    })
    output_buf = io.StringIO()

    result = _post_run_atom_capture(
        temp_db,
        coverage,
        skip_hitl=True,
        output_fn=output_buf,
    )

    assert result == 0
    assert output_buf.getvalue() == ""
    count = temp_db.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
    assert count == 0


# ---------------------------------------------------------------------------
# test_post_run_prompt_user_declines
# ---------------------------------------------------------------------------


def test_post_run_prompt_user_declines(temp_db):
    """AC4: User enters 'n' — no atoms created."""
    coverage = _make_coverage({
        "Cloud infrastructure": False,
    })
    input_buf = io.StringIO("n\n")
    output_buf = io.StringIO()

    result = _post_run_atom_capture(
        temp_db,
        coverage,
        skip_hitl=False,
        input_fn=input_buf,
        output_fn=output_buf,
    )

    assert result == 0
    count = temp_db.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
    assert count == 0


# ---------------------------------------------------------------------------
# test_post_run_prompt_empty_input_declines
# ---------------------------------------------------------------------------


def test_post_run_prompt_empty_input_declines(temp_db):
    """AC4: Bare Enter (default No) — no atoms created."""
    coverage = _make_coverage({
        "Cloud infrastructure": False,
    })
    input_buf = io.StringIO("\n")
    output_buf = io.StringIO()

    result = _post_run_atom_capture(
        temp_db,
        coverage,
        skip_hitl=False,
        input_fn=input_buf,
        output_fn=output_buf,
    )

    assert result == 0
    count = temp_db.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
    assert count == 0


# ---------------------------------------------------------------------------
# test_post_run_evidence_refs_context
# ---------------------------------------------------------------------------


def test_post_run_evidence_refs_context(temp_db):
    """AC3: Evidence refs include context with must-have text."""
    coverage = _make_coverage({
        "5+ years Python experience": False,
    })
    input_buf = io.StringIO("y\n8 years of Python development\n")
    output_buf = io.StringIO()

    _post_run_atom_capture(
        temp_db,
        coverage,
        skip_hitl=False,
        input_fn=input_buf,
        output_fn=output_buf,
    )

    row = temp_db.execute(
        "SELECT evidence_refs FROM atoms WHERE review_status='pending'"
    ).fetchone()
    assert row is not None
    refs = json.loads(row[0])
    assert refs[0]["context"] == "must_have: 5+ years Python experience"


# ---------------------------------------------------------------------------
# test_post_run_prompt_summary
# ---------------------------------------------------------------------------


def test_post_run_prompt_summary(temp_db):
    """AC7: Summary shows correct count of added atoms."""
    coverage = _make_coverage({
        "Req A": False,
        "Req B": False,
        "Req C": False,
    })
    input_buf = io.StringIO("y\nAtom for A\nAtom for B\n\n")
    output_buf = io.StringIO()

    result = _post_run_atom_capture(
        temp_db,
        coverage,
        skip_hitl=False,
        input_fn=input_buf,
        output_fn=output_buf,
    )

    assert result == 2
    output = output_buf.getvalue()
    assert "Added 2 atoms." in output
    assert "Run review-atoms to accept them." in output


# ---------------------------------------------------------------------------
# test_post_run_interrupt_safe
# ---------------------------------------------------------------------------


def test_post_run_interrupt_safe(temp_db):
    """AC9: KeyboardInterrupt preserves previously entered atoms."""
    coverage = _make_coverage({
        "Req A": False,
        "Req B": False,
    })
    # First readline: "y" (accept prompt)
    # Second readline: "First atom text" (atom for Req A)
    # Third readline: KeyboardInterrupt (during Req B prompt)
    mock_input = MagicMock()
    mock_input.readline = MagicMock(
        side_effect=["y\n", "First atom text\n", KeyboardInterrupt]
    )
    output_buf = io.StringIO()

    _post_run_atom_capture(
        temp_db,
        coverage,
        skip_hitl=False,
        input_fn=mock_input,
        output_fn=output_buf,
    )

    # First atom should be preserved
    count = temp_db.execute(
        "SELECT COUNT(*) FROM atoms WHERE review_status='pending'"
    ).fetchone()[0]
    assert count == 1

    # Run status would be unaffected (tested via integration test)
