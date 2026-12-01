"""
PostgreSQL advisory locking for the SLA scheduler.

Uses a session-level ``pg_advisory_lock`` to ensure that only one backend
instance executes the SLA breach-check job at a time. This makes the
in-process APScheduler safe for multi-replica deployments without introducing
any new infrastructure dependency (no Redis, no Celery).

The lock key is derived deterministically from a namespaced string using
SHA-256. Python's built-in ``hash()`` is intentionally avoided because it is
randomized per process (PYTHONHASHSEED) and would produce a different key in
each replica, defeating the purpose of a distributed lock.

A dedicated SQLAlchemy engine with ``NullPool`` is used for the lock-holding
connection so that it is never pooled or reused in an uncertain lock state.
"""

import asyncio
import hashlib
import logging
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.config import settings

logger = logging.getLogger(__name__)


# Deterministic advisory lock key.
# Derived from SHA-256 of a namespaced string; the first 8 bytes are
# interpreted as a signed 64-bit integer for PostgreSQL advisory locks.
# This is stable across processes and does not depend on Python's hash().
_LOCK_KEY_STRING = "itms:sla_scheduler"
_LOCK_KEY: int = int.from_bytes(
    hashlib.sha256(_LOCK_KEY_STRING.encode("utf-8")).digest()[:8],
    "big",
    signed=True,
)

# Dedicated engine for advisory-lock connections.
# NullPool ensures each connection is short-lived and never returned to a
# shared pool in an uncertain lock state. statement_timeout guards against a
# hung lock request blocking the scheduler job indefinitely.
_lock_engine = create_engine(
    settings.database_url,
    poolclass=NullPool,
    connect_args={"options": "-c statement_timeout=10000"},
)


class SlaSchedulerLock:
    """PostgreSQL advisory lock for the SLA scheduler.

    The lock is session-level: it persists for the lifetime of the
    dedicated database connection and is released explicitly via
    ``pg_advisory_unlock`` or implicitly when the connection closes.
    """

    def __init__(self) -> None:
        self._conn = None

    def acquire(self) -> bool:
        """Try to acquire the advisory lock (non-blocking).

        Returns ``True`` if the lock was acquired, ``False`` if another
        instance already holds it. Uses ``pg_try_advisory_lock`` which never
        blocks.
        """
        if self._conn is not None:
            # Lock already held by this instance.
            return True

        conn = _lock_engine.connect()
        try:
            result = conn.execute(
                text("SELECT pg_try_advisory_lock(:key)"),
                {"key": _LOCK_KEY},
            )
            acquired = bool(result.scalar())
            # End the transaction but keep the session-level advisory lock.
            conn.commit()

            if acquired:
                self._conn = conn
                logger.info("SLA scheduler advisory lock acquired")
                return True

            # Another instance holds the lock; release this connection.
            conn.close()
            logger.info("SLA scheduler advisory lock held by another instance")
            return False
        except Exception:
            # Connection may be in an uncertain state; do not reuse it.
            try:
                conn.close()
            except Exception:
                pass
            logger.exception("Failed to acquire SLA scheduler advisory lock")
            return False

    def release(self) -> None:
        """Release the advisory lock and close the dedicated connection.

        Safe to call multiple times. Never returns the connection to a pool.
        """
        if self._conn is None:
            return

        conn = self._conn
        self._conn = None

        try:
            conn.execute(
                text("SELECT pg_advisory_unlock(:key)"),
                {"key": _LOCK_KEY},
            )
            conn.commit()
            logger.info("SLA scheduler advisory lock released")
        except Exception:
            # Invalidate the connection rather than returning it to a pool.
            logger.exception(
                "Failed to release SLA scheduler advisory lock; "
                "invalidating connection"
            )
        finally:
            # Advisory locks are session-level; closing the connection releases
            # any lock still held. Never reuse this connection.
            try:
                conn.close()
            except Exception:
                pass


# Module-level lock instance shared by the scheduler job.
sla_scheduler_lock = SlaSchedulerLock()


async def acquire_sla_lock() -> bool:
    """Acquire the SLA scheduler advisory lock in a worker thread.

    The underlying lock acquisition uses a synchronous SQLAlchemy connection,
    so it runs off the event loop to avoid blocking asyncio.
    """
    return await asyncio.to_thread(sla_scheduler_lock.acquire)


async def release_sla_lock() -> None:
    """Release the SLA scheduler advisory lock in a worker thread."""
    await asyncio.to_thread(sla_scheduler_lock.release)
