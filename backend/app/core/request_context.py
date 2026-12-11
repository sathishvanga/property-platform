from contextvars import ContextVar, Token
from dataclasses import dataclass


@dataclass
class RequestInfo:
    request_id: str
    user_id: str | None = None
    agency_id: str | None = None


# Default is None (never a shared mutable object): each request sets a fresh RequestInfo.
_current: ContextVar[RequestInfo | None] = ContextVar("request_info", default=None)


def set_request_info(info: RequestInfo) -> Token[RequestInfo | None]:
    return _current.set(info)


def get_request_info() -> RequestInfo | None:
    return _current.get()


def reset_request_info(token: Token[RequestInfo | None]) -> None:
    _current.reset(token)
