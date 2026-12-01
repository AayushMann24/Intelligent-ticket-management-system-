from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError
from pydantic import ValidationError as PydanticValidationError

from app.utils.exceptions import (
    ITMSException,
    NotFoundError,
    AuthorizationError,
    ValidationError as ITMSValidationError,
    RateLimitExceededError,
)
from app.utils.logging_config import get_logger


logger = get_logger(__name__)


def _get_request_id(request: Request) -> str:
    """Extract request ID from request state."""
    return getattr(request.state, "request_id", "unknown")


def _get_user_id(request: Request) -> str:
    """Extract authenticated user ID from request state if available."""
    user = getattr(request.state, "user", None)
    if user and isinstance(user, dict):
        return str(user.get("id", "unknown"))
    return "anonymous"


def _sanitize_request_data(request: Request) -> dict:
    """Extract safe request data for logging (no sensitive fields)."""
    return {
        "method": request.method,
        "path": request.url.path,
        "query_params": dict(request.query_params),
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers."""

    @app.exception_handler(RateLimitExceededError)
    async def rate_limit_handler(request: Request, exc: RateLimitExceededError):
        retry_after = exc.details.get("retry_after", 60) if exc.details else 60
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
            headers={"Retry-After": str(retry_after)},
        )

    @app.exception_handler(ITMSException)
    async def itms_exception_handler(request: Request, exc: ITMSException):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    @app.exception_handler(NotFoundError)
    async def not_found_handler(request: Request, exc: NotFoundError):
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={
                "error": {
                    "code": "NOT_FOUND",
                    "message": exc.message,
                }
            },
        )

    @app.exception_handler(AuthorizationError)
    async def authorization_handler(request: Request, exc: AuthorizationError):
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={
                "error": {
                    "code": "FORBIDDEN",
                    "message": exc.message,
                }
            },
        )

    @app.exception_handler(ITMSValidationError)
    async def validation_error_handler(request: Request, exc: ITMSValidationError):
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def pydantic_validation_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Invalid request data",
                    "details": exc.errors(),
                }
            },
        )

    @app.exception_handler(PydanticValidationError)
    async def pydantic_model_validation_handler(request: Request, exc: PydanticValidationError):
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Invalid data",
                    "details": exc.errors(),
                }
            },
        )

    @app.exception_handler(SQLAlchemyError)
    async def sqlalchemy_error_handler(request: Request, exc: SQLAlchemyError):
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "DATABASE_ERROR",
                    "message": "A database error occurred",
                }
            },
        )

    @app.exception_handler(Exception)
    async def generic_exception_handler(request: Request, exc: Exception):
        # F-002: Structured exception logging with request context
        request_id = _get_request_id(request)
        user_id = _get_user_id(request)
        safe_request_data = _sanitize_request_data(request)

        # Log with structured fields for JSON formatter
        logger.exception(
            "Unhandled exception occurred",
            extra={
                "request_id": request_id,
                "user_id": user_id,
                "http_method": safe_request_data["method"],
                "path": safe_request_data["path"],
                "query_params": safe_request_data["query_params"],
                "exception_type": type(exc).__name__,
                "exception_message": str(exc),
            },
        )

        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "An unexpected error occurred",
                }
            },
        )