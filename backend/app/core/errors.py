import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_context import get_request_info

log = logging.getLogger(__name__)


class ProblemError(Exception):
    status: int = 500
    type_: str = "internal-error"
    title: str = "Something went wrong"

    def __init__(
        self,
        detail: str | None = None,
        *,
        title: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail or self.title)
        self.detail = detail
        if title is not None:
            self.title = title
        self.headers = headers or {}


class BadRequest(ProblemError):
    status, type_, title = 400, "bad-request", "Bad request"


class Unauthorized(ProblemError):
    status, type_, title = 401, "session-expired", "Your session has expired"


class Forbidden(ProblemError):
    status, type_, title = 403, "forbidden", "You don't have permission"


class CsrfFailed(ProblemError):
    status, type_, title = 403, "csrf-failed", "Security check failed"


class NotFound(ProblemError):
    status, type_, title = 404, "not-found", "Not found"


class Conflict(ProblemError):
    status, type_, title = 409, "conflict", "Conflict"


class WorkspaceSuspended(Conflict):
    """Any write in a suspended workspace (spec 12, D14)."""

    type_ = "workspace-suspended"
    title = "This workspace is suspended"


class Gone(ProblemError):
    """A public listing that is closed, taken down or unknown. The body never says which."""

    status, type_, title = 410, "gone", "This property is no longer available"


class RateLimited(ProblemError):
    status, type_, title = 429, "rate-limited", "Too many requests"


class ServiceUnavailable(ProblemError):
    status, type_, title = 503, "service-unavailable", "Service unavailable"


def problem_response(
    status: int,
    type_: str,
    title: str,
    detail: str | None = None,
    headers: dict[str, str] | None = None,
    extra: dict[str, object] | None = None,
) -> JSONResponse:
    info = get_request_info()
    body: dict[str, object] = {
        "type": type_,
        "title": title,
        "status": status,
        "detail": detail,
        "request_id": info.request_id if info else None,
    }
    if extra:
        body.update(extra)
    return JSONResponse(
        body, status_code=status, headers=headers, media_type="application/problem+json"
    )


# Deadlock detected and serialization failure: the transaction was rolled back and a retry
# is safe, so the caller gets a 409 rather than a 500.
_RETRYABLE_SQLSTATES = {"40P01", "40001"}
TRY_AGAIN = "Someone else changed this at the same time. Please try again."

_HTTP_TYPES = {404: ("not-found", "Not found"), 405: ("method-not-allowed", "Method not allowed")}


ENTER_EMAIL = "Enter an email address"
_EMAIL_REFUSED = "value is not a valid email address"  # how pydantic starts every such message


def _plain(error: Any) -> str:
    """A malformed query-string date names the field and the format, not the validator's wording,
    and every refused email address reads the same, in every form of both sites."""
    if str(error["msg"]).startswith(_EMAIL_REFUSED):
        return ENTER_EMAIL
    loc = error["loc"]
    if loc and loc[0] == "query" and str(error.get("type", "")).startswith("date_"):
        return f"Enter '{loc[-1]}' as a date like 2027-03-31 (year-month-day)"
    return str(error["msg"])


def field_error(*loc: str, msg: str) -> RequestValidationError:
    """A 422 for one field, in the same shape as a schema validation error. For the few rules
    a route checks itself, so the app can show the message under the field."""
    return RequestValidationError([{"loc": loc, "msg": msg, "type": "value_error"}])


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ProblemError)
    async def _problem(_: Request, exc: ProblemError) -> JSONResponse:
        return problem_response(exc.status, exc.type_, exc.title, exc.detail, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": list(e["loc"]), "msg": _plain(e)} for e in exc.errors()]
        return problem_response(
            422, "validation-error", "Invalid request", extra={"errors": errors}
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        type_, title = _HTTP_TYPES.get(exc.status_code, ("http-error", "Request failed"))
        return problem_response(exc.status_code, type_, title)

    @app.exception_handler(DBAPIError)
    async def _db(_: Request, exc: DBAPIError) -> JSONResponse:
        if getattr(exc.orig, "sqlstate", None) in _RETRYABLE_SQLSTATES:
            log.warning("retryable database conflict: %s", type(exc.orig).__name__)
            return problem_response(409, Conflict.type_, Conflict.title, TRY_AGAIN)
        raise exc  # the last-resort middleware turns it into a plain 500
