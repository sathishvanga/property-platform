from datetime import UTC, datetime

import pytest

from app.core.errors import BadRequest
from app.core.pagination import clamp_limit, decode_cursor, encode_cursor


def test_cursor_roundtrip() -> None:
    ts = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    assert decode_cursor(encode_cursor(ts, "abc")) == (ts, "abc")


def test_garbage_cursor_is_bad_request() -> None:
    with pytest.raises(BadRequest):
        decode_cursor("not-a-cursor")


@pytest.mark.parametrize(("given", "expected"), [(0, 1), (25, 25), (500, 100)])
def test_clamp_limit(given: int, expected: int) -> None:
    assert clamp_limit(given) == expected
