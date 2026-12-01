"""
Transactional Outbox Admin API (P0-4)

Admin-only endpoints for observing outbox delivery health. Exposes aggregate
counts and paginated event listings. No SMTP credentials or sensitive payload
data are returned.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query, HTTPException, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.dependencies.roles import require_admin
from app.models.outbox import OutboxEvent, OutboxEventStatus
from app.schemas.outbox import (
    OutboxCountsResponse,
    OutboxEventListResponse,
    OutboxEventResponse,
    OutboxRetryRequest,
    OutboxRetryResponse,
)
from app.services.outbox_service import (
    get_outbox_counts,
    list_outbox_events,
    retry_failed_events,
)

router = APIRouter(
    prefix="/outbox",
    tags=["Outbox"],
)


@router.get(
    "/counts",
    response_model=OutboxCountsResponse,
)
def get_outbox_counts_endpoint(
    db: Session = Depends(get_db),
    user=Depends(require_admin),
):
    """Get outbox event counts by status for admin observability."""
    return get_outbox_counts(db)


@router.get(
    "/events",
    response_model=OutboxEventListResponse,
)
def list_outbox_events_endpoint(
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    status: Optional[OutboxEventStatus] = Query(
        None, description="Filter by event status"
    ),
    aggregate_type: Optional[str] = Query(
        None, description="Filter by aggregate type (e.g. 'escalation')"
    ),
    db: Session = Depends(get_db),
    user=Depends(require_admin),
):
    """List outbox events with pagination and optional filters.

    Sensitive payload data (email bodies, etc.) is intentionally excluded
    from the response.
    """
    events, total = list_outbox_events(
        db,
        page=page,
        page_size=page_size,
        status=status,
        aggregate_type=aggregate_type,
    )
    return OutboxEventListResponse(
        items=[OutboxEventResponse.model_validate(e) for e in events],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(total + page_size - 1) // page_size,
    )


@router.post(
    "/retry",
    response_model=OutboxRetryResponse,
)
def retry_failed_events_endpoint(
    request: OutboxRetryRequest,
    db: Session = Depends(get_db),
    user=Depends(require_admin),
):
    """Manually retry failed or dead-letter outbox events.

    Only events with remaining retries (retry_count < max_retries) are
    retried. If no event_ids are provided, all eligible failed and
    dead-letter events are retried.
    """
    retried = retry_failed_events(db, event_ids=request.event_ids)
    return OutboxRetryResponse(
        retried=retried,
        message=f"Retried {retried} outbox event(s).",
    )
