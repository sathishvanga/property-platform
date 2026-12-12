from types import SimpleNamespace
from typing import Any, cast

from fastapi import Request

from app.core.ratelimit import client_ip


def req(xff: str | None, peer: str | None = "10.0.0.1") -> Request:
    headers = {"x-forwarded-for": xff} if xff is not None else {}
    client = SimpleNamespace(host=peer) if peer else None
    return cast(Request, SimpleNamespace(headers=headers, client=cast(Any, client)))


def test_forged_leftmost_entry_is_ignored() -> None:
    assert client_ip(req("6.6.6.6, 203.0.113.5, 130.176.1.1"), 2) == "203.0.113.5"


def test_short_chain_falls_back_to_peer() -> None:
    assert client_ip(req("203.0.113.5"), 2) == "10.0.0.1"


def test_zero_hops_uses_peer_and_ignores_xff() -> None:
    assert client_ip(req("6.6.6.6, 1.1.1.1"), 0) == "10.0.0.1"
    assert client_ip(req(None, peer=None), 0) == "unknown"
