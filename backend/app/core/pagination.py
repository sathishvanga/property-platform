import base64
import json
from datetime import datetime
from typing import Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel

from app.core.errors import BadRequest

T = TypeVar("T")
DEFAULT_LIMIT = 25
MAX_LIMIT = 100


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None


def clamp_limit(limit: int) -> int:
    return max(1, min(MAX_LIMIT, limit))


def encode_cursor(created_at: datetime, id_: str) -> str:
    raw = json.dumps([created_at.isoformat(), id_]).encode()
    return base64.urlsafe_b64encode(raw).decode()


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        ts, id_ = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(ts), str(id_)
    except (ValueError, TypeError) as exc:
        raise BadRequest("invalid cursor") from exc


def decode_id_cursor(cursor: str) -> tuple[datetime, UUID]:
    """A (timestamp, id) cursor; a crafted id is a 400, not a 500."""
    at, id_ = decode_cursor(cursor)
    try:
        return at, UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc
