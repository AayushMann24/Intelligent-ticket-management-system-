"""Custom exceptions for ITMS application."""

from typing import Any, Optional


class ITMSException(Exception):
    """Base exception for ITMS application errors."""

    def __init__(
        self,
        message: str,
        code: str = "INTERNAL_ERROR",
        status_code: int = 500,
        details: Optional[dict] = None,
    ):
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


class NotFoundError(ITMSException):
    """Resource not found."""

    def __init__(self, message: str = "Resource not found", details: Optional[dict] = None):
        super().__init__(
            message=message,
            code="NOT_FOUND",
            status_code=404,
            details=details,
        )


class AuthorizationError(ITMSException):
    """Authorization failed."""

    def __init__(self, message: str = "Not authorized", details: Optional[dict] = None):
        super().__init__(
            message=message,
            code="FORBIDDEN",
            status_code=403,
            details=details,
        )


class ValidationError(ITMSException):
    """Validation error."""

    def __init__(self, message: str = "Validation failed", details: Optional[dict] = None):
        super().__init__(
            message=message,
            code="VALIDATION_ERROR",
            status_code=422,
            details=details,
        )


class RateLimitExceededError(ITMSException):
    """Rate limit exceeded."""

    def __init__(self, message: str = "Rate limit exceeded", details: Optional[dict] = None):
        super().__init__(
            message=message,
            code="RATE_LIMIT_EXCEEDED",
            status_code=429,
            details=details,
        )


# F-007: AI Exception Types
class AIException(ITMSException):
    """Base exception for AI-related errors."""

    def __init__(
        self,
        message: str,
        code: str = "AI_ERROR",
        status_code: int = 500,
        details: Optional[dict] = None,
    ):
        super().__init__(message=message, code=code, status_code=status_code, details=details)


class AIProviderUnavailableError(AIException):
    """AI provider is unavailable (e.g., Ollama not running)."""

    def __init__(self, message: str = "AI provider unavailable", details: Optional[dict] = None):
        super().__init__(
            message=message,
            code="AI_PROVIDER_UNAVAILABLE",
            status_code=503,
            details=details,
        )


class AITimeoutError(AIException):
    """AI request timed out."""

    def __init__(self, message: str = "AI request timed out", details: Optional[dict] = None):
        super().__init__(
            message=message,
            code="AI_TIMEOUT",
            status_code=504,
            details=details,
        )


class AIInvalidJSONError(AIException):
    """AI returned invalid JSON that could not be parsed."""

    def __init__(self, message: str = "AI returned invalid JSON", details: Optional[dict] = None):
        super().__init__(
            message=message,
            code="AI_INVALID_JSON",
            status_code=502,
            details=details,
        )


class AIValidationError(AIException):
    """AI response failed schema validation."""

    def __init__(self, message: str = "AI response failed validation", details: Optional[dict] = None):
        super().__init__(
            message=message,
            code="AI_VALIDATION_ERROR",
            status_code=502,
            details=details,
        )