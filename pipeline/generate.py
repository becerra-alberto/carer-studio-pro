"""Pipeline orchestrator for asset generation (Module E-F integration).

Orchestrates the full generation pipeline from confirmed JD analysis
through PDF delivery in strict sequential order:

    1. Validate confirmed analysis
    2. Create run record
    3. Retrieve and rank atoms
    4. HITL Gate B (atom selection)
    5. Compose resume
    6. Compose cover letter
    7. Lint
    8. HITL Gate C (generation review)
    9. Render PDFs
   10. Deliver files
   11. Finalize run

The pipeline is transactional at the run level: if any stage fails, the
run record is updated to status='failed' with a detailed failure_reason
and no partial outputs are persisted to the delivery directory.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

from pipeline.checklist import run_pre_application_checklist
from pipeline.composer import (
    COVER_LETTER_COMPOSER_PROMPT,
    RESUME_COMPOSER_PROMPT,
    CompositionError,
    compose_cover_letter,
    compose_resume,
)
from pipeline.config import Settings
from pipeline.deliverer import deliver
from pipeline.hitl import display_generation_review
from pipeline.linter import lint_outputs, merge_quality_result
from pipeline.llm import load_prompt
from pipeline.models.analysis import ApplicationAnalysis
from pipeline.models.quality import BulletQualityScore
from pipeline.quality_gate import FAILING_SCORE_THRESHOLD, evaluate_quality, repair_quality
from pipeline.renderer import render_cover_letter_pdf, render_resume_pdf
from pipeline.hybrid_retriever import constrained_rerank, expand_candidates
from pipeline.atom_ops import add_atom
from pipeline.retriever import ScoredAtom, coverage_checklist, rank_atoms

logger = logging.getLogger(__name__)

# Number of atoms to select for each document type in skip-hitl mode
RESUME_ATOM_COUNT = 12
COVER_LETTER_ATOM_COUNT = 5

# Template filenames for version tracking
RESUME_TEMPLATE = "resume_v1.html"
COVER_LETTER_TEMPLATE = "cover_letter_v1.html"
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _get_pipeline_version() -> str:
    """Return git commit hash, or 'dev' if not in a git repo."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
        return "dev"
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return "dev"


def _create_run(
    conn: sqlite3.Connection,
    application_id: str,
    pipeline_version: str,
) -> str:
    """Insert a new in-progress run record and return the run_id."""
    run_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO runs
            (run_id, application_id, status, started_at, pipeline_version)
        VALUES (?, ?, 'in_progress', ?, ?)
        """,
        (run_id, application_id, now, pipeline_version),
    )
    conn.commit()
    return run_id


def _fail_run(
    conn: sqlite3.Connection,
    run_id: str,
    stage: str,
    error: Exception,
) -> None:
    """Update run to failed status. Should be called before re-raising."""
    now = datetime.now(timezone.utc).isoformat()
    failure_reason = f"stage={stage} error={type(error).__name__}: {error}"
    try:
        conn.execute(
            """
            UPDATE runs
            SET status='failed', ended_at=?, failure_reason=?
            WHERE run_id=?
            """,
            (now, failure_reason, run_id),
        )
        conn.commit()
    except Exception:  # noqa: BLE001
        logger.exception("Failed to record failure for run %s", run_id)


def _abort_run_db(conn: sqlite3.Connection, run_id: str) -> None:
    """Update run to aborted status."""
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "UPDATE runs SET status='aborted', ended_at=? WHERE run_id=?",
        (now, run_id),
    )
    conn.commit()


def _save_selection(
    conn: sqlite3.Connection,
    run_id: str,
    scored_atoms: list[ScoredAtom],
) -> None:
    """Persist confirmed atom selection to run_selections table.

    Each row records rank_score, rank_position (1-indexed), reason_codes
    (which scoring components were non-zero), and keywords_covered.
    """
    for pos, atom in enumerate(scored_atoms, 1):
        reason_codes: list[str] = []
        if atom.keyword_coverage_score > 0:
            reason_codes.append("keyword_coverage")
        if atom.domain_fit_score > 0:
            reason_codes.append("domain_fit")
        if atom.impact_score > 0:
            reason_codes.append("impact")
        if atom.leadership_score > 0:
            reason_codes.append("leadership")

        conn.execute(
            """
            INSERT INTO run_selections
                (run_id, atom_id, rank_score, rank_position,
                 reason_codes, keywords_covered)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                atom.atom_id,
                atom.final_score,
                pos,
                json.dumps(reason_codes),
                json.dumps(atom.keywords_covered),
            ),
        )
    conn.commit()


def _template_hash(template_name: str) -> str:
    """Return SHA-256 hex of a template file, or empty string if not found."""
    path = TEMPLATES_DIR / template_name
    if not path.exists():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _display_gate_b(
    ranked_atoms: list[ScoredAtom],
    coverage: list[Any],
    out: TextIO,
    *,
    retrieval_method: str = "keyword",
    pool_size: int | None = None,
) -> None:
    """Display ranked atoms and coverage checklist for Gate B review."""
    if retrieval_method == "hybrid" and pool_size is not None:
        out.write(
            f"=== HITL Gate B: Atom Selection "
            f"({len(ranked_atoms)} selected from {pool_size} candidates, hybrid) ===\n\n"
        )
    else:
        out.write(
            f"=== HITL Gate B: Atom Selection ({len(ranked_atoms)} candidates) ===\n\n"
        )
    for i, atom in enumerate(ranked_atoms[:RESUME_ATOM_COUNT], 1):
        preview = atom.text_canonical[:60]
        if len(atom.text_canonical) > 60:
            preview += "..."
        out.write(
            f"  {i:2d}. [{atom.atom_type:20s}]"
            f" score={atom.final_score:.3f}"
            f" sim={atom.semantic_similarity_score:.2f}"
            f" | {preview}\n"
        )
    out.write("\nCoverage:\n")
    for item in coverage:
        status = "COVERED" if item.covered else "MISSING"
        out.write(f"  [{status}] {item.must_have}\n")
    out.write("\n[Enter=Confirm]  [A]bort > ")
    if hasattr(out, "flush"):
        out.flush()


def _gate_b(
    conn: sqlite3.Connection,
    run_id: str,
    ranked_atoms: list[ScoredAtom],
    coverage: list[Any],
    *,
    skip_hitl: bool = False,
    input_fn: TextIO | None = None,
    output_fn: TextIO | None = None,
    retrieval_method: str = "keyword",
    pool_size: int | None = None,
) -> tuple[list[ScoredAtom], bool]:
    """HITL Gate B: atom selection review.

    In skip-hitl mode, auto-confirms the top-RESUME_ATOM_COUNT selection.
    In interactive mode, displays ranked atoms and coverage, then prompts
    for confirm or abort.

    Returns:
        Tuple of (selected_atoms, aborted). If aborted=True, the run has
        already been marked aborted in the database.
    """
    if skip_hitl:
        selection = ranked_atoms[:RESUME_ATOM_COUNT]
        _save_selection(conn, run_id, selection)
        return selection, False

    out = output_fn or sys.stdout
    inp = input_fn or sys.stdin

    _display_gate_b(
        ranked_atoms,
        coverage,
        out,
        retrieval_method=retrieval_method,
        pool_size=pool_size,
    )

    line = inp.readline()
    if not line:
        _abort_run_db(conn, run_id)
        return [], True

    choice = line.strip().lower()
    if choice in ("a", "abort"):
        _abort_run_db(conn, run_id)
        out.write("Aborted at Gate B.\n")
        return [], True

    # Default: confirm (any other input treated as confirm)
    selection = ranked_atoms[:RESUME_ATOM_COUNT]
    _save_selection(conn, run_id, selection)
    return selection, False


def _scored_atoms_to_dicts(atoms: list[ScoredAtom]) -> list[dict[str, Any]]:
    """Convert ScoredAtom instances to plain dicts for composer/linter/deliverer."""
    return [
        {
            "atom_id": a.atom_id,
            "atom_type": a.atom_type,
            "text_canonical": a.text_canonical,
            "domain_tags": list(a.domain_tags),
            "tool_tags": list(a.tool_tags),
            "keywords_covered": list(a.keywords_covered),
        }
        for a in atoms
    ]


def _post_run_atom_capture(
    conn: sqlite3.Connection,
    coverage: list[Any],
    *,
    skip_hitl: bool = False,
    input_fn: TextIO | None = None,
    output_fn: TextIO | None = None,
) -> int:
    """Prompt user to capture atoms for uncovered must-haves after a run.

    Advisory only — failures do not affect run status.

    Returns the number of atoms created.
    """
    if skip_hitl:
        return 0

    uncovered = [item for item in coverage if not item.covered]
    if not uncovered:
        return 0

    out = output_fn or sys.stdout
    inp = input_fn or sys.stdin

    out.write(
        f"{len(uncovered)} must-haves were uncovered. "
        f"Would you like to add atoms for them now? [y/N]\n"
    )
    if hasattr(out, "flush"):
        out.flush()

    line = inp.readline().strip()
    if line.lower() != "y":
        return 0

    created = 0
    try:
        for item in uncovered:
            out.write(f"\nMust-have: {item.must_have}\n")
            out.write(
                f"Enter atom text for '{item.must_have}' (or press Enter to skip): "
            )
            if hasattr(out, "flush"):
                out.flush()

            text = inp.readline().strip()
            if not text:
                continue

            atom_id = add_atom(
                conn,
                atom_type="achievement",
                text=text,
                context=f"must_have: {item.must_have}",
            )
            out.write(f"Created atom {atom_id} (pending review)\n")
            created += 1
    except KeyboardInterrupt:
        pass

    if created > 0:
        out.write(
            f"\nAdded {created} atoms. Run review-atoms to accept them.\n"
        )

    return created


# ---------------------------------------------------------------------------
# Quality gate helpers
# ---------------------------------------------------------------------------


def _substitute_repaired_bullets(
    resume_dict: dict[str, Any],
    failing_bullets: list[BulletQualityScore],
    repaired_texts: list[str],
) -> None:
    """Substitute repaired bullet texts into resume_dict in-place.

    Parses location strings of the form ``experience[{i}].bullets[{j}]``
    and updates the corresponding bullet's ``text`` field.

    Args:
        resume_dict: Mutable resume JSON dict (modified in-place).
        failing_bullets: Failing BulletQualityScore objects with location fields.
        repaired_texts: Repaired bullet strings, positionally matched to failing_bullets.
    """
    import re as _re
    _loc_re = _re.compile(r"experience\[(\d+)\]\.bullets\[(\d+)\]")

    for score, text in zip(failing_bullets, repaired_texts):
        m = _loc_re.fullmatch(score.location.strip())
        if m is None:
            logger.warning(
                "Could not parse quality bullet location %r; skipping substitution",
                score.location,
            )
            continue
        exp_idx = int(m.group(1))
        bullet_idx = int(m.group(2))
        try:
            experiences = resume_dict["experiences"]
            bullet = experiences[exp_idx]["bullets"][bullet_idx]
            if isinstance(bullet, dict):
                bullet["text"] = text
            else:
                experiences[exp_idx]["bullets"][bullet_idx] = text
        except (KeyError, IndexError, TypeError):
            logger.warning(
                "Could not substitute repaired bullet at %r; skipping",
                score.location,
            )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def run_generation_pipeline(
    conn: sqlite3.Connection,
    application_id: str,
    *,
    skip_hitl: bool = False,
    skip_checklist: bool = False,
    skip_quality_gate: bool = False,
    claude_cli: str | None = None,
    settings: Settings | None = None,
    input_fn: TextIO | None = None,
    output_fn: TextIO | None = None,
) -> dict[str, Any]:
    """Run the full generation pipeline from confirmed JD analysis to PDF delivery.

    Orchestrates Modules C through F in strict sequential order. Each stage's
    output is the next stage's input.

    The pipeline is transactional at the run level:
    - If any stage fails, the run record is updated to status='failed' with
      a structured failure_reason and no partial outputs are persisted.
    - If the user aborts at a HITL gate, the run is marked status='aborted'
      and the function returns without raising.

    Args:
        conn: Open SQLite connection (caller-provided; must have migrations applied).
        application_id: UUID of the application to generate assets for.
        skip_hitl: If True, auto-confirm all HITL gates (for CI/testing).
        skip_checklist: If True, skip the pre-application checklist.
        claude_cli: Optional path to the claude CLI binary (for testing).
        settings: Optional Settings instance; defaults to Settings().
        input_fn: Input stream for HITL interaction (default: sys.stdin).
        output_fn: Output stream for HITL interaction (default: sys.stdout).

    Returns:
        Dict with keys:
            run_id: UUID of the created run record.
            status: Final run status ('success', 'aborted', 'failed').
            delivery_directory: Absolute path to delivery dir, or None on failure.
            timing_breakdown: Per-stage durations in milliseconds.
            prompt_versions: Mapping of prompt filename -> SHA-256 hash.
            model_versions: Mapping of invocation purpose -> model identifier.
            template_versions: Mapping of template filename -> SHA-256 hash.
            pipeline_version: Git commit hash or 'dev'.

    Raises:
        ValueError: If no confirmed analysis exists for application_id.
        CompositionError: If both initial and repair composition fail.
        Exception: Any unexpected exception from a pipeline stage; the run
            record is always updated to status='failed' before re-raising.
    """
    if settings is None:
        settings = Settings()

    pipeline_start = time.monotonic()
    timing: dict[str, int] = {}
    prompt_versions: dict[str, str] = {}
    model_versions: dict[str, str] = {}
    template_versions: dict[str, str] = {}
    pipeline_version = _get_pipeline_version()

    # -------------------------------------------------------------------------
    # Stage 0: Pre-application checklist
    # -------------------------------------------------------------------------
    proceed = run_pre_application_checklist(
        conn,
        application_id,
        settings,
        skip_hitl=skip_hitl,
        skip_checklist=skip_checklist,
        input_fn=input_fn,
        output_fn=output_fn,
    )
    if not proceed:
        return {
            "run_id": None,
            "status": "aborted",
            "delivery_directory": None,
            "timing_breakdown": {},
            "prompt_versions": {},
            "model_versions": {},
            "template_versions": {},
            "pipeline_version": pipeline_version,
        }

    # -------------------------------------------------------------------------
    # Stage 1: Validate confirmed analysis
    # -------------------------------------------------------------------------
    row = conn.execute(
        """
        SELECT
            aa.status, aa.role_archetype, aa.seniority_level,
            aa.rubric, aa.must_haves, aa.nice_to_haves, aa.keywords,
            aa.company_context, aa.role_summary,
            a.company, a.job_title
        FROM application_analysis aa
        JOIN applications a ON a.application_id = aa.application_id
        WHERE aa.application_id = ?
        """,
        (application_id,),
    ).fetchone()

    if row is None:
        raise ValueError(
            f"No analysis found for application_id={application_id!r}. "
            "Run the JD analyzer (Module C) first."
        )

    analysis_status = row[0]

    if analysis_status == "draft":
        if not skip_hitl:
            raise ValueError(
                f"Analysis for application_id={application_id!r} has status='draft'. "
                "Confirm the analysis at HITL Gate A before running generation, "
                "or use skip_hitl=True to auto-confirm."
            )
        # skip_hitl: auto-confirm the draft analysis
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "UPDATE application_analysis SET status='confirmed', updated_at=?"
            " WHERE application_id=?",
            (now, application_id),
        )
        conn.commit()

    elif analysis_status != "confirmed":
        raise ValueError(
            f"Analysis for application_id={application_id!r} has unexpected"
            f" status={analysis_status!r}. Expected 'confirmed'."
        )

    company: str = row[9]
    role: str = row[10]

    analysis_dict: dict[str, Any] = {
        "application_id": application_id,
        "status": "confirmed",
        "role_archetype": row[1],
        "seniority_level": row[2],
        "rubric": json.loads(row[3]),
        "must_haves": json.loads(row[4]),
        "nice_to_haves": json.loads(row[5]),
        "keywords": json.loads(row[6]),
        "company_context": row[7],
        "role_summary": row[8],
    }
    analysis_model = ApplicationAnalysis.model_validate(analysis_dict)

    # -------------------------------------------------------------------------
    # Stage 2: Create run record
    # -------------------------------------------------------------------------
    run_id = _create_run(conn, application_id, pipeline_version)

    current_stage = "init"
    _fail_recorded = False

    def _record_failure(exc: Exception) -> None:
        nonlocal _fail_recorded
        if not _fail_recorded:
            _fail_run(conn, run_id, current_stage, exc)
            _fail_recorded = True

    try:
        # ---------------------------------------------------------------------
        # Stage 3: Retrieve and rank atoms
        # ---------------------------------------------------------------------
        current_stage = "retrieval"
        t0 = time.monotonic()

        # Check if embeddings exist for hybrid retrieval
        try:
            has_embeddings = conn.execute(
                "SELECT COUNT(*) FROM atom_embeddings"
            ).fetchone()[0] > 0
        except sqlite3.OperationalError:
            has_embeddings = False

        if has_embeddings:
            expanded = expand_candidates(conn, analysis_dict)
            pool_size = len(expanded)
            ranked_atoms = constrained_rerank(
                expanded,
                analysis_dict,
                n_select=RESUME_ATOM_COUNT,
            )
            retrieval_method = "hybrid"
        else:
            ranked_atoms = rank_atoms(conn, analysis_dict)
            pool_size = None
            retrieval_method = "keyword"

        timing["retrieval_ms"] = int((time.monotonic() - t0) * 1000)

        coverage = coverage_checklist(analysis_dict.get("must_haves", []), ranked_atoms)

        # ---------------------------------------------------------------------
        # Stage 4: HITL Gate B (atom selection)
        # ---------------------------------------------------------------------
        current_stage = "gate_b"
        selected_atoms, aborted = _gate_b(
            conn,
            run_id,
            ranked_atoms,
            coverage,
            skip_hitl=skip_hitl,
            input_fn=input_fn,
            output_fn=output_fn,
            retrieval_method=retrieval_method,
            pool_size=pool_size,
        )
        if aborted:
            return {
                "run_id": run_id,
                "status": "aborted",
                "delivery_directory": None,
                "timing_breakdown": timing,
                "prompt_versions": prompt_versions,
                "model_versions": model_versions,
                "template_versions": template_versions,
                "pipeline_version": pipeline_version,
            }

        atoms_dicts = _scored_atoms_to_dicts(selected_atoms)
        cl_atoms_dicts = atoms_dicts[:COVER_LETTER_ATOM_COUNT]

        # ---------------------------------------------------------------------
        # Stages 5-6: Compose resume + cover letter (parallel)
        # ---------------------------------------------------------------------
        current_stage = "composition"
        parallel_t0 = time.monotonic()
        _db_path = str(settings.db_path_resolved)

        def _compose_resume_task():
            from pipeline.db.migrator import get_connection as _gc
            t0 = time.monotonic()
            _conn = _gc(_db_path)
            try:
                obj = compose_resume(analysis_dict, atoms_dicts, conn=_conn, claude_cli=claude_cli)
            finally:
                _conn.close()
            elapsed = int((time.monotonic() - t0) * 1000)
            return obj, elapsed

        def _compose_cover_letter_task():
            from pipeline.db.migrator import get_connection as _gc
            t0 = time.monotonic()
            _conn = _gc(_db_path)
            try:
                obj = compose_cover_letter(
                    analysis_dict, cl_atoms_dicts, conn=_conn, claude_cli=claude_cli
                )
            finally:
                _conn.close()
            elapsed = int((time.monotonic() - t0) * 1000)
            return obj, elapsed

        resume_obj = None
        cl_obj = None
        resume_error = None
        cl_error = None

        try:
            executor = ThreadPoolExecutor(max_workers=2)
        except Exception:
            logger.warning(
                "ThreadPoolExecutor init failed, falling back to sequential"
            )
            # Sequential fallback
            current_stage = "composition_resume"
            t0 = time.monotonic()
            resume_obj = compose_resume(
                analysis_dict, atoms_dicts, conn=conn, claude_cli=claude_cli
            )
            timing["composition_resume_ms"] = int(
                (time.monotonic() - t0) * 1000
            )

            current_stage = "composition_cover_letter"
            t0 = time.monotonic()
            cl_obj = compose_cover_letter(
                analysis_dict, cl_atoms_dicts, conn=conn, claude_cli=claude_cli
            )
            timing["composition_cover_letter_ms"] = int(
                (time.monotonic() - t0) * 1000
            )

            timing["composition_parallel_ms"] = int(
                (time.monotonic() - parallel_t0) * 1000
            )
        else:
            with executor:
                resume_future = executor.submit(_compose_resume_task)
                cl_future = executor.submit(_compose_cover_letter_task)

                # Collect both futures — don't short-circuit on first error
                for future in as_completed([resume_future, cl_future]):
                    try:
                        result = future.result()
                    except Exception as exc:
                        if future is resume_future:
                            resume_error = exc
                        else:
                            cl_error = exc
                    else:
                        if future is resume_future:
                            resume_obj, timing["composition_resume_ms"] = result
                        else:
                            cl_obj, timing["composition_cover_letter_ms"] = result

            timing["composition_parallel_ms"] = int(
                (time.monotonic() - parallel_t0) * 1000
            )

            # Surface errors after both futures are collected
            if resume_error is not None:
                current_stage = "composition_resume"
                raise resume_error
            if cl_error is not None:
                current_stage = "composition_cover_letter"
                raise cl_error

        resume_dict = resume_obj.model_dump()
        cl_dict = cl_obj.model_dump()

        # Record prompt and model versions for both compositions
        _, _, resume_prompt_hash = load_prompt(RESUME_COMPOSER_PROMPT)
        prompt_versions[RESUME_COMPOSER_PROMPT] = resume_prompt_hash
        model_versions["resume_composition"] = "claude"

        _, _, cl_prompt_hash = load_prompt(COVER_LETTER_COMPOSER_PROMPT)
        prompt_versions[COVER_LETTER_COMPOSER_PROMPT] = cl_prompt_hash
        model_versions["cover_letter_composition"] = "claude"

        # ---------------------------------------------------------------------
        # Stage 7: Lint
        # ---------------------------------------------------------------------
        current_stage = "lint"
        t0 = time.monotonic()
        lint_result = lint_outputs(resume_dict, cl_dict, analysis_model, settings)
        timing["lint_ms"] = int((time.monotonic() - t0) * 1000)

        # ---------------------------------------------------------------------
        # Stage 7b: Quality gate (runs after structural lint, before Gate C)
        # ---------------------------------------------------------------------
        if not skip_quality_gate:
            current_stage = "quality_gate"
            t0 = time.monotonic()
            quality_result = evaluate_quality(
                resume_dict,
                cl_dict,
                analysis_dict,
                enriched_atoms=None,
            )

            if not quality_result.quality_pass:
                # Single repair attempt on failing bullets
                failing_bullets = [
                    b for b in quality_result.bullet_scores
                    if b.overall < FAILING_SCORE_THRESHOLD
                ]
                if failing_bullets:
                    try:
                        repaired_texts = repair_quality(failing_bullets)
                        _substitute_repaired_bullets(resume_dict, failing_bullets, repaired_texts)
                    except Exception:
                        logger.warning(
                            "Quality repair failed; proceeding with original output",
                            exc_info=True,
                        )
                    else:
                        # Re-evaluate with repaired output
                        quality_result = evaluate_quality(
                            resume_dict,
                            cl_dict,
                            analysis_dict,
                            enriched_atoms=None,
                        )

            lint_result = merge_quality_result(lint_result, quality_result)
            timing["quality_gate_ms"] = int((time.monotonic() - t0) * 1000)

        # ---------------------------------------------------------------------
        # Stage 8: HITL Gate C (generation review)
        # ---------------------------------------------------------------------
        current_stage = "gate_c"
        selection_rows = [
            {"keywords_covered": json.dumps(list(a.keywords_covered))}
            for a in selected_atoms
        ]
        run_record = {"run_id": run_id, "application_id": application_id}

        gate_c_result = display_generation_review(
            lint_result,
            analysis_dict,
            selection_rows,
            run_record,
            resume_dict,
            cl_dict,
            conn=conn,
            settings=settings,
            skip_hitl=skip_hitl,
            input_fn=input_fn,
            output_fn=output_fn,
        )

        if gate_c_result == "abort":
            # display_generation_review already aborted the run in DB
            return {
                "run_id": run_id,
                "status": "aborted",
                "delivery_directory": None,
                "timing_breakdown": timing,
                "prompt_versions": prompt_versions,
                "model_versions": model_versions,
                "template_versions": template_versions,
                "pipeline_version": pipeline_version,
            }

        if gate_c_result == "fail":
            # skip_hitl mode: lint hard-failed and cannot proceed
            lint_fail_error = RuntimeError(
                f"Lint failed with {len(lint_result.failures)} failure(s): "
                f"{lint_result.failures}"
            )
            _record_failure(lint_fail_error)
            raise lint_fail_error

        # gate_c_result == "render" — proceed to rendering

        # ---------------------------------------------------------------------
        # Stage 9: Render PDFs
        # ---------------------------------------------------------------------
        current_stage = "render"
        t0 = time.monotonic()

        _, resume_pdf_path = render_resume_pdf(resume_dict, settings)
        _, cl_pdf_path = render_cover_letter_pdf(cl_dict, settings)
        resume_pdf_bytes = Path(resume_pdf_path).read_bytes()
        cl_pdf_bytes = Path(cl_pdf_path).read_bytes()

        timing["render_ms"] = int((time.monotonic() - t0) * 1000)

        # Record template versions
        for tname in (RESUME_TEMPLATE, COVER_LETTER_TEMPLATE):
            h = _template_hash(tname)
            if h:
                template_versions[tname] = h

        # ---------------------------------------------------------------------
        # Stage 10: Deliver files
        # ---------------------------------------------------------------------
        current_stage = "delivery"
        t0 = time.monotonic()

        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        # Flatten keywords covered across all selected atoms
        keywords_covered: list[str] = []
        seen_kws: set[str] = set()
        for atom in selected_atoms:
            for kw in atom.keywords_covered:
                if kw not in seen_kws:
                    keywords_covered.append(kw)
                    seen_kws.add(kw)

        # Build must-haves coverage map
        must_haves_coverage = {item.must_have: item.covered for item in coverage}

        delivery_dir = deliver(
            run_id=run_id,
            company=company,
            role=role,
            date_str=date_str,
            resume_pdf=resume_pdf_bytes,
            cover_letter_pdf=cl_pdf_bytes,
            resume_dict=resume_dict,
            cover_letter_dict=cl_dict,
            lint_result=lint_result,
            atoms=atoms_dicts,
            keywords_covered=keywords_covered,
            must_haves_coverage=must_haves_coverage,
            prompt_versions=prompt_versions,
            model_versions=model_versions,
            template_versions=template_versions,
            db_conn=conn,
            settings=settings,
        )

        timing["delivery_ms"] = int((time.monotonic() - t0) * 1000)

        # ---------------------------------------------------------------------
        # Stage 11: Finalize run record
        # ---------------------------------------------------------------------
        current_stage = "finalize"
        timing["total_ms"] = int((time.monotonic() - pipeline_start) * 1000)

        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            UPDATE runs
            SET status='success',
                ended_at=?,
                timing_breakdown=?,
                prompt_versions=?,
                model_versions=?,
                template_versions=?,
                pipeline_version=?
            WHERE run_id=?
            """,
            (
                now,
                json.dumps(timing),
                json.dumps(prompt_versions),
                json.dumps(model_versions),
                json.dumps(template_versions),
                pipeline_version,
                run_id,
            ),
        )

        # Upsert run_outputs (deliverer may have already inserted a row)
        lint_report_dict = lint_result.model_dump(by_alias=True)
        conn.execute(
            """
            INSERT INTO run_outputs
                (run_id, resume_pdf_path, cover_letter_pdf_path,
                 resume_json, cover_letter_json, lint_report_json,
                 delivery_directory)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                resume_pdf_path       = excluded.resume_pdf_path,
                cover_letter_pdf_path = excluded.cover_letter_pdf_path,
                resume_json           = excluded.resume_json,
                cover_letter_json     = excluded.cover_letter_json,
                lint_report_json      = excluded.lint_report_json,
                delivery_directory    = excluded.delivery_directory
            """,
            (
                run_id,
                delivery_dir + "/resume.pdf",
                delivery_dir + "/cover_letter.pdf",
                json.dumps(resume_dict),
                json.dumps(cl_dict),
                json.dumps(lint_report_dict),
                delivery_dir,
            ),
        )
        conn.commit()

        logger.info("Pipeline run %s completed → %s", run_id, delivery_dir)

        # -------------------------------------------------------------------
        # Post-run: Atom capture prompt (advisory, non-transactional)
        # -------------------------------------------------------------------
        try:
            _post_run_atom_capture(
                conn,
                coverage,
                skip_hitl=skip_hitl,
                input_fn=input_fn,
                output_fn=output_fn,
            )
        except Exception:  # noqa: BLE001
            logger.debug("Post-run atom capture prompt failed", exc_info=True)

        return {
            "run_id": run_id,
            "status": "success",
            "delivery_directory": delivery_dir,
            "timing_breakdown": timing,
            "prompt_versions": prompt_versions,
            "model_versions": model_versions,
            "template_versions": template_versions,
            "pipeline_version": pipeline_version,
        }

    except Exception as exc:
        _record_failure(exc)
        raise
