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
    """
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
        required=True,
        help="UUID of the captured application to analyze.",
    )
    parser.add_argument(
        "--skip-hitl",
        action="store_true",
        default=False,
        help="Skip HITL Gate A, auto-confirm the analysis.",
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
        import pipeline.analyzer as analyzer
        import pipeline.hitl as hitl

        try:
            analysis = analyzer.analyze_jd(conn, args.application_id, claude_cli=None)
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
            skip_hitl=args.skip_hitl,
            input_fn=sys.stdin,
            output_fn=sys.stdout,
        )

        if result == hitl.HITLResult.aborted:
            print("Analysis aborted. No changes committed.")
            sys.exit(0)
        else:
            print(f"Analysis confirmed. Version: {analysis['analysis_version']}")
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
        help="Port to listen on (default: from CARER_SERVER_PORT or 8099)",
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
