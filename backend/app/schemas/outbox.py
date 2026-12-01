"""
Outbox API Schemas (P0-4)

Request/response models for the Admin-only outbox observability API.
Payload contents are deliberately excluded from responses to avoid leaking
sensitive data (email bodies, reset tokens, etc.).
"""

from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.outbox import OutboxEventStatus


class OutboxEventStatusSchema(str, Enum):
    """API-facing status enum mirroring the ORM model."""

    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SENT = "SENT"
    FAILED = "FAILED"
    DEAD_LETTER = "DEAD_LETTER"


# -----------------------------
# Outbox Event Schemas
# -----------------------------


class OutboxEventResponse(BaseModel):
    """Serialized outbox event for admin observability.

    The full payload_json is intentionally NOT included to avoid leaking
    email bodies or other sensitive content.
    """

    id: int
    aggregate_type: str
    aggregate_id: str
    event_type: str
    status: OutboxEventStatusSchema
    retry_count: int
    max_retries: int
    next_retry_at: Optional[datetime] = None
    last_error: Optional[str] = None
    created_at: Optional[datetime] = None
    processed_at: Optional[datetime] = None
    idempotency_key: Optional[str] = None
    claim_token: Optional[str] = None
    claim_expires_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class OutboxEventListResponse(BaseModel):
    items: List[OutboxEventResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


# -----------------------------
# Outbox Counts / Summary
# -----------------------------


class OutboxCountsResponse(BaseModel):
    """Aggregate counts by status for admin dashboards."""

    pending: int
    processing: int
    sent: int
    failed: int
    dead_letter: int
    total: int


# -----------------------------
# Outbox Retry / Requeue
# -----------------------------


class OutboxRetryRequest(BaseModel):
    """Request to manually retry failed outbox events."""

    event_ids: Optional[List[int]] = Field(
        default=None,
        description="Specific event IDs to retry. If omitted, all FAILED "
        "and DEAD_LETTER events with remaining retries are retried.",
    )


class OutboxRetryResponse(BaseModel):
    retried: int
    message: str
