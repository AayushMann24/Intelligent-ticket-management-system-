"""Add outbox_events table for transactional email delivery (P0-4)

Revision ID: outbox_events
Revises: password_reset_tokens
Create Date: 2026-11-30

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'outbox_events'
down_revision: Union[str, Sequence[str], None] = 'password_reset_tokens'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create outbox_events table."""
    op.create_table(
        'outbox_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('aggregate_type', sa.String(), nullable=False),
        sa.Column('aggregate_id', sa.String(), nullable=False),
        sa.Column('event_type', sa.String(), nullable=False),
        sa.Column('payload_json', sa.Text(), nullable=False),
        sa.Column(
            'status',
            sa.String(),
            nullable=False,
            server_default=sa.text("'PENDING'"),
        ),
        sa.Column('retry_count', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('max_retries', sa.Integer(), nullable=False, server_default=sa.text('5')),
        sa.Column(
            'next_retry_at',
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text('now()'),
        ),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text('now()'),
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text('now()'),
        ),
        sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('idempotency_key', sa.String(), nullable=False),
        sa.Column('claim_token', sa.String(), nullable=True),
        sa.Column('claim_expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        op.f('ix_outbox_events_id'), 'outbox_events', ['id'], unique=False
    )
    op.create_index(
        op.f('ix_outbox_events_aggregate_type'),
        'outbox_events',
        ['aggregate_type'],
        unique=False,
    )
    op.create_index(
        op.f('ix_outbox_events_aggregate_id'),
        'outbox_events',
        ['aggregate_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_outbox_events_event_type'),
        'outbox_events',
        ['event_type'],
        unique=False,
    )
    op.create_index(
        op.f('ix_outbox_events_status'),
        'outbox_events',
        ['status'],
        unique=False,
    )
    op.create_index(
        op.f('ix_outbox_events_next_retry_at'),
        'outbox_events',
        ['next_retry_at'],
        unique=False,
    )
    op.create_index(
        op.f('ix_outbox_events_created_at'),
        'outbox_events',
        ['created_at'],
        unique=False,
    )
    op.create_index(
        'ix_outbox_events_pending_due',
        'outbox_events',
        ['status', 'next_retry_at'],
        unique=False,
    )
    op.create_index(
        'ix_outbox_events_processing_expired',
        'outbox_events',
        ['status', 'claim_expires_at'],
        unique=False,
    )
    op.create_index(
        'ix_outbox_events_idempotency_key',
        'outbox_events',
        ['idempotency_key'],
        unique=True,
    )
    op.create_index(
        'ix_outbox_events_aggregate',
        'outbox_events',
        ['aggregate_type', 'aggregate_id'],
        unique=False,
    )


def downgrade() -> None:
    """Drop outbox_events table."""
    op.drop_index('ix_outbox_events_aggregate', table_name='outbox_events')
    op.drop_index('ix_outbox_events_idempotency_key', table_name='outbox_events')
    op.drop_index(
        'ix_outbox_events_processing_expired', table_name='outbox_events'
    )
    op.drop_index('ix_outbox_events_pending_due', table_name='outbox_events')
    op.drop_index(op.f('ix_outbox_events_created_at'), table_name='outbox_events')
    op.drop_index(
        op.f('ix_outbox_events_next_retry_at'), table_name='outbox_events'
    )
    op.drop_index(op.f('ix_outbox_events_status'), table_name='outbox_events')
    op.drop_index(
        op.f('ix_outbox_events_event_type'), table_name='outbox_events'
    )
    op.drop_index(
        op.f('ix_outbox_events_aggregate_id'), table_name='outbox_events'
    )
    op.drop_index(
        op.f('ix_outbox_events_aggregate_type'), table_name='outbox_events'
    )
    op.drop_index(op.f('ix_outbox_events_id'), table_name='outbox_events')
    op.drop_table('outbox_events')
