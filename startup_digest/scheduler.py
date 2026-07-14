"""
scheduler.py — APScheduler CronTrigger wrapper for the Daily Startup Jobs Digest.

Runs the full pipeline once per day at the configured send_hour:send_minute
in the configured timezone.  Exceptions inside the job function are caught
and logged so the scheduler continues running for the next trigger.
"""

from __future__ import annotations

from startup_digest.config import Config
from startup_digest.utils import logger


def start_scheduler(config: Config) -> None:
    """Start the blocking scheduler.

    This function blocks until the process receives SIGINT or SIGTERM.
    Errors raised by the pipeline job are caught and logged; the scheduler
    continues running and will attempt the next scheduled trigger.

    Args:
        config: Populated :class:`Config` instance.
    """
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger

    def run_pipeline_job() -> None:
        """Wrapper that runs the full pipeline and catches all exceptions."""
        import sqlite3
        from startup_digest import db
        from startup_digest.pipeline import run_pipeline, ALL_PHASES

        try:
            conn = db.init_db(config.database_path)
            run_pipeline(config, conn, ALL_PHASES)
        except Exception as exc:
            logger.error(f"[scheduler] Pipeline job failed: {exc}")

    scheduler = BlockingScheduler(timezone=config.timezone)

    trigger = CronTrigger(
        hour=config.send_hour,
        minute=config.send_minute,
        timezone=config.timezone,
    )

    scheduler.add_job(
        run_pipeline_job,
        trigger,
        id="daily_digest",
        name="Daily Startup Jobs Digest",
        misfire_grace_time=3600,  # allow up to 1 hour late start
    )

    logger.info(
        f"[scheduler] Starting scheduler — will run daily at "
        f"{config.send_hour:02d}:{config.send_minute:02d} {config.timezone}"
    )

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("[scheduler] Scheduler stopped by user.")
