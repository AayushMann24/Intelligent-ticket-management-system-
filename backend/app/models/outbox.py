"""
Transactional Outbox Model (Phase 2D-4 / P0-4)

Provides durable, at-least-once email delivery for SLA escalation notifications.
Instead of sending email inline inside the escalation database transaction
(which risks state divergence if the process crashes between SMTP acceptance
and commit), email intent is written to this table in the same transaction as
the escalation record. A separate outbox processor then delivers messages with
bounded retries and claim-based concurrency control.
"""

from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    Boolean,
    DateTime,
    Index,
    UniqueConstraint,
    func,
)

from app.database.connection import Base


class OutboxEventStatus(str, Enum):
    """Lifecycle status of an outbox event."""

    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SENT = "SENT"
    FAILED = "FAILED"
    DEAD_LETTER = "DEAD_LETTER"


class OutboxEvent(Base):
    """
    Durable outbox event for reliable email delivery.

    One row per logical email event. Created atomically with the business
    event (e.g. an EscalationRecord) so that either both are persisted or
    neither is. A separate outbox processor claims, delivers, and resolves
    rows with bounded retries.
    """

    __tablename__ = "outbox_events"

    id = Column(Integer, primary_key=True, index=True)

    # Logical grouping: e.g. "escalation", "password_reset", etc.
    aggregate_type = Column(String, nullable=False, index=True)

    # ID of the aggregate root this event relates to (e.g. ticket ID).
    aggregate_id = Column(String, nullable=False, index=True)

    # Event subtype within the aggregate: e.g. "escalation_email".
    event_type = Column(String, nullable=False, index=True)

    # JSON payload with all fields needed to render and send the email:
    #   to, subject, body_text, from_name, etc.
    payload_json = Column(Text, nullable=False)

    # Current lifecycle status.
    status = Column(
        String,
        nullable=False,
        default=OutboxEventStatus.PENDING.value,
        index=True,
    )

    # Number of delivery attempts made.
    retry_count = Column(Integer, nullable=False, default=0)

    # Maximum attempts before moving to DEAD_LETTER.
    max_retries = Column(Integer, nullable=False, default=5)

    # Earliest time at which the event may be retried.
    # Set by the database clock (server_default) so that it is always
    # comparable with `now()` in the same database session, avoiding
    # application-clock vs database-clock skew that would otherwise make
    # newly-created PENDING events appear not-yet-due and unclaimable.
    next_retry_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    # Sanitized error message from the last failed attempt (no secrets).
    last_error = Column(Text, nullable=True)

    # When the event was first created.
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )

    # When the event reached a terminal state (SENT / FAILED / DEAD_LETTER).
    processed_at = Column(DateTime(timezone=True), nullable=True)

    # When the event was last updated (claim, delivery attempt, resolution).
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # Client-provided idempotency key to prevent duplicate events for the
    # same logical email. One row per idempotency_key.
    idempotency_key = Column(String, nullable=False, unique=True, index=True)

    # Opaque token claimed by a worker while processing; prevents concurrent
    # workers from double-processing the same event.
    claim_token = Column(String, nullable=True, index=True)

    # When the current claim expires (UTC). After expiry, another worker may
    # reclaim the event.
    claim_expires_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # Pending events due soon - the processor's primary query.
        Index("ix_outbox_events_pending_due", "status", "next_retry_at"),
        # Processing events whose claims have expired - for recovery.
        Index("ix_outbox_events_processing_expired", "status", "claim_expires_at"),
        # Idempotency lookup.
        Index("ix_outbox_events_idempotency_key", "idempotency_key", unique=True),
        # Aggregate lookup for debugging/admin.
        Index("ix_outbox_events_aggregate", "aggregate_type", "aggregate_id"),
    )

    def is_claim_expired(self) -> bool:
        """Return True if the claim token has expired or no claim exists."""
        if self.claim_expires_at is None:
            return True
        expires_at = self.claim_expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) >= expires_at

    def next_retry_delay(self) -> int:
        """
        Return the delay in seconds for the next retry attempt.

        Schedule: 1 minute, 5 minutes, 15 minutes, 1 hour, 6 hours.
        Returns -1 if no more retries remain.
        """
        if self.retry_count >= self.max_retries:
            return -1
        schedule = [60, 300, 900, 3600, 21600]
        idx = min(self.retry_count, len(schedule) - 1)
        return schedule[idx]

    def to_dict(self) -> dict:
        """Serialize for API responses (excludes full payload)."""
        return {
            "id": self.id,
            "aggregate_type": self.aggregate_type,
            "aggregate_id": self.aggregate_id,
            "event_type": self.event_type,
            "status": self.status,
            "retry_count": self.retry_count,
            "max_retries": self.max_retries,
            "next_retry_at": (
                self.next_retry_at.isoformat() if self.next_retry_at else None
            ),
            "last_error": self.last_error,
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
            "processed_at": (
                self.processed_at.isoformat() if self.processed_at else None
            ),
            "idempotency_key": self.idempotency_key,
            "claim_token": self.claim_token,
            "claim_expires_at": (
                self.claim_expires_at.isoformat()
                if self.claim_expires_at
                else None
            ),
        }
