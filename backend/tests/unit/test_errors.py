import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, EmailStr
from sqlalchemy.exc import DBAPIError

from app.core.errors import Forbidden, register_error_handlers
from app.core.middleware import RequestContextMiddleware


def make_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)

    class Body(BaseModel):
        n: int

    class Person(BaseModel):
        email: EmailStr

    @app.get("/forbidden")
    async def forbidden() -> None:
        raise Forbidden("nope")

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internals")

    @app.post("/validate")
    async def validate(body: Body) -> dict[str, int]:
        return {"n": body.n}

    @app.post("/people")
    async def people(body: Person) -> dict[str, str]:
        return {"email": body.email}

    return app


async def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=make_app()), base_url="http://t")


async def test_problem_error_is_rfc7807_with_request_id() -> None:
    async with await _client() as c:
        r = await c.get("/forbidden", headers={"X-Request-Id": "abcdef12-req"})
    assert r.status_code == 403
    assert r.headers["content-type"] == "application/problem+json"
    assert r.headers["x-request-id"] == "abcdef12-req"
    body = r.json()
    assert body["type"] == "forbidden"
    assert body["status"] == 403
    assert body["detail"] == "nope"
    assert body["request_id"] == "abcdef12-req"


async def test_invalid_inbound_request_id_is_replaced() -> None:
    async with await _client() as c:
        r = await c.get("/forbidden", headers={"X-Request-Id": "bad id\nwith newline"})
    assert r.headers["x-request-id"] != "bad id\nwith newline"
    assert len(r.headers["x-request-id"]) == 32


async def test_unhandled_error_hides_internals() -> None:
    async with await _client() as c:
        r = await c.get("/boom")
    assert r.status_code == 500
    assert "secret internals" not in r.text
    assert r.json()["type"] == "internal-error"
    assert r.json()["request_id"] == r.headers["x-request-id"]


async def test_validation_error_shape() -> None:
    async with await _client() as c:
        r = await c.post("/validate", json={"n": "x"})
    assert r.status_code == 422
    body = r.json()
    assert body["type"] == "validation-error"
    assert body["errors"][0]["loc"] == ["body", "n"]
    assert "input" not in body["errors"][0]


async def test_unknown_route_is_problem_404() -> None:
    async with await _client() as c:
        r = await c.get("/nope")
    assert r.status_code == 404
    assert r.json()["type"] == "not-found"


class _PgError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__("db internals")
        self.sqlstate = sqlstate


def _db_app() -> FastAPI:
    app = make_app()

    @app.get("/db/{code}")
    async def db(code: str) -> None:
        raise DBAPIError("SELECT 1", {}, _PgError(code))

    return app


async def test_deadlock_and_serialization_failures_are_409_try_again() -> None:
    async with AsyncClient(transport=ASGITransport(app=_db_app()), base_url="http://t") as c:
        for code in ("40P01", "40001"):
            r = await c.get(f"/db/{code}")
            assert r.status_code == 409
            body = r.json()
            assert body["type"] == "conflict"
            assert "try again" in body["detail"].lower()
            assert "internals" not in r.text


async def test_other_database_errors_stay_500() -> None:
    async with AsyncClient(transport=ASGITransport(app=_db_app()), base_url="http://t") as c:
        r = await c.get("/db/23505")
    assert r.status_code == 500
    assert r.json()["type"] == "internal-error"


@pytest.mark.parametrize("email", ["a@example..com", "a.@example.com", "a@-b.com", "a@b.test", ""])
async def test_a_refused_email_address_is_one_plain_sentence(email: str) -> None:
    async with await _client() as c:
        r = await c.post("/people", json={"email": email})
    assert r.status_code == 422
    assert r.json()["errors"] == [{"loc": ["body", "email"], "msg": "Enter an email address"}]
