"""Regression runner for golden fixture testing (Module H).

Orchestrates per-fixture regression testing against golden expectations.
In mock mode (default), zero LLM calls are made — all composition outputs
come from pre-defined fixture files.

Entry point: run_regressions()
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import sqlite3
import tempfile
import uuid
from pathlib import Path
from typing import Any

from pipeline.config import Settings
from pipeline.db.migrator import get_connection, run_migrations
from pipeline.linter import lint_outputs
from pipeline.llm import LLMInvocationError, LLMParseError, load_prompt
from pipeline.models.analysis import ApplicationAnalysis
from pipeline.retriever import ScoredAtom, coverage_checklist, rank_atoms

logger = logging.getLogger(__name__)

GOLDEN_DIR = Path(__file__).resolve().parent.parent / "tests" / "golden"
RESUME_ATOM_COUNT = 12

# Required files for a valid golden fixture
_REQUIRED_FILES = (
    "jd.txt",
    "atoms.json",
    "expected_analysis.json",
    "expected_selection.json",
    "thresholds.json",
    "metadata.json",
)

# Status ordering for rollup: pass < warn < fail
_STATUS_ORDER = {"pass": 0, "warn": 1, "fail": 2}


def _worst_status(*statuses: str) -> str:
    """Return the worst status from a set of statuses."""
    return max(statuses, key=lambda s: _STATUS_ORDER.get(s, 0))


def _discover_fixtures(fixture_names: list[str] | None = None) -> list[Path]:
    """Discover golden fixture directories.

    If fixture_names is provided, only those named fixtures are returned.
    Otherwise, all valid fixture directories are auto-discovered.
    """
    if not GOLDEN_DIR.is_dir():
        return []

    candidates = []
    for entry in sorted(GOLDEN_DIR.iterdir()):
        if not entry.is_dir():
            continue
        # Check all required files exist
        if all((entry / f).is_file() for f in _REQUIRED_FILES):
            candidates.append(entry)

    if fixture_names is not None:
        name_set = set(fixture_names)
        candidates = [d for d in candidates if d.name in name_set]

    return candidates


def _load_fixture(fixture_dir: Path) -> dict[str, Any]:
    """Load all fixture files from a golden fixture directory."""
    jd_text = (fixture_dir / "jd.txt").read_text(encoding="utf-8")
    atoms = json.loads((fixture_dir / "atoms.json").read_text(encoding="utf-8"))
    expected_analysis = json.loads(
        (fixture_dir / "expected_analysis.json").read_text(encoding="utf-8")
    )
    expected_selection = json.loads(
        (fixture_dir / "expected_selection.json").read_text(encoding="utf-8")
    )
    thresholds = json.loads(
        (fixture_dir / "thresholds.json").read_text(encoding="utf-8")
    )
    metadata = json.loads(
        (fixture_dir / "metadata.json").read_text(encoding="utf-8")
    )

    result: dict[str, Any] = {
        "jd_text": jd_text,
        "atoms": atoms,
        "expected_analysis": expected_analysis,
        "expected_selection": expected_selection,
        "thresholds": thresholds,
        "metadata": metadata,
    }

    # Mock composition responses (optional in discovery, required for mock mode)
    mock_resume_path = fixture_dir / "mock_resume_response.json"
    if mock_resume_path.is_file():
        result["mock_resume"] = json.loads(
            mock_resume_path.read_text(encoding="utf-8")
        )

    mock_cl_path = fixture_dir / "mock_cover_letter_response.json"
    if mock_cl_path.is_file():
        result["mock_cover_letter"] = json.loads(
            mock_cl_path.read_text(encoding="utf-8")
        )

    return result


def _seed_temp_db(
    db_path: str,
    fixture: dict[str, Any],
    application_id: str,
    *,
    seed_analysis: bool = True,
) -> None:
    """Seed a temporary database with fixture data."""
    conn = get_connection(db_path)
    try:
        metadata = fixture["metadata"]
        jd_text = fixture["jd_text"]
        atoms = fixture["atoms"]
        expected_analysis = fixture["expected_analysis"]

        now = datetime.datetime.now(datetime.timezone.utc).isoformat()

        # Insert application record
        conn.execute(
            """INSERT INTO applications
               (application_id, source, source_url, captured_at,
                company, job_title, description, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                application_id,
                "manual",
                "",
                now,
                metadata.get("company", "Test Company"),
                metadata.get("role_title", "Test Role"),
                jd_text,
                "captured",
            ),
        )

        # Collect unique role_ids from atoms and insert roles
        role_ids_seen: set[str] = set()
        for atom in atoms:
            role_id = atom.get("role_id")
            if role_id and role_id not in role_ids_seen:
                role_ids_seen.add(role_id)
                conn.execute(
                    """INSERT OR IGNORE INTO roles
                       (role_id, company, title)
                       VALUES (?, ?, ?)""",
                    (role_id, metadata.get("company", "Test Company"), "Test Role"),
                )

        # Insert atoms
        for atom in atoms:
            domain_tags = json.dumps(atom.get("domain_tags", []))
            tool_tags = json.dumps(atom.get("tool_tags", []))
            conn.execute(
                """INSERT INTO atoms
                   (atom_id, role_id, atom_type, text_canonical,
                    domain_tags, tool_tags, strength_score,
                    review_status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    atom["atom_id"],
                    atom.get("role_id"),
                    atom["atom_type"],
                    atom["text_canonical"],
                    domain_tags,
                    tool_tags,
                    atom.get("strength_score"),
                    "accepted",
                    now,
                    now,
                ),
            )

        # Insert application_analysis (skipped in live mode so analyze_jd can create fresh)
        if seed_analysis:
            analysis = expected_analysis.copy()
            analysis["application_id"] = application_id
            conn.execute(
                """INSERT INTO application_analysis
                   (application_id, role_archetype, seniority_level, status,
                    rubric, must_haves, nice_to_haves, keywords,
                    company_context, role_summary, analysis_version,
                    created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    application_id,
                    analysis.get("role_archetype", "other"),
                    analysis.get("seniority_level", "mid"),
                    "confirmed",
                    json.dumps(analysis.get("rubric", {})),
                    json.dumps(analysis.get("must_haves", [])),
                    json.dumps(analysis.get("nice_to_haves", [])),
                    json.dumps(analysis.get("keywords", [])),
                    analysis.get("company_context", ""),
                    analysis.get("role_summary", ""),
                    "regression-fixture",
                    now,
                    now,
                ),
            )

        conn.commit()
    finally:
        conn.close()


def _compare_analysis(
    expected: dict[str, Any],
    actual: dict[str, Any],
    application_id: str,
) -> tuple[str, dict[str, Any]]:
    """Compare expected vs actual analysis, return (status, diffs).

    In mock mode, actual == expected, so diffs should be zero.
    """
    diffs: dict[str, Any] = {}

    # Compare key fields
    fields_to_compare = [
        "role_archetype",
        "seniority_level",
        "rubric",
        "must_haves",
        "nice_to_haves",
        "keywords",
        "company_context",
        "role_summary",
    ]
    for field in fields_to_compare:
        expected_val = expected.get(field)
        actual_val = actual.get(field)
        if expected_val != actual_val:
            diffs[field] = {"expected": expected_val, "actual": actual_val}

    status = "pass" if not diffs else "fail"
    return status, diffs


def _compare_selection(
    expected_atom_ids: list[str],
    actual_atom_ids: list[str],
) -> tuple[str, dict[str, Any]]:
    """Compare expected vs actual atom selection, return (status, diffs).

    - Exact match: pass
    - Same atom_ids, different order: warn
    - Atoms added or removed: fail
    """
    diffs: dict[str, Any] = {
        "expected": expected_atom_ids,
        "actual": actual_atom_ids,
    }

    if expected_atom_ids == actual_atom_ids:
        return "pass", diffs

    expected_set = set(expected_atom_ids)
    actual_set = set(actual_atom_ids)

    if expected_set == actual_set:
        # Same atoms, different order
        diffs["reordered"] = True
        return "warn", diffs

    # Different atoms
    added = sorted(actual_set - expected_set)
    removed = sorted(expected_set - actual_set)
    diffs["added"] = added
    diffs["removed"] = removed
    return "fail", diffs


def _check_lint_thresholds(
    lint_result: Any,
    thresholds: dict[str, Any],
    selected_atoms: list[ScoredAtom],
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Check lint scores against fixture thresholds.

    Returns (status, scores_dict, threshold_results).
    """
    scores = lint_result.scores
    scores_dict = {
        "keyword_coverage": scores.keyword_coverage,
        "quantification_rate": scores.quantification_rate,
        "repetition_count": scores.repetition_count,
        "estimated_resume_pages": scores.estimated_resume_pages,
        "estimated_cover_letter_pages": scores.estimated_cover_letter_pages,
        "readability_grade": scores.readability_grade,
    }

    threshold_results: dict[str, Any] = {}
    all_pass = True

    # keyword_coverage >= min_keyword_coverage
    min_kw = thresholds.get("min_keyword_coverage", 0.0)
    kw_pass = scores.keyword_coverage >= min_kw
    threshold_results["keyword_coverage"] = {
        "actual": scores.keyword_coverage,
        "threshold": min_kw,
        "pass": kw_pass,
    }
    if not kw_pass:
        all_pass = False

    # quantification_rate >= min_quantification_rate
    min_quant = thresholds.get("min_quantification_rate", 0.0)
    quant_pass = scores.quantification_rate >= min_quant
    threshold_results["quantification_rate"] = {
        "actual": scores.quantification_rate,
        "threshold": min_quant,
        "pass": quant_pass,
    }
    if not quant_pass:
        all_pass = False

    # estimated_resume_pages <= max_estimated_pages_resume
    max_pages = thresholds.get("max_estimated_pages_resume", 2.0)
    pages_pass = scores.estimated_resume_pages <= max_pages
    threshold_results["estimated_resume_pages"] = {
        "actual": scores.estimated_resume_pages,
        "threshold": max_pages,
        "pass": pages_pass,
    }
    if not pages_pass:
        all_pass = False

    # must-haves covered count
    required_mh_count = thresholds.get("required_must_haves_covered", 0)
    if required_mh_count > 0:
        # We need the analysis to get must_haves, but we check via coverage_checklist
        # at the caller level. For now, mark as pass (checked in run_fixture).
        threshold_results["must_haves_covered"] = {
            "note": "checked_at_fixture_level",
            "pass": True,
        }

    # required atom types present in selection
    required_types = thresholds.get("required_atom_types_present", [])
    if required_types:
        actual_types = {a.atom_type for a in selected_atoms}
        missing_types = [t for t in required_types if t not in actual_types]
        types_pass = len(missing_types) == 0
        threshold_results["required_atom_types_present"] = {
            "required": required_types,
            "actual": sorted(actual_types),
            "missing": missing_types,
            "pass": types_pass,
        }
        if not types_pass:
            all_pass = False

    status = "pass" if all_pass else "fail"
    return status, scores_dict, threshold_results


def _get_prompt_versions() -> dict[str, str]:
    """Collect current prompt versions (SHA-256 hashes)."""
    versions: dict[str, str] = {}
    prompt_names = [
        "jd_analyzer_v1.md",
        "resume_composer_v1.md",
        "cover_letter_composer_v1.md",
    ]
    for name in prompt_names:
        try:
            _, _, file_hash = load_prompt(name)
            versions[name] = file_hash
        except FileNotFoundError:
            versions[name] = "not_found"
    return versions


def _scored_atoms_to_dicts(atoms: list[ScoredAtom]) -> list[dict[str, Any]]:
    """Convert ScoredAtom dataclass instances to dicts for composer functions."""
    return [
        {
            "atom_id": a.atom_id,
            "atom_type": a.atom_type,
            "text_canonical": a.text_canonical,
            "role_id": a.role_id,
            "domain_tags": a.domain_tags,
            "tool_tags": a.tool_tags,
            "strength_score": a.strength_score,
        }
        for a in atoms
    ]


def _fail_result(
    fixture_name: str,
    error: Exception,
    *,
    analysis_status: str = "fail",
    selection_status: str = "fail",
    lint_status: str = "fail",
    analysis_diffs: dict[str, Any] | None = None,
    selection_diffs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a fail result dict for a fixture that encountered an error."""
    error_info = {"error": str(error), "error_type": type(error).__name__}
    return {
        "fixture_name": fixture_name,
        "analysis_status": analysis_status,
        "selection_status": selection_status,
        "lint_status": lint_status,
        "overall_status": "fail",
        "analysis_diffs": analysis_diffs if analysis_diffs is not None else error_info,
        "selection_diffs": selection_diffs if selection_diffs is not None else {},
        "lint_scores": {},
        "lint_threshold_results": {},
    }


def _run_fixture(
    fixture_dir: Path,
    *,
    live: bool = False,
) -> dict[str, Any]:
    """Run regression testing for a single fixture.

    Returns a dict with fixture results including analysis_status,
    selection_status, lint_status, overall_status, and diff details.
    """
    fixture_name = fixture_dir.name
    fixture = _load_fixture(fixture_dir)
    application_id = f"regression-{fixture_name}-{uuid.uuid4().hex[:8]}"

    # Create isolated temp DB
    tmp_db = tempfile.NamedTemporaryFile(
        suffix=".db", prefix=f"regression_{fixture_name}_", delete=False
    )
    tmp_db_path = tmp_db.name
    tmp_db.close()

    try:
        # Apply migrations
        run_migrations(db_path=tmp_db_path)

        # Seed temp DB (skip analysis when live so analyze_jd can create fresh)
        _seed_temp_db(
            tmp_db_path, fixture, application_id, seed_analysis=not live
        )

        conn = get_connection(tmp_db_path)
        try:
            expected_analysis = fixture["expected_analysis"]

            # Step 4: Analysis
            if live:
                try:
                    from pipeline.analyzer import analyze_jd

                    live_analysis = analyze_jd(
                        conn, application_id, skip_hitl=True
                    )
                    analysis_dict = live_analysis.copy()

                    # Compare live output against golden expected
                    analysis_status, analysis_diffs = _compare_analysis(
                        expected_analysis, analysis_dict, application_id
                    )

                    # Confirm the analysis for downstream retrieval
                    conn.execute(
                        "UPDATE application_analysis SET status = 'confirmed' "
                        "WHERE application_id = ?",
                        (application_id,),
                    )
                    conn.commit()
                except (LLMInvocationError, LLMParseError, Exception) as exc:
                    logger.warning(
                        "Live analysis failed for %s: %s", fixture_name, exc
                    )
                    return _fail_result(fixture_name, exc)
            else:
                # Mock mode: use expected analysis as actual
                analysis_dict = expected_analysis.copy()
                analysis_dict["application_id"] = application_id
                analysis_status, analysis_diffs = _compare_analysis(
                    expected_analysis, analysis_dict, application_id
                )

            # Step 5: Retrieval + reranking (identical for both modes)
            embedding_count = conn.execute(
                "SELECT COUNT(*) FROM atom_embeddings"
            ).fetchone()[0]

            if embedding_count > 0:
                from pipeline.hybrid_retriever import expand_candidates

                try:
                    from pipeline.hybrid_retriever import constrained_rerank

                    expanded = expand_candidates(conn, analysis_dict)
                    ranked = constrained_rerank(
                        expanded, analysis_dict, n_select=RESUME_ATOM_COUNT
                    )
                except ImportError:
                    expanded = expand_candidates(conn, analysis_dict)
                    ranked = sorted(
                        expanded, key=lambda a: a.final_score, reverse=True
                    )[:RESUME_ATOM_COUNT]
            else:
                all_ranked = rank_atoms(conn, analysis_dict)
                ranked = all_ranked[:RESUME_ATOM_COUNT]

            actual_atom_ids = [a.atom_id for a in ranked]

            # Compare against expected selection
            expected_selection = fixture["expected_selection"]
            expected_atom_ids = expected_selection["ranked_atom_ids"][
                :RESUME_ATOM_COUNT
            ]

            selection_status, selection_diffs = _compare_selection(
                expected_atom_ids, actual_atom_ids
            )

            # Step 6: Composition
            if live:
                try:
                    from pipeline.composer import (
                        CompositionError,
                        compose_cover_letter,
                        compose_resume,
                    )

                    atom_dicts = _scored_atoms_to_dicts(ranked)
                    role_ids = {a.role_id for a in ranked if a.role_id}
                    distinct_role_count = max(1, len(role_ids))

                    resume_obj = compose_resume(
                        analysis_dict,
                        atom_dicts,
                        distinct_role_count=distinct_role_count,
                    )
                    cover_letter_obj = compose_cover_letter(
                        analysis_dict, atom_dicts
                    )

                    resume_dict = resume_obj.model_dump()
                    cover_letter_dict = cover_letter_obj.model_dump()
                except (
                    LLMInvocationError,
                    LLMParseError,
                    CompositionError,
                    Exception,
                ) as exc:
                    logger.warning(
                        "Live composition failed for %s: %s", fixture_name, exc
                    )
                    return _fail_result(
                        fixture_name,
                        exc,
                        analysis_status=analysis_status,
                        selection_status=selection_status,
                        analysis_diffs=analysis_diffs,
                        selection_diffs=selection_diffs,
                    )
            else:
                # Mock mode: use fixture composition responses
                resume_dict = fixture.get("mock_resume", {})
                cover_letter_dict = fixture.get("mock_cover_letter", {})

            # Step 7: Linting (identical for both modes)
            analysis_model = ApplicationAnalysis.model_validate(analysis_dict)

            settings = Settings()
            lint_result = lint_outputs(
                resume_dict, cover_letter_dict, analysis_model, settings
            )

            # Check thresholds
            thresholds = fixture["thresholds"]

            must_haves = analysis_dict.get("must_haves", [])
            coverage = coverage_checklist(must_haves, ranked)
            covered_count = sum(1 for c in coverage if c.covered)
            required_mh = thresholds.get("required_must_haves_covered", 0)

            lint_status, lint_scores, lint_threshold_results = (
                _check_lint_thresholds(lint_result, thresholds, ranked)
            )

            mh_pass = covered_count >= required_mh
            lint_threshold_results["must_haves_covered"] = {
                "actual": covered_count,
                "threshold": required_mh,
                "pass": mh_pass,
            }
            if not mh_pass:
                lint_status = "fail"

            # Step 8: Compute per-fixture overall status
            overall_status = _worst_status(
                analysis_status, selection_status, lint_status
            )

            return {
                "fixture_name": fixture_name,
                "analysis_status": analysis_status,
                "selection_status": selection_status,
                "lint_status": lint_status,
                "overall_status": overall_status,
                "analysis_diffs": analysis_diffs,
                "selection_diffs": selection_diffs,
                "lint_scores": lint_scores,
                "lint_threshold_results": lint_threshold_results,
            }

        finally:
            conn.close()
    finally:
        # Clean up temp DB
        try:
            os.unlink(tmp_db_path)
        except OSError:
            pass


def _store_results(
    db_path: str,
    run_id: str,
    started_at: str,
    ended_at: str,
    prompt_versions: dict[str, str],
    fixture_names: list[str],
    overall_status: str,
    report_json: str,
    mode: str,
    fixture_results: list[dict[str, Any]],
) -> None:
    """Write regression results to the target database."""
    conn = get_connection(db_path)
    try:
        conn.execute(
            """INSERT INTO regression_runs
               (regression_run_id, started_at, ended_at, prompt_versions,
                fixture_names, overall_status, report_json, mode)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id,
                started_at,
                ended_at,
                json.dumps(prompt_versions),
                json.dumps(fixture_names),
                overall_status,
                report_json,
                mode,
            ),
        )

        for result in fixture_results:
            conn.execute(
                """INSERT INTO regression_fixture_results
                   (regression_run_id, fixture_name, analysis_status,
                    selection_status, lint_status, overall_status,
                    analysis_diffs, selection_diffs,
                    lint_scores, lint_threshold_results)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run_id,
                    result["fixture_name"],
                    result["analysis_status"],
                    result["selection_status"],
                    result["lint_status"],
                    result["overall_status"],
                    json.dumps(result.get("analysis_diffs", {})),
                    json.dumps(result.get("selection_diffs", {})),
                    json.dumps(result.get("lint_scores", {})),
                    json.dumps(result.get("lint_threshold_results", {})),
                ),
            )

        conn.commit()
    finally:
        conn.close()


def _format_report(
    started_at: str,
    prompt_versions: dict[str, str],
    fixture_results: list[dict[str, Any]],
    overall_status: str,
) -> str:
    """Format the terminal report per PRD FR-13."""
    lines: list[str] = []
    lines.append(f"=== Regression Report: {started_at} ===")

    # Prompt versions
    pv_parts = []
    for name, version_hash in sorted(prompt_versions.items()):
        short_name = name.replace(".md", "")
        short_hash = version_hash[:8] if version_hash != "not_found" else "N/A"
        pv_parts.append(f"{short_name} ({short_hash})")
    lines.append(f"Prompt versions: {', '.join(pv_parts)}")

    total = len(fixture_results)
    pass_count = sum(1 for r in fixture_results if r["overall_status"] == "pass")
    warn_count = sum(1 for r in fixture_results if r["overall_status"] == "warn")
    fail_count = sum(1 for r in fixture_results if r["overall_status"] == "fail")
    lines.append(
        f"Fixtures: {total}  Pass: {pass_count}  Warn: {warn_count}  Fail: {fail_count}"
    )
    lines.append("")

    for result in fixture_results:
        status_label = result["overall_status"].upper()
        lines.append(f"FIXTURE: {result['fixture_name']:<30} {status_label}")

        # Analysis
        a_status = result["analysis_status"].upper()
        a_detail = "no diffs" if result["analysis_status"] == "pass" else "diffs found"
        lines.append(f"  Analysis:  {a_status} ({a_detail})")

        # Selection
        s_status = result["selection_status"].upper()
        lines.append(f"  Selection: {s_status}")

        # Lint
        l_status = result["lint_status"].upper()
        lint_scores = result.get("lint_scores", {})
        kw_cov = lint_scores.get("keyword_coverage", 0)
        thresholds = result.get("lint_threshold_results", {})
        kw_threshold = thresholds.get("keyword_coverage", {}).get("threshold", 0)
        lines.append(
            f"  Lint:      {l_status} (keyword_coverage {kw_cov:.2f} >= {kw_threshold:.2f})"
        )
        lines.append("")

    lines.append(f"Overall: {overall_status.upper()}")
    return "\n".join(lines)


def run_regressions(
    fixture_names: list[str] | None = None,
    *,
    live: bool = False,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Run regression tests against golden fixtures.

    Args:
        fixture_names: Optional list of fixture names to run. If None, all
            discovered fixtures are run.
        live: If True, make real LLM calls. If False (default), use mock mode.
        db_path: Path to the database for storing results. Defaults to
            data/pipeline.db.

    Returns:
        Dict with regression run metadata and per-fixture results.
    """
    started_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    run_id = f"reg-{uuid.uuid4().hex[:12]}"
    mode = "live" if live else "mock"

    # Discover fixtures
    fixture_dirs = _discover_fixtures(fixture_names)
    if not fixture_dirs:
        logger.warning("No golden fixtures found")
        return {
            "regression_run_id": run_id,
            "started_at": started_at,
            "fixture_names": [],
            "overall_status": "pass",
            "fixture_results": [],
            "mode": mode,
        }

    # Collect prompt versions
    prompt_versions = _get_prompt_versions()

    # Run each fixture
    fixture_results: list[dict[str, Any]] = []
    for fixture_dir in fixture_dirs:
        result = _run_fixture(fixture_dir, live=live)
        fixture_results.append(result)

    # Compute overall status
    if fixture_results:
        overall_status = _worst_status(
            *(r["overall_status"] for r in fixture_results)
        )
    else:
        overall_status = "pass"

    ended_at = datetime.datetime.now(datetime.timezone.utc).isoformat()

    # Format report
    report = _format_report(
        started_at, prompt_versions, fixture_results, overall_status
    )

    # Print report
    print(report)

    # Store results
    target_db = db_path or os.path.join(os.getcwd(), "data", "pipeline.db")
    actual_fixture_names = [r["fixture_name"] for r in fixture_results]

    try:
        _store_results(
            target_db,
            run_id,
            started_at,
            ended_at,
            prompt_versions,
            actual_fixture_names,
            overall_status,
            report,
            mode,
            fixture_results,
        )
    except Exception as exc:
        logger.warning("Failed to store regression results: %s", exc)

    return {
        "regression_run_id": run_id,
        "started_at": started_at,
        "ended_at": ended_at,
        "prompt_versions": prompt_versions,
        "fixture_names": actual_fixture_names,
        "overall_status": overall_status,
        "fixture_results": fixture_results,
        "report": report,
        "mode": mode,
    }


# Metric direction: True means higher is better, False means lower is better
_METRIC_HIGHER_IS_BETTER = {
    "keyword_coverage": True,
    "quantification_rate": True,
    "estimated_resume_pages": False,
    "estimated_cover_letter_pages": False,
    "readability_grade": False,
}

_DIFF_METRICS = list(_METRIC_HIGHER_IS_BETTER.keys())


def diff_regression_reports(
    baseline_id: str,
    current_id: str,
    conn: sqlite3.Connection,
) -> dict[str, Any]:
    """Compare two regression runs and produce a structured diff.

    Args:
        baseline_id: Regression run ID to use as the baseline.
        current_id: Regression run ID to compare against the baseline.
        conn: SQLite connection to the database containing regression results.

    Returns:
        Structured dict with changed prompts, per-fixture metric/selection
        diffs, and a net summary of improved/regressed/unchanged fixtures.

    Raises:
        ValueError: If either run ID is not found in the database.
    """
    # 1. Load both runs
    baseline_row = conn.execute(
        "SELECT prompt_versions, fixture_names FROM regression_runs "
        "WHERE regression_run_id = ?",
        (baseline_id,),
    ).fetchone()
    if baseline_row is None:
        raise ValueError(f"Baseline regression run not found: {baseline_id}")

    current_row = conn.execute(
        "SELECT prompt_versions, fixture_names FROM regression_runs "
        "WHERE regression_run_id = ?",
        (current_id,),
    ).fetchone()
    if current_row is None:
        raise ValueError(f"Current regression run not found: {current_id}")

    baseline_prompts = json.loads(baseline_row[0])
    current_prompts = json.loads(current_row[0])
    baseline_fixtures = json.loads(baseline_row[1])
    current_fixtures = json.loads(current_row[1])

    # 2. Compare prompt versions
    changed_prompts: list[dict[str, Any]] = []
    all_prompt_names = sorted(set(baseline_prompts.keys()) | set(current_prompts.keys()))
    for name in all_prompt_names:
        baseline_hash = baseline_prompts.get(name)
        current_hash = current_prompts.get(name)
        if baseline_hash != current_hash:
            changed_prompts.append({
                "prompt": name,
                "baseline_version": baseline_hash,
                "current_version": current_hash,
            })

    # 3. Per-fixture comparison
    common_fixtures = sorted(set(baseline_fixtures) & set(current_fixtures))
    fixtures_diff: dict[str, Any] = {}

    for fixture_name in common_fixtures:
        baseline_fr = conn.execute(
            "SELECT selection_diffs, lint_scores, lint_threshold_results "
            "FROM regression_fixture_results "
            "WHERE regression_run_id = ? AND fixture_name = ?",
            (baseline_id, fixture_name),
        ).fetchone()

        current_fr = conn.execute(
            "SELECT selection_diffs, lint_scores, lint_threshold_results "
            "FROM regression_fixture_results "
            "WHERE regression_run_id = ? AND fixture_name = ?",
            (current_id, fixture_name),
        ).fetchone()

        if baseline_fr is None or current_fr is None:
            continue

        baseline_selection = json.loads(baseline_fr[0]) if baseline_fr[0] else {}
        current_selection = json.loads(current_fr[0]) if current_fr[0] else {}
        baseline_scores = json.loads(baseline_fr[1]) if baseline_fr[1] else {}
        current_scores = json.loads(current_fr[1]) if current_fr[1] else {}
        current_thresholds = json.loads(current_fr[2]) if current_fr[2] else {}

        # Selection changes: compare actual atom lists
        baseline_atoms = baseline_selection.get("actual", [])
        current_atoms = current_selection.get("actual", [])
        baseline_set = set(baseline_atoms)
        current_set = set(current_atoms)

        added = sorted(current_set - baseline_set)
        removed = sorted(baseline_set - current_set)

        rank_changes: list[dict[str, Any]] = []
        for atom_id in sorted(baseline_set & current_set):
            baseline_rank = baseline_atoms.index(atom_id)
            current_rank = current_atoms.index(atom_id)
            if baseline_rank != current_rank:
                rank_changes.append({
                    "atom_id": atom_id,
                    "baseline_rank": baseline_rank,
                    "current_rank": current_rank,
                })

        selection_changes = {
            "added": added,
            "removed": removed,
            "rank_changes": rank_changes,
        }

        # Metric changes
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

            entry: dict[str, Any] = {
                "baseline": baseline_val,
                "current": current_val,
                "delta": round(delta, 6),
                "direction": direction,
            }

            # Threshold breach check from current run
            if metric in current_thresholds:
                thresh_info = current_thresholds[metric]
                if isinstance(thresh_info, dict) and not thresh_info.get("pass", True):
                    entry["threshold_breach"] = thresh_info.get("threshold")

            metric_changes[metric] = entry

        # Fixture direction
        directions = [mc["direction"] for mc in metric_changes.values()]
        if any(d == "regressed" for d in directions):
            fixture_direction = "regressed"
        elif all(d == "unchanged" for d in directions):
            fixture_direction = "unchanged"
        else:
            fixture_direction = "improved"

        fixtures_diff[fixture_name] = {
            "selection_changes": selection_changes,
            "metric_changes": metric_changes,
            "fixture_direction": fixture_direction,
        }

    # 4. Net summary
    fixture_directions = [f["fixture_direction"] for f in fixtures_diff.values()]
    net_summary = {
        "improved": sum(1 for d in fixture_directions if d == "improved"),
        "regressed": sum(1 for d in fixture_directions if d == "regressed"),
        "unchanged": sum(1 for d in fixture_directions if d == "unchanged"),
    }

    return {
        "baseline_id": baseline_id,
        "current_id": current_id,
        "changed_prompts": changed_prompts,
        "fixtures": fixtures_diff,
        "net_summary": net_summary,
    }


def _format_diff_report(diff: dict[str, Any]) -> str:
    """Format a diff result dict into terminal output per FR-14."""
    lines: list[str] = []
    lines.append(f"=== Diff: {diff['baseline_id']} -> {diff['current_id']} ===")
    lines.append("")

    if diff["changed_prompts"]:
        parts = []
        for cp in diff["changed_prompts"]:
            name = cp["prompt"].replace(".md", "")
            b_hash = cp["baseline_version"][:8] if cp["baseline_version"] else "N/A"
            c_hash = cp["current_version"][:8] if cp["current_version"] else "N/A"
            parts.append(f"{name} {b_hash} -> {c_hash}")
        lines.append(f"Changed prompts: {', '.join(parts)}")
    else:
        lines.append("Changed prompts: none")
    lines.append("")

    for fixture_name, fixture_data in diff["fixtures"].items():
        lines.append(f"FIXTURE: {fixture_name}")

        sel = fixture_data["selection_changes"]
        if sel["added"] or sel["removed"]:
            parts = []
            for atom_id in sel["added"]:
                parts.append(f"atom {atom_id[:6]} added")
            for atom_id in sel["removed"]:
                parts.append(f"atom {atom_id[:6]} removed")
            lines.append(f"  Selection:        {', '.join(parts)}")
        else:
            lines.append("  Selection:        no change")

        for metric, mc in fixture_data["metric_changes"].items():
            delta_sign = "+" if mc["delta"] >= 0 else ""
            threshold_note = ""
            if "threshold_breach" in mc:
                threshold_note = f" (threshold {mc['threshold_breach']:.2f})"
            lines.append(
                f"  {metric + ':':22s} {mc['baseline']:.2f} -> {mc['current']:.2f}  "
                f"({delta_sign}{mc['delta']:.2f}) {mc['direction']}{threshold_note}"
            )

        lines.append("")

    ns = diff["net_summary"]
    lines.append(
        f"Net: {ns['improved']} fixture improved, "
        f"{ns['regressed']} regressed, {ns['unchanged']} unchanged"
    )

    return "\n".join(lines)


def pin_prompts(
    run_id: str,
    conn: sqlite3.Connection,
) -> dict[str, Any]:
    """Extract prompt version info from a historical run for reproducibility.

    Args:
        run_id: Run ID (from runs or regression_runs table).
        conn: SQLite connection to the database.

    Returns:
        Dict with prompt filenames, stored/current hashes, match status,
        reproduction command, and warnings for modified prompts.

    Raises:
        ValueError: If the run ID is not found in either table.
    """
    # 1. Try runs table first
    row = conn.execute(
        "SELECT run_id, prompt_versions, application_id FROM runs WHERE run_id = ?",
        (run_id,),
    ).fetchone()

    source_table = "runs"
    application_id = None

    if row is not None:
        prompt_versions_raw = row[1]
        application_id = row[2]
    else:
        # Try regression_runs
        row = conn.execute(
            "SELECT regression_run_id, prompt_versions FROM regression_runs "
            "WHERE regression_run_id = ?",
            (run_id,),
        ).fetchone()

        if row is None:
            raise ValueError(f"Run not found: {run_id}")

        source_table = "regression_runs"
        prompt_versions_raw = row[1]

    # 2. Parse prompt_versions
    prompt_versions = json.loads(prompt_versions_raw) if prompt_versions_raw else {}

    # 3. Resolve each prompt and compare hashes
    result_versions: dict[str, Any] = {}
    warnings: list[str] = []

    for prompt_name, stored_hash in prompt_versions.items():
        try:
            _, _, current_hash = load_prompt(prompt_name)
            matches = stored_hash == current_hash
            result_versions[prompt_name] = {
                "hash": stored_hash,
                "current_hash": current_hash,
                "matches": matches,
            }
            if not matches:
                warnings.append(f"{prompt_name} has been modified since this run")
        except FileNotFoundError:
            result_versions[prompt_name] = {
                "hash": stored_hash,
                "current_hash": None,
                "matches": False,
            }
            warnings.append(f"{prompt_name} not found in prompts directory")

    # 4. Build reproduction command
    db_path_row = conn.execute("PRAGMA database_list").fetchone()
    db_path = db_path_row[2] if db_path_row else "<db_path>"

    if source_table == "runs" and application_id:
        reproduction_command = (
            f"generate-assets --application_id {application_id} "
            f"--skip-hitl --db {db_path}"
        )
    else:
        reproduction_command = f"run-regressions --db {db_path}"

    return {
        "run_id": run_id,
        "prompt_versions": result_versions,
        "reproduction_command": reproduction_command,
        "warnings": warnings,
    }
