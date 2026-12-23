"""Keeps query strings out of tracing spans.

FastAPI's own tracing writes the query string of every request on the server span as
`url.query`, and has no switch for it. A query string can hold personal data: the people
list and the operator's workspace list are searched by exact email (`?q=`). The tracing
runs before any middleware, so it cannot be told from inside the middleware stack. Instead
the query string is put aside before the tracing looks at the request and put back as the
first step of the middleware stack: routes read it as always, and no span ever holds it.
"""

from fastapi import FastAPI
from starlette.types import ASGIApp, Receive, Scope, Send

HIDDEN_QUERY = "app.hidden_query_string"


class _RestoreQuery:
    """The outermost layer of the middleware stack: gives the request its query string back."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app  # the name FastAPI's tracing follows when it walks the stack

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        hidden = scope.pop(HIDDEN_QUERY, None)
        if hidden is not None:
            scope["query_string"] = hidden
        await self.app(scope, receive, send)


class QueryHiddenFromTelemetry(FastAPI):
    """A FastAPI app whose tracing never sees a query string."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("query_string"):
            scope[HIDDEN_QUERY] = scope["query_string"]
            scope["query_string"] = b""
        await super().__call__(scope, receive, send)

    def build_middleware_stack(self) -> ASGIApp:
        return _RestoreQuery(super().build_middleware_stack())
