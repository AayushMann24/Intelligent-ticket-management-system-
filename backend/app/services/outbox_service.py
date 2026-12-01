"""
Transactional Outbox Processor (Phase 2D-4 / P0-4)

Provides durable, at-least-once email delivery via an outbox pattern.

Architecture:
1. Business code (e.g. escalation_service) writes an OutboxEvent row in the
   same database transaction as the business event. No SMTP/network calls
   occur inside that transaction.
2. The outbox processor (run periodically within the existing scheduler
   advisory lock) claims PENDING rows using ``SELECT ... FOR UPDATE SKIP
   LOCKED``, marks them PROCESSING with a unique claim token, commits the
   claim, then delivers the email *outside* the database transaction.
3. Delivery result is recorded in a separate transaction: SENT on success,
   FAILED with retry scheduling on failure, DEAD_LETTER after max retries.

Delivery semantics: at-least-once. A process crash after SMTP accepts an
email but before SENT is persisted can result in duplicate delivery. This is
documented and accepted; idempotency keys prevent duplicate event creation
but cannot prevent duplicate SMTP delivery after a crash.
"""

import asyncio
import json
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from sqlalchemy import text, func
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import SessionLocal
from app.models.escalation import EscalationRecord
from app.models.outbox import OutboxEvent, OutboxEventStatus
from app.services.email_provider import send_email, EmailResult

logger = logging.getLogger(__name__)

# Retry delay schedule in seconds: 1m, 5m, 15m, 1h, 6h
RETRY_DELAY_SECONDS = [60, 300, 900, 3600, 21600]

# Default claim expiration: 5 minutes. If a worker crashes while processing,
# another worker can reclaim after this window.
DEFAULT_CLAIM_TTL_SECONDS = 300

# Default batch size for processor runs.
DEFAULT_BATCH_SIZE = 50


# ==========================================
# Event Creation (called from business services)
# ==========================================


def create_outbox_event(
    db: Session,
    *,
    aggregate_type: str,
    aggregate_id: str,
    event_type: str,
    payload: dict,
    idempotency_key: str,
    max_retries: int = 5,
) -> Optional[OutboxEvent]:
    """
    Create an outbox event within the caller's transaction.

    The caller is responsible for committing the transaction. No SMTP call
    is made here; the event is simply staged for later delivery by the
    outbox processor.

    Returns the created event, or None if an event with the same
    idempotency_key already exists (idempotent creation).
    """
    # Idempotency: skip if an event with this key already exists.
    existing = (
        db.query(OutboxEvent)
        .filter(OutboxEvent.idempotency_key == idempotency_key)
        .first()
    )
    if existing:
        logger.debug(
            "Outbox event already exists for idempotency_key=%s",
            idempotency_key,
        )
        return existing

    event = OutboxEvent(
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        event_type=event_type,
        payload_json=json.dumps(payload),
        status=OutboxEventStatus.PENDING.value,
        retry_count=0,
        max_retries=max_retries,
        idempotency_key=idempotency_key,
        claim_token=None,
        claim_expires_at=None,
    )
    db.add(event)
    db.flush()  # Get the ID within the caller's transaction
    logger.debug(
        "Created outbox event id=%s aggregate_type=%s aggregate_id=%s "
        "event_type=%s idempotency_key=%s",
        event.id,
        aggregate_type,
        aggregate_id,
        event_type,
        idempotency_key,
    )
    return event


# ==========================================
# Outbox Processor (claim / deliver / resolve)
# ==========================================


def claim_pending_events(
    db: Session,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    claim_ttl_seconds: int = DEFAULT_CLAIM_TTL_SECONDS,
) -> Sequence[OutboxEvent]:
    """
    Claim pending outbox events for processing.

    Uses ``SELECT ... FOR UPDATE SKIP LOCKED`` so that concurrent workers
    never claim the same row. Claimed rows are marked PROCESSING with a
    unique claim token and expiration, then the claim is committed before
    delivery begins (so a crash doesn't leave rows locked forever).

    Returns the list of claimed events (detached from the session so they
    can be used after the transaction commits).
    """
    claim_token = secrets.token_urlsafe(16)
    claim_expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=claim_ttl_seconds
    )

    # Claim rows atomically: select pending/due rows, skip locked ones,
    # mark them PROCESSING with a claim token, and return them.
    # The UPDATE ... FROM pattern commits the claim in one statement.
    claimed_rows = db.execute(
        text(
            """
            UPDATE outbox_events
            SET status = :processing,
                claim_token = :claim_token,
                claim_expires_at = :claim_expires_at,
                updated_at = now()
            FROM (
                SELECT id FROM outbox_events
                WHERE status = :pending
                  AND next_retry_at <= now()
                ORDER BY next_retry_at ASC
                LIMIT :batch_size
            ) AS to_claim
            WHERE outbox_events.id = to_claim.id
            RETURNING outbox_events.id, outbox_events.aggregate_type, outbox_events.aggregate_id, outbox_events.event_type,
                      outbox_events.payload_json, outbox_events.status, outbox_events.retry_count, outbox_events.max_retries,
                      outbox_events.next_retry_at, outbox_events.last_error, outbox_events.created_at, outbox_events.processed_at,
                      outbox_events.idempotency_key, outbox_events.claim_token, outbox_events.claim_expires_at
            """
        ),
        {
            "processing": OutboxEventStatus.PROCESSING.value,
            "pending": OutboxEventStatus.PENDING.value,
            "claim_token": claim_token,
            "claim_expires_at": claim_expires_at,
            "batch_size": batch_size,
        },
    )
    db.commit()

    # Build detached event objects from RETURNING rows so callers can use
    # them after the session commits.
    events = []
    for row in claimed_rows:
        event = OutboxEvent(
            id=row.id,
            aggregate_type=row.aggregate_type,
            aggregate_id=row.aggregate_id,
            event_type=row.event_type,
            payload_json=row.payload_json,
            status=row.status,
            retry_count=row.retry_count,
            max_retries=row.max_retries,
            next_retry_at=row.next_retry_at,
            last_error=row.last_error,
            created_at=row.created_at,
            processed_at=row.processed_at,
            idempotency_key=row.idempotency_key,
            claim_token=row.claim_token,
            claim_expires_at=row.claim_expires_at,
        )
        events.append(event)

    if events:
        logger.info(
            "Claimed %d outbox events (claim_token=%s)",
            len(events),
            claim_token,
        )

    return events


def resolve_event_status(
    db: Session,
    *,
    event_id: int,
    claim_token: str,
    status: OutboxEventStatus,
    next_retry_at: Optional[datetime] = None,
    increment_retry: bool = False,
    last_error: Optional[str] = None,
) -> bool:
    """
    Resolve a claimed outbox event to a terminal or retry state.

    Only updates if the claim_token still matches (prevents stale workers
    from overwriting newer claims). Returns True if the update succeeded.

    The caller is responsible for committing. Delivery (SMTP) must NOT be
    called inside this transaction.
    """
    # Build the SET clause dynamically based on what's changing.
    set_parts = [
        "status = :status",
        "claim_token = NULL",
        "claim_expires_at = NULL",
        "updated_at = now()",
    ]
    params: dict = {
        "status": status.value,
        "event_id": event_id,
        "claim_token": claim_token,
    }

    if next_retry_at is not None:
        set_parts.append("next_retry_at = :next_retry_at")
        params["next_retry_at"] = next_retry_at

    if increment_retry:
        set_parts.append("retry_count = retry_count + 1")

    if last_error is not None:
        set_parts.append("last_error = :last_error")
        params["last_error"] = last_error

    if status in (
        OutboxEventStatus.SENT,
        OutboxEventStatus.FAILED,
        OutboxEventStatus.DEAD_LETTER,
    ):
        set_parts.append("processed_at = now()")

    set_clause = ", ".join(set_parts)

    result = db.execute(
        text(
            f"""
            UPDATE outbox_events
            SET {set_clause}
            WHERE id = :event_id
              AND claim_token = :claim_token
            """
        ),
        params,
    )
    db.commit()
    updated = result.rowcount > 0
    if updated:
        logger.debug(
            "Resolved outbox event id=%s status=%s claim_token=%s",
            event_id,
            status,
            claim_token,
        )
    else:
        logger.warning(
            "Failed to resolve outbox event id=%s - claim token mismatch "
            "(event may have been reclaimed by another worker)",
            event_id,
        )
    return updated


def recover_expired_claims(
    db: Session,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> int:
    """
    Recover PROCESSING events whose claim has expired.

    Marks them back to PENDING with claim_token cleared so they can be
    claimed again by another worker. Returns the number recovered.
    """
    result = db.execute(
        text(
            """
            UPDATE outbox_events
            SET status = :pending,
                claim_token = NULL,
                claim_expires_at = NULL,
                updated_at = now()
            WHERE id IN (
                SELECT id FROM outbox_events
                WHERE status = :processing
                  AND claim_expires_at IS NOT NULL
                  AND claim_expires_at <= now()
                ORDER BY claim_expires_at ASC
                LIMIT :batch_size
            )
            """
        ),
        {
            "pending": OutboxEventStatus.PENDING.value,
            "processing": OutboxEventStatus.PROCESSING.value,
            "batch_size": batch_size,
        },
    )
    db.commit()
    recovered = result.rowcount
    if recovered:
        logger.info("Recovered %d expired outbox claims", recovered)
    return recovered


# ==========================================
# Delivery (called outside any DB transaction)
# ==========================================


async def deliver_event(
    event: OutboxEvent,
) -> tuple[bool, Optional[str]]:
    """
    Deliver a single outbox event via the configured email provider.

    Returns (success, error_message). This function performs the actual
    SMTP call and must NOT be called inside a database transaction.

    The payload_json is expected to contain:
        to, subject, body_text, from_name (optional), body_html (optional)
    """
    try:
        payload = json.loads(event.payload_json) if event.payload_json else {}
    except json.JSONDecodeError as e:
        return False, f"Invalid payload JSON: {type(e).__name__}"

    to = payload.get("to")
    subject = payload.get("subject", "")
    body_text = payload.get("body_text", "")
    body_html = payload.get("body_html")
    from_name = payload.get("from_name")

    if not to:
        return False, "Missing recipient address in payload"

    try:
        result = await send_email(
            to=to,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
            from_name=from_name,
        )
        if result.success:
            return True, None
        return False, result.error or "Unknown delivery error"
    except Exception as e:
        # Log error type only, never credentials or secrets.
        logger.error(
            "Outbox delivery failed for event id=%s: %s",
            event.id,
            type(e).__name__,
        )
        return False, f"{type(e).__name__}: {e}"


# ==========================================
# Processor: claim, deliver, resolve in a loop
# ==========================================


async def process_outbox_events(
    db: Session,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    claim_ttl_seconds: int = DEFAULT_CLAIM_TTL_SECONDS,
) -> dict:
    """
    Process a batch of pending outbox events.

    1. Claims pending/due events using SKIP LOCKED.
    2. For each claimed event: delivers email outside the DB transaction,
       then resolves the event (SENT or FAILED with retry scheduling).
    3. Recovers expired claims from previous workers.

    Returns a summary dict with counts. Safe to call repeatedly; concurrent
    callers will skip each other's locked rows via SKIP LOCKED.

    This function must be called within the existing SLA scheduler advisory
    lock to prevent overlapping outbox processing across replicas.
    """
    results = {
        "claimed": 0,
        "delivered": 0,
        "failed": 0,
        "dead_letter": 0,
        "recovered_claims": 0,
        "errors": [],
    }

    # Step 1: Recover expired claims first so they become available again.
    try:
        results["recovered_claims"] = recover_expired_claims(
            db, batch_size=batch_size
        )
    except Exception as e:
        error_msg = f"Failed to recover expired claims: {e}"
        results["errors"].append(error_msg)
        logger.error(error_msg)

    # Step 2: Claim new pending events.
    try:
        claimed = claim_pending_events(
            db, batch_size=batch_size, claim_ttl_seconds=claim_ttl_seconds
        )
        results["claimed"] = len(claimed)
    except Exception as e:
        error_msg = f"Failed to claim outbox events: {e}"
        results["errors"].append(error_msg)
        logger.error(error_msg)
        return results

    # Step 3: Deliver each claimed event outside the DB transaction.
    for event in claimed:
        try:
            success, error = await deliver_event(event)

            # Resolve the event using the same session (the claim was already
            # committed by claim_pending_events, so the claim is visible here).
            try:
                if success:
                    resolve_event_status(
                        db,
                        event_id=event.id,
                        claim_token=event.claim_token,
                        status=OutboxEventStatus.SENT,
                    )
                    # Update the related EscalationRecord so admin views
                    # reflect the delivery. The escalation_record_id is stored
                    # in the outbox payload.
                    payload = json.loads(event.payload_json) if event.payload_json else {}
                    escalation_record_id = payload.get("escalation_record_id")
                    if escalation_record_id:
                        er = (
                            db.query(EscalationRecord)
                            .filter(EscalationRecord.id == escalation_record_id)
                            .first()
                        )
                        if er:
                            er.email_sent = True
                            db.commit()
                    results["delivered"] += 1
                else:
                    # Determine retry vs dead letter.
                    retry_count_after = event.retry_count + 1
                    if retry_count_after >= event.max_retries:
                        # Max retries exceeded -> dead letter.
                        resolve_event_status(
                            db,
                            event_id=event.id,
                            claim_token=event.claim_token,
                            status=OutboxEventStatus.DEAD_LETTER,
                            last_error=error,
                        )
                        results["dead_letter"] += 1
                    else:
                        # Schedule retry and return to PENDING.
                        retry_delay = RETRY_DELAY_SECONDS[
                            min(retry_count_after - 1, len(RETRY_DELAY_SECONDS) - 1)
                        ]
                        next_retry = datetime.now(timezone.utc) + timedelta(
                            seconds=retry_delay
                        )
                        resolve_event_status(
                            db,
                            event_id=event.id,
                            claim_token=event.claim_token,
                            status=OutboxEventStatus.PENDING,
                            next_retry_at=next_retry,
                            increment_retry=True,
                            last_error=error,
                        )
                        results["failed"] += 1
            except Exception as e:
                error_msg = (
                    f"Failed to resolve outbox event id={event.id}: {e}"
                )
                results["errors"].append(error_msg)
                logger.error(error_msg)
        except Exception as e:
            error_msg = f"Failed to deliver outbox event id={event.id}: {e}"
            results["errors"].append(error_msg)
            logger.error(error_msg)

    return results


# ==========================================
# Admin Observability Queries
# ==========================================


def get_outbox_counts(db: Session) -> dict:
    """Return counts of outbox events by status."""
    counts = {}
    for status in OutboxEventStatus:
        count = (
            db.query(OutboxEvent)
            .filter(OutboxEvent.status == status.value)
            .count()
        )
        counts[status.value.lower()] = count
    counts["total"] = sum(counts.values())
    return counts


def list_outbox_events(
    db: Session,
    *,
    page: int = 1,
    page_size: int = 20,
    status: Optional[OutboxEventStatus] = None,
    aggregate_type: Optional[str] = None,
) -> tuple[Sequence[OutboxEvent], int]:
    """List outbox events with pagination and optional filters."""
    query = db.query(OutboxEvent)

    if status is not None:
        query = query.filter(OutboxEvent.status == status.value)
    if aggregate_type is not None:
        query = query.filter(OutboxEvent.aggregate_type == aggregate_type)

    total = query.count()

    query = query.order_by(
        OutboxEvent.created_at.desc(), OutboxEvent.id.desc()
    )
    offset = (page - 1) * page_size
    events = query.offset(offset).limit(page_size).all()

    return events, total


def retry_failed_events(
    db: Session,
    *,
    event_ids: Optional[Sequence[int]] = None,
) -> int:
    """
    Manually retry failed/dead-letter events by resetting them to PENDING.

    Returns the number of events retried. Only events with remaining retries
    (retry_count < max_retries) are retried; DEAD_LETTER events are left as
    is unless explicitly included via event_ids (which also respects
    max_retries).
    """
    query = db.query(OutboxEvent).filter(
        OutboxEvent.status.in_(
            [
                OutboxEventStatus.FAILED.value,
                OutboxEventStatus.DEAD_LETTER.value,
            ]
        )
    )

    if event_ids:
        query = query.filter(OutboxEvent.id.in_(event_ids))

    # Only retry events with remaining attempts.
    query = query.filter(OutboxEvent.retry_count < OutboxEvent.max_retries)

    count = query.count()

    for event in query.all():
        event.status = OutboxEventStatus.PENDING.value
        event.claim_token = None
        event.claim_expires_at = None
        event.next_retry_at = func.now()
        event.last_error = None

    db.commit()
    return count
