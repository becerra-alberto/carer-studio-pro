"""Unit tests for Module I: Speed, Caching & Streamlined UX.

Consolidates and expands test definitions from Stories 14.1--14.5:
  - Story 14.1: Parallel composition (ThreadPoolExecutor in generate.py)
  - Story 14.2: Async analyze-jd (subprocess.Popen background analysis)
  - Story 14.3: Content-hash caching (cache table in llm.py invoke())
  - Story 14.4: Warm embedding index (module-level singleton in hybrid_retriever.py)
  - Story 14.5: Streamlined HITL UX (Enter-to-confirm at all gates)

Tests that depend on features from stories not yet implemented are marked
with @pytest.mark.skip pointing to the required story.
"""

from __future__ import annotations

import io
import json
import sqlite3
import uuid
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from pipeline.generate import (
    COVER_LETTER_ATOM_COUNT,
    RESUME_ATOM_COUNT,
    _gate_b,
    run_generation_pipeline,
)
from pipeline.hitl import HITLResult, display_analysis, display_generation_review
from pipeline.llm import LLMInvocationError, LLMParseError, invoke
from pipeline.models.lint import LintResult, LintScores
from pipeline.retriever import ScoredAtom


# ---------------------------------------------------------------------------
# Constants and helpers
# ---------------------------------------------------------------------------

NOW = "2026-02-23T10:00:00+00:00"


def _make_scored_atom(
    atom_id: str,
    *,
    final_score: float = 0.75,
    keywords_covered: list[str] | None = None,
    atom_type: str = "achievement",
) -> ScoredAtom:
    return ScoredAtom(
        atom_id=atom_id,
        atom_type=atom_type,
        text_canonical=f"Built system {atom_id} with measurable impact.",
        final_score=final_score,
        keyword_coverage_score=0.4,
        domain_fit_score=0.2,
        impact_score=0.1,
        leadership_score=0.05,
        keywords_covered=keywords_covered or ["python", "aws"],
    )


def _make_scored_atoms(atom_ids: list[str]) -> list[ScoredAtom]:
    return [_make_scored_atom(aid) for aid in atom_ids]


def _make_lint_result(*, pass_: bool = True) -> LintResult:
    scores = LintScores(
        keyword_coverage=0.85,
        quantification_rate=0.70,
        repetition_count=0,
        estimated_resume_pages=1.2,
        estimated_cover_letter_pages=0.8,
        readability_grade=11.0,
    )
    return LintResult(
        **{
            "pass": pass_,
            "scores": scores,
            "failures": [] if pass_ else ["Keyword coverage too low"],
            "warnings": [],
            "fix_suggestions": [],
        }
    )


def _make_resume_json() -> dict:
    return {
        "header": {
            "name": "Jane Doe", "email": "jane@example.com",
            "phone": "555-0100", "location": "San Francisco", "linkedin_url": "",
        },
        "summary": {"text": "Senior engineer with Python and AWS experience."},
        "experiences": [
            {
                "company": "Acme Corp", "title": "Senior Engineer",
                "start_date": "Jan 2020", "end_date": "Present",
                "location": "San Francisco",
                "bullets": [
                    {"text": "Reduced latency by 40% using Python optimizations.",
                     "atom_ids": ["a1"], "keywords_covered": ["python"]},
                ],
            }
        ],
        "skills": {"categories": [{"category": "Languages", "skills": ["Python", "Go"]}]},
        "education": [{"institution": "State University", "degree": "BS",
                        "field_of_study": "CS", "graduation_year": "2015"}],
    }


def _make_cover_letter_json() -> dict:
    return {
        "recipient": {"company": "Acme Corp", "name": "Hiring Manager", "title": ""},
        "opening": {"text": "I am excited to apply for the Senior Engineer role."},
        "body_paragraphs": [
            {"text": "My Python expertise aligns with your requirements.",
             "must_haves_addressed": ["Python"], "atom_ids": ["a1"]},
            {"text": "I have extensive cloud infrastructure experience.",
             "must_haves_addressed": ["Cloud infrastructure"], "atom_ids": ["a2"]},
        ],
        "closing": {"text": "I look forward to hearing from you."},
    }


def _make_resume_mock() -> MagicMock:
    m = MagicMock()
    m.model_dump.return_value = _make_resume_json()
    return m


def _make_cl_mock() -> MagicMock:
    m = MagicMock()
    m.model_dump.return_value = _make_cover_letter_json()
    return m


def _insert_application(conn: sqlite3.Connection, app_id: str) -> None:
    conn.execute(
        "INSERT INTO applications "
        "(application_id, source, source_url, captured_at, company, job_title, description) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (app_id, "manual", "http://example.com/job", NOW,
         "Acme Corp", "Senior Engineer",
         "We are looking for a senior engineer."),
    )
    conn.commit()


def _insert_analysis(conn: sqlite3.Connection, app_id: str) -> None:
    rubric = json.dumps(
        {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1}
    )
    must_haves = json.dumps(["Python", "Cloud infrastructure"])
    keywords = json.dumps(["python", "aws", "kubernetes"])
    conn.execute(
        """INSERT INTO application_analysis
            (application_id, role_archetype, seniority_level, status,
             rubric, must_haves, nice_to_haves, keywords,
             company_context, role_summary, analysis_version,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (app_id, "engineering", "senior", "confirmed", rubric,
         must_haves, "[]", keywords, "Acme Corp is a leading tech company.",
         "Build scalable cloud systems.", "abc123:claude", NOW, NOW),
    )
    conn.commit()


def _insert_atoms(conn: sqlite3.Connection, count: int = RESUME_ATOM_COUNT) -> list[str]:
    atom_ids = [f"mi-atom-{i:03d}" for i in range(1, count + 1)]
    for aid in atom_ids:
        conn.execute(
            """INSERT INTO atoms
                (atom_id, atom_type, text_canonical, review_status,
                 domain_tags, tool_tags, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (aid, "achievement", f"Built system {aid}.", "accepted",
             "[]", "[]", NOW, NOW),
        )
    conn.commit()
    return atom_ids


def _setup_db(conn: sqlite3.Connection, app_id: str) -> list[str]:
    _insert_application(conn, app_id)
    _insert_analysis(conn, app_id)
    return _insert_atoms(conn)


def _make_run(conn: sqlite3.Connection, app_id: str) -> dict:
    run_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO runs (run_id, application_id, started_at, pipeline_version, status) "
        "VALUES (?, ?, ?, 'test', 'in_progress')",
        (run_id, app_id, NOW),
    )
    conn.commit()
    return {"run_id": run_id, "application_id": app_id}


def _make_app_dict(app_id: str) -> dict:
    return {"application_id": app_id, "company": "Acme Corp", "job_title": "Senior Engineer"}


def _make_analysis_dict(app_id: str) -> dict:
    return {
        "application_id": app_id,
        "role_archetype": "engineering",
        "seniority_level": "senior",
        "status": "confirmed",
        "rubric": {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1},
        "must_haves": ["Python", "Cloud infrastructure"],
        "nice_to_haves": [],
        "keywords": ["python", "aws", "kubernetes"],
        "company_context": "Acme Corp is a leading tech company.",
        "role_summary": "Build scalable cloud systems.",
    }


def _call_gate_c(
    conn: sqlite3.Connection,
    lint: LintResult,
    analysis: dict,
    selection: list[dict],
    run: dict,
    user_input: str,
) -> tuple[str, str]:
    out = io.StringIO()
    inp = io.StringIO(user_input)
    result = display_generation_review(
        lint, analysis, selection, run, {}, {},
        conn=conn, input_fn=inp, output_fn=out,
    )
    return result, out.getvalue()


# ===========================================================================
# Section 1: Parallel Composition (Story 14.1)
# ===========================================================================


@pytest.mark.skip(reason="Requires Story 14.1: parallel composition in generate.py")
class TestParallelComposition:
    """Tests for ThreadPoolExecutor-based parallel resume + cover letter composition."""

    def test_parallel_composition_both_succeed(self, temp_db, tmp_path):
        """Both compose_resume and compose_cover_letter succeed in parallel."""

    def test_parallel_composition_resume_fails(self, temp_db, tmp_path):
        """Resume composition fails, cover letter succeeds; pipeline fails with resume error."""

    def test_parallel_composition_cover_letter_fails(self, temp_db, tmp_path):
        """Cover letter fails, resume succeeds; pipeline fails with cover letter error."""

    def test_parallel_composition_fallback_sequential(self, temp_db, tmp_path):
        """If ThreadPoolExecutor fails, pipeline falls back to sequential composition."""

    def test_parallel_timing_keys(self, temp_db, tmp_path):
        """timing_breakdown includes composition_parallel_ms key."""

    def test_parallel_prompt_model_versions(self, temp_db, tmp_path):
        """prompt_versions and model_versions still correctly recorded in parallel mode."""


# ===========================================================================
# Section 2: Async Analyze-JD (Story 14.2)
# ===========================================================================


@pytest.mark.skip(reason="Requires Story 14.2: async analyze-jd in cli.py")
class TestAsyncAnalyze:
    """Tests for async JD analysis via subprocess.Popen background worker."""

    def test_async_flag_creates_task(self, temp_db):
        """--async flag creates a background_tasks row with status='pending'."""

    def test_async_spawns_subprocess(self, temp_db):
        """Async mode spawns a subprocess.Popen for the analysis worker."""

    def test_status_flag_pending(self, temp_db):
        """--status shows 'pending' for a newly created async task."""

    def test_status_flag_completed(self, temp_db):
        """--status shows 'completed' after worker finishes successfully."""

    def test_status_flag_failed(self, temp_db):
        """--status shows 'failed' after worker encounters an error."""

    def test_status_flag_not_found(self, temp_db):
        """--status for a non-existent task returns 'not found'."""

    def test_async_worker_success(self, temp_db):
        """Worker function transitions task pending -> running -> completed."""

    def test_async_worker_failure(self, temp_db):
        """Worker function transitions task pending -> running -> failed on error."""


class TestSyncModeUnchanged:
    """Verify existing synchronous analyze-jd path is not broken by Story 14.2."""

    def test_sync_mode_unchanged(self, temp_db):
        """Without --async flag, analyze_jd runs synchronously (existing behavior).

        Verifies it calls invoke() directly (not via subprocess.Popen).
        """
        from pipeline.analyzer import analyze_jd

        app_id = str(uuid.uuid4())
        _insert_application(temp_db, app_id)

        mock_response = {
            "role_archetype": "engineering",
            "seniority_level": "senior",
            "rubric": {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.3, "leadership": 0.1},
            "must_haves": ["Python"],
            "nice_to_haves": ["Go"],
            "keywords": ["python"],
            "company_context": "Tech company.",
            "role_summary": "Build systems.",
            "dealbreakers": [],
        }

        with patch("pipeline.analyzer.invoke", return_value=mock_response) as mock_invoke:
            result = analyze_jd(temp_db, app_id, claude_cli="/fake/claude")

        mock_invoke.assert_called_once()
        assert result["application_id"] == app_id
        assert result["status"] == "draft"


# ===========================================================================
# Section 3: Content-Hash Cache (Story 14.3)
# ===========================================================================


@pytest.mark.skip(reason="Requires Story 14.3: content-hash cache in llm.py")
class TestContentHashCache:
    """Tests for content-hash caching in llm.invoke()."""

    def test_cache_miss_stores_result(self, temp_db):
        """First invoke() call with DB conn: cache miss, LLM called, result stored."""

    def test_cache_hit_returns_cached(self, temp_db):
        """Second invoke() with same inputs and DB conn: cache hit, no LLM call."""

    def test_cache_miss_on_prompt_change(self, temp_db):
        """Same input but different prompt: cache miss (different key)."""

    def test_cache_miss_on_input_change(self, temp_db):
        """Same prompt but different variables: cache miss (different key)."""

    def test_no_cache_flag_bypasses(self, temp_db):
        """no_cache=True bypasses cache lookup and doesn't write."""

    def test_clear_cache_deletes_all(self, temp_db):
        """clear_cache() removes all rows from the cache table."""

    def test_failed_invocation_not_cached(self, temp_db):
        """LLMInvocationError result is not written to cache."""

    def test_no_conn_skips_cache(self):
        """When no DB connection provided, caching is skipped entirely."""

    def test_cache_key_determinism(self):
        """Same (prompt_hash, variables) always produces the same cache key."""


# ===========================================================================
# Section 4: Warm Embedding Index (Story 14.4)
# ===========================================================================


@pytest.mark.skip(reason="Requires Story 14.4: warm embedding index in hybrid_retriever.py")
class TestWarmEmbeddingIndex:
    """Tests for module-level singleton warm embedding index."""

    def test_warm_index_first_load(self, module_i_seeded_db, mock_sentence_transformer):
        """First call to expand_candidates loads model and caches it."""

    def test_warm_index_reuse(self, module_i_seeded_db, mock_sentence_transformer):
        """Second call reuses cached model (SentenceTransformer.__init__ called once)."""

    def test_warm_index_invalidation(self, module_i_seeded_db, mock_sentence_transformer):
        """Modifying embeddings invalidates the warm index on next call."""

    def test_warm_index_disabled(self, module_i_seeded_db, mock_sentence_transformer):
        """CAREER_WARM_INDEX=0 disables singleton; fresh model every call."""

    def test_warm_index_staleness_check_query(self, module_i_seeded_db, mock_sentence_transformer):
        """Staleness check queries max(generated_at) from atom_embeddings."""

    def test_warm_index_empty_embeddings(self, temp_db, mock_sentence_transformer):
        """Empty atom_embeddings table: no model loaded, returns empty candidates."""


# ===========================================================================
# Section 5: Streamlined HITL UX — Enter-to-Confirm (Story 14.5)
# ===========================================================================


class TestGateAEnterConfirm:
    """Gate A (JD analysis review) Enter-to-confirm tests."""

    @pytest.mark.skip(reason="Requires Story 14.5: Enter-to-confirm at Gate A")
    def test_gate_a_enter_confirms(self, temp_db):
        """AC5: Empty input (just Enter) at Gate A returns CONFIRMED.

        Given: A draft analysis displayed at Gate A.
        When: User presses Enter (empty line '\\n').
        Then: Gate A returns HITLResult.CONFIRMED and status is updated.
        """
        app_id = str(uuid.uuid4())
        _insert_application(temp_db, app_id)
        _insert_analysis(temp_db, app_id)
        # Override to draft for Gate A
        temp_db.execute(
            "UPDATE application_analysis SET status='draft' WHERE application_id=?",
            (app_id,),
        )
        temp_db.commit()

        analysis = _make_analysis_dict(app_id)
        analysis["status"] = "draft"
        application = _make_app_dict(app_id)

        result = display_analysis(
            analysis, application,
            conn=temp_db,
            input_fn=io.StringIO("\n"),
            output_fn=io.StringIO(),
        )
        assert result == HITLResult.CONFIRMED

    def test_gate_a_c_still_confirms(self, temp_db):
        """Existing 'c' input still returns CONFIRMED after Enter-to-confirm change."""
        app_id = str(uuid.uuid4())
        _insert_application(temp_db, app_id)
        _insert_analysis(temp_db, app_id)
        temp_db.execute(
            "UPDATE application_analysis SET status='draft' WHERE application_id=?",
            (app_id,),
        )
        temp_db.commit()

        analysis = _make_analysis_dict(app_id)
        analysis["status"] = "draft"
        application = _make_app_dict(app_id)

        result = display_analysis(
            analysis, application,
            conn=temp_db,
            input_fn=io.StringIO("c\n"),
            output_fn=io.StringIO(),
        )
        assert result == HITLResult.CONFIRMED

        row = temp_db.execute(
            "SELECT status FROM application_analysis WHERE application_id=?",
            (app_id,),
        ).fetchone()
        assert row[0] == "confirmed"

    def test_gate_a_e_still_edits(self, temp_db):
        """Existing 'e' input still triggers edit flow after Enter-to-confirm change."""
        app_id = str(uuid.uuid4())
        _insert_application(temp_db, app_id)
        _insert_analysis(temp_db, app_id)
        temp_db.execute(
            "UPDATE application_analysis SET status='draft' WHERE application_id=?",
            (app_id,),
        )
        temp_db.commit()

        analysis = _make_analysis_dict(app_id)
        analysis["status"] = "draft"
        application = _make_app_dict(app_id)

        new_keywords = '["python", "go", "rust"]'
        result = display_analysis(
            analysis, application,
            conn=temp_db,
            input_fn=io.StringIO(f"e\nkeywords\n{new_keywords}\nc\n"),
            output_fn=io.StringIO(),
        )
        # After edit + confirm, the analysis dict gets updated and returns CONFIRMED
        assert result == HITLResult.CONFIRMED

        # Verify the edit was persisted
        row = temp_db.execute(
            "SELECT keywords FROM application_analysis WHERE application_id=?",
            (app_id,),
        ).fetchone()
        stored = json.loads(row[0])
        assert stored == ["python", "go", "rust"]

    def test_gate_a_a_still_aborts(self, temp_db):
        """Existing 'a' input still returns ABORTED after Enter-to-confirm change."""
        app_id = str(uuid.uuid4())
        _insert_application(temp_db, app_id)
        _insert_analysis(temp_db, app_id)
        temp_db.execute(
            "UPDATE application_analysis SET status='draft' WHERE application_id=?",
            (app_id,),
        )
        temp_db.commit()

        analysis = _make_analysis_dict(app_id)
        analysis["status"] = "draft"
        application = _make_app_dict(app_id)

        result = display_analysis(
            analysis, application,
            conn=temp_db,
            input_fn=io.StringIO("a\n"),
            output_fn=io.StringIO(),
        )
        assert result == HITLResult.ABORTED

        row = temp_db.execute(
            "SELECT status FROM application_analysis WHERE application_id=?",
            (app_id,),
        ).fetchone()
        assert row[0] == "draft"

    @pytest.mark.skip(reason="Requires Story 14.5: Enter-to-confirm prompt text update")
    def test_gate_a_prompt_text(self, temp_db):
        """Gate A prompt includes Enter-to-confirm hint in the action line.

        After Story 14.5, prompt should show '[Enter/C]onfirm' or similar
        to indicate Enter is accepted.
        """


class TestGateBEnterConfirm:
    """Gate B (atom selection) Enter-to-confirm tests."""

    def test_gate_b_enter_confirms(self, temp_db):
        """AC5: Empty input (just Enter) at Gate B confirms selection.

        Gate B already defaults empty input to confirm (any non-abort input confirms).
        """
        app_id = str(uuid.uuid4())
        _insert_application(temp_db, app_id)
        _insert_analysis(temp_db, app_id)
        _insert_atoms(temp_db)
        run = _make_run(temp_db, app_id)
        run_id = run["run_id"]

        atoms = _make_scored_atoms([f"mi-atom-{i:03d}" for i in range(1, RESUME_ATOM_COUNT + 1)])
        coverage = []

        selected, aborted = _gate_b(
            temp_db, run_id, atoms, coverage,
            skip_hitl=False,
            input_fn=io.StringIO("\n"),
            output_fn=io.StringIO(),
        )

        assert not aborted
        assert len(selected) == RESUME_ATOM_COUNT

        sel_count = temp_db.execute(
            "SELECT COUNT(*) FROM run_selections WHERE run_id=?", (run_id,)
        ).fetchone()[0]
        assert sel_count == RESUME_ATOM_COUNT

    @pytest.mark.skip(reason="Requires Story 14.5: Enter-to-confirm prompt text update")
    def test_gate_b_prompt_text(self, temp_db):
        """Gate B prompt includes Enter-to-confirm hint."""


class TestGateCEnterConfirm:
    """Gate C (generation review) Enter-to-confirm tests."""

    @pytest.mark.skip(reason="Requires Story 14.5: Enter-to-confirm at Gate C")
    def test_gate_c_enter_renders(self, temp_db):
        """AC5: Empty input (just Enter) at Gate C returns 'render'.

        After Story 14.5, pressing Enter at Gate C should proceed to render.
        """
        app_id = str(uuid.uuid4())
        _insert_application(temp_db, app_id)
        run = _make_run(temp_db, app_id)
        lint = _make_lint_result(pass_=True)

        result, _ = _call_gate_c(
            temp_db, lint, {"must_haves": [], "keywords": []}, [], run, "\n"
        )
        assert result == "render"

    @pytest.mark.skip(reason="Requires Story 14.5: Enter-to-confirm at Gate C")
    def test_gate_c_enter_renders_with_lint_failure(self, temp_db):
        """Enter at Gate C with lint failure still renders (overrides lint)."""
        app_id = str(uuid.uuid4())
        _insert_application(temp_db, app_id)
        run = _make_run(temp_db, app_id)
        lint = _make_lint_result(pass_=False)

        result, _ = _call_gate_c(
            temp_db, lint, {"must_haves": [], "keywords": []}, [], run, "\n"
        )
        assert result == "render"

    def test_gate_c_p_still_previews(self, temp_db):
        """Existing 'p' input still triggers preview after Enter-to-confirm change."""
        app_id = str(uuid.uuid4())
        _insert_application(temp_db, app_id)
        run = _make_run(temp_db, app_id)
        lint = _make_lint_result(pass_=True)

        with patch("pipeline.hitl.webbrowser.open"):
            result, text = _call_gate_c(
                temp_db, lint,
                {"must_haves": [], "keywords": []}, [], run,
                "p\na\n",
            )
        # After preview, user aborted — but preview was triggered
        assert result == "abort"

    def test_gate_c_a_still_aborts(self, temp_db):
        """Existing 'a' input still returns 'abort' after Enter-to-confirm change."""
        app_id = str(uuid.uuid4())
        _insert_application(temp_db, app_id)
        run = _make_run(temp_db, app_id)
        lint = _make_lint_result(pass_=True)

        result, _ = _call_gate_c(
            temp_db, lint, {"must_haves": [], "keywords": []}, [], run, "a\n"
        )
        assert result == "abort"

        row = temp_db.execute(
            "SELECT status FROM runs WHERE run_id=?", (run["run_id"],)
        ).fetchone()
        assert row[0] == "aborted"

    @pytest.mark.skip(reason="Requires Story 14.5: Enter-to-confirm prompt text update")
    def test_gate_c_prompt_text(self, temp_db):
        """Gate C prompt includes Enter-to-confirm/render hint."""
