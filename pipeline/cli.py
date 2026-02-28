"""CLI entry points for the pipeline. Thin wrappers that delegate to implementation modules."""

from __future__ import annotations

import argparse
import logging
import sys


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--debug",
        action="store_true",
        default=False,
        help="Set log level to DEBUG",
    )


def _configure_logging(debug: bool) -> None:
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(level=level, format="%(levelname)s: %(message)s", force=True)
    logging.getLogger().setLevel(level)


def ingest_artifacts(argv: list[str] | None = None) -> None:
    """Process career documents from the inbox directory."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="ingest-artifacts",
        description="Scan inbox for career documents (PDF, DOCX, TXT, MD), "
        "extract text, normalize, segment, and store in the local SQLite database. "
        "Files already processed (by SHA-256 hash) are skipped automatically.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    parser.add_argument(
        "--inbox",
        default=None,
        help="Path to inbox directory (default: ./user_docs/)",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        default=False,
        help="Run full pipeline: ingest → boilerplate → atomize → dedup",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved
    inbox_path = Path(args.inbox).expanduser().resolve() if args.inbox else settings.inbox_path_resolved

    if args.full:
        from pipeline.ingest import run_full_pipeline

        report = run_full_pipeline(inbox_path, db_path)
    else:
        from pipeline.ingest import run_ingestion

        report = run_ingestion(inbox_path, db_path)
    print(report)


def review_atoms(argv: list[str] | None = None) -> None:
    """Interactive HITL atom review queue.

    Presents pending atoms one at a time. Actions:
      [a]ccept   — mark accepted
      [e]dit     — edit text_canonical inline, then accept
      [r]eject   — mark rejected
      [c]onfidential — accept + mark confidential
      [m]erge    — merge near-duplicate pair (pick canonical)
      [s]kip     — leave unchanged, defer to next session

    Progress is saved after every action. Restarting resumes where you left off.
    """
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="review-atoms",
        description="Interactive human-in-the-loop atom review queue. "
        "Review pending atoms one at a time: accept, edit, reject, "
        "mark confidential, merge near-duplicates, or skip.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.review import run_review
        run_review(conn)
    finally:
        conn.close()


def analyze_jd(argv: list[str] | None = None) -> None:
    """Analyze a captured job description and review the results interactively.

    Invokes the JD analyzer LLM prompt against the specified application,
    validates output, writes a draft analysis record, then presents the
    analysis at HITL Gate A for user confirmation before proceeding.

    Supports ``--async`` to run analysis in a background subprocess and
    ``--status <task_id>`` to poll the progress of a background analysis.
    """
    import json
    import subprocess
    from pathlib import Path

    from pydantic import ValidationError

    from pipeline.config import Settings
    from pipeline.llm import LLMInvocationError, LLMParseError

    parser = argparse.ArgumentParser(
        prog="analyze-jd",
        description="Analyze a captured job description using the JD analyzer LLM, "
        "then review the analysis interactively before proceeding to asset generation.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--application_id",
        default=None,
        help="UUID of the captured application to analyze.",
    )
    parser.add_argument(
        "--skip-hitl",
        action="store_true",
        default=False,
        help="Skip HITL Gate A, auto-confirm the analysis.",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        default=False,
        help="Bypass LLM cache (always invoke LLM, do not read or write cache).",
    )
    parser.add_argument(
        "--clear-cache",
        action="store_true",
        default=False,
        help="Delete all cache entries before proceeding with analysis.",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    parser.add_argument(
        "--async",
        dest="async_mode",
        action="store_true",
        default=False,
        help="Run analysis in background subprocess and return immediately.",
    )
    parser.add_argument(
        "--status",
        default=None,
        metavar="TASK_ID",
        help="Poll the status of a background analysis task by task_id.",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    # --- Status polling mode ---
    if args.status:
        from pipeline.db.migrator import get_connection, run_migrations

        db_path.parent.mkdir(parents=True, exist_ok=True)
        run_migrations(str(db_path))
        conn = get_connection(str(db_path))
        try:
            from server.tasks import get_task

            task = get_task(conn, args.status)
            if task is None:
                print(f"Error: Task not found: {args.status}", file=sys.stderr)
                sys.exit(1)

            status = task["status"]
            print(status)

            if status == "completed" and task.get("result_json"):
                result_data = task["result_json"]
                if isinstance(result_data, str):
                    result_data = json.loads(result_data)
                summary = result_data.get("role_summary", "")
                app_id = result_data.get("application_id", "")
                version = result_data.get("analysis_version", "")
                if summary:
                    print(f"Application: {app_id}")
                    print(f"Summary: {summary}")
                    print(f"Version: {version}")
            elif status == "failed" and task.get("result_json"):
                result_data = task["result_json"]
                if isinstance(result_data, str):
                    result_data = json.loads(result_data)
                error = result_data.get("error", "Unknown error")
                print(f"Error: {error}")
        finally:
            conn.close()
        return

    # --- Require application_id for analysis modes ---
    if not args.application_id:
        parser.error("--application_id is required unless --status is used")

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))

    # --- Async mode ---
    if args.async_mode:
        conn = get_connection(str(db_path))
        try:
            from server.tasks import create_task

            task_id = create_task(conn, "analyze_jd", params={
                "application_id": args.application_id,
            })
        finally:
            conn.close()

        subprocess.Popen(
            [
                sys.executable, "-m", "pipeline.analyzer",
                "--task-id", task_id,
                "--application-id", args.application_id,
                "--db", str(db_path),
            ],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        print(task_id)
        return

    # --- Synchronous mode (existing behavior) ---
    conn = get_connection(str(db_path))

    try:
        # Handle --clear-cache: delete all cache entries before proceeding
        if args.clear_cache:
            conn.execute("DELETE FROM cache")
            conn.commit()
            logging.info("Cache cleared.")

        import pipeline.analyzer as analyzer
        import pipeline.hitl as hitl

        try:
            analysis = analyzer.analyze_jd(
                conn, args.application_id, claude_cli=None, no_cache=args.no_cache
            )
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
        except LLMInvocationError as e:
            print(f"Error: JD analysis failed: {e}", file=sys.stderr)
            sys.exit(1)
        except LLMParseError as e:
            print(f"Error: JD analysis failed: {e}", file=sys.stderr)
            sys.exit(1)
        except ValidationError as e:
            print(f"Error: JD analysis output invalid: {e}", file=sys.stderr)
            sys.exit(1)

        # Fetch the application record for HITL display metadata
        row = conn.execute(
            "SELECT application_id, company, job_title, description FROM applications "
            "WHERE application_id = ?",
            (args.application_id,),
        ).fetchone()
        application = dict(zip(["application_id", "company", "job_title", "description"], row))

        result = hitl.display_analysis(
            analysis,
            application,
            conn=conn,
            skip_hitl=args.skip_hitl,
            input_fn=sys.stdin,
            output_fn=sys.stdout,
        )

        if result == hitl.HITLResult.ABORTED:
            print("Analysis aborted. No changes committed.")
            sys.exit(0)
        else:
            print(f"Analysis confirmed. Version: {analysis['analysis_version']}")
    finally:
        conn.close()


def generate_assets(argv: list[str] | None = None) -> None:
    """Run the full generation pipeline for a captured application.

    Invokes the complete end-to-end generation pipeline (Modules C-F):
    retrieve atoms -> compose resume + cover letter -> lint -> render PDFs -> deliver.
    On success, prints the delivery directory path to stdout.
    """
    from pathlib import Path

    from pipeline.config import Settings
    from pipeline.llm import LLMInvocationError

    parser = argparse.ArgumentParser(
        prog="generate-assets",
        description="Run the full generation pipeline for a captured application "
        "and deliver tailored resume and cover letter PDFs.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--application_id",
        required=True,
        help="UUID of the captured application to generate assets for.",
    )
    parser.add_argument(
        "--skip-hitl",
        action="store_true",
        default=False,
        help="Non-interactive mode. Auto-confirms all HITL gates.",
    )
    parser.add_argument(
        "--skip-checklist",
        action="store_true",
        default=False,
        help="Skip the pre-application checklist.",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        default=False,
        help="Bypass LLM cache (always invoke LLM, do not read or write cache).",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.generate import run_generation_pipeline

        try:
            result = run_generation_pipeline(
                conn,
                args.application_id,
                skip_hitl=args.skip_hitl,
                skip_checklist=args.skip_checklist,
                claude_cli=None,
            )
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
        except LLMInvocationError as e:
            print(f"Error: Generation failed: {e}", file=sys.stderr)
            sys.exit(1)
        except Exception as e:
            print(f"Error: Generation failed: {e}", file=sys.stderr)
            sys.exit(1)

        if result.get("status") == "aborted":
            print("Generation aborted by user.", file=sys.stderr)
            sys.exit(1)

        delivery_dir = result.get("delivery_directory")
        if delivery_dir:
            print(delivery_dir)
        else:
            print(f"Error: Generation completed but no delivery directory returned.", file=sys.stderr)
            sys.exit(1)
    finally:
        conn.close()


def list_runs(argv: list[str] | None = None) -> None:
    """List past generation runs, with optional filters.

    Queries the runs table and prints a formatted table to stdout.
    Supports filtering by status and application_id, and a --limit flag.
    """
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="list-runs",
        description="List past generation runs with optional filters.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--status",
        default=None,
        choices=["in_progress", "success", "failed", "aborted"],
        help="Filter by run status.",
    )
    parser.add_argument(
        "--application_id",
        default=None,
        help="Filter by application UUID.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of rows to return (default: 20).",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        conditions: list[str] = []
        params: list[object] = []

        if args.status:
            conditions.append("r.status = ?")
            params.append(args.status)
        if args.application_id:
            conditions.append("r.application_id = ?")
            params.append(args.application_id)

        where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        # started_at may or may not exist depending on migration; fall back gracefully
        sql = f"""
            SELECT
                r.run_id,
                r.status,
                a.company,
                a.job_title,
                r.started_at
            FROM runs r
            JOIN applications a ON a.application_id = r.application_id
            {where_clause}
            ORDER BY r.started_at DESC
            LIMIT ?
        """
        params.append(args.limit)

        rows = conn.execute(sql, params).fetchall()

        if not rows:
            print("No runs found.")
            return

        # Print formatted table
        col_widths = (13, 9, 14, 18, 19)
        headers = ("Run ID", "Status", "Company", "Role", "Started")
        sep = " ".join("-" * w for w in col_widths)

        header_line = "  ".join(h.ljust(col_widths[i]) for i, h in enumerate(headers))
        print(header_line)
        print(sep)

        for row in rows:
            run_id, status, company, role, started_at = row
            # Truncate run_id to first 13 chars for readability
            run_id_display = (run_id or "")[:col_widths[0]]
            status_display = (status or "")[:col_widths[1]]
            company_display = (company or "")[:col_widths[2]]
            role_display = (role or "")[:col_widths[3]]
            # Format ISO timestamp to YYYY-MM-DD HH:MM:SS
            if started_at:
                # Remove timezone offset / fractional seconds for display
                started_display = started_at[:19].replace("T", " ")
            else:
                started_display = ""
            started_display = started_display[:col_widths[4]]

            line = "  ".join([
                run_id_display.ljust(col_widths[0]),
                status_display.ljust(col_widths[1]),
                company_display.ljust(col_widths[2]),
                role_display.ljust(col_widths[3]),
                started_display.ljust(col_widths[4]),
            ])
            print(line)
    finally:
        conn.close()


def show_run(argv: list[str] | None = None) -> None:
    """Display full details for a specific generation run.

    Queries the runs table joined with applications, run_selections, and
    run_outputs, then prints a detailed summary to stdout.
    """
    import json
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="show-run",
        description="Display full details for a specific generation run.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--run_id",
        required=True,
        help="UUID of the run to display.",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        row = conn.execute(
            """
            SELECT
                r.run_id,
                r.status,
                a.company,
                a.job_title,
                r.started_at,
                r.ended_at,
                r.timing_breakdown,
                r.prompt_versions,
                r.failure_reason
            FROM runs r
            JOIN applications a ON a.application_id = r.application_id
            WHERE r.run_id = ?
            """,
            (args.run_id,),
        ).fetchone()

        if row is None:
            print(f"Run not found: {args.run_id}", file=sys.stderr)
            sys.exit(1)

        (
            run_id,
            status,
            company,
            job_title,
            started_at,
            ended_at,
            timing_breakdown_raw,
            prompt_versions_raw,
            failure_reason,
        ) = row

        # Parse JSON columns
        timing: dict = {}
        if timing_breakdown_raw:
            try:
                timing = json.loads(timing_breakdown_raw)
            except (json.JSONDecodeError, TypeError):
                pass

        prompt_versions: dict = {}
        if prompt_versions_raw:
            try:
                prompt_versions = json.loads(prompt_versions_raw)
            except (json.JSONDecodeError, TypeError):
                pass

        # Count selected atoms (try both table name variants)
        atom_count = 0
        for table in ("run_selections", "run_selection"):
            try:
                result = conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
                atom_count = result[0] if result else 0
                break
            except Exception:
                continue

        # Get delivery directory from run_outputs
        delivery_dir = None
        try:
            out_row = conn.execute(
                "SELECT delivery_directory FROM run_outputs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if out_row:
                delivery_dir = out_row[0]
        except Exception:
            pass

        # Format timestamps for display
        def _fmt_ts(ts: str | None) -> str:
            if not ts:
                return "—"
            return ts[:19].replace("T", " ")

        started_display = _fmt_ts(started_at)
        ended_display = _fmt_ts(ended_at)

        # Print full run detail
        print(f"=== Run: {run_id} ===")
        print(f"Status:       {status}")
        print(f"Application:  {job_title} at {company}")
        print(f"Started:      {started_display}")
        print(f"Ended:        {ended_display}")
        print()
        print(f"Atoms selected:  {atom_count}")
        if delivery_dir:
            print(f"Delivery dir:    {delivery_dir}")

        # Timing breakdown
        timing_labels = [
            ("retrieval_ms", "Retrieval"),
            ("composition_resume_ms", "Resume composition"),
            ("composition_cover_letter_ms", "CL composition"),
            ("lint_ms", "Lint"),
            ("render_ms", "Render"),
            ("delivery_ms", "Delivery"),
            ("total_ms", "Total"),
        ]
        if timing:
            print()
            print("Timing:")
            for key, label in timing_labels:
                if key in timing:
                    print(f"  {label + ':':28s} {timing[key]} ms")

        # Prompt versions
        if prompt_versions:
            print()
            print("Prompt versions:")
            for prompt_file, version_hash in prompt_versions.items():
                print(f"  {prompt_file + ':':36s} {version_hash}")

        # Failure reason (for failed runs)
        if status == "failed" and failure_reason:
            print()
            print(f"Failure reason: {failure_reason}")

        # Aborted stage info
        if status == "aborted":
            print()
            print("Run was aborted by user.")
    finally:
        conn.close()


def run_regressions_cli(argv: list[str] | None = None) -> None:
    """Run regression checks against golden fixtures."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="run-regressions",
        description="Run regression checks against golden fixtures and report results.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--fixture",
        default=None,
        help="Run only the named golden fixture. If omitted, all discovered fixtures are run.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        default=False,
        help="Use real claude -p calls instead of mock fixture responses.",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))

    from pipeline.regression import run_regressions

    fixture_names = [args.fixture] if args.fixture else None
    result = run_regressions(
        fixture_names=fixture_names,
        live=args.live,
        db_path=str(db_path),
    )

    overall = result.get("overall_status", "fail")
    if overall == "fail":
        sys.exit(1)


def show_regression_report(argv: list[str] | None = None) -> None:
    """Display a stored regression report by its run ID."""
    import json
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="show-regression-report",
        description="Display a stored regression report by its run ID.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--report_id",
        required=True,
        help="UUID of the regression run to display.",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        row = conn.execute(
            "SELECT report_json, overall_status, started_at, prompt_versions, fixture_names "
            "FROM regression_runs WHERE regression_run_id = ?",
            (args.report_id,),
        ).fetchone()

        if row is None:
            print(f"Regression report not found: {args.report_id}", file=sys.stderr)
            sys.exit(1)

        report_json_raw, overall_status, started_at, prompt_versions_raw, fixture_names_raw = row

        # Try to use report_json directly if available
        if report_json_raw:
            try:
                report = json.loads(report_json_raw)
                print(_format_regression_report(report))
                return
            except (json.JSONDecodeError, TypeError):
                pass

        # Fallback: reconstruct report from DB columns and fixture results
        prompt_versions = {}
        if prompt_versions_raw:
            try:
                prompt_versions = json.loads(prompt_versions_raw)
            except (json.JSONDecodeError, TypeError):
                pass

        fixture_names = []
        if fixture_names_raw:
            try:
                fixture_names = json.loads(fixture_names_raw)
            except (json.JSONDecodeError, TypeError):
                pass

        fixture_rows = conn.execute(
            "SELECT fixture_name, overall_status, analysis_status, selection_status, "
            "lint_status, lint_scores, lint_threshold_results "
            "FROM regression_fixture_results WHERE regression_run_id = ?",
            (args.report_id,),
        ).fetchall()

        report = _build_report_dict(
            started_at, prompt_versions, overall_status, fixture_rows
        )
        print(_format_regression_report(report))
    finally:
        conn.close()


def _build_report_dict(
    started_at: str,
    prompt_versions: dict,
    overall_status: str,
    fixture_rows: list,
) -> dict:
    """Build a report dict from DB columns for FR-13 formatting."""
    fixtures = []
    for row in fixture_rows:
        name, f_overall, f_analysis, f_selection, f_lint, lint_scores_raw, lint_thresh_raw = row
        import json as _json

        lint_details = ""
        if lint_scores_raw:
            try:
                scores = _json.loads(lint_scores_raw)
                parts = [f"{k} {v}" for k, v in scores.items()]
                lint_details = ", ".join(parts)
            except (ValueError, TypeError):
                pass

        fixtures.append({
            "fixture_name": name,
            "overall_status": f_overall,
            "analysis_status": f_analysis,
            "selection_status": f_selection,
            "lint_status": f_lint,
            "lint_details": lint_details,
        })

    pass_count = sum(1 for f in fixtures if f["overall_status"] == "pass")
    warn_count = sum(1 for f in fixtures if f["overall_status"] == "warn")
    fail_count = sum(1 for f in fixtures if f["overall_status"] == "fail")

    return {
        "started_at": started_at,
        "prompt_versions": prompt_versions,
        "overall_status": overall_status,
        "fixtures": fixtures,
        "summary": {
            "total": len(fixtures),
            "pass": pass_count,
            "warn": warn_count,
            "fail": fail_count,
        },
    }


def _format_regression_report(report: dict) -> str:
    """Format a regression report dict into the FR-13 terminal format."""
    lines = []
    started_at = report.get("started_at", "unknown")
    lines.append(f"=== Regression Report: {started_at} ===")

    prompt_versions = report.get("prompt_versions", {})
    if prompt_versions:
        version_parts = [f"{k}" for k in prompt_versions]
        lines.append(f"Prompt versions: {', '.join(version_parts)}")

    summary = report.get("summary", {})
    total = summary.get("total", 0)
    pass_count = summary.get("pass", 0)
    warn_count = summary.get("warn", 0)
    fail_count = summary.get("fail", 0)
    lines.append(f"Fixtures: {total}  Pass: {pass_count}  Warn: {warn_count}  Fail: {fail_count}")
    lines.append("")

    for fixture in report.get("fixtures", []):
        name = fixture.get("fixture_name", "unknown")
        status = fixture.get("overall_status", "unknown").upper()
        lines.append(f"FIXTURE: {name:40s} {status}")

        analysis_status = fixture.get("analysis_status", "unknown").upper()
        analysis_details = fixture.get("analysis_details", "")
        detail_str = f" ({analysis_details})" if analysis_details else ""
        lines.append(f"  Analysis:  {analysis_status}{detail_str}")

        selection_status = fixture.get("selection_status", "unknown").upper()
        selection_details = fixture.get("selection_details", "")
        detail_str = f" ({selection_details})" if selection_details else ""
        lines.append(f"  Selection: {selection_status}{detail_str}")

        lint_status = fixture.get("lint_status", "unknown").upper()
        lint_details = fixture.get("lint_details", "")
        detail_str = f" ({lint_details})" if lint_details else ""
        lines.append(f"  Lint:      {lint_status}{detail_str}")
        lines.append("")

    overall = report.get("overall_status", "unknown").upper()
    lines.append(f"Overall: {overall}")
    return "\n".join(lines)


def diff_regression_reports_cli(argv: list[str] | None = None) -> None:
    """Compare two regression runs and display a structured diff."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="diff-regression-reports",
        description="Compare two regression runs and display a structured diff "
        "showing metric changes, selection changes, and prompt version differences.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--baseline",
        required=True,
        help="Baseline regression run ID.",
    )
    parser.add_argument(
        "--current",
        required=True,
        help="Current regression run ID.",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.regression import _format_diff_report, diff_regression_reports

        try:
            diff = diff_regression_reports(args.baseline, args.current, conn)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)

        print(_format_diff_report(diff))
    finally:
        conn.close()


def pin_prompts_cli(argv: list[str] | None = None) -> None:
    """Display prompt version pinning info for a historical run."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="pin-prompts",
        description="Extract prompt version information from a historical run "
        "and display reproduction commands.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--run_id",
        required=True,
        help="Run ID (from runs or regression_runs table).",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.regression import pin_prompts

        try:
            result = pin_prompts(args.run_id, conn)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)

        print(f"=== Prompt Versions: {result['run_id']} ===")
        print()
        for prompt_name, info in result["prompt_versions"].items():
            match_str = "MATCH" if info["matches"] else "MISMATCH"
            current = info["current_hash"][:8] if info["current_hash"] else "N/A"
            print(f"  {prompt_name + ':':36s} {info['hash'][:8]} (current: {current}) [{match_str}]")

        if result["warnings"]:
            print()
            print("Warnings:")
            for warning in result["warnings"]:
                print(f"  - {warning}")

        print()
        print(f"Reproduction command:")
        print(f"  {result['reproduction_command']}")
    finally:
        conn.close()


def retire_atom_cli(argv: list[str] | None = None) -> None:
    """Retire an atom so it is excluded from future retrieval."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="retire-atom",
        description="Retire an atom so it is excluded from future retrieval. "
        "Retirement preserves provenance and historical run data.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--atom-id",
        required=True,
        help="UUID of the atom to retire.",
    )
    parser.add_argument(
        "--reason",
        default=None,
        help="Optional reason for retirement.",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.atom_ops import retire_atom

        try:
            retire_atom(conn, args.atom_id, reason=args.reason)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)

        row = conn.execute(
            "SELECT text_canonical FROM atoms WHERE atom_id = ?",
            (args.atom_id,),
        ).fetchone()
        text_preview = (row[0][:80] + "...") if row and len(row[0]) > 80 else (row[0] if row else "")
        print(f"Atom {args.atom_id} retired: {text_preview}")
    finally:
        conn.close()


def build_embeddings_cli(argv: list[str] | None = None) -> None:
    """Compute semantic embeddings for all accepted atoms.

    Generates 384-dimensional float32 vectors using all-MiniLM-L6-v2.
    Incremental by default: only embeds atoms whose text_canonical has
    changed or that have no embedding yet.
    """
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="build-embeddings",
        description="Compute semantic embeddings for all accepted atoms. "
        "Incremental by default: only processes new or changed atoms.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    parser.add_argument(
        "--rebuild-all",
        action="store_true",
        default=False,
        help="Regenerate all embeddings regardless of hash state.",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.embeddings import build_embeddings

        summary = build_embeddings(conn, rebuild_all=args.rebuild_all)
        print(
            f"Embeddings complete: "
            f"total: {summary['total_atoms']}, "
            f"new: {summary['new']}, "
            f"refreshed: {summary['refreshed']}, "
            f"skipped: {summary['skipped']}"
        )
    finally:
        conn.close()


def status_cli(argv: list[str] | None = None) -> None:
    """Display a summary dashboard of the job search pipeline state."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="status",
        description="Display a summary dashboard of application status, "
        "recency metrics, lint scores, and items needing attention.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.dashboard import dashboard_summary, format_dashboard

        summary = dashboard_summary(conn)
        print(format_dashboard(summary))
    finally:
        conn.close()


def insights_cli(argv: list[str] | None = None) -> None:
    """Display aggregated insights: lint score trends, atom freshness, and analytics."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="insights",
        description="Display aggregated insights: lint score trends, atom freshness, "
        "company history, atom usage, and archetype distribution.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.insights import compile_insights, format_insights

        data = compile_insights(conn)
        print(format_insights(data))
    finally:
        conn.close()


def search_cli(argv: list[str] | None = None) -> None:
    """Search application history by company, role, status, date range, or atom."""
    from pathlib import Path

    from pipeline.config import Settings
    from pipeline.search import VALID_STATUSES

    parser = argparse.ArgumentParser(
        prog="search",
        description="Search application history by company, role, status, "
        "date range, or atom used.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--company",
        default=None,
        help="Filter by company name (case-insensitive substring match).",
    )
    parser.add_argument(
        "--role",
        default=None,
        help="Filter by job title (case-insensitive substring match).",
    )
    parser.add_argument(
        "--status",
        default=None,
        choices=sorted(VALID_STATUSES),
        help="Filter by application status.",
    )
    parser.add_argument(
        "--since",
        default=None,
        help="Filter applications captured on or after this date (YYYY-MM-DD).",
    )
    parser.add_argument(
        "--until",
        default=None,
        help="Filter applications captured on or before this date (YYYY-MM-DD).",
    )
    parser.add_argument(
        "--atom",
        default=None,
        help="Filter by atom ID (find applications whose runs selected this atom).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum number of results (default: 50).",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.search import format_search_results, search_applications

        results = search_applications(
            conn,
            company=args.company,
            role=args.role,
            status=args.status,
            since=args.since,
            until=args.until,
            atom_id=args.atom,
            limit=args.limit,
        )
        print(format_search_results(results))
    finally:
        conn.close()


def atom_health_cli(argv: list[str] | None = None) -> None:
    """Display a health report for the atom database."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="atom-health",
        description="Display a health report for the atom database: "
        "freshness, coverage gaps, and quality metrics.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.atom_health import atom_health_report, format_health_report

        report = atom_health_report(conn)
        print(format_health_report(report))
    finally:
        conn.close()


_VALID_FEEDBACK_SOURCES = (
    "recruiter",
    "interviewer",
    "rejection_email",
    "self_assessment",
    "other",
)


def _record_status_update(
    conn,
    application_id: str,
    new_status: str,
    old_status: str,
    *,
    note: str | None = None,
    feedback: str | None = None,
    feedback_source: str = "other",
    now: str | None = None,
) -> None:
    """Record a status transition (and optional feedback) in a single transaction.

    Inserts a row into ``application_status_history`` and, when ``feedback`` is
    provided, into ``application_feedback`` as well.  All writes are atomic: if
    any insert fails the entire transaction is rolled back.

    Raises:
        sqlite3.Error: on any database error (caller receives clean state).
    """
    import uuid
    from datetime import datetime, timezone

    if now is None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        conn.execute(
            "UPDATE applications SET status = ? WHERE application_id = ?",
            (new_status, application_id),
        )
        conn.execute(
            "INSERT INTO application_status_history "
            "(application_id, old_status, new_status, changed_at, changed_by, note) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (application_id, old_status, new_status, now, "user", note or ""),
        )
        if feedback is not None:
            feedback_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO application_feedback "
                "(feedback_id, application_id, feedback_text, feedback_source, recorded_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (feedback_id, application_id, feedback, feedback_source, now),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def update_status_cli(argv: list[str] | None = None) -> None:
    """Record a status transition for an application, with optional feedback.

    Updates the application status, writes a history record, and (when
    ``--feedback`` is provided) inserts a row into ``application_feedback``.
    All three writes are atomic: a failure in any one rolls back the others.
    """
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="update-status",
        description="Record a status transition for an application. "
        "Optionally capture recruiter or interviewer feedback alongside "
        "the status change.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--application-id",
        required=True,
        dest="application_id",
        help="UUID of the application to update.",
    )
    parser.add_argument(
        "--status",
        required=True,
        choices=["captured", "drafted", "applied", "interviewing", "rejected", "offer"],
        help="New status value for the application.",
    )
    parser.add_argument(
        "--note",
        default=None,
        help="Optional free-text note recorded alongside the status transition.",
    )
    parser.add_argument(
        "--feedback",
        default=None,
        help="Recruiter or interviewer feedback text to record.",
    )
    parser.add_argument(
        "--feedback-source",
        default=None,
        dest="feedback_source",
        choices=list(_VALID_FEEDBACK_SOURCES),
        help=(
            "Source of the feedback. One of: "
            + ", ".join(_VALID_FEEDBACK_SOURCES)
            + ". Defaults to 'other' when --feedback is provided."
        ),
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    # --feedback requires --status (always true now since --status is required)
    feedback_source = args.feedback_source if args.feedback_source else "other"

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        row = conn.execute(
            "SELECT status FROM applications WHERE application_id = ?",
            (args.application_id,),
        ).fetchone()

        if row is None:
            print(f"Error: Application not found: {args.application_id}", file=sys.stderr)
            sys.exit(1)

        old_status = row[0]

        _record_status_update(
            conn,
            args.application_id,
            args.status,
            old_status,
            note=args.note,
            feedback=args.feedback,
            feedback_source=feedback_source,
        )

        print(f"Status updated: {args.application_id} -> {args.status}")
        if args.feedback:
            print(f"Feedback recorded ({feedback_source})")
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        conn.close()


def retire_atom_cli(argv: list[str] | None = None) -> None:
    """Retire an atom, excluding it from future retrieval."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="retire-atom",
        description="Retire an atom so it is excluded from retrieval. "
        "Historical run data and provenance are preserved.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--atom-id",
        required=True,
        dest="atom_id",
        help="UUID of the atom to retire",
    )
    parser.add_argument(
        "--reason",
        default=None,
        help="Optional human-readable reason for retirement",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.atom_ops import retire_atom

        # Fetch text preview before retiring
        row = conn.execute(
            "SELECT text_canonical FROM atoms WHERE atom_id = ?",
            (args.atom_id,),
        ).fetchone()
        if row is None:
            print(f"Error: Atom not found: {args.atom_id}", file=sys.stderr)
            sys.exit(1)

        text_preview = row[0][:80] if row[0] else ""
        retire_atom(conn, args.atom_id, reason=args.reason)
        print(f"Atom {args.atom_id} retired: {text_preview}...")
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        conn.close()


def diff_runs_cli(argv: list[str] | None = None) -> None:
    """Compare two pipeline runs for the same application and display a diff."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="diff-runs",
        description="Compare two pipeline runs for the same application, "
        "showing atom selection changes, rank changes, and lint score deltas.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--baseline",
        required=True,
        help="Baseline run ID.",
    )
    parser.add_argument(
        "--current",
        required=True,
        help="Current run ID to compare against the baseline.",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved

    from pipeline.db.migrator import get_connection, run_migrations

    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        from pipeline.diff import diff_runs, format_run_diff

        try:
            diff = diff_runs(conn, args.baseline, args.current)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)

        print(format_run_diff(diff))
    finally:
        conn.close()


def start_server(argv: list[str] | None = None) -> None:
    """Start the FastAPI local server."""
    parser = argparse.ArgumentParser(
        prog="start-server",
        description="Start the FastAPI local server.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port to listen on (default: from CAREER_SERVER_PORT or 8099)",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    from pipeline.config import Settings

    settings = Settings()
    port = args.port if args.port is not None else settings.server_port
    logging.info("start-server: starting on port %d", port)
    # Delegate to uvicorn when the server module exists
    try:
        import uvicorn
        uvicorn.run("server.main:app", host="127.0.0.1", port=port, log_level="debug" if args.debug else "info")
    except ImportError:
        logging.error("uvicorn is not installed")
        sys.exit(1)
    except Exception as exc:
        logging.error("Failed to start server: %s", exc)
        sys.exit(1)


def intelligence_status_cli(argv: list[str] | None = None) -> None:
    """Print a formatted table of intelligence provider health for each stage."""
    import time

    from pipeline.intelligence.config import VALID_STAGES
    from pipeline.intelligence.protocol import IntelligenceStage
    from pipeline.intelligence.registry import get_registry

    parser = argparse.ArgumentParser(
        prog="intelligence-status",
        description="Show configured intelligence providers and their health status for each pipeline stage.",
    )
    _add_common_args(parser)
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    registry = get_registry()

    # Build ordered list of stages in IntelligenceStage enum order
    stages = [stage.value for stage in IntelligenceStage]

    rows: list[dict] = []
    for stage in stages:
        provider_type, model = registry._stage_config(stage)
        provider = registry._get_or_create(provider_type, model)

        t0 = time.perf_counter()
        try:
            healthy = provider.health_check()
            latency_ms: float | None = (time.perf_counter() - t0) * 1000
        except Exception:
            healthy = False
            latency_ms = None

        rows.append(
            {
                "stage": stage,
                "provider_name": provider.provider_name,
                "model_id": model,
                "healthy": healthy,
                "latency_ms": latency_ms,
            }
        )

    # Column widths
    col_stage = max(len("Stage"), max(len(r["stage"]) for r in rows))
    col_provider = max(len("Provider"), max(len(r["provider_name"]) for r in rows))
    col_model = max(len("Model"), max(len(r["model_id"]) for r in rows))
    col_health = len("Health")
    col_latency = len("Latency(ms)")

    header = (
        f"{'Stage':{col_stage}}  "
        f"{'Provider':{col_provider}}  "
        f"{'Model':{col_model}}  "
        f"{'Health':{col_health}}  "
        f"{'Latency(ms)':{col_latency}}"
    )
    separator = "-" * len(header)
    print(header)
    print(separator)

    for row in rows:
        health_str = "PASS" if row["healthy"] else "FAIL"
        latency_str = f"{row['latency_ms']:.1f}" if row["latency_ms"] is not None else "N/A"
        prefix = "  " if row["healthy"] else "! "
        line = (
            f"{prefix}"
            f"{row['stage']:{col_stage}}  "
            f"{row['provider_name']:{col_provider}}  "
            f"{row['model_id']:{col_model}}  "
            f"{health_str:{col_health}}  "
            f"{latency_str:{col_latency}}"
        )
        print(line)


def intelligence_test_cli(argv: list[str] | None = None) -> None:
    """Send a trivial prompt through the configured provider for a given stage."""
    import time

    from pipeline.intelligence.config import VALID_STAGES
    from pipeline.intelligence.protocol import IntelligenceStage
    from pipeline.intelligence.registry import get_registry
    from pipeline.llm import LLMInvocationError

    valid_stage_values = [stage.value for stage in IntelligenceStage]

    parser = argparse.ArgumentParser(
        prog="intelligence-test",
        description="Send a trivial prompt through the configured provider for a pipeline stage to verify connectivity.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--stage",
        required=True,
        help=f"Pipeline stage to test. Valid values: {', '.join(valid_stage_values)}",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    if args.stage not in valid_stage_values:
        print(
            f"Error: unknown stage {args.stage!r}. "
            f"Valid stages: {', '.join(valid_stage_values)}",
            file=sys.stderr,
        )
        sys.exit(1)

    registry = get_registry()
    provider_type, model = registry._stage_config(args.stage)
    provider = registry._get_or_create(provider_type, model)

    test_prompt = "Hello, respond with 'OK'"
    t0 = time.perf_counter()
    try:
        response_text = provider.invoke(test_prompt)
        latency_ms = (time.perf_counter() - t0) * 1000
    except (LLMInvocationError, Exception) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Response:  {response_text.strip()}")
    print(f"Latency:   {latency_ms:.1f}ms")
    print(f"Provider:  {provider.provider_name}")
    print(f"Model:     {model}")
    sys.exit(0)


def score_atoms_cli(argv: list[str] | None = None) -> None:
    """Score atoms across five quality dimensions using the configured intelligence provider."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="score-atoms",
        description="Score atoms across five quality dimensions (technical_depth, "
        "commercial_relevance, seniority_signal, evidence_quality, clarity). "
        "By default, scores all accepted atoms lacking a current-version score.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    parser.add_argument(
        "--atom-id",
        default=None,
        metavar="ID",
        help="Score a single atom by ID",
    )
    parser.add_argument(
        "--provider",
        default=None,
        metavar="NAME",
        help="Override the default scoring provider (e.g. claude_subprocess)",
    )
    parser.add_argument(
        "--model",
        default=None,
        metavar="MODEL_ID",
        help="Override the provider's default model",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    from pipeline.intelligence.registry import get_registry
    from pipeline.db.migrator import get_connection, run_migrations
    from pipeline.atom_scorer import score_atom, score_atoms_batch

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved
    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        # Resolve provider
        registry = get_registry()
        if args.provider:
            model = args.model or "haiku"
            provider = registry._get_or_create(args.provider, model)
        elif args.model:
            provider_type, _ = registry._stage_config("scoring")
            provider = registry._get_or_create(provider_type, args.model)
        else:
            provider = registry.get_provider("scoring")

        if args.atom_id:
            # Single atom mode
            row = conn.execute(
                "SELECT text_canonical, atom_type FROM atoms WHERE atom_id = ?",
                (args.atom_id,),
            ).fetchone()
            if row is None:
                print(f"Error: atom_id {args.atom_id!r} not found.", file=sys.stderr)
                sys.exit(1)

            text_canonical, atom_type = row
            print(f"Scoring atom {args.atom_id!r} ...", file=sys.stderr)

            import datetime
            import uuid
            from pipeline.models.enrichment import AtomScore

            score = score_atom(text_canonical, atom_type, provider)
            # Reconstruct with correct atom_id (score_atom returns "" for atom_id)
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            final_score = AtomScore(
                score_id=str(uuid.uuid4()),
                atom_id=args.atom_id,
                scorer_version=score.scorer_version,
                provider_name=score.provider_name,
                model_id=score.model_id,
                technical_depth=score.technical_depth,
                commercial_relevance=score.commercial_relevance,
                seniority_signal=score.seniority_signal,
                evidence_quality=score.evidence_quality,
                clarity=score.clarity,
                overall=score.overall,
                gap_labels=score.gap_labels,
                rationale=score.rationale,
                created_at=now,
            )
            import json as _json
            print(_json.dumps({
                "atom_id": final_score.atom_id,
                "overall": final_score.overall,
                "technical_depth": final_score.technical_depth,
                "commercial_relevance": final_score.commercial_relevance,
                "seniority_signal": final_score.seniority_signal,
                "evidence_quality": final_score.evidence_quality,
                "clarity": final_score.clarity,
                "gap_labels": final_score.gap_labels,
                "scorer_version": final_score.scorer_version,
                "provider_name": final_score.provider_name,
                "model_id": final_score.model_id,
            }))
        else:
            # Batch mode
            total_atoms = conn.execute(
                "SELECT COUNT(*) FROM atoms WHERE review_status = 'accepted'"
            ).fetchone()[0]
            print(f"Scoring up to {total_atoms} accepted atoms ...", file=sys.stderr)

            results = score_atoms_batch(conn, provider=provider)

            total_scored = len(results)
            avg_overall = (
                sum(s.overall for s in results) / total_scored if total_scored > 0 else 0.0
            )
            # Aggregate gap labels across all results
            gap_counts: dict[str, int] = {}
            for s in results:
                for label in s.gap_labels:
                    gap_counts[label] = gap_counts.get(label, 0) + 1
            top_gaps = sorted(gap_counts.items(), key=lambda x: -x[1])[:5]
            top_gap_labels = [label for label, _ in top_gaps]

            import json as _json
            print(_json.dumps({
                "total_scored": total_scored,
                "avg_overall": round(avg_overall, 4),
                "top_gap_labels": top_gap_labels,
            }))
            print(
                f"Done: scored {total_scored} atom(s), avg_overall={avg_overall:.4f}",
                file=sys.stderr,
            )
    finally:
        conn.close()


def enrich_atoms_cli(argv: list[str] | None = None) -> None:
    """Enrich atoms using career-coach writing principles via the configured intelligence provider."""
    from pathlib import Path

    from pipeline.config import Settings

    parser = argparse.ArgumentParser(
        prog="enrich-atoms",
        description="Enrich atoms using career-coach writing principles. "
        "By default, enriches all accepted atoms lacking a current-version enrichment.",
    )
    _add_common_args(parser)
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (default: ./data/pipeline.db)",
    )
    parser.add_argument(
        "--atom-id",
        default=None,
        metavar="ID",
        help="Enrich a single atom by ID",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        default=False,
        help="Re-enrich all atoms regardless of existing enrichments",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Preview enrichments without writing to the database",
    )
    parser.add_argument(
        "--provider",
        default=None,
        metavar="NAME",
        help="Override the default enrichment provider (e.g. claude_subprocess)",
    )
    parser.add_argument(
        "--model",
        default=None,
        metavar="MODEL_ID",
        help="Override the provider's default model",
    )
    parser.add_argument(
        "--review",
        action="store_true",
        default=False,
        help="Enter interactive review mode for flagged enrichments",
    )
    args = parser.parse_args(argv)
    _configure_logging(args.debug)

    from pipeline.intelligence.registry import get_registry
    from pipeline.db.migrator import get_connection, run_migrations
    from pipeline.enricher import enrich_atom, enrich_atoms_batch

    settings = Settings()
    db_path = Path(args.db).expanduser().resolve() if args.db else settings.db_path_resolved
    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    try:
        # Resolve provider
        registry = get_registry()
        if args.provider:
            model = args.model or "haiku"
            provider = registry._get_or_create(args.provider, model)
        elif args.model:
            provider_type, _ = registry._stage_config("enrichment")
            provider = registry._get_or_create(provider_type, args.model)
        else:
            provider = registry.get_provider("enrichment")

        if args.review:
            # Interactive review mode for flagged enrichments
            _run_enrichment_review(conn)
        elif args.atom_id:
            # Single atom mode
            row = conn.execute(
                "SELECT atom_type, text_canonical FROM atoms WHERE atom_id = ?",
                (args.atom_id,),
            ).fetchone()
            if row is None:
                print(f"Error: atom_id {args.atom_id!r} not found.", file=sys.stderr)
                sys.exit(1)

            atom_type, text_canonical = row

            # Look up latest score for this atom
            from pipeline.models.enrichment import AtomScore
            import json as _json

            score_row = conn.execute(
                """SELECT score_id, atom_id, scorer_version, provider_name, model_id,
                          technical_depth, commercial_relevance, seniority_signal,
                          evidence_quality, clarity, overall, gap_labels, rationale, created_at
                   FROM atom_scores WHERE atom_id = ? ORDER BY created_at DESC LIMIT 1""",
                (args.atom_id,),
            ).fetchone()

            atom_scores = None
            if score_row is not None:
                (
                    score_id, _aid, scorer_version, pname, mid,
                    tech, comm, sen, ev, clar, overall, gap_json, rat_json, cat,
                ) = score_row
                atom_scores = AtomScore(
                    score_id=score_id,
                    atom_id=_aid,
                    scorer_version=scorer_version,
                    provider_name=pname,
                    model_id=mid,
                    technical_depth=float(tech),
                    commercial_relevance=float(comm),
                    seniority_signal=float(sen),
                    evidence_quality=float(ev),
                    clarity=float(clar),
                    overall=float(overall),
                    gap_labels=_json.loads(gap_json or "[]"),
                    rationale=_json.loads(rat_json or "{}"),
                    created_at=cat,
                )

            print(f"Enriching atom {args.atom_id!r} ...", file=sys.stderr)
            enriched = enrich_atom(
                text_canonical,
                atom_type,
                atom_scores,
                provider,
                atom_id=args.atom_id,
            )

            if not args.dry_run:
                from pipeline.enricher import _save_enriched_atom
                _save_enriched_atom(conn, enriched)
                conn.commit()

            print(_json.dumps({
                "atom_id": enriched.atom_id,
                "enriched_text": enriched.enriched_text,
                "review_verdict": enriched.review_verdict,
                "review_reasons": enriched.review_reasons,
                "transformations_applied": enriched.transformations_applied,
                "dry_run": args.dry_run,
            }))
        else:
            # Batch mode
            total_atoms = conn.execute(
                "SELECT COUNT(*) FROM atoms WHERE review_status = 'accepted'"
            ).fetchone()[0]
            print(
                f"Enriching up to {total_atoms} accepted atoms "
                f"(force={args.force}, dry_run={args.dry_run}) ...",
                file=sys.stderr,
            )

            results = enrich_atoms_batch(
                conn,
                provider=provider,
                force=args.force,
                dry_run=args.dry_run,
            )

            total_enriched = len(results)
            passed_count = sum(1 for e in results if e.review_verdict == "passed")
            flagged_count = sum(1 for e in results if e.review_verdict == "flagged")
            flagged_ids = [e.atom_id for e in results if e.review_verdict == "flagged"]

            import json as _json
            print(_json.dumps({
                "total_enriched": total_enriched,
                "passed_count": passed_count,
                "flagged_count": flagged_count,
                "flagged_atom_ids": flagged_ids,
                "dry_run": args.dry_run,
            }))
            print(
                f"Done: enriched {total_enriched} atom(s), "
                f"passed={passed_count}, flagged={flagged_count}",
                file=sys.stderr,
            )
    finally:
        conn.close()


def _run_enrichment_review(conn) -> None:
    """Interactive review loop for flagged enrichments.

    Displays each flagged enrichment with raw and enriched text, then prompts
    the user to accept, revert, or skip. Writes verdict updates to DB.
    """
    rows = conn.execute(
        """SELECT ea.enrichment_id, ea.atom_id, ea.enriched_text,
                  a.text_canonical
           FROM enriched_atoms ea
           JOIN atoms a ON a.atom_id = ea.atom_id
           WHERE ea.review_verdict = 'flagged'
           ORDER BY ea.created_at ASC"""
    ).fetchall()

    if not rows:
        print("No flagged enrichments to review.", file=sys.stderr)
        return

    print(f"Reviewing {len(rows)} flagged enrichment(s).", file=sys.stderr)

    for enrichment_id, atom_id, enriched_text, raw_text in rows:
        print("\n" + "=" * 70)
        print(f"Atom ID: {atom_id}")
        print("-" * 70)
        print("RAW TEXT:")
        print(f"  {raw_text}")
        print("-" * 70)
        print("ENRICHED TEXT:")
        print(f"  {enriched_text}")
        print("=" * 70)

        while True:
            try:
                choice = input("[a]ccept / [r]evert / [s]kip: ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print("\nReview interrupted.", file=sys.stderr)
                return

            if choice in ("a", "accept"):
                conn.execute(
                    "UPDATE enriched_atoms SET review_verdict = 'accepted' "
                    "WHERE enrichment_id = ?",
                    (enrichment_id,),
                )
                conn.commit()
                print(f"  -> Accepted enrichment for atom {atom_id}.", file=sys.stderr)
                break
            elif choice in ("r", "revert"):
                conn.execute(
                    "UPDATE enriched_atoms SET review_verdict = 'reverted' "
                    "WHERE enrichment_id = ?",
                    (enrichment_id,),
                )
                conn.commit()
                print(f"  -> Reverted enrichment for atom {atom_id}.", file=sys.stderr)
                break
            elif choice in ("s", "skip"):
                print(f"  -> Skipped atom {atom_id}.", file=sys.stderr)
                break
            else:
                print("  Invalid choice. Enter 'a', 'r', or 's'.", file=sys.stderr)
