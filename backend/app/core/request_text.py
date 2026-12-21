"""PostgreSQL text cannot hold a NUL character: one in any request string would surface as a
500 from the database, so it is refused up front as a validation error naming the field."""

import json
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError

MESSAGE = "Remove the special character that cannot be saved"


def _find(value: Any, loc: tuple[str | int, ...]) -> tuple[str | int, ...] | None:
    """Where the first NUL is. A NUL in an object's key is reported at the object."""
    stack: list[tuple[Any, tuple[str | int, ...]]] = [(value, loc)]
    while stack:  # not recursion: the body's nesting depth is the client's choice
        item, at = stack.pop()
        if isinstance(item, str):
            if "\x00" in item:
                return at
        elif isinstance(item, dict):
            if any("\x00" in key for key in item):
                return at
            stack.extend((v, (*at, k)) for k, v in reversed(item.items()))
        elif isinstance(item, list):
            stack.extend((v, (*at, i)) for i, v in reversed(list(enumerate(item))))
    return None


async def refuse_nul(request: Request) -> None:
    found = _find(dict(request.path_params), ("path",))
    for key, value in request.query_params.multi_items():
        found = found or _find({key: value}, ("query",))
    if found is None:
        try:
            body = json.loads(await request.body())
        except (ValueError, RecursionError):
            return  # no body, or not JSON: the route answers for itself
        found = _find(body, ("body",))
    if found is not None:
        raise RequestValidationError([{"type": "value_error", "loc": found, "msg": MESSAGE}])
