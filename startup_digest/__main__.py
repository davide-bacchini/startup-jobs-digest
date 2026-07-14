"""
__main__.py — CLI entry point for the Daily Startup Jobs Digest.

Usage:
    python -m startup_digest run-now
    python -m startup_digest scrape-only
    python -m startup_digest summarize-only
    python -m startup_digest send-test-email
    python -m startup_digest schedule
"""

from __future__ import annotations

import argparse
import sys


def _build_parser() -> argparse.ArgumentParser:
    """Build and return the argument parser with all five subcommands."""
    parser = argparse.ArgumentParser(
        prog="startup_digest",
        description="Daily Startup Jobs Digest — collect, summarize, and email startup job listings.",
    )

    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
    subparsers.required = True

    subparsers.add_parser(
        "run-now",
        help="Run the full pipeline: collect, deduplicate, enrich, summarize, render, and send.",
    )
    subparsers.add_parser(
        "scrape-only",
        help="Run collection and deduplication only — no summarization or email.",
    )
    subparsers.add_parser(
        "summarize-only",
        help="Summarize already-collected records in the database (no collection or email).",
    )
    subparsers.add_parser(
        "send-test-email",
        help="Send the most recently rendered digest HTML without running the collection pipeline.",
    )
    subparsers.add_parser(
        "schedule",
        help="Start the APScheduler blocking scheduler (runs once per day at the configured time).",
    )

    return parser


def main() -> None:
    """Parse CLI arguments and dispatch to the appropriate pipeline phase(s)."""
    parser = _build_parser()
    args = parser.parse_args()

    # Import here to avoid circular imports at module load time
    from startup_digest import db
    from startup_digest.config import load_config
    from startup_digest.pipeline import ALL_PHASES, run_pipeline

    config = load_config()

    if args.command == "schedule":
        from startup_digest.scheduler import start_scheduler
        start_scheduler(config)
        return

    # All other commands need a DB connection
    conn = db.init_db(config.database_path)

    try:
        if args.command == "run-now":
            run_pipeline(config, conn, ALL_PHASES)

        elif args.command == "scrape-only":
            run_pipeline(config, conn, {"collect"})

        elif args.command == "summarize-only":
            run_pipeline(config, conn, {"summarize"})

        elif args.command == "send-test-email":
            run_pipeline(config, conn, {"render", "send"})

        else:
            parser.print_help()
            sys.exit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
