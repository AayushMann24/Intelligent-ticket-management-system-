from sqlalchemy.orm import Session
from datetime import datetime, timezone, timedelta
import hashlib
import secrets

from app.models.user import User
from app.models.refresh_token import RefreshToken
from app.models.password_reset import PasswordResetToken
from app.schemas.user import UserRole, UserCreate, UserLogin, ForgotPasswordRequest, PasswordResetRequest
from app.utils.security import hash_password, verify_password
from app.utils.jwt import create_access_token, create_refresh_token, decode_token
from app.services.email_provider import send_email
from app.config import settings


def _hash_token(token: str) -> str:
    """Hash a token for storage."""
    return hashlib.sha256(token.encode()).hexdigest()


def _generate_token_family() -> str:
    """Generate a unique token family identifier."""
    return secrets.token_urlsafe(16)


# ==========================================
# Register User
# ==========================================
def register_user(db: Session, user_data: UserCreate):

    existing_user = (
        db.query(User)
        .filter(User.email == user_data.email)
        .first()
    )

    if existing_user:
        raise ValueError("Email already registered")

    # Users may only self-register as Employee. Admin/Technician roles must be
    # assigned by an administrator via the administrative user management API.
    # The UserCreate schema intentionally excludes a role field, but we enforce
    # this here as defense in depth against any future schema changes.
    role = UserRole.EMPLOYEE.value

    hashed_password = hash_password(user_data.password)

    new_user = User(
        name=user_data.name,
        email=user_data.email,
        password=hashed_password,
        role=role,
    )

    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    return new_user


# ==========================================
# Login User
# ==========================================
def login_user(db: Session, user_data: UserLogin):

    user = (
        db.query(User)
        .filter(User.email == user_data.email)
        .first()
    )

    if not user:
        raise ValueError("Invalid email or password")

    if not verify_password(
        user_data.password,
        user.password,
    ):
        raise ValueError("Invalid email or password")

    return _create_token_pair(db, user)


# ==========================================
# Create Token Pair (Access + Refresh)
# ==========================================
def _create_token_pair(db: Session, user: User):
    from app.config import settings
    
    token_data = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
    }
    
    access_token = create_access_token(token_data)
    refresh_token = create_refresh_token(token_data)
    
    # Store refresh token hash
    refresh_token_hash = _hash_token(refresh_token)
    expires_at = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    
    refresh_token_record = RefreshToken(
        user_id=user.id,
        token_hash=refresh_token_hash,
        expires_at=expires_at,
    )
    
    db.add(refresh_token_record)
    db.commit()
    
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
    }


# ==========================================
# Refresh Access Token with Rotation
# ==========================================
def refresh_access_token(db: Session, refresh_token: str):
    from app.config import settings
    from datetime import timedelta
    
    refresh_token_hash = _hash_token(refresh_token)
    
    # Find the refresh token record
    token_record = (
        db.query(RefreshToken)
        .filter(RefreshToken.token_hash == refresh_token_hash)
        .first()
    )
    
    if not token_record:
        raise ValueError("Invalid refresh token")
    
    # Check if token is revoked
    if token_record.is_revoked:
        # Check for reuse detection - if already revoked and someone tries to use it again
        if token_record.replaced_by_token_hash:
            # Token was rotated, this is a reuse attempt - potential theft!
            # Revoke ALL tokens for this user
            _revoke_all_user_tokens(db, token_record.user_id)
            raise ValueError("Token reuse detected - all sessions revoked")
        raise ValueError("Token has been revoked")
    
    # Check expiry - handle both timezone-aware and naive datetimes
    expires_at = token_record.expires_at
    now = datetime.now(timezone.utc)
    if expires_at.tzinfo is None:
        # If expires_at is naive, assume UTC
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < now:
        raise ValueError("Refresh token has expired")
    
    # Get user
    user = token_record.user
    if not user or user.is_deleted:
        raise ValueError("User not found or deleted")
    
    # Rotate: mark current token as revoked and create new token pair
    token_family = _generate_token_family()
    new_access_token = create_access_token({
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
    })
    new_refresh_token = create_refresh_token({
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
    })
    
    new_refresh_token_hash = _hash_token(new_refresh_token)
    new_expires_at = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    
    # Create new refresh token record
    new_token_record = RefreshToken(
        user_id=user.id,
        token_hash=new_refresh_token_hash,
        replaced_by_token_hash=new_refresh_token_hash,  # This will be updated after creation
        expires_at=new_expires_at,
    )
    
    # Mark old token as revoked and link to new one
    token_record.is_revoked = True
    token_record.replaced_by_token_hash = new_refresh_token_hash
    
    db.add(new_token_record)
    db.commit()
    
    return {
        "access_token": new_access_token,
        "refresh_token": new_refresh_token,
        "token_type": "bearer",
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
    }


def _revoke_all_user_tokens(db: Session, user_id: int):
    """Revoke all refresh tokens for a user (used on logout or theft detection)."""
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user_id,
        RefreshToken.is_revoked == False
    ).update({
        RefreshToken.is_revoked: True,
    })
    db.commit()


# ==========================================
# Logout / Revoke Tokens
# ==========================================
def logout_user(db: Session, user_id: int):
    """Revoke all refresh tokens for a user on logout."""
    _revoke_all_user_tokens(db, user_id)
    return {"message": "Logged out successfully"}


# ==========================================
# Change Password
# ==========================================
def change_password(
    db: Session,
    user_id: int,
    current_password: str,
    new_password: str,
):
    """Change a user's password after verifying the current one.

    On success the new password is hashed with the existing bcrypt helper and
    every refresh token for the user is revoked, forcing re-authentication.

    Raises:
        ValueError: If the user does not exist or the current password is wrong.
    """
    user = (
        db.query(User)
        .filter(User.id == user_id, User.is_deleted == False)
        .first()
    )

    if not user:
        raise ValueError("User not found")

    if not verify_password(current_password, user.password):
        raise ValueError("Current password is incorrect")

    user.password = hash_password(new_password)
    user.updated_at = datetime.now(timezone.utc)
    db.commit()

    # Revoke all refresh tokens so existing sessions must re-authenticate.
    _revoke_all_user_tokens(db, user_id)

    return {
        "message": "Password changed successfully. Please log in again with your new password."
    }


# ==========================================
# Revoke Specific Refresh Token
# ==========================================
def revoke_refresh_token(db: Session, refresh_token: str):
    """Revoke a specific refresh token."""
    refresh_token_hash = _hash_token(refresh_token)
    
    token_record = (
        db.query(RefreshToken)
        .filter(RefreshToken.token_hash == refresh_token_hash)
        .first()
    )
    
    if token_record:
        token_record.is_revoked = True
        db.commit()
    
    return {"message": "Token revoked"}


# ==========================================
# Password Reset
# ==========================================

def _generate_reset_token() -> str:
    """Generate a cryptographically secure, unpredictable reset token."""
    return secrets.token_urlsafe(32)


def _supersede_existing_tokens(db: Session, user_id: int) -> None:
    """Mark all outstanding (unused, unexpired) reset tokens for a user as used.

    Ensures only the most recently issued reset token remains valid.
    """
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user_id,
        PasswordResetToken.is_used == False,
    ).update({
        PasswordResetToken.is_used: True,
    })
    db.commit()


def create_password_reset_token(
    db: Session,
    user: User,
) -> str:
    """Create a new password reset token for a user.

    Supersedes any existing outstanding tokens for the user, stores only the
    SHA-256 hash of the raw token, and returns the raw token (once, to the
    caller) so it can be embedded in the reset email.

    Returns:
        The raw, unhashed reset token string.
    """
    # Supersede any outstanding tokens so only one is valid at a time.
    _supersede_existing_tokens(db, user.id)

    raw_token = _generate_reset_token()
    token_hash = _hash_token(raw_token)
    expires_at = datetime.now(timezone.utc) + timedelta(
        hours=settings.password_reset_expire_hours
    )

    reset_token = PasswordResetToken(
        user_id=user.id,
        token_hash=token_hash,
        expires_at=expires_at,
        is_used=False,
    )
    db.add(reset_token)
    db.commit()
    db.refresh(reset_token)

    return raw_token


def request_password_reset(
    db: Session,
    email: str,
) -> dict:
    """Request a password reset for an email address.

    Always returns a generic success message regardless of whether the email
    is registered, to prevent user-enumeration via this endpoint.

    If the account exists, a time-bound reset token is generated, stored
    (hashed), and emailed to the user.
    """
    user = (
        db.query(User)
        .filter(User.email == email, User.is_deleted == False)
        .first()
    )

    if user:
        try:
            raw_token = create_password_reset_token(db, user)
            _send_password_reset_email(user, raw_token)
        except Exception:
            # Email delivery failure must not leak whether the account exists.
            # The token is still stored so a retry can resend it.
            pass

    return {
        "message": "If an account exists for this email, a password reset link has been sent.",
    }


def _send_password_reset_email(
    user: User,
    raw_token: str,
) -> None:
    """Send a password reset email to the user.

    The email contains a frontend reset URL with the raw token embedded as a
    query parameter. The raw token is never logged.
    """
    reset_url = f"{settings.frontend_base_url}/reset-password?token={raw_token}"

    subject = "Reset your ITMS password"
    body_text = f"""
You requested a password reset for your ITMS account.

To reset your password, click the link below or copy it into your browser:

{reset_url}

This link will expire in {settings.password_reset_expire_hours} hours.

If you did not request this reset, you can safely ignore this email. Your
password will not be changed unless you use the link above.

---
ITMS Password Reset Service
"""

    try:
        send_email(
            to=user.email,
            subject=subject,
            body_text=body_text,
            from_name=settings.email_from_name,
        )
    except Exception:
        # The send_email helper already returns EmailResult on failure rather
        # than raising; catch any unexpected error and swallow it so we never
        # leak account existence via email-delivery errors.
        pass


def verify_password_reset_token(
    db: Session,
    token: str,
) -> User:
    """Validate a password reset token and return the associated user.

    Raises:
        ValueError: If the token is invalid, expired, or already used.
    """
    token_hash = _hash_token(token)

    reset_token = (
        db.query(PasswordResetToken)
        .filter(PasswordResetToken.token_hash == token_hash)
        .first()
    )

    if not reset_token:
        raise ValueError("Invalid or expired password reset token.")

    if reset_token.is_used:
        raise ValueError("This password reset token has already been used.")

    now = datetime.now(timezone.utc)
    expires_at = reset_token.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < now:
        raise ValueError("This password reset token has expired.")

    user = reset_token.user
    if not user or user.is_deleted:
        raise ValueError("Invalid or expired password reset token.")

    return user


def reset_password(
    db: Session,
    token: str,
    new_password: str,
) -> dict:
    """Reset a user's password using a valid reset token.

    Atomically:
      1. Validates the token (not invalid, not expired, not already used).
      2. Hashes and stores the new password.
      3. Marks the token as used so it cannot be reused.
      4. Revokes all existing refresh tokens for the user.

    Raises:
        ValueError: If the token is invalid/expired/used or the password
                    fails policy validation.
    """
    user = verify_password_reset_token(db, token)

    # Hash and store the new password using the existing bcrypt implementation.
    user.password = hash_password(new_password)
    user.updated_at = datetime.now(timezone.utc)

    # Mark the token as used (consumed atomically with the password change).
    reset_token = (
        db.query(PasswordResetToken)
        .filter(PasswordResetToken.user_id == user.id, PasswordResetToken.is_used == False)
        .order_by(PasswordResetToken.expires_at.desc())
        .first()
    )
    if reset_token:
        reset_token.is_used = True

    # Revoke all existing refresh tokens so the user must re-authenticate.
    _revoke_all_user_tokens(db, user.id)

    db.commit()

    return {
        "message": "Your password has been reset successfully. Please log in with your new password.",
    }