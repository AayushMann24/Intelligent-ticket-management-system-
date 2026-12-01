"""
SLA Background Scheduler (Phase 2C-2)

Uses APScheduler for lightweight background job execution.
APScheduler is used instead of Celery/Redis because:
- No existing task queue infrastructure
- Simple interval-based scheduling needs
- Can run in-process with FastAPI lifespan
- Lightweight and no external dependencies beyond the scheduler itself

Distributed locking (Phase 3 / F-003):
A PostgreSQL advisory lock (see ``sla_distributed_lock``) ensures that only
one backend instance executes the SLA breach-check job at a time. The lock is
session-level and held for the complete job execution. If another replica
already holds the lock, the job logs and skips.
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.config import settings
from app.database.connection import SessionLocal
from app.services.sla_breach_service import check_all_sla_breaches
from app.services.outbox_service import process_outbox_events
from app.services.sla_distributed_lock import (
    acquire_sla_lock,
    release_sla_lock,
    sla_scheduler_lock,
)

logger = logging.getLogger(__name__)

# Global scheduler instance
_scheduler: Optional[AsyncIOScheduler] = None

# Stable job id - deterministic across restarts and replicas.
SLA_BREACH_CHECK_JOB_ID = "sla_breach_check"


async def sla_breach_check_job() -> None:
    """
    Scheduled job to check for SLA breaches.
    Runs in its own database session.

    A PostgreSQL advisory lock is acquired before processing and released
    afterward (in a ``finally`` block) so that the job cannot run
    concurrently on multiple backend instances.
    """
    logger.info("Starting scheduled SLA breach check")

    # Acquire the distributed advisory lock (non-blocking). Runs in a worker
    # thread because it uses a synchronous SQLAlchemy connection.
    lock_acquired = await acquire_sla_lock()
    if not lock_acquired:
        logger.info(
            "SLA scheduler advisory lock held by another instance; "
            "skipping this breach-check run"
        )
        return

    db = SessionLocal()
    try:
        try:
            results = await check_all_sla_breaches(db)

            logger.info(
                "SLA breach check completed",
                extra={
                    "response_candidates": results["response_candidates"],
                    "response_breaches_processed": results[
                        "response_breaches_processed"
                    ],
                    "resolution_candidates": results["resolution_candidates"],
                    "resolution_breaches_processed": results[
                        "resolution_breaches_processed"
                    ],
                    "errors_count": len(results["errors"]),
                },
            )

            if results["errors"]:
                for error in results["errors"]:
                    logger.error(
                        "SLA breach check error", extra={"error": error}
                    )

            # Process outbox events (email delivery retry) within the same
            # advisory lock. This ensures only one replica processes the
            # outbox at a time.
            try:
                outbox_results = await process_outbox_events(db)
                logger.info(
                    "Outbox processing completed",
                    extra={
                        "claimed": outbox_results["claimed"],
                        "delivered": outbox_results["delivered"],
                        "failed": outbox_results["failed"],
                        "dead_letter": outbox_results["dead_letter"],
                        "recovered_claims": outbox_results[
                            "recovered_claims"
                        ],
                    },
                )
                if outbox_results["errors"]:
                    for error in outbox_results["errors"]:
                        logger.error(
                            "Outbox processing error",
                            extra={"error": error},
                        )
            except Exception as e:
                # Log but do not crash the scheduler; the lock is still
                # released.
                logger.exception(
                    "Outbox processing job failed", extra={"error": str(e)}
                )
        except Exception as e:
            # Log but do not crash the scheduler; the lock is still released.
            logger.exception(
                "SLA breach check job failed", extra={"error": str(e)}
            )
    finally:
        db.close()
        # Always release the lock, even if the job failed, so another replica
        # can take over. Runs in a worker thread (sync connection).
        await release_sla_lock()


def get_scheduler() -> AsyncIOScheduler:
    """Get or create the global scheduler instance."""
    global _scheduler
    if _scheduler is None:
        _scheduler = AsyncIOScheduler()
    return _scheduler


def start_sla_scheduler() -> None:
    """Start the SLA breach monitoring scheduler."""
    if not settings.sla_monitor_enabled:
        logger.info("SLA monitor is disabled via configuration")
        return

    global _scheduler
    scheduler = get_scheduler()

    if scheduler.running:
        logger.warning("SLA scheduler already running")
        return

    # Add the periodic job with a stable id.
    # max_instances=1 prevents overlapping executions within a single process.
    # coalesce=True collapses missed intervals into a single run.
    interval = settings.sla_check_interval_seconds
    scheduler.add_job(
        sla_breach_check_job,
        trigger=IntervalTrigger(seconds=interval),
        id=SLA_BREACH_CHECK_JOB_ID,
        name="SLA Breach Detection",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=30,  # Allow up to 30s grace for misfires
    )

    scheduler.start()
    logger.info(
        "SLA scheduler started",
        extra={"interval_seconds": interval},
    )


def stop_sla_scheduler() -> None:
    """Stop the SLA breach monitoring scheduler.

    Shuts down with ``wait=True`` so that any in-flight breach-check job
    (and its advisory lock) completes before the scheduler stops, avoiding
    a premature lock release while a worker is still running.
    """
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=True)
        _scheduler = None
        logger.info("SLA scheduler stopped")
    elif _scheduler:
        _scheduler = None


@asynccontextmanager
async def sla_scheduler_lifespan(app):
    """
    FastAPI lifespan context manager for SLA scheduler.
    Ensures scheduler starts on startup and stops on shutdown.
    """
    # Startup
    start_sla_scheduler()
    try:
        yield
    finally:
        # Shutdown
        stop_sla_scheduler()


def is_scheduler_running() -> bool:
    """Check if scheduler is running (for health checks)."""
    global _scheduler
    return _scheduler is not None and _scheduler.running


def get_scheduler_status() -> dict:
    """Get scheduler status for admin/debug endpoints."""
    global _scheduler
    if _scheduler is None:
        return {
            "running": False,
            "enabled": settings.sla_monitor_enabled,
            "interval_seconds": settings.sla_check_interval_seconds,
            "jobs": [],
        }

    jobs = []
    for job in _scheduler.get_jobs():
        jobs.append({
            "id": job.id,
            "name": job.name,
            "next_run_time": job.next_run_time.isoformat()
            if job.next_run_time
            else None,
            "trigger": str(job.trigger),
        })

    return {
        "running": _scheduler.running,
        "enabled": settings.sla_monitor_enabled,
        "interval_seconds": settings.sla_check_interval_seconds,
        "jobs": jobs,
    }
