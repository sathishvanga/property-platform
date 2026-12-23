from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from opentelemetry import trace

from app.core.config import Settings
from app.core.telemetry import HIDDEN_QUERY, QueryHiddenFromTelemetry
from app.main import AUTH_PATH_PREFIX, TELEMETRY_CONFIG, create_app


def test_auth_routes_excluded_from_native_telemetry() -> None:
    exclude = TELEMETRY_CONFIG["exclude"]
    assert exclude is not None
    assert exclude({"path": f"{AUTH_PATH_PREFIX}/callback", "query_string": b"code=x&state=y"})
    assert exclude({"path": AUTH_PATH_PREFIX})
    assert not exclude({"path": "/api/v1/authors"})
    assert not exclude({"path": "/api/v1/health"})


def test_exception_recording_disabled_and_config_applied_to_app() -> None:
    assert TELEMETRY_CONFIG["logs"] is False
    app = create_app(Settings())
    assert app._telemetry["exclude"] is TELEMETRY_CONFIG["exclude"]  # noqa: SLF001
    assert app._telemetry["logs"] is False  # noqa: SLF001


class _RecordingTracer(trace.NoOpTracer):
    def __init__(self, started: list[dict[str, Any]]) -> None:
        self.started = started

    def start_span(self, name: str, *args: Any, **kwargs: Any) -> trace.Span:
        self.started.append(dict(kwargs.get("attributes") or {}))
        return super().start_span(name, *args, **kwargs)

    @contextmanager
    def start_as_current_span(self, name: str, *args: Any, **kwargs: Any) -> Iterator[trace.Span]:
        self.started.append(dict(kwargs.get("attributes") or {}))
        yield trace.INVALID_SPAN


class _RecordingProvider(trace.TracerProvider):
    """Stands in for a configured tracing provider: keeps the attributes of every span."""

    def __init__(self) -> None:
        self.started: list[dict[str, Any]] = []

    def get_tracer(self, *args: Any, **kwargs: Any) -> trace.Tracer:
        return _RecordingTracer(self.started)


async def _search(app: FastAPI) -> tuple[dict[str, Any], dict[str, Any]]:
    """(what the route read, what the route saw in its scope) for a search by email."""
    seen: dict[str, Any] = {}

    @app.get("/people")
    async def people(q: str, page: int = 1) -> dict[str, Any]:
        return {"q": q, "page": page}

    @app.middleware("http")
    async def look(request: Any, call_next: Any) -> Any:
        seen["query"] = request.scope["query_string"]
        seen["hidden"] = HIDDEN_QUERY in request.scope
        return await call_next(request)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/people", params={"q": "sam@example.com", "page": 2})
    assert response.status_code == 200
    return response.json(), seen


async def test_plain_fastapi_tracing_records_the_query_string() -> None:
    """The framework behaviour the app guards against (security review L8). If this stops
    being true the guard can go."""
    provider = _RecordingProvider()
    await _search(FastAPI(telemetry={"tracer_provider": provider, "logs": False}))
    assert any("sam%40example.com" in span.get("url.query", "") for span in provider.started)


async def test_no_span_holds_a_query_string_and_routes_still_read_it() -> None:
    provider = _RecordingProvider()
    read, seen = await _search(
        QueryHiddenFromTelemetry(telemetry={"tracer_provider": provider, "logs": False})
    )
    assert read == {"q": "sam@example.com", "page": 2}
    assert seen == {"query": b"q=sam%40example.com&page=2", "hidden": False}
    assert provider.started  # tracing was on
    assert [span for span in provider.started if "url.query" in span] == []
    assert "example.com" not in str(provider.started)
    assert any(span.get("url.path") == "/people" for span in provider.started)


@pytest.mark.parametrize("telemetry", [None, {"tracing": False, "metrics": False, "logs": False}])
async def test_the_query_string_reaches_routes_when_tracing_is_off(telemetry: Any) -> None:
    read, seen = await _search(QueryHiddenFromTelemetry(telemetry=telemetry))
    assert read == {"q": "sam@example.com", "page": 2}
    assert seen == {"query": b"q=sam%40example.com&page=2", "hidden": False}


def test_the_app_is_built_with_the_guard() -> None:
    assert isinstance(create_app(Settings()), QueryHiddenFromTelemetry)
