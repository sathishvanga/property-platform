import json
import logging
import re
import sys
import traceback
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, TextIO

from app.core.request_context import get_request_info


def mask_email(email: str) -> str:
    local, sep, domain = email.partition("@")
    if not sep or not local or not domain:
        return "***"
    return f"{local[0]}***@{domain}"


_PARAMETER_BLOCK = re.compile(r"\[(?:SQL|parameters):.*", re.DOTALL)
_KEY_DETAIL = re.compile(r"Key \(.*?\)=\(.*")
_EMAIL = re.compile(r"[^\s@()\[\],;'\"]+@[^\s@()\[\],;'\"]+")
_DB_ERROR_MODULES = ("sqlalchemy", "asyncpg", "psycopg", "psycopg2")


def scrub(message: str) -> str:
    """Strip SQL parameter blocks, constraint key details and email addresses."""
    message = _PARAMETER_BLOCK.sub("[redacted]", message)
    message = _KEY_DETAIL.sub("Key (redacted)", message)
    return _EMAIL.sub("***", message)


def _is_db_error(exc: BaseException) -> bool:
    return type(exc).__module__.split(".")[0] in _DB_ERROR_MODULES


def format_exception_safely(
    exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None
) -> str:
    """Traceback frames plus exception types; messages are scrubbed, and dropped entirely
    for database driver errors (they embed row values and SQL parameters)."""
    chain: list[BaseException] = []
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        chain.append(cur)
        cur = cur.__cause__ or cur.__context__
    lines: list[str] = []
    for item in reversed(chain):
        name = f"{type(item).__module__}.{type(item).__qualname__}"
        message = "" if _is_db_error(item) else scrub(str(item))
        lines.extend(traceback.format_tb(item.__traceback__ if item is not exc else tb))
        lines.append(f"{name}: {message}\n" if message else f"{name}\n")
    return "".join(lines)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        info = get_request_info()
        if info:
            out["request_id"] = info.request_id
            out["user_id"] = info.user_id
            out["agency_id"] = info.agency_id
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            out.update(fields)
        if record.exc_info:
            exc_type, exc, tb = record.exc_info
            if exc_type is not None and exc is not None:
                out["exc"] = format_exception_safely(exc_type, exc, tb)
        return json.dumps(out, default=str)


def configure_logging(level: str, stream: TextIO | None = None) -> None:
    """JSON lines to `stream` (stdout by default; the commands use stderr, so that their
    printed result stays the only thing on stdout)."""
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    logging.getLogger("uvicorn.access").disabled = True  # we log requests ourselves
