"""
Tests for the SLA scheduler distributed locking (Phase 3 / F-003 / F-008 / H-002).

These tests verify:
- PostgreSQL advisory lock acquisition and release
- Lock contention between simulated scheduler instances
- Lock release after success and failure
- Connection invalidation on unlock failure
- Job skipping when another instance holds the lock
- No duplicate job registration
- Scheduler shutdown
- SLA breach processing without per-ticket event-loop creation

NOTE: Tests that acquire the real advisory lock require a running PostgreSQL
database (the same test database used by conftest.py, port 5433). In
environments without PostgreSQL, those tests are skipped.
"""

import asyncio
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import text

from app.services.sla_distributed_lock import (
    SlaSchedulerLock,
    sla_scheduler_lock,
)
from app.services.sla_scheduler import (
    SLA_BREACH_CHECK_JOB_ID,
    get_scheduler,
    get_scheduler_status,
    is_scheduler_running,
    sla_breach_check_job,
    start_sla_scheduler,
    stop_sla_scheduler,
)
from app.services.sla_breach_service import check_all_sla_breaches

from app.config import settings
from app.database.connection import engine


# ---------------------------------------------------------------------------
# Helper: skip when no PostgreSQL is available
# ---------------------------------------------------------------------------

def _postgres_available() -> bool:
    """Return True if a PostgreSQL test database appears reachable."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


requires_postgres = pytest.mark.skipif(
    not _postgres_available(),
    reason="PostgreSQL test database is not available",
)


# ---------------------------------------------------------------------------
# Advisory lock tests (require PostgreSQL)
# ---------------------------------------------------------------------------

@requires_postgres
class TestAdvisoryLockAcquisition:
    """Tests for acquiring and releasing the advisory lock."""

    def test_acquire_lock_returns_true(self):
        """A fresh lock acquisition should succeed."""
        lock = SlaSchedulerLock()
        try:
            assert lock.acquire() is True
        finally:
            lock.release()

    def test_lock_is_reentrant_for_same_instance(self):
        """Calling acquire() twice on the same instance should not fail."""
        lock = SlaSchedulerLock()
        try:
            assert lock.acquire() is True
            assert lock.acquire() is True  # already held, no-op
        finally:
            lock.release()

    def test_contended_lock_returns_false(self):
        """A second instance should not acquire the lock while held."""
        lock1 = SlaSchedulerLock()
        lock2 = SlaSchedulerLock()
        try:
            assert lock1.acquire() is True
            assert lock2.acquire() is False  # contended
        finally:
            lock1.release()
            lock2.release()

    def test_release_makes_lock_available_again(self):
        """After release, another instance can acquire the lock."""
        lock1 = SlaSchedulerLock()
        lock2 = SlaSchedulerLock()
        try:
            assert lock1.acquire() is True
            lock1.release()
            assert lock2.acquire() is True
        finally:
            lock2.release()

    def test_release_after_failure_makes_lock_available(self):
        """Lock should be released even if the job fails."""
        lock1 = SlaSchedulerLock()
        lock2 = SlaSchedulerLock()
        try:
            assert lock1.acquire() is True
            # Simulate a job failure while holding the lock
            raise RuntimeError("simulated job failure")
        except RuntimeError:
            pass
        finally:
            lock1.release()
        # After release (even after failure), another instance can acquire.
        assert lock2.acquire() is True
        lock2.release()


@requires_postgres
class TestLockConnectionHandling:
    """Tests for connection handling around the advisory lock."""

    def test_connection_invalidated_on_unlock_failure(self):
        """If unlock fails, the connection should be invalidated (not pooled)."""
        lock = SlaSchedulerLock()
        # Manually break the connection before release to simulate failure.
        assert lock.acquire() is True
        # Close the underlying connection so unlock will fail.
        lock._conn.close()
        # Release should not raise; it should invalidate and move on.
        lock.release()
        assert lock._conn is None
        # A fresh lock should still be acquirable (new connection).
        lock2 = SlaSchedulerLock()
        try:
            assert lock2.acquire() is True
        finally:
            lock2.release()


# ---------------------------------------------------------------------------
# Scheduler lifecycle tests (no PostgreSQL required for most)
# ---------------------------------------------------------------------------

class TestSchedulerLifecycle:
    """Tests for scheduler start, shutdown, and job registration."""

    @pytest.fixture(autouse=True)
    def enable_sla_monitor(self):
        """Enable the SLA monitor for scheduler lifecycle tests and restore after."""
        original = settings.sla_monitor_enabled
        settings.sla_monitor_enabled = True
        yield
        settings.sla_monitor_enabled = original

    async def test_no_duplicate_job_registration(self):
        """Calling start_sla_scheduler() twice should not register duplicate jobs."""
        scheduler = get_scheduler()
        # Ensure clean state
        if scheduler.running:
            stop_sla_scheduler()
        try:
            start_sla_scheduler()
            jobs_before = scheduler.get_jobs()
            sla_jobs = [j for j in jobs_before if j.id == SLA_BREACH_CHECK_JOB_ID]
            assert len(sla_jobs) == 1

            # Start again - should replace, not duplicate
            start_sla_scheduler()
            jobs_after = scheduler.get_jobs()
            sla_jobs_after = [j for j in jobs_after if j.id == SLA_BREACH_CHECK_JOB_ID]
            assert len(sla_jobs_after) == 1
        finally:
            stop_sla_scheduler()

    async def test_scheduler_shutdown(self):
        """stop_sla_scheduler() should stop the scheduler."""
        scheduler = get_scheduler()
        if scheduler.running:
            stop_sla_scheduler()
        try:
            start_sla_scheduler()
            assert scheduler.running is True
            stop_sla_scheduler()
            assert not is_scheduler_running()
        finally:
            # Ensure clean state for other tests
            if scheduler.running:
                stop_sla_scheduler()

    async def test_scheduler_not_running_when_stopped(self):
        """get_scheduler_status() should report stopped when not running."""
        scheduler = get_scheduler()
        if scheduler.running:
            stop_sla_scheduler()
        try:
            status = get_scheduler_status()
            assert status["running"] is False
        finally:
            if scheduler.running:
                stop_sla_scheduler()


# ---------------------------------------------------------------------------
# SLA breach processing without per-ticket event-loop creation (F-008)
# ---------------------------------------------------------------------------

@requires_postgres
class TestBreachProcessingNoEventLoopWorkaround:
    """Tests that check_all_sla_breaches works without creating event loops."""

    def test_check_all_sla_breaches_runs_without_new_event_loop(
        self, client, auth_headers, admin_auth_headers, db_session
    ):
        """check_all_sla_breaches should be awaitable and not spawn event loops."""
        from app.services.sla_service import create_sla_policy

        policy = create_sla_policy(
            db=db_session,
            name="Test No Event Loop",
            priority="High",
            response_time_minutes=1,
            resolution_time_minutes=240,
        )

        response = client.post("/tickets/", json={
            "title": "SLA Test - No Event Loop",
            "description": "Test ticket",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        # Set deadline to past
        from datetime import datetime, timezone, timedelta
        from app.models.ticket import Ticket
        ticket = db_session.query(Ticket).filter(Ticket.id == ticket_id).first()
        ticket.sla_response_deadline = datetime.now(timezone.utc) - timedelta(minutes=5)
        db_session.commit()

        # Run breach check - should work without creating a new event loop
        result = asyncio.run(check_all_sla_breaches(db_session))
        assert result["response_breaches_processed"] == 1

        # Second run should be idempotent
        result2 = asyncio.run(check_all_sla_breaches(db_session))
        assert result2["response_breaches_processed"] == 0


# ---------------------------------------------------------------------------
# Scheduler job skip-when-locked tests (require PostgreSQL)
# ---------------------------------------------------------------------------

@requires_postgres
class TestSchedulerJobSkipWhenLocked:
    """Tests that the scheduler job skips when another instance holds the lock."""

    def test_job_skips_when_lock_held(self, client, auth_headers, admin_auth_headers, db_session):
        """If another instance holds the lock, the job should log and skip."""
        from app.services.sla_service import create_sla_policy

        # Manually hold the lock
        lock = SlaSchedulerLock()
        assert lock.acquire() is True

        try:
            # Create a ticket with a past deadline
            policy = create_sla_policy(
                db=db_session,
                name="Test Skip When Locked",
                priority="High",
                response_time_minutes=1,
                resolution_time_minutes=240,
            )
            response = client.post("/tickets/", json={
                "title": "SLA Test - Skip When Locked",
                "description": "Test ticket",
                "priority": "High",
            }, headers=auth_headers)
            assert response.status_code == 200
            ticket_id = response.json()["id"]

            from datetime import datetime, timezone, timedelta
            from app.models.ticket import Ticket
            ticket = db_session.query(Ticket).filter(Ticket.id == ticket_id).first()
            ticket.sla_response_deadline = datetime.now(timezone.utc) - timedelta(minutes=5)
            db_session.commit()

            # Run the job - should skip because lock is held
            import asyncio
            asyncio.run(sla_breach_check_job())

            # Verify no breach was processed (lock was held)
            breach_count = db_session.query(Ticket).filter(
                Ticket.id == ticket_id,
                Ticket.sla_response_breached == True,  # noqa: E712
            ).count()
            assert breach_count == 0
        finally:
            lock.release()
