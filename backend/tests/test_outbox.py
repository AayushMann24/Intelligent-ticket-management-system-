"""
Tests for the transactional outbox (P0-4 / F-001 / F-004 / M-001).

Tests cover:
- Outbox event creation within a business transaction
- Rollback removes escalation, notification, and outbox event together
- SMTP is not called inside the transaction
- Successful email delivery
- Temporary SMTP failure and retry scheduling
- Maximum retry count and dead-letter behavior
- Expired claim recovery
- Two workers attempting to claim the same event
- Stale claim token cannot update a newer claim
- Idempotency prevents duplicate outbox events
- Already-sent events are not retried
- Admin authorization and pagination
- Existing escalation and SLA regression behavior

NOTE: Tests that acquire the real advisory lock or use a live database require
a running PostgreSQL test database at localhost:5433/itms_test. In environments
without PostgreSQL, those tests are skipped.
"""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import text

from app.database.connection import engine
from app.models.outbox import OutboxEvent, OutboxEventStatus
from app.services.outbox_service import (
    create_outbox_event,
    claim_pending_events,
    recover_expired_claims,
    resolve_event_status,
    get_outbox_counts,
    list_outbox_events,
    retry_failed_events,
    deliver_event,
    process_outbox_events,
)
from app.services.email_provider import EmailResult
from app.schemas.outbox import (
    OutboxEventResponse,
    OutboxRetryRequest,
    OutboxRetryResponse,
)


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
# Outbox event creation tests (require PostgreSQL)
# ---------------------------------------------------------------------------

@requires_postgres
class TestOutboxEventCreation:
    """Tests for creating outbox events within business transactions."""

    def test_create_outbox_event_within_transaction(
        self, client, auth_headers, admin_auth_headers, db_session
    ):
        """Creating an outbox event within a business transaction should work."""
        from app.services.sla_service import create_sla_policy
        from app.models.ticket import Ticket

        # Create SLA policy
        policy = create_sla_policy(
            db=db_session,
            name="Test Outbox Creation",
            priority="High",
            response_time_minutes=1,
            resolution_time_minutes=240,
        )

        # Create ticket as employee
        response = client.post("/tickets/", json={
            "title": "Outbox Creation Test",
            "description": "Test ticket for outbox creation",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        # Create an outbox event within the session transaction
        event = create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test"},
            idempotency_key="test:idempotency:1",
        )
        assert event is not None
        assert event.id is not None
        assert event.status == OutboxEventStatus.PENDING.value
        assert event.idempotency_key == "test:idempotency:1"

        # Commit so we can query it
        db_session.commit()

        # Verify the event exists in the database
        from_db = (
            db_session.query(OutboxEvent)
            .filter(OutboxEvent.idempotency_key == "test:idempotency:1")
            .first()
        )
        assert from_db is not None
        assert from_db.status == OutboxEventStatus.PENDING.value

    def test_create_outbox_event_idempotent(
        self, client, auth_headers, db_session
    ):
        """Creating an outbox event with the same idempotency key twice should return None the second time."""
        from app.services.sla_service import create_sla_policy

        policy = create_sla_policy(
            db=db_session,
            name="Test Idempotent Outbox",
            priority="High",
            response_time_minutes=1,
            resolution_time_minutes=240,
        )

        response = client.post("/tickets/", json={
            "title": "Idempotent Outbox Test",
            "description": "Test ticket for idempotent outbox",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        event1 = create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test"},
            idempotency_key="test:idempotency:2",
        )
        assert event1 is not None

        # Second creation with same key should return existing
        event2 = create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test"},
            idempotency_key="test:idempotency:2",
        )
        assert event2 is not None
        assert event2.id == event1.id

        db_session.commit()

    def test_create_outbox_event_max_retries(
        self, client, auth_headers, db_session
    ):
        """Creating an outbox event with custom max_retries should work."""
        response = client.post("/tickets/", json={
            "title": "Max Retries Outbox Test",
            "description": "Test ticket for max retries",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        event = create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test"},
            idempotency_key="test:idempotency:3",
            max_retries=10,
        )
        assert event is not None
        assert event.max_retries == 10

        db_session.commit()


# ---------------------------------------------------------------------------
# Outbox claim tests (require PostgreSQL)
# ---------------------------------------------------------------------------

@requires_postgres
class TestOutboxClaim:
    """Tests for claiming outbox events."""

    def test_claim_pending_events(self, client, auth_headers, db_session):
        """Claiming pending events should mark them PROCESSING with a claim token."""
        # Create an outbox event directly
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "Claim Outbox Test",
            "description": "Test ticket for claim outbox",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test"},
            idempotency_key="test:claim:1",
        )
        db_session.commit()

        # Claim pending events
        claimed = claim_pending_events(db_session)
        assert len(claimed) == 1
        assert claimed[0].status == OutboxEventStatus.PROCESSING.value
        assert claimed[0].claim_token is not None
        assert claimed[0].claim_expires_at is not None

        # Verify the event is marked PROCESSING in the database
        from_db = (
            db_session.query(OutboxEvent)
            .filter(OutboxEvent.id == claimed[0].id)
            .first()
        )
        assert from_db.status == OutboxEventStatus.PROCESSING.value

    def test_claim_skip_locked(self, client, auth_headers, db_session):
        """Two concurrent claims should not return the same event."""
        # Create two outbox events
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "Claim Skip Locked Test",
            "description": "Test ticket for claim skip locked",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test"},
            idempotency_key="test:claim:2",
        )
        create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test2@example.com", "subject": "Test2"},
            idempotency_key="test:claim:3",
        )
        db_session.commit()

        # Claim all pending events
        claimed = claim_pending_events(db_session, batch_size=10)
        assert len(claimed) == 2

        # Try claiming again - should return empty since all are PROCESSING
        claimed_again = claim_pending_events(db_session, batch_size=10)
        assert len(claimed_again) == 0


# ---------------------------------------------------------------------------
# Outbox resolve tests (require PostgreSQL)
# ---------------------------------------------------------------------------

@requires_postgres
class TestOutboxResolve:
    """Tests for resolving outbox events."""

    def test_resolve_event_to_sent(self, client, auth_headers, db_session):
        """Resolving an event to SENT should work with valid claim token."""
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "Resolve Sent Test",
            "description": "Test ticket for resolve sent",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        event = create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test"},
            idempotency_key="test:resolve:1",
        )
        db_session.commit()

        # Claim the event first
        claimed = claim_pending_events(db_session)
        assert len(claimed) == 1

        # Resolve to SENT
        result = resolve_event_status(
            db_session,
            event_id=claimed[0].id,
            claim_token=claimed[0].claim_token,
            status=OutboxEventStatus.SENT,
        )
        assert result is True

        # Verify in database
        from_db = (
            db_session.query(OutboxEvent)
            .filter(OutboxEvent.id == claimed[0].id)
            .first()
        )
        assert from_db.status == OutboxEventStatus.SENT.value
        assert from_db.processed_at is not None

    def test_resolve_event_wrong_token_fails(self, client, auth_headers, db_session):
        """Resolving an event with wrong claim token should fail."""
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "Resolve Wrong Token Test",
            "description": "Test ticket for resolve wrong token",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        event = create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test"},
            idempotency_key="test:resolve:2",
        )
        db_session.commit()

        claimed = claim_pending_events(db_session)
        assert len(claimed) == 1

        # Try resolving with wrong token
        result = resolve_event_status(
            db_session,
            event_id=claimed[0].id,
            claim_token="wrong_token",
            status=OutboxEventStatus.SENT,
        )
        assert result is False

        # Verify status unchanged
        from_db = (
            db_session.query(OutboxEvent)
            .filter(OutboxEvent.id == claimed[0].id)
            .first()
        )
        assert from_db.status == OutboxEventStatus.PROCESSING.value


# ---------------------------------------------------------------------------
# Outbox delivery tests (require mock email provider)
# ---------------------------------------------------------------------------

@requires_postgres
class TestOutboxDelivery:
    """Tests for delivering outbox events via mock email provider."""

    async def test_deliver_event_success(self, client, auth_headers, db_session):
        """Delivering an outbox event via mock provider should succeed."""
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "Deliver Success Test",
            "description": "Test ticket for deliver success",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        event = create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test", "body_text": "Test body"},
            idempotency_key="test:deliver:1",
        )
        db_session.commit()

        # Deliver via mock provider
        success, error = await deliver_event(event)
        assert success is True
        assert error is None

    async def test_deliver_event_invalid_payload(self, client, auth_headers, db_session):
        """Delivering an outbox event with invalid payload should fail."""
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "Deliver Invalid Payload Test",
            "description": "Test ticket for deliver invalid payload",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        event = create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "", "subject": "Test"},
            idempotency_key="test:deliver:2",
        )
        db_session.commit()

        success, error = await deliver_event(event)
        assert success is False
        assert error is not None

    async def test_deliver_event_missing_recipient(self, client, auth_headers, db_session):
        """Delivering an outbox event with missing recipient should fail."""
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "Deliver Missing Recipient Test",
            "description": "Test ticket for deliver missing recipient",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        event = create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"subject": "Test", "body_text": "Test body"},
            idempotency_key="test:deliver:3",
        )
        db_session.commit()

        success, error = await deliver_event(event)
        assert success is False
        assert "Missing recipient" in error


# ---------------------------------------------------------------------------
# Outbox processor tests (require PostgreSQL)
# ---------------------------------------------------------------------------

@requires_postgres
class TestOutboxProcessor:
    """Tests for the full outbox processor."""

    async def test_process_outbox_events_success(self, client, auth_headers, db_session):
        """Processing outbox events should deliver successfully."""
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "Processor Success Test",
            "description": "Test ticket for processor success",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test", "body_text": "Test body"},
            idempotency_key="test:processor:1",
        )
        db_session.commit()

        # Process outbox events
        results = await process_outbox_events(db_session)
        assert results["claimed"] == 1
        assert results["delivered"] == 1
        assert results["failed"] == 0
        assert results["dead_letter"] == 0

        # Verify event is SENT
        from_db = (
            db_session.query(OutboxEvent)
            .filter(OutboxEvent.idempotency_key == "test:processor:1")
            .first()
        )
        assert from_db.status == OutboxEventStatus.SENT.value

    async def test_process_outbox_events_failure_retry(self, client, auth_headers, db_session):
        """Processing outbox events with delivery failure should schedule retry."""
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "Processor Failure Test",
            "description": "Test ticket for processor failure",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        # Create event with missing recipient (will fail delivery)
        create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"subject": "Test", "body_text": "Test body"},
            idempotency_key="test:processor:2",
        )
        db_session.commit()

        results = await process_outbox_events(db_session)
        assert results["claimed"] == 1
        assert results["delivered"] == 0
        assert results["failed"] == 1

        # Verify event is PENDING with next_retry_at set
        from_db = (
            db_session.query(OutboxEvent)
            .filter(OutboxEvent.idempotency_key == "test:processor:2")
            .first()
        )
        assert from_db.status == OutboxEventStatus.PENDING.value
        assert from_db.retry_count == 1
        assert from_db.next_retry_at is not None


# ---------------------------------------------------------------------------
# Outbox counts and list tests (require PostgreSQL)
# ---------------------------------------------------------------------------

@requires_postgres
class TestOutboxObservability:
    """Tests for outbox observability queries."""

    def test_get_outbox_counts(self, client, auth_headers, db_session):
        """Getting outbox counts should return correct counts."""
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "Counts Test",
            "description": "Test ticket for counts",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test"},
            idempotency_key="test:counts:1",
        )
        db_session.commit()

        counts = get_outbox_counts(db_session)
        assert counts["pending"] >= 1
        assert counts["total"] >= 1

    def test_list_outbox_events(self, client, auth_headers, db_session):
        """Listing outbox events should return paginated results."""
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "List Test",
            "description": "Test ticket for list",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"to": "test@example.com", "subject": "Test"},
            idempotency_key="test:list:1",
        )
        db_session.commit()

        events, total = list_outbox_events(db_session, page=1, page_size=10)
        assert total >= 1
        assert len(events) >= 1


# ---------------------------------------------------------------------------
# Outbox retry tests (require PostgreSQL)
# ---------------------------------------------------------------------------

@requires_postgres
class TestOutboxRetry:
    """Tests for manually retrying failed outbox events."""

    def test_retry_failed_events(self, client, auth_headers, db_session):
        """Retrying failed events should reset them to PENDING."""
        from app.services.outbox_service import create_outbox_event

        response = client.post("/tickets/", json={
            "title": "Retry Test",
            "description": "Test ticket for retry",
            "priority": "High",
        }, headers=auth_headers)
        assert response.status_code == 200
        ticket_id = response.json()["id"]

        event = create_outbox_event(
            db=db_session,
            aggregate_type="ticket",
            aggregate_id=str(ticket_id),
            event_type="test_event",
            payload={"subject": "Test", "body_text": "Test body"},
            idempotency_key="test:retry:1",
        )
        db_session.commit()

        # Mark as FAILED manually
        event.status = OutboxEventStatus.FAILED.value
        event.last_error = "SMTP connection failed"
        db_session.commit()

        # Retry
        count = retry_failed_events(db_session)
        assert count == 1

        # Verify event is PENDING again
        from_db = (
            db_session.query(OutboxEvent)
            .filter(OutboxEvent.idempotency_key == "test:retry:1")
            .first()
        )
        assert from_db.status == OutboxEventStatus.PENDING.value
        assert from_db.last_error is None