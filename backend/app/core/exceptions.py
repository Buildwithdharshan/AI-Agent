from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, ProgrammingError, SQLAlchemyError

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base application exception with HTTP status and machine-readable code."""

    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        code: str = "app_error",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details or {}


class ServiceUnavailableError(AppError):
    def __init__(self, message: str, code: str = "service_unavailable", details: dict[str, Any] | None = None) -> None:
        super().__init__(message, status_code=status.HTTP_503_SERVICE_UNAVAILABLE, code=code, details=details)


class NotFoundError(AppError):
    def __init__(self, message: str, code: str = "not_found") -> None:
        super().__init__(message, status_code=status.HTTP_404_NOT_FOUND, code=code)


class DuplicateDocumentError(AppError):
    """Raised when an organization attempts to upload a document whose content already exists in that organization."""

    def __init__(
        self,
        message: str = "This document already exists in your organization.",
        code: str = "duplicate_document",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, status_code=status.HTTP_409_CONFLICT, code=code, details=details)


class ValidationAppError(AppError):
    def __init__(self, message: str, code: str = "validation_error", details: dict[str, Any] | None = None) -> None:
        super().__init__(message, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, code=code, details=details)


def _error_payload(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
        }
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Register centralized exception handlers returning consistent JSON errors."""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        safe_errors = jsonable_encoder(
            exc.errors(),
            custom_encoder={Exception: lambda e: str(e)},
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=_error_payload(
                "request_validation_error",
                "Invalid request payload or parameters.",
                {"errors": safe_errors},
            ),
        )

    @app.exception_handler(OperationalError)
    async def handle_db_operational_error(_request: Request, exc: OperationalError) -> JSONResponse:
        logger.error("Database operational error: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=_error_payload(
                "database_unavailable",
                "PostgreSQL database is unavailable. Verify the server is running and DATABASE_URL is configured.",
            ),
        )

    @app.exception_handler(ProgrammingError)
    async def handle_db_programming_error(_request: Request, exc: ProgrammingError) -> JSONResponse:
        logger.error("Database schema error: %s", exc)
        hint = "Run 'alembic upgrade head' to apply database migrations."
        if "vector" in str(exc).lower():
            hint = "The pgvector extension is not enabled or installed in PostgreSQL. See README.md for pgvector setup."
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=_error_payload("database_schema_error", f"Database schema error. {hint}"),
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_sqlalchemy_error(_request: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.exception("Unhandled SQLAlchemy error: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_payload("database_error", "A database error occurred while processing the request."),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_payload("internal_error", "An unexpected internal server error occurred."),
        )
