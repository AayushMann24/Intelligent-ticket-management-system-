"""Password reset token model.

Stores single-use, time-bound password reset tokens associated with a user.
Tokens are hashed before storage; only the hash is persisted.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, Integer, String, DateTime, Boolean, ForeignKey, Index
from sqlalchemy.orm import relationship

from app.database.connection import Base


class PasswordResetToken(Base):
    """A single-use password reset token.

    One row per active reset request. Older rows for the same user are
    superseded (marked used) when a new token is generated, so only the
    most recent token remains valid at any time.
    """

    __tablename__ = "password_reset_tokens"

    id = Column(Integer, primary_key=True, index=True)

    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # SHA-256 hash of the reset token; the raw token is never stored.
    token_hash = Column(
        String,
        nullable=False,
        unique=True,
        index=True,
    )

    # Whether the token has already been consumed by a successful reset.
    is_used = Column(
        Boolean,
        default=False,
        nullable=False,
    )

    # Absolute expiry (UTC). Tokens are invalid after this time.
    expires_at = Column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )

    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationship to user
    user = relationship("User")

    __table_args__ = (
        Index("ix_password_reset_tokens_user_id", "user_id"),
        Index("ix_password_reset_tokens_expires_used", "expires_at", "is_used"),
    )
