# Foundation Plan 1 - Backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A FastAPI service with Cognito sign-in, Redis sessions, database-backed permissions, Postgres row-level security per agency, the members/invite API and an isolation test matrix.

**Architecture:** Modular monolith under `backend/app`: `core` (config, errors, logging, db, redis, health), `auth` (OIDC, sessions, request context, auth routes), `access` (agencies, users, memberships, roles, permissions, audit). Routers are thin; services hold rules; repositories hold SQL. Writes commit explicitly in routers; the DB session dependency rolls back anything uncommitted.

**Tech Stack:** Python 3.12, uv, FastAPI 0.115, SQLAlchemy 2.0 async + asyncpg, Alembic, Pydantic v2, redis-py 5 (asyncio), httpx, PyJWT[crypto], boto3; pytest, pytest-asyncio, testcontainers, respx, asgi-lifespan.

**Spec:** `docs/superpowers/specs/2026-12-11-foundation-design.md` (read with `2026-12-11-foundation-00-overview.md`, whose Global Constraints and spec clarifications apply to every task).

## Global Constraints

See the overview file. Every task implicitly includes them.

## Conventions for every task

- Run commands from `backend/` unless stated.
- Unit tests in `tests/unit/` must not need Docker. Integration tests in `tests/integration/` and `tests/isolation/` use the containers from `tests/conftest.py` and are marked `@pytest.mark.integration`.
- Commit messages use Conventional Commits and end with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` when written by an agent.

---

### Task B1: Backend scaffold, settings, liveness endpoint

**Depends on:** nothing. **Parallel group:** wave 1.

**Files:**
- Create: `backend/pyproject.toml`, `backend/.python-version`, `backend/app/__init__.py`, `backend/app/main.py`, `backend/app/core/__init__.py`, `backend/app/core/config.py`, `backend/app/core/health.py`, `backend/tests/__init__.py`, `backend/tests/unit/__init__.py`, `backend/tests/unit/test_health_live.py`, `backend/tests/unit/test_config.py`, `.gitignore` (repo root)

**Interfaces:**
- Produces: `Settings` (fields below), `get_settings() -> Settings`, `create_app(settings: Settings | None = None) -> FastAPI` (signature extended in B3/B11), `health_router` (`APIRouter`, prefix `/api/health`).

- [ ] **Step 1: Create project files**

`.gitignore` (repo root):
```gitignore
__pycache__/
*.pyc
.venv/
.env
.coverage
coverage.xml
htmlcov/
.mypy_cache/
.ruff_cache/
.pytest_cache/
node_modules/
dist/
cdk.out/
playwright-report/
test-results/
```

`backend/.python-version`:
```
3.12
```

`backend/pyproject.toml`:
```toml
[project]
name = "property-platform-backend"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = [
  "fastapi==0.115.6",
  "uvicorn[standard]==0.32.1",
  "pydantic==2.10.3",
  "pydantic-settings==2.7.0",
  "email-validator==2.2.0",
  "sqlalchemy[asyncio]==2.0.36",
  "asyncpg==0.30.0",
  "alembic==1.14.0",
  "redis==5.2.1",
  "httpx==0.28.1",
  "pyjwt[crypto]==2.10.1",
  "boto3==1.35.80",
]

[dependency-groups]
dev = [
  "pytest==8.3.4",
  "pytest-asyncio==0.25.0",
  "pytest-cov==6.0.0",
  "asgi-lifespan==2.1.0",
  "testcontainers[postgres,redis]==4.9.0",
  "psycopg[binary]==3.2.3",
  "respx==0.22.0",
  "ruff==0.8.4",
  "mypy==1.14.0",
  "boto3-stubs[cognito-idp]==1.35.80",
]

[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
testpaths = ["tests"]
markers = ["integration: needs Docker (Postgres and Redis containers)"]

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP", "S", "ASYNC"]

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101", "S105", "S106"]

[tool.mypy]
python_version = "3.12"
strict = true
plugins = ["pydantic.mypy"]

[[tool.mypy.overrides]]
module = ["testcontainers.*", "asgi_lifespan.*"]
ignore_missing_imports = true

[tool.coverage.run]
source = ["app"]
branch = true

[tool.coverage.report]
fail_under = 85
show_missing = true
```

Then run: `uv sync` (creates `.venv` and `uv.lock`). Expected: completes without errors.

- [ ] **Step 2: Write the failing tests**

`backend/tests/unit/test_config.py`:
```python
import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_cookie_name_depends_on_secure_flag() -> None:
    assert Settings(cookie_secure=True).cookie_name == "__Host-session"
    assert Settings(cookie_secure=False).cookie_name == "session"


def test_derived_urls() -> None:
    s = Settings(
        app_base_url="https://dev.example.co.uk",
        cognito_region="eu-west-2",
        cognito_user_pool_id="eu-west-2_abc",
    )
    assert s.callback_url == "https://dev.example.co.uk/api/v1/auth/callback"
    assert s.cognito_issuer == "https://cognito-idp.eu-west-2.amazonaws.com/eu-west-2_abc"


def test_non_local_env_requires_cognito_settings() -> None:
    with pytest.raises(ValidationError):
        Settings(env="dev", cognito_user_pool_id="", cognito_client_id="", cognito_domain="")


def test_session_timeouts_are_bounded() -> None:
    with pytest.raises(ValidationError):
        Settings(session_idle_seconds=10)
```

`backend/tests/unit/test_health_live.py`:
```python
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


async def test_live_returns_ok() -> None:
    app = create_app(Settings())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/unit -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.core.config'`.

- [ ] **Step 4: Implement**

`backend/app/__init__.py`, `backend/app/core/__init__.py`, `backend/tests/__init__.py`, `backend/tests/unit/__init__.py`: empty files.

`backend/app/core/config.py`:
```python
from functools import lru_cache
from typing import Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PP_", env_file=".env", extra="ignore")

    env: str = "local"
    database_url: str = "postgresql+asyncpg://app_user:app_user_local_password@localhost:5432/pp"
    migrator_database_url: str = "postgresql+asyncpg://app_migrator:app_migrator_local@localhost:5432/pp"
    redis_url: str = "redis://localhost:6379/0"
    app_base_url: str = "http://localhost:5173"

    cognito_region: str = "eu-west-2"
    cognito_user_pool_id: str = ""
    cognito_client_id: str = ""
    cognito_domain: str = ""  # e.g. https://pp-dev.auth.eu-west-2.amazoncognito.com

    cookie_secure: bool = True
    session_idle_seconds: int = Field(28800, ge=300, le=86400)
    session_absolute_seconds: int = Field(43200, ge=600, le=86400)

    db_pool_size: int = Field(5, ge=1, le=50)
    db_max_overflow: int = Field(5, ge=0, le=50)
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _require_cognito_outside_local(self) -> Self:
        if self.env != "local":
            missing = [
                name
                for name in ("cognito_user_pool_id", "cognito_client_id", "cognito_domain")
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError(f"missing settings for env={self.env}: {', '.join(missing)}")
        return self

    @property
    def cookie_name(self) -> str:
        return "__Host-session" if self.cookie_secure else "session"

    @property
    def callback_url(self) -> str:
        return f"{self.app_base_url}/api/v1/auth/callback"

    @property
    def cognito_issuer(self) -> str:
        return (
            f"https://cognito-idp.{self.cognito_region}.amazonaws.com/{self.cognito_user_pool_id}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

`backend/app/core/health.py`:
```python
from fastapi import APIRouter

health_router = APIRouter(prefix="/api/health", tags=["health"])


@health_router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}
```

`backend/app/main.py`:
```python
from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.health import health_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="Property Platform API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.include_router(health_router)
    return app
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/unit -q`
Expected: 5 passed.

- [ ] **Step 6: Lint and type-check**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: no errors (run `uv run ruff format .` first if formatting differs).

- [ ] **Step 7: Commit**

```bash
git add .gitignore backend
git commit -m "feat(backend): scaffold FastAPI app with settings and liveness endpoint"
```

---

### Task B2: Problem errors, request context, JSON logging

**Depends on:** B1. **Parallel group:** wave 2.

**Files:**
- Create: `backend/app/core/errors.py`, `backend/app/core/request_context.py`, `backend/app/core/logging.py`, `backend/app/core/middleware.py`, `backend/tests/unit/test_errors.py`, `backend/tests/unit/test_logging.py`
- Modify: `backend/app/main.py` (full replacement below)

**Interfaces:**
- Produces:
  - `ProblemError(detail: str | None = None, *, title: str | None = None, headers: dict[str, str] | None = None)` with class attrs `status: int`, `type_: str`, `title: str`; subclasses `BadRequest`(400 `bad-request`), `Unauthorized`(401 `session-expired`), `Forbidden`(403 `forbidden`), `CsrfFailed`(403 `csrf-failed`), `MfaSetupRequired`(403 `mfa-setup-required`), `NotFound`(404 `not-found`), `Conflict`(409 `conflict`), `RateLimited`(429 `rate-limited`), `ServiceUnavailable`(503 `service-unavailable`).
  - `problem_response(status: int, type_: str, title: str, detail: str | None = None, headers: dict[str, str] | None = None, extra: dict[str, object] | None = None) -> JSONResponse`
  - `register_error_handlers(app: FastAPI) -> None`
  - `RequestInfo` dataclass (`request_id: str`, `user_id: str | None`, `agency_id: str | None`), `set_request_info(info) -> Token`, `get_request_info() -> RequestInfo | None`, `reset_request_info(token) -> None`
  - `configure_logging(level: str) -> None`, `mask_email(email: str) -> str`, `JsonFormatter`
  - `RequestContextMiddleware` (pure ASGI)

- [ ] **Step 1: Write the failing tests**

`backend/tests/unit/test_errors.py`:
```python
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from app.core.errors import Forbidden, register_error_handlers
from app.core.middleware import RequestContextMiddleware


def make_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)

    class Body(BaseModel):
        n: int

    @app.get("/forbidden")
    async def forbidden() -> None:
        raise Forbidden("nope")

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internals")

    @app.post("/validate")
    async def validate(body: Body) -> dict[str, int]:
        return {"n": body.n}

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
```

`backend/tests/unit/test_logging.py`:
```python
import json
import logging

from app.core.logging import JsonFormatter, mask_email
from app.core.request_context import RequestInfo, reset_request_info, set_request_info


def test_mask_email() -> None:
    assert mask_email("jane.doe@example.com") == "j***@example.com"
    assert mask_email("not-an-email") == "***"


def test_json_formatter_includes_request_context_and_fields() -> None:
    token = set_request_info(RequestInfo(request_id="r1", user_id="u1", agency_id="a1"))
    try:
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "hello", None, None)
        record.fields = {"status": 200}
        out = json.loads(JsonFormatter().format(record))
    finally:
        reset_request_info(token)
    assert out["msg"] == "hello"
    assert out["level"] == "INFO"
    assert out["request_id"] == "r1"
    assert out["user_id"] == "u1"
    assert out["agency_id"] == "a1"
    assert out["status"] == 200
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_errors.py tests/unit/test_logging.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.core.errors'`.

- [ ] **Step 3: Implement**

`backend/app/core/request_context.py`:
```python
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
```

`backend/app/core/errors.py`:
```python
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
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


class MfaSetupRequired(ProblemError):
    status, type_, title = 403, "mfa-setup-required", "Set up two-factor sign-in to continue"


class NotFound(ProblemError):
    status, type_, title = 404, "not-found", "Not found"


class Conflict(ProblemError):
    status, type_, title = 409, "conflict", "Conflict"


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


_HTTP_TYPES = {404: ("not-found", "Not found"), 405: ("method-not-allowed", "Method not allowed")}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ProblemError)
    async def _problem(_: Request, exc: ProblemError) -> JSONResponse:
        return problem_response(exc.status, exc.type_, exc.title, exc.detail, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        return problem_response(
            422, "validation-error", "Invalid request", extra={"errors": errors}
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        type_, title = _HTTP_TYPES.get(exc.status_code, ("http-error", "Request failed"))
        return problem_response(exc.status_code, type_, title)
```

`backend/app/core/logging.py`:
```python
import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from app.core.request_context import get_request_info


def mask_email(email: str) -> str:
    local, sep, domain = email.partition("@")
    if not sep or not local or not domain:
        return "***"
    return f"{local[0]}***@{domain}"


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
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    logging.getLogger("uvicorn.access").disabled = True  # we log requests ourselves
```

`backend/app/core/middleware.py`:
```python
import logging
import re
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import problem_response
from app.core.request_context import RequestInfo, reset_request_info, set_request_info

log = logging.getLogger("app.request")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


class RequestContextMiddleware:
    """Fresh RequestInfo per request, X-Request-Id echo, access log, last-resort 500."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        inbound = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        request_id = inbound if _REQUEST_ID.match(inbound) else uuid.uuid4().hex
        token = set_request_info(RequestInfo(request_id=request_id))
        started = time.perf_counter()
        status = 500
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            log.exception("unhandled error")
            if response_started:
                raise
            await problem_response(500, "internal-error", "Something went wrong")(
                scope, receive, send_wrapper
            )
        finally:
            log.info(
                "request",
                extra={
                    "fields": {
                        "method": scope["method"],
                        "path": scope["path"],
                        "status": status,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    }
                },
            )
            reset_request_info(token)
```

`backend/app/main.py` (full replacement):
```python
from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.health import health_router
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="Property Platform API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)
    app.include_router(health_router)
    return app
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/unit -q`
Expected: all pass (11 tests).

- [ ] **Step 5: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): RFC 7807 errors, per-request context and JSON logging"
```

---

### Task B3: Database, Redis, Alembic, test containers, readiness

**Depends on:** B2. **Parallel group:** wave 3.

**Files:**
- Create: `docker-compose.yml` (repo root), `backend/alembic.ini`, `backend/migrations/env.py`, `backend/migrations/script.py.mako`, `backend/migrations/versions/0001_base.py`, `backend/app/core/db.py`, `backend/app/core/redis.py`, `backend/tests/conftest.py`, `backend/tests/integration/__init__.py`, `backend/tests/integration/test_ready.py`
- Modify: `backend/app/core/health.py` (full replacement), `backend/app/main.py` (full replacement)

**Interfaces:**
- Consumes: `Settings` (B1), `ServiceUnavailable` (B2).
- Produces:
  - `build_engine(url: str, settings: Settings) -> AsyncEngine`, `build_sessionmaker(engine) -> async_sessionmaker[AsyncSession]`
  - `get_db(request: Request) -> AsyncIterator[AsyncSession]` - yields a session with an open transaction and rolls back anything not committed. **Routers that write must call `await db.commit()` before returning.**
  - `build_redis(url: str) -> Redis` (`decode_responses=True`)
  - `app.state.engine`, `app.state.sessionmaker`, `app.state.redis` (set in lifespan)
  - Fixtures in `tests/conftest.py`: `pg_container`, `migrated_db` (`{"migrator": url, "app": url}`), `redis_url`, `settings`, `app`, `client`, `migrator_engine`.
  - DB roles: `app_migrator` (owner, runs migrations), `app_user` (runtime, `statement_timeout=5s`).

- [ ] **Step 1: Local services**

`docker-compose.yml`:
```yaml
services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: pp
      POSTGRES_USER: app_migrator
      POSTGRES_PASSWORD: app_migrator_local
    ports: ["5432:5432"]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U app_migrator -d pp"]
      interval: 5s
      retries: 10
  redis:
    image: redis:7-alpine
    ports: ["6379:6379"]
```

- [ ] **Step 2: Alembic setup and first migration**

`backend/alembic.ini`:
```ini
[alembic]
script_location = migrations
sqlalchemy.url =

[loggers]
keys = root

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARNING
handlers = console

[handler_console]
class = StreamHandler
args = (sys.stderr,)
formatter = generic

[formatter_generic]
format = %%(levelname)s %%(name)s %%(message)s
```

`backend/migrations/script.py.mako`:
```mako
"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
"""
from alembic import op

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = None
depends_on = None


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
```

`backend/migrations/env.py`:
```python
import asyncio

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings


def _url() -> str:
    return context.config.get_main_option("sqlalchemy.url") or get_settings().migrator_database_url


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=None, transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()


async def _run_async() -> None:
    engine = create_async_engine(_url())
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(url=_url(), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_run_async())
```

`backend/migrations/versions/0001_base.py`:
```python
"""base: extensions and runtime role

Revision ID: 0001
Revises:
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    op.execute(
        """
        DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            CREATE ROLE app_user NOLOGIN;
          END IF;
        END $$
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO app_user")
    op.execute("ALTER ROLE app_user SET statement_timeout = '5s'")


def downgrade() -> None:
    # The role is cluster-wide and may be in use; it is intentionally not dropped.
    op.execute("REVOKE USAGE ON SCHEMA public FROM app_user")
```

- [ ] **Step 3: Write the fixtures and failing tests**

`backend/tests/conftest.py`:
```python
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from psycopg import sql
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from testcontainers.postgres import PostgresContainer
from testcontainers.redis import RedisContainer

from app.core.config import Settings
from app.main import create_app

BACKEND = Path(__file__).resolve().parents[1]
MIGRATOR_PASSWORD = "migrator_test"
APP_USER_PASSWORD = "app_user_test"


def _pg_url(pg: PostgresContainer, user: str, password: str, scheme: str) -> str:
    host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
    return f"{scheme}://{user}:{password}@{host}:{port}/pp"


@pytest.fixture(scope="session")
def pg_container() -> Iterator[PostgresContainer]:
    with PostgresContainer(
        "postgres:16-alpine", username="app_migrator", password=MIGRATOR_PASSWORD, dbname="pp"
    ) as pg:
        yield pg


@pytest.fixture(scope="session")
def migrated_db(pg_container: PostgresContainer) -> dict[str, str]:
    migrator = _pg_url(pg_container, "app_migrator", MIGRATOR_PASSWORD, "postgresql+asyncpg")
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrator)
    command.upgrade(cfg, "head")
    plain = _pg_url(pg_container, "app_migrator", MIGRATOR_PASSWORD, "postgresql")
    with psycopg.connect(plain, autocommit=True) as conn:
        conn.execute(
            sql.SQL("ALTER ROLE app_user WITH LOGIN PASSWORD {}").format(
                sql.Literal(APP_USER_PASSWORD)
            )
        )
    return {
        "migrator": migrator,
        "app": _pg_url(pg_container, "app_user", APP_USER_PASSWORD, "postgresql+asyncpg"),
    }


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    with RedisContainer("redis:7-alpine") as r:
        yield f"redis://{r.get_container_host_ip()}:{r.get_exposed_port(6379)}/0"


@pytest.fixture
def settings(migrated_db: dict[str, str], redis_url: str) -> Settings:
    return Settings(
        env="local",
        database_url=migrated_db["app"],
        migrator_database_url=migrated_db["migrator"],
        redis_url=redis_url,
        cookie_secure=False,
        app_base_url="http://test",
        cognito_user_pool_id="eu-west-2_test",
        cognito_client_id="test-client",
        cognito_domain="https://auth.test",
    )


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with LifespanManager(app) as manager:
        async with AsyncClient(
            transport=ASGITransport(app=manager.app), base_url="http://test"
        ) as c:
            yield c


@pytest.fixture
async def migrator_engine(migrated_db: dict[str, str]) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_db["migrator"])
    yield engine
    await engine.dispose()
```

`backend/tests/integration/__init__.py`: empty.

`backend/tests/integration/test_ready.py`:
```python
import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.main import create_app

pytestmark = pytest.mark.integration


async def test_ready_ok(client: AsyncClient) -> None:
    r = await client.get("/api/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_ready_503_when_redis_unreachable(settings: Settings) -> None:
    broken = settings.model_copy(update={"redis_url": "redis://127.0.0.1:1/0"})
    app = create_app(broken)
    async with LifespanManager(app) as m:
        async with AsyncClient(transport=ASGITransport(app=m.app), base_url="http://t") as c:
            r = await c.get("/api/health/ready")
    assert r.status_code == 503
    assert r.json()["type"] == "service-unavailable"


async def test_app_user_statement_timeout(settings: Settings) -> None:
    engine = create_async_engine(settings.database_url)
    async with engine.connect() as conn:
        value = (await conn.execute(text("SHOW statement_timeout"))).scalar_one()
    await engine.dispose()
    assert value == "5s"
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `uv run pytest tests/integration/test_ready.py -q` (Docker must be running)
Expected: FAIL - `ModuleNotFoundError: No module named 'app.core.db'` from `app.main`.

- [ ] **Step 5: Implement**

`backend/app/core/db.py`:
```python
from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings


def build_engine(url: str, settings: Settings) -> AsyncEngine:
    return create_async_engine(
        url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        pool_recycle=1800,
    )


def build_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """One transaction per request. Writers commit explicitly; the rest is rolled back."""
    maker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with maker() as session:
        await session.begin()
        try:
            yield session
        finally:
            if session.in_transaction():
                await session.rollback()
```

`backend/app/core/redis.py`:
```python
from redis.asyncio import Redis


def build_redis(url: str) -> "Redis":
    return Redis.from_url(url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2)
```

`backend/app/core/health.py` (full replacement):
```python
import logging

from fastapi import APIRouter, Request
from sqlalchemy import text

from app.core.errors import ServiceUnavailable

log = logging.getLogger(__name__)
health_router = APIRouter(prefix="/api/health", tags=["health"])


@health_router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@health_router.get("/ready")
async def ready(request: Request) -> dict[str, str]:
    try:
        async with request.app.state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        await request.app.state.redis.ping()
    except Exception as exc:
        log.warning("readiness check failed", extra={"fields": {"error": type(exc).__name__}})
        raise ServiceUnavailable("dependency check failed") from exc
    return {"status": "ok"}
```

`backend/app/main.py` (full replacement):
```python
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.db import build_engine, build_sessionmaker
from app.core.errors import register_error_handlers
from app.core.health import health_router
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.redis import build_redis


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    app.state.engine = build_engine(settings.database_url, settings)
    app.state.sessionmaker = build_sessionmaker(app.state.engine)
    app.state.redis = build_redis(settings.redis_url)
    try:
        yield
    finally:
        await app.state.redis.aclose()
        await app.state.engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="Property Platform API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)
    app.include_router(health_router)
    return app
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `uv run pytest -q`
Expected: all unit and integration tests pass.

- [ ] **Step 7: Verify the migration against local compose**

Run (repo root): `docker compose up -d postgres redis`
Run (backend): `uv run alembic upgrade head`
Expected: `Running upgrade  -> 0001`, exit 0.

- [ ] **Step 8: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add docker-compose.yml backend
git commit -m "feat(backend): async Postgres, Redis, Alembic baseline and readiness check"
```

---

### Task B4: Access schema, ORM models, role and permission seeds

**Depends on:** B3. **Parallel group:** wave 4.

**Files:**
- Create: `backend/migrations/versions/0002_access_schema.py`, `backend/app/access/__init__.py`, `backend/app/access/models.py`, `backend/tests/factories.py`, `backend/tests/integration/test_access_schema.py`

**Interfaces:**
- Consumes: B3 fixtures (`migrator_engine`, `migrated_db`).
- Produces:
  - Tables: `agencies`, `users`, `roles`, `permissions`, `role_permissions`, `memberships`, `audit_log` (columns below).
  - ORM classes in `app.access.models`: `Base`, `Agency`, `User`, `Role`, `Permission`, `Membership`, `AuditLog`, table object `role_permissions`.
  - Constants: `ROLE_KEYS = ("agency_admin", "agency_staff", "landlord", "tenant")`, `MembershipStatus` (`StrEnum`: `pending`, `active`, `removed`).
  - Test factories (`tests/factories.py`, all async, take an `AsyncEngine` connected as the migrator): `create_agency(engine, name: str | None = None) -> UUID`, `create_user(engine, email: str | None = None, sub: str | None = None, full_name: str = "Test User") -> UUID`, `create_membership(engine, agency_id: UUID, user_id: UUID, role_key: str, status: str = "active") -> UUID`.

- [ ] **Step 1: Write the failing test**

`backend/tests/integration/test_access_schema.py`:
```python
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import create_agency, create_membership, create_user

pytestmark = pytest.mark.integration


async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        roles = (await conn.execute(text("SELECT key FROM roles ORDER BY id"))).scalars().all()
        admin_perms = (
            await conn.execute(
                text(
                    "SELECT p.key FROM permissions p JOIN role_permissions rp "
                    "ON rp.permission_id = p.id JOIN roles r ON r.id = rp.role_id "
                    "WHERE r.key = 'agency_admin' ORDER BY p.key"
                )
            )
        ).scalars().all()
        tenant_perms = (
            await conn.execute(
                text(
                    "SELECT p.key FROM permissions p JOIN role_permissions rp "
                    "ON rp.permission_id = p.id JOIN roles r ON r.id = rp.role_id "
                    "WHERE r.key = 'tenant'"
                )
            )
        ).scalars().all()
    assert roles == ["agency_admin", "agency_staff", "landlord", "tenant"]
    assert admin_perms == ["audit.view", "profile.view", "staff.invite", "staff.remove", "staff.view"]
    assert tenant_perms == ["profile.view"]


async def test_membership_unique_per_agency_user_role(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, user, "landlord")
    await create_membership(migrator_engine, agency, user, "tenant")  # different role is fine
    with pytest.raises(IntegrityError):
        await create_membership(migrator_engine, agency, user, "landlord")


async def test_email_is_case_insensitive_unique(migrator_engine: AsyncEngine) -> None:
    await create_user(migrator_engine, email="Case.Test@Example.com")
    with pytest.raises(IntegrityError):
        await create_user(migrator_engine, email="case.test@example.com")
```

`backend/tests/factories.py`:
```python
import uuid
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


async def create_agency(engine: AsyncEngine, name: str | None = None) -> UUID:
    async with engine.begin() as conn:
        return (
            await conn.execute(
                text("INSERT INTO agencies (name) VALUES (:n) RETURNING id"),
                {"n": name or f"Agency {uuid.uuid4().hex[:6]}"},
            )
        ).scalar_one()


async def create_user(
    engine: AsyncEngine,
    email: str | None = None,
    sub: str | None = None,
    full_name: str = "Test User",
) -> UUID:
    async with engine.begin() as conn:
        return (
            await conn.execute(
                text(
                    "INSERT INTO users (cognito_sub, email, full_name) "
                    "VALUES (:s, :e, :f) RETURNING id"
                ),
                {
                    "s": sub or f"sub-{uuid.uuid4()}",
                    "e": email or f"user-{uuid.uuid4().hex[:10]}@example.test",
                    "f": full_name,
                },
            )
        ).scalar_one()


async def create_membership(
    engine: AsyncEngine, agency_id: UUID, user_id: UUID, role_key: str, status: str = "active"
) -> UUID:
    async with engine.begin() as conn:
        # Set the agency so this also works if the migrator is subject to RLS (e.g. on RDS).
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency_id)}
        )
        return (
            await conn.execute(
                text(
                    "INSERT INTO memberships (agency_id, user_id, role_id, status) "
                    "VALUES (:a, :u, (SELECT id FROM roles WHERE key = :r), :s) RETURNING id"
                ),
                {"a": agency_id, "u": user_id, "r": role_key, "s": status},
            )
        ).scalar_one()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/integration/test_access_schema.py -q`
Expected: FAIL with `relation "roles" does not exist`.

- [ ] **Step 3: Write the migration**

`backend/migrations/versions/0002_access_schema.py`:
```python
"""access schema: agencies, users, roles, permissions, memberships, audit log

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

ROLES = [
    (1, "agency_admin", "Agency admin"),
    (2, "agency_staff", "Agency staff"),
    (3, "landlord", "Landlord"),
    (4, "tenant", "Tenant"),
]
PERMISSIONS = [
    (1, "staff.view", "View agency members"),
    (2, "staff.invite", "Invite people to the agency"),
    (3, "staff.remove", "Remove people from the agency"),
    (4, "audit.view", "View the audit log"),
    (5, "profile.view", "View own profile"),
]
ROLE_PERMISSIONS = {
    "agency_admin": ["staff.view", "staff.invite", "staff.remove", "audit.view", "profile.view"],
    "agency_staff": ["staff.view", "profile.view"],
    "landlord": ["profile.view"],
    "tenant": ["profile.view"],
}


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE agencies (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          name text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE users (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          cognito_sub text NOT NULL UNIQUE,
          email citext NOT NULL UNIQUE,
          full_name text NOT NULL DEFAULT '',
          phone text,
          erased_at timestamptz,
          created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE roles (
          id smallint PRIMARY KEY,
          key text NOT NULL UNIQUE,
          name text NOT NULL
        );
        CREATE TABLE permissions (
          id smallint PRIMARY KEY,
          key text NOT NULL UNIQUE,
          description text NOT NULL
        );
        CREATE TABLE role_permissions (
          role_id smallint NOT NULL REFERENCES roles(id),
          permission_id smallint NOT NULL REFERENCES permissions(id),
          PRIMARY KEY (role_id, permission_id)
        );
        CREATE TABLE memberships (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          agency_id uuid NOT NULL REFERENCES agencies(id),
          user_id uuid NOT NULL REFERENCES users(id),
          role_id smallint NOT NULL REFERENCES roles(id),
          status text NOT NULL CHECK (status IN ('pending', 'active', 'removed')),
          invited_by uuid REFERENCES users(id),
          created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (agency_id, user_id, role_id),
          UNIQUE (agency_id, id)
        );
        CREATE INDEX memberships_user_id_idx ON memberships (user_id);
        CREATE TABLE audit_log (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          agency_id uuid REFERENCES agencies(id),
          actor_user_id uuid REFERENCES users(id),
          action text NOT NULL,
          target_type text,
          target_id text,
          outcome text NOT NULL CHECK (outcome IN ('allowed', 'denied')),
          request_id text,
          metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX audit_log_agency_created_idx ON audit_log (agency_id, created_at DESC, id DESC);
        """
    )
    for rid, key, name in ROLES:
        op.execute(f"INSERT INTO roles (id, key, name) VALUES ({rid}, '{key}', '{name}')")  # noqa: S608
    for pid, key, desc in PERMISSIONS:
        op.execute(  # noqa: S608
            f"INSERT INTO permissions (id, key, description) VALUES ({pid}, '{key}', '{desc}')"
        )
    for role, perms in ROLE_PERMISSIONS.items():
        for perm in perms:
            op.execute(  # noqa: S608
                "INSERT INTO role_permissions (role_id, permission_id) "
                f"SELECT r.id, p.id FROM roles r, permissions p "
                f"WHERE r.key = '{role}' AND p.key = '{perm}'"
            )


def downgrade() -> None:
    op.execute(
        "DROP TABLE audit_log, memberships, role_permissions, permissions, roles, users, agencies"
    )
```
(The f-strings use only constants defined in this file, never user input.)

- [ ] **Step 4: Write the ORM models**

`backend/app/access/__init__.py`: empty.

`backend/app/access/models.py`:
```python
import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Column, DateTime, ForeignKey, SmallInteger, Table, Text, func
from sqlalchemy.dialects.postgresql import CITEXT, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLE_KEYS = ("agency_admin", "agency_staff", "landlord", "tenant")


class MembershipStatus(StrEnum):
    pending = "pending"
    active = "active"
    removed = "removed"


class Base(DeclarativeBase):
    pass


class Agency(Base):
    __tablename__ = "agencies"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    cognito_sub: Mapped[str] = mapped_column(Text, unique=True)
    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    full_name: Mapped[str] = mapped_column(Text, server_default="")
    phone: Mapped[str | None] = mapped_column(Text)
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    key: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)


class Permission(Base):
    __tablename__ = "permissions"
    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    key: Mapped[str] = mapped_column(Text, unique=True)
    description: Mapped[str] = mapped_column(Text)


role_permissions = Table(
    "role_permissions",
    Base.metadata,
    Column("role_id", SmallInteger, ForeignKey("roles.id"), primary_key=True),
    Column("permission_id", SmallInteger, ForeignKey("permissions.id"), primary_key=True),
)


class Membership(Base):
    __tablename__ = "memberships"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    role_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("roles.id"))
    status: Mapped[str] = mapped_column(Text)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(Text)
    target_type: Mapped[str | None] = mapped_column(Text)
    target_id: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(Text)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```
(Run `uv run ruff format app/access/models.py` to wrap long lines.)

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/integration/test_access_schema.py -q`
Expected: 3 passed.

- [ ] **Step 6: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): access schema with seeded roles and permissions"
```

---

### Task B5: Row-level security, grants and migration round-trip

**Depends on:** B4. **Parallel group:** wave 5.

**Files:**
- Create: `backend/migrations/versions/0003_rls_and_grants.py`, `backend/tests/integration/test_rls.py`, `backend/tests/integration/test_migrations_roundtrip.py`

**Interfaces:**
- Consumes: tables from B4; factories from B4; `migrated_db`, `migrator_engine`, `settings` fixtures.
- Produces: DB session settings contract used by B10: `app.agency_id` and `app.user_id` (text UUIDs, set with `set_config(..., true)` per transaction). Policies:
  - `agencies`: visible if `id` = current agency **or** the current user has a membership in it. app_user: SELECT only.
  - `memberships`: SELECT/UPDATE if `agency_id` = current agency **or** `user_id` = current user; INSERT only if `agency_id` = current agency. app_user: SELECT, INSERT, UPDATE.
  - `audit_log`: SELECT if `agency_id` = current agency; INSERT if `agency_id` IS NULL or = current agency. app_user: SELECT, INSERT only (no UPDATE/DELETE).
  - `users`, `roles`, `permissions`, `role_permissions`: no RLS. app_user: users SELECT/INSERT/UPDATE; the rest SELECT.
  - RLS **enabled and forced** on `agencies`, `memberships`, `audit_log`.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_rls.py`:
```python
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from tests.factories import create_agency, create_membership, create_user

pytestmark = pytest.mark.integration


@pytest.fixture
async def app_engine(migrated_db: dict[str, str]) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_db["app"])
    yield engine
    await engine.dispose()


async def _scope(conn: AsyncConnection, agency: UUID | None = None, user: UUID | None = None) -> None:
    if agency:
        await conn.execute(text("SELECT set_config('app.agency_id', :v, true)"), {"v": str(agency)})
    if user:
        await conn.execute(text("SELECT set_config('app.user_id', :v, true)"), {"v": str(user)})


@pytest.fixture
async def two_agencies(migrator_engine: AsyncEngine) -> dict[str, UUID]:
    a, b = await create_agency(migrator_engine), await create_agency(migrator_engine)
    ua, ub = await create_user(migrator_engine), await create_user(migrator_engine)
    ma = await create_membership(migrator_engine, a, ua, "agency_admin")
    mb = await create_membership(migrator_engine, b, ub, "agency_admin")
    return {"a": a, "b": b, "ua": ua, "ub": ub, "ma": ma, "mb": mb}


async def test_no_scope_sees_nothing(app_engine: AsyncEngine, two_agencies: dict[str, UUID]) -> None:
    async with app_engine.begin() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM memberships"))).scalar_one() == 0
        assert (await conn.execute(text("SELECT count(*) FROM agencies"))).scalar_one() == 0
        assert (await conn.execute(text("SELECT count(*) FROM audit_log"))).scalar_one() == 0


async def test_agency_scope_sees_only_own_rows(app_engine: AsyncEngine, two_agencies: dict[str, UUID]) -> None:
    async with app_engine.begin() as conn:
        await _scope(conn, agency=two_agencies["a"])
        agencies = (await conn.execute(text("SELECT id FROM agencies"))).scalars().all()
        members = (await conn.execute(text("SELECT agency_id FROM memberships"))).scalars().all()
    assert agencies == [two_agencies["a"]]
    assert set(members) == {two_agencies["a"]}


async def test_user_scope_sees_own_memberships_and_their_agencies(
    app_engine: AsyncEngine, two_agencies: dict[str, UUID]
) -> None:
    async with app_engine.begin() as conn:
        await _scope(conn, user=two_agencies["ub"])
        members = (await conn.execute(text("SELECT id FROM memberships"))).scalars().all()
        agencies = (await conn.execute(text("SELECT id FROM agencies"))).scalars().all()
    assert members == [two_agencies["mb"]]
    assert agencies == [two_agencies["b"]]


async def test_cannot_insert_membership_into_other_agency(
    app_engine: AsyncEngine, two_agencies: dict[str, UUID]
) -> None:
    with pytest.raises(DBAPIError):
        async with app_engine.begin() as conn:
            await _scope(conn, agency=two_agencies["a"], user=two_agencies["ua"])
            await conn.execute(
                text(
                    "INSERT INTO memberships (agency_id, user_id, role_id, status) "
                    "VALUES (:b, :u, 4, 'active')"
                ),
                {"b": two_agencies["b"], "u": two_agencies["ua"]},
            )


async def test_audit_log_is_append_only(app_engine: AsyncEngine, two_agencies: dict[str, UUID]) -> None:
    async with app_engine.begin() as conn:
        await _scope(conn, agency=two_agencies["a"])
        await conn.execute(
            text("INSERT INTO audit_log (agency_id, action, outcome) VALUES (:a, 'test', 'allowed')"),
            {"a": two_agencies["a"]},
        )
    for stmt in ("UPDATE audit_log SET action = 'x'", "DELETE FROM audit_log"):
        with pytest.raises(DBAPIError):
            async with app_engine.begin() as conn:
                await _scope(conn, agency=two_agencies["a"])
                await conn.execute(text(stmt))


async def test_app_user_cannot_bypass_rls(app_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        bypass = (
            await conn.execute(text("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'app_user'"))
        ).scalar_one()
        forced = (
            await conn.execute(
                text(
                    "SELECT relname FROM pg_class WHERE relname IN "
                    "('agencies','memberships','audit_log') AND relrowsecurity AND relforcerowsecurity"
                )
            )
        ).scalars().all()
    assert bypass is False
    assert set(forced) == {"agencies", "memberships", "audit_log"}
```

`backend/tests/integration/test_migrations_roundtrip.py`:
```python
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]


def test_downgrade_to_base_and_upgrade_again(migrated_db: dict[str, str]) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    command.downgrade(cfg, "0001")
    command.upgrade(cfg, "head")
```
(This test is sync so Alembic's `asyncio.run` does not collide with the test event loop. It drops and recreates the access tables; other tests create their own rows, so they are unaffected.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/integration/test_rls.py -q`
Expected: FAIL - `test_no_scope_sees_nothing` errors with `permission denied for table memberships` (no grants yet), and the forced-RLS assertion fails.

- [ ] **Step 3: Write the migration**

`backend/migrations/versions/0003_rls_and_grants.py`:
```python
"""row-level security and runtime grants

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

AGENCY = "nullif(current_setting('app.agency_id', true), '')::uuid"
USER = "nullif(current_setting('app.user_id', true), '')::uuid"


def upgrade() -> None:
    op.execute(
        f"""
        GRANT SELECT ON roles, permissions, role_permissions TO app_user;
        GRANT SELECT, INSERT, UPDATE ON users TO app_user;
        GRANT SELECT ON agencies TO app_user;
        GRANT SELECT, INSERT, UPDATE ON memberships TO app_user;
        GRANT SELECT, INSERT ON audit_log TO app_user;
        GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO app_user;

        ALTER TABLE agencies ENABLE ROW LEVEL SECURITY;
        ALTER TABLE agencies FORCE ROW LEVEL SECURITY;
        CREATE POLICY agencies_select ON agencies FOR SELECT USING (
          id = {AGENCY}
          OR EXISTS (SELECT 1 FROM memberships m WHERE m.agency_id = agencies.id AND m.user_id = {USER})
        );
        -- The migrator (owner) can still read and create agencies, e.g. from the seed CLI.
        CREATE POLICY agencies_owner_select ON agencies FOR SELECT TO app_migrator USING (true);
        CREATE POLICY agencies_owner_insert ON agencies FOR INSERT TO app_migrator WITH CHECK (true);

        ALTER TABLE memberships ENABLE ROW LEVEL SECURITY;
        ALTER TABLE memberships FORCE ROW LEVEL SECURITY;
        CREATE POLICY memberships_select ON memberships FOR SELECT
          USING (agency_id = {AGENCY} OR user_id = {USER});
        CREATE POLICY memberships_insert ON memberships FOR INSERT
          WITH CHECK (agency_id = {AGENCY});
        CREATE POLICY memberships_update ON memberships FOR UPDATE
          USING (agency_id = {AGENCY} OR user_id = {USER})
          WITH CHECK (agency_id = {AGENCY} OR user_id = {USER});

        ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;
        ALTER TABLE audit_log FORCE ROW LEVEL SECURITY;
        CREATE POLICY audit_select ON audit_log FOR SELECT USING (agency_id = {AGENCY});
        CREATE POLICY audit_insert ON audit_log FOR INSERT
          WITH CHECK (agency_id IS NULL OR agency_id = {AGENCY});
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP POLICY audit_insert ON audit_log;
        DROP POLICY audit_select ON audit_log;
        ALTER TABLE audit_log NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE audit_log DISABLE ROW LEVEL SECURITY;
        DROP POLICY memberships_update ON memberships;
        DROP POLICY memberships_insert ON memberships;
        DROP POLICY memberships_select ON memberships;
        ALTER TABLE memberships NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE memberships DISABLE ROW LEVEL SECURITY;
        DROP POLICY agencies_owner_insert ON agencies;
        DROP POLICY agencies_owner_select ON agencies;
        DROP POLICY agencies_select ON agencies;
        ALTER TABLE agencies NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE agencies DISABLE ROW LEVEL SECURITY;
        REVOKE ALL ON roles, permissions, role_permissions, users, agencies, memberships, audit_log
          FROM app_user;
        """
    )
```
Note: `agencies_owner_insert` names role `app_migrator`, which must exist (it does locally, in tests and on RDS, where it is the master user created by CDK in Plan 3).

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/integration -q`
Expected: all pass, including `test_rls.py` (6 tests) and the round-trip test.

- [ ] **Step 5: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): forced row-level security and least-privilege grants for app_user"
```

---

### Task B6: Redis session store

**Depends on:** B3. **Parallel group:** wave 4.

**Files:**
- Create: `backend/app/auth/__init__.py`, `backend/app/auth/sessions.py`, `backend/tests/integration/test_sessions.py`

**Interfaces:**
- Consumes: `build_redis` (B3), `redis_url` fixture.
- Produces:
  - `SessionData` dataclass: `user_id: str`, `cognito_sub: str`, `access_token: str`, `refresh_token: str`, `access_expires_at: float`, `csrf_token: str`, `created_at: float`, `last_seen: float`, `active_membership_id: str | None = None`, `mfa_setup_only: bool = False`.
  - `SessionStore(redis, idle_seconds: int, absolute_seconds: int, clock: Callable[[], float] = time.time)` with async methods: `create(data) -> str` (new random id), `get(session_id) -> SessionData | None` (None when missing or past idle/absolute limit; expired sessions are deleted), `save(session_id, data) -> None` (sets `last_seen=clock()`, refreshes TTL), `delete(session_id) -> None`, `put_oauth_state(state, verifier, nonce) -> None` (10 min TTL), `pop_oauth_state(state) -> tuple[str, str] | None` (single use).
  - Redis keys store a SHA-256 of the session id (`sess:<hex>`), never the raw id.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_sessions.py`:
```python
import hashlib
from collections.abc import AsyncIterator

import pytest
from redis.asyncio import Redis

from app.auth.sessions import SessionData, SessionStore
from app.core.redis import build_redis

pytestmark = pytest.mark.integration


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
async def redis(redis_url: str) -> AsyncIterator[Redis]:
    r = build_redis(redis_url)
    yield r
    await r.aclose()


def _data(clock: Clock) -> SessionData:
    return SessionData(
        user_id="u1", cognito_sub="s1", access_token="at", refresh_token="rt",
        access_expires_at=clock.now + 3600, csrf_token="csrf",
        created_at=clock.now, last_seen=clock.now,
    )


async def test_create_and_get_roundtrip(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    got = await store.get(sid)
    assert got is not None and got.user_id == "u1" and got.csrf_token == "csrf"
    assert len(sid) >= 43


async def test_raw_session_id_is_not_stored_as_key(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    assert await redis.exists(f"sess:{sid}") == 0
    assert await redis.exists(f"sess:{hashlib.sha256(sid.encode()).hexdigest()}") == 1


async def test_idle_expiry(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    clock.now += 601
    assert await store.get(sid) is None


async def test_save_extends_idle_but_not_absolute(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    for _ in range(3):
        clock.now += 500
        data = await store.get(sid)
        if data is None:
            break
        await store.save(sid, data)
    # 1500 s after creation: past the absolute limit even though never idle for 600 s.
    assert await store.get(sid) is None


async def test_delete(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    await store.delete(sid)
    assert await store.get(sid) is None


async def test_oauth_state_is_single_use(redis: Redis) -> None:
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200)
    await store.put_oauth_state("st", "verifier", "nonce")
    assert await store.pop_oauth_state("st") == ("verifier", "nonce")
    assert await store.pop_oauth_state("st") is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/integration/test_sessions.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.auth'`.

- [ ] **Step 3: Implement**

`backend/app/auth/__init__.py`: empty.

`backend/app/auth/sessions.py`:
```python
import hashlib
import json
import secrets
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass

from redis.asyncio import Redis

OAUTH_STATE_TTL = 600


@dataclass
class SessionData:
    user_id: str
    cognito_sub: str
    access_token: str
    refresh_token: str
    access_expires_at: float
    csrf_token: str
    created_at: float
    last_seen: float
    active_membership_id: str | None = None
    mfa_setup_only: bool = False


def _key(session_id: str) -> str:
    return "sess:" + hashlib.sha256(session_id.encode()).hexdigest()


class SessionStore:
    def __init__(
        self,
        redis: "Redis",
        idle_seconds: int,
        absolute_seconds: int,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._redis = redis
        self._idle = idle_seconds
        self._absolute = absolute_seconds
        self._clock = clock

    def _ttl(self, data: SessionData) -> int:
        remaining_absolute = self._absolute - (self._clock() - data.created_at)
        return max(1, int(min(self._idle, remaining_absolute)))

    def _expired(self, data: SessionData) -> bool:
        now = self._clock()
        return now - data.last_seen > self._idle or now - data.created_at > self._absolute

    async def create(self, data: SessionData) -> str:
        session_id = secrets.token_urlsafe(32)
        await self._redis.set(_key(session_id), json.dumps(asdict(data)), ex=self._ttl(data))
        return session_id

    async def get(self, session_id: str) -> SessionData | None:
        raw = await self._redis.get(_key(session_id))
        if raw is None:
            return None
        data = SessionData(**json.loads(raw))
        if self._expired(data):
            await self.delete(session_id)
            return None
        return data

    async def save(self, session_id: str, data: SessionData) -> None:
        data.last_seen = self._clock()
        await self._redis.set(_key(session_id), json.dumps(asdict(data)), ex=self._ttl(data))

    async def delete(self, session_id: str) -> None:
        await self._redis.delete(_key(session_id))

    async def put_oauth_state(self, state: str, verifier: str, nonce: str) -> None:
        await self._redis.set(
            f"oauth:{state}", json.dumps([verifier, nonce]), ex=OAUTH_STATE_TTL
        )

    async def pop_oauth_state(self, state: str) -> tuple[str, str] | None:
        raw = await self._redis.getdel(f"oauth:{state}")
        if raw is None:
            return None
        verifier, nonce = json.loads(raw)
        return verifier, nonce
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/integration/test_sessions.py -q`
Expected: 6 passed.

- [ ] **Step 5: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): Redis session store with idle and absolute expiry"
```

---

### Task B7: OIDC client (PKCE, token exchange, JWT validation)

**Depends on:** B1. **Parallel group:** wave 2.

**Files:**
- Create: `backend/app/auth/oidc.py`, `backend/tests/oidc_fakes.py`, `backend/tests/unit/test_oidc.py`

**Interfaces:**
- Consumes: `Settings` (B1).
- Produces:
  - `Pkce(verifier: str, challenge: str)`, `new_pkce() -> Pkce`
  - `TokenSet(access_token: str, refresh_token: str | None, id_token: str | None, expires_in: int)`
  - `OidcError(Exception)` (exchange/refresh failures), `InvalidToken(Exception)` (validation failures)
  - `OidcClient(settings: Settings, http: httpx.AsyncClient, clock: Callable[[], float] = time.time)` with: `authorize_url(state: str, code_challenge: str, nonce: str) -> str`, `async exchange_code(code: str, verifier: str) -> TokenSet`, `async refresh(refresh_token: str) -> TokenSet`, `async validate_id_token(token: str, nonce: str) -> dict[str, Any]`, `async validate_access_token(token: str) -> dict[str, Any]`, `logout_url() -> str`
  - Requested scopes: `openid email profile aws.cognito.signin.user.admin` (the last one lets the backend call Cognito `GetUser` and the TOTP APIs with the user's access token).
  - Test helper `tests/oidc_fakes.py`: `FakeIssuer(issuer: str, client_id: str)` with `.jwks() -> dict`, `.id_token(sub, email, nonce, **overrides) -> str`, `.access_token(sub, **overrides) -> str`, `.rotate() -> None` (new signing key and kid).

- [ ] **Step 1: Write the test helper**

`backend/tests/oidc_fakes.py`:
```python
import time
import uuid
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm


class FakeIssuer:
    """Signs Cognito-shaped tokens with a local RSA key and serves the matching JWKS."""

    def __init__(self, issuer: str, client_id: str) -> None:
        self.issuer = issuer
        self.client_id = client_id
        self.rotate()

    def rotate(self) -> None:
        self.kid = uuid.uuid4().hex
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def jwks(self) -> dict[str, Any]:
        jwk: dict[str, Any] = RSAAlgorithm.to_jwk(self._key.public_key(), as_dict=True)
        jwk.update({"kid": self.kid, "alg": "RS256", "use": "sig"})
        return {"keys": [jwk]}

    def _sign(self, claims: dict[str, Any]) -> str:
        return jwt.encode(claims, self._key, algorithm="RS256", headers={"kid": self.kid})

    def id_token(self, sub: str, email: str, nonce: str, **overrides: Any) -> str:
        now = int(time.time())
        claims = {
            "sub": sub, "email": email, "email_verified": True, "aud": self.client_id,
            "iss": self.issuer, "token_use": "id", "nonce": nonce, "iat": now, "exp": now + 3600,
        }
        claims.update(overrides)
        return self._sign(claims)

    def access_token(self, sub: str, **overrides: Any) -> str:
        now = int(time.time())
        claims = {
            "sub": sub, "client_id": self.client_id, "iss": self.issuer, "token_use": "access",
            "scope": "openid email profile aws.cognito.signin.user.admin",
            "iat": now, "exp": now + 3600,
        }
        claims.update(overrides)
        return self._sign(claims)
```

- [ ] **Step 2: Write the failing tests**

`backend/tests/unit/test_oidc.py`:
```python
import base64
import hashlib
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx

from app.auth.oidc import InvalidToken, OidcClient, OidcError, new_pkce
from app.core.config import Settings
from tests.oidc_fakes import FakeIssuer

SETTINGS = Settings(
    app_base_url="https://app.test",
    cognito_user_pool_id="eu-west-2_pool",
    cognito_client_id="client-1",
    cognito_domain="https://auth.test",
)
JWKS_URL = f"{SETTINGS.cognito_issuer}/.well-known/jwks.json"


@pytest.fixture
def issuer() -> FakeIssuer:
    return FakeIssuer(SETTINGS.cognito_issuer, "client-1")


def test_pkce_challenge_is_s256_of_verifier() -> None:
    p = new_pkce()
    expected = base64.urlsafe_b64encode(hashlib.sha256(p.verifier.encode()).digest()).rstrip(b"=")
    assert p.challenge == expected.decode()
    assert 43 <= len(p.verifier) <= 128


def test_authorize_url_contains_required_params() -> None:
    client = OidcClient(SETTINGS, httpx.AsyncClient())
    url = urlparse(client.authorize_url("state-1", "chal", "nonce-1"))
    q = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://auth.test/oauth2/authorize"
    assert q["response_type"] == ["code"]
    assert q["client_id"] == ["client-1"]
    assert q["redirect_uri"] == ["https://app.test/api/v1/auth/callback"]
    assert q["code_challenge_method"] == ["S256"]
    assert q["state"] == ["state-1"] and q["nonce"] == ["nonce-1"]
    assert "aws.cognito.signin.user.admin" in q["scope"][0].split()


@respx.mock
async def test_exchange_code_posts_form() -> None:
    route = respx.post("https://auth.test/oauth2/token").mock(
        return_value=httpx.Response(
            200, json={"access_token": "a", "refresh_token": "r", "id_token": "i", "expires_in": 3600}
        )
    )
    async with httpx.AsyncClient() as http:
        tokens = await OidcClient(SETTINGS, http).exchange_code("code-1", "verifier-1")
    form = parse_qs(route.calls.last.request.content.decode())
    assert form["grant_type"] == ["authorization_code"]
    assert form["code_verifier"] == ["verifier-1"]
    assert tokens.access_token == "a" and tokens.refresh_token == "r"


@respx.mock
async def test_exchange_failure_raises_oidc_error() -> None:
    respx.post("https://auth.test/oauth2/token").mock(return_value=httpx.Response(400, json={"error": "invalid_grant"}))
    async with httpx.AsyncClient() as http:
        with pytest.raises(OidcError):
            await OidcClient(SETTINGS, http).exchange_code("bad", "v")


@respx.mock
async def test_validate_id_token_ok_and_nonce_checked(issuer: FakeIssuer) -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    async with httpx.AsyncClient() as http:
        oidc = OidcClient(SETTINGS, http)
        claims = await oidc.validate_id_token(issuer.id_token("sub-1", "a@b.test", "n1"), "n1")
        assert claims["sub"] == "sub-1"
        with pytest.raises(InvalidToken):
            await oidc.validate_id_token(issuer.id_token("sub-1", "a@b.test", "n1"), "other")


@respx.mock
@pytest.mark.parametrize(
    "overrides",
    [
        {"exp": int(time.time()) - 10},
        {"iss": "https://evil.test"},
        {"aud": "other-client"},
        {"token_use": "access"},
    ],
)
async def test_validate_id_token_rejects_bad_claims(issuer: FakeIssuer, overrides: dict[str, object]) -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    async with httpx.AsyncClient() as http:
        with pytest.raises(InvalidToken):
            await OidcClient(SETTINGS, http).validate_id_token(
                issuer.id_token("s", "a@b.test", "n", **overrides), "n"
            )


@respx.mock
async def test_access_token_validation(issuer: FakeIssuer) -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    async with httpx.AsyncClient() as http:
        oidc = OidcClient(SETTINGS, http)
        assert (await oidc.validate_access_token(issuer.access_token("s")))["sub"] == "s"
        with pytest.raises(InvalidToken):
            await oidc.validate_access_token(issuer.access_token("s", token_use="id"))
        with pytest.raises(InvalidToken):
            await oidc.validate_access_token(issuer.access_token("s", client_id="other"))


@respx.mock
async def test_unknown_kid_refetch_is_rate_limited(issuer: FakeIssuer) -> None:
    now = [1000.0]
    route = respx.get(JWKS_URL).mock(side_effect=lambda _: httpx.Response(200, json=issuer.jwks()))
    async with httpx.AsyncClient() as http:
        oidc = OidcClient(SETTINGS, http, clock=lambda: now[0])
        await oidc.validate_access_token(issuer.access_token("s"))  # fetch 1
        issuer.rotate()
        with pytest.raises(InvalidToken):  # within 60 s: no re-fetch, unknown key
            await oidc.validate_access_token(issuer.access_token("s"))
        now[0] += 61
        await oidc.validate_access_token(issuer.access_token("s"))  # fetch 2 picks up new key
    assert route.call_count == 2


def test_logout_url() -> None:
    url = OidcClient(SETTINGS, httpx.AsyncClient()).logout_url()
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://auth.test/logout?")
    assert q["client_id"] == ["client-1"] and q["logout_uri"] == ["https://app.test/"]
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_oidc.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.auth.oidc'`.

- [ ] **Step 4: Implement**

`backend/app/auth/oidc.py`:
```python
import base64
import hashlib
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from app.core.config import Settings

SCOPES = "openid email profile aws.cognito.signin.user.admin"
JWKS_MIN_REFETCH_SECONDS = 60


class OidcError(Exception):
    pass


class InvalidToken(Exception):
    pass


@dataclass(frozen=True)
class Pkce:
    verifier: str
    challenge: str


def new_pkce() -> Pkce:
    verifier = secrets.token_urlsafe(64)  # 86 chars, within RFC 7636's 43-128
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return Pkce(verifier, challenge)


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str | None
    id_token: str | None
    expires_in: int


class OidcClient:
    def __init__(
        self, settings: Settings, http: httpx.AsyncClient, clock: Callable[[], float] = time.time
    ) -> None:
        self._s = settings
        self._http = http
        self._clock = clock
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at = 0.0

    def authorize_url(self, state: str, code_challenge: str, nonce: str) -> str:
        params = {
            "response_type": "code",
            "client_id": self._s.cognito_client_id,
            "redirect_uri": self._s.callback_url,
            "scope": SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{self._s.cognito_domain}/oauth2/authorize?{urlencode(params)}"

    def logout_url(self) -> str:
        params = {"client_id": self._s.cognito_client_id, "logout_uri": f"{self._s.app_base_url}/"}
        return f"{self._s.cognito_domain}/logout?{urlencode(params)}"

    async def _token_request(self, form: dict[str, str]) -> TokenSet:
        try:
            r = await self._http.post(
                f"{self._s.cognito_domain}/oauth2/token", data=form, timeout=10.0
            )
        except httpx.HTTPError as exc:
            raise OidcError("token endpoint unreachable") from exc
        if r.status_code != 200:
            raise OidcError(f"token endpoint returned {r.status_code}")
        body = r.json()
        return TokenSet(
            access_token=body["access_token"],
            refresh_token=body.get("refresh_token"),
            id_token=body.get("id_token"),
            expires_in=int(body.get("expires_in", 3600)),
        )

    async def exchange_code(self, code: str, verifier: str) -> TokenSet:
        return await self._token_request(
            {
                "grant_type": "authorization_code",
                "client_id": self._s.cognito_client_id,
                "code": code,
                "redirect_uri": self._s.callback_url,
                "code_verifier": verifier,
            }
        )

    async def refresh(self, refresh_token: str) -> TokenSet:
        return await self._token_request(
            {
                "grant_type": "refresh_token",
                "client_id": self._s.cognito_client_id,
                "refresh_token": refresh_token,
            }
        )

    async def _fetch_jwks(self) -> None:
        r = await self._http.get(f"{self._s.cognito_issuer}/.well-known/jwks.json", timeout=5.0)
        r.raise_for_status()
        self._keys = {k["kid"]: jwt.PyJWK(k) for k in r.json()["keys"]}
        self._fetched_at = self._clock()

    async def _key_for(self, token: str) -> jwt.PyJWK:
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except jwt.PyJWTError as exc:
            raise InvalidToken("malformed token") from exc
        if not kid:
            raise InvalidToken("token has no kid")
        # Fetch on first use; on an unknown kid (key rotation) re-fetch, at most once per
        # JWKS_MIN_REFETCH_SECONDS so random kids cannot make us hammer the JWKS endpoint.
        if not self._keys or (
            kid not in self._keys
            and self._clock() - self._fetched_at >= JWKS_MIN_REFETCH_SECONDS
        ):
            await self._fetch_jwks()
        key = self._keys.get(kid)
        if key is None:
            raise InvalidToken("unknown signing key")
        return key

    async def _decode(self, token: str, **kwargs: Any) -> dict[str, Any]:
        key = await self._key_for(token)
        try:
            claims: dict[str, Any] = jwt.decode(
                token, key=key, algorithms=["RS256"], issuer=self._s.cognito_issuer, **kwargs
            )
        except jwt.PyJWTError as exc:
            raise InvalidToken(str(exc)) from exc
        return claims

    async def validate_id_token(self, token: str, nonce: str) -> dict[str, Any]:
        claims = await self._decode(token, audience=self._s.cognito_client_id)
        if claims.get("token_use") != "id":
            raise InvalidToken("not an id token")
        if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
            raise InvalidToken("nonce mismatch")
        return claims

    async def validate_access_token(self, token: str) -> dict[str, Any]:
        claims = await self._decode(token, options={"verify_aud": False})
        if claims.get("token_use") != "access":
            raise InvalidToken("not an access token")
        if claims.get("client_id") != self._s.cognito_client_id:
            raise InvalidToken("wrong client")
        return claims
```
- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/unit/test_oidc.py -q`
Expected: all pass (the rotation test sees exactly 2 JWKS fetches).

- [ ] **Step 6: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): OIDC client with PKCE, token exchange and JWKS validation"
```

---

### Task B8: Access repository and service (users, memberships, permissions, audit)

**Depends on:** B5. **Parallel group:** wave 6.

**Files:**
- Create: `backend/app/core/pagination.py`, `backend/app/access/repository.py`, `backend/app/access/service.py`, `backend/tests/unit/test_pagination.py`, `backend/tests/integration/test_access_service.py`
- Modify: `backend/app/core/db.py` (add `set_db_scope`)

**Interfaces:**
- Consumes: tables and RLS contract (B4, B5), factories (B4), `migrated_db` fixture.
- Produces:
  - `set_db_scope(session: AsyncSession, *, agency_id: UUID | None = None, user_id: UUID | None = None) -> None` in `app.core.db` (transaction-local `set_config`).
  - `app.core.pagination`: `encode_cursor(created_at: datetime, id_: str) -> str`, `decode_cursor(cursor: str) -> tuple[datetime, str]` (raises `BadRequest` on garbage), `Page[T]` (Pydantic generic: `items: list[T]`, `next_cursor: str | None`), `clamp_limit(limit: int) -> int` (1..100).
  - `app.access.repository` dataclasses: `UserRow(id: UUID, cognito_sub: str, email: str, full_name: str)`, `MembershipRow(id: UUID, agency_id: UUID, agency_name: str, user_id: UUID, role_key: str, status: str)`, `MemberRow(membership_id: UUID, user_id: UUID, email: str, full_name: str, role_key: str, status: str, created_at: datetime)`, `AuditRow(id: int, actor_user_id: UUID | None, action: str, target_type: str | None, target_id: str | None, outcome: str, created_at: datetime)`.
  - `app.access.repository` async functions (first arg `session: AsyncSession`): `upsert_user(session, *, sub, email, full_name) -> UserRow`, `get_user(session, user_id) -> UserRow | None`, `get_user_by_email(session, email) -> UserRow | None`, `list_user_memberships(session, user_id) -> list[MembershipRow]`, `get_membership(session, membership_id) -> MembershipRow | None`, `activate_pending(session, user_id) -> int`, `permissions_for_role(session, role_key) -> frozenset[str]`, `upsert_membership(session, *, agency_id, user_id, role_key, invited_by) -> MembershipRow`, `set_membership_status(session, membership_id, status) -> None`, `count_active_admins(session, agency_id) -> int`, `list_members(session, agency_id, *, limit, after: tuple[datetime, str] | None) -> list[MemberRow]`, `insert_audit(session, *, agency_id, actor_user_id, action, outcome, target_type=None, target_id=None, request_id=None, metadata=None) -> None`, `list_audit(session, agency_id, *, limit, after: tuple[datetime, str] | None) -> list[AuditRow]`.
  - `app.access.service`: `LoginResult(user: UserRow, memberships: list[MembershipRow])`; `async complete_login(session, *, sub, email, full_name) -> LoginResult` (upsert user, scope to user, activate pending, return **active** memberships); `ActiveMembership(membership_id, agency_id, agency_name, role_key, permissions: frozenset[str])`; `async load_active_membership(session, *, user_id: UUID, membership_id: UUID) -> ActiveMembership | None` (sets user scope; returns None unless the membership belongs to the user and is `active`); `async audit(session, *, agency_id, actor_user_id, action, outcome, target_type=None, target_id=None, metadata=None) -> None` (adds the current request id).

- [ ] **Step 1: Write the failing tests**

`backend/tests/unit/test_pagination.py`:
```python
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
```

`backend/tests/integration/test_access_service.py`:
```python
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.access import repository as repo
from app.access.service import complete_login, load_active_membership
from app.core.db import set_db_scope
from tests.factories import create_agency, create_membership, create_user

pytestmark = pytest.mark.integration


@pytest.fixture
async def session(migrated_db: dict[str, str]) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(migrated_db["app"])
    async with async_sessionmaker(engine)() as s:
        await s.begin()
        yield s
        await s.rollback()
    await engine.dispose()


async def test_complete_login_upserts_user_and_activates_pending(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    agency = await create_agency(migrator_engine, "Prime Test")
    sub = f"sub-{uuid.uuid4()}"
    email = f"login-{uuid.uuid4().hex[:8]}@example.test"
    user_id = await create_user(migrator_engine, email=email, sub=sub, full_name="")
    await create_membership(migrator_engine, agency, user_id, "landlord", status="pending")

    result = await complete_login(session, sub=sub, email=email, full_name="Jane Doe")

    assert result.user.id == user_id and result.user.full_name == "Jane Doe"
    assert [(m.agency_name, m.role_key, m.status) for m in result.memberships] == [
        ("Prime Test", "landlord", "active")
    ]


async def test_complete_login_creates_unknown_user_without_memberships(session: AsyncSession) -> None:
    result = await complete_login(
        session, sub=f"sub-{uuid.uuid4()}", email=f"new-{uuid.uuid4().hex[:8]}@example.test", full_name="N"
    )
    assert result.memberships == []


async def test_load_active_membership_returns_permissions(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    m = await create_membership(migrator_engine, agency, user, "agency_staff")
    active = await load_active_membership(session, user_id=user, membership_id=m)
    assert active is not None
    assert active.agency_id == agency and active.role_key == "agency_staff"
    assert active.permissions == frozenset({"staff.view", "profile.view"})


async def test_load_active_membership_rejects_other_users_and_removed(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    agency = await create_agency(migrator_engine)
    owner, other = await create_user(migrator_engine), await create_user(migrator_engine)
    m = await create_membership(migrator_engine, agency, owner, "tenant")
    removed = await create_membership(migrator_engine, agency, owner, "landlord", status="removed")
    assert await load_active_membership(session, user_id=other, membership_id=m) is None
    assert await load_active_membership(session, user_id=owner, membership_id=removed) is None


async def test_list_members_paginates_within_agency(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    a, b = await create_agency(migrator_engine), await create_agency(migrator_engine)
    for _ in range(3):
        await create_membership(migrator_engine, a, await create_user(migrator_engine), "tenant")
    await create_membership(migrator_engine, b, await create_user(migrator_engine), "tenant")
    await set_db_scope(session, agency_id=a)
    first = await repo.list_members(session, a, limit=2, after=None)
    second = await repo.list_members(session, a, limit=2, after=(first[-1].created_at, str(first[-1].membership_id)))
    assert len(first) == 2 and len(second) == 1
    assert {r.membership_id for r in first}.isdisjoint({r.membership_id for r in second})


async def test_upsert_membership_reactivates_removed_as_pending(
    migrator_engine: AsyncEngine, session: AsyncSession
) -> None:
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, user, "tenant", status="removed")
    await set_db_scope(session, agency_id=agency)
    row = await repo.upsert_membership(session, agency_id=agency, user_id=user, role_key="tenant", invited_by=None)
    assert row.status == "pending"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_pagination.py tests/integration/test_access_service.py -q`
Expected: FAIL with `ModuleNotFoundError` (`app.core.pagination`, `app.access.repository`).

- [ ] **Step 3: Implement `set_db_scope` and pagination**

Append to `backend/app/core/db.py`:
```python
from uuid import UUID

from sqlalchemy import text


async def set_db_scope(
    session: AsyncSession, *, agency_id: UUID | None = None, user_id: UUID | None = None
) -> None:
    """Transaction-local settings read by the row-level security policies."""
    if agency_id is not None:
        await session.execute(
            text("SELECT set_config('app.agency_id', :v, true)"), {"v": str(agency_id)}
        )
    if user_id is not None:
        await session.execute(
            text("SELECT set_config('app.user_id', :v, true)"), {"v": str(user_id)}
        )
```
(Move the two new imports to the top of the file with the others.)

`backend/app/core/pagination.py`:
```python
import base64
import json
from datetime import datetime
from typing import Generic, TypeVar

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
```

- [ ] **Step 4: Implement the repository**

`backend/app/access/repository.py`:
```python
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class UserRow:
    id: UUID
    cognito_sub: str
    email: str
    full_name: str


@dataclass(frozen=True)
class MembershipRow:
    id: UUID
    agency_id: UUID
    agency_name: str
    user_id: UUID
    role_key: str
    status: str


@dataclass(frozen=True)
class MemberRow:
    membership_id: UUID
    user_id: UUID
    email: str
    full_name: str
    role_key: str
    status: str
    created_at: datetime


@dataclass(frozen=True)
class AuditRow:
    id: int
    actor_user_id: UUID | None
    action: str
    target_type: str | None
    target_id: str | None
    outcome: str
    created_at: datetime


_MEMBERSHIP_SELECT = """
    SELECT m.id, m.agency_id, a.name AS agency_name, m.user_id, r.key AS role_key, m.status
    FROM memberships m
    JOIN agencies a ON a.id = m.agency_id
    JOIN roles r ON r.id = m.role_id
"""


async def upsert_user(session: AsyncSession, *, sub: str, email: str, full_name: str) -> UserRow:
    row = (
        await session.execute(
            text(
                """
                INSERT INTO users (cognito_sub, email, full_name) VALUES (:sub, :email, :name)
                ON CONFLICT (cognito_sub) DO UPDATE SET
                  email = EXCLUDED.email,
                  full_name = CASE WHEN EXCLUDED.full_name <> '' THEN EXCLUDED.full_name
                                   ELSE users.full_name END,
                  updated_at = now()
                RETURNING id, cognito_sub, email, full_name
                """
            ),
            {"sub": sub, "email": email, "name": full_name},
        )
    ).one()
    return UserRow(*row)


async def get_user(session: AsyncSession, user_id: UUID) -> UserRow | None:
    row = (
        await session.execute(
            text("SELECT id, cognito_sub, email, full_name FROM users WHERE id = :id"),
            {"id": user_id},
        )
    ).one_or_none()
    return UserRow(*row) if row else None


async def get_user_by_email(session: AsyncSession, email: str) -> UserRow | None:
    row = (
        await session.execute(
            text("SELECT id, cognito_sub, email, full_name FROM users WHERE email = :e"),
            {"e": email},
        )
    ).one_or_none()
    return UserRow(*row) if row else None


async def list_user_memberships(session: AsyncSession, user_id: UUID) -> list[MembershipRow]:
    rows = await session.execute(
        text(_MEMBERSHIP_SELECT + " WHERE m.user_id = :u ORDER BY a.name, r.id"), {"u": user_id}
    )
    return [MembershipRow(*r) for r in rows]


async def get_membership(session: AsyncSession, membership_id: UUID) -> MembershipRow | None:
    row = (
        await session.execute(text(_MEMBERSHIP_SELECT + " WHERE m.id = :id"), {"id": membership_id})
    ).one_or_none()
    return MembershipRow(*row) if row else None


async def activate_pending(session: AsyncSession, user_id: UUID) -> int:
    result = await session.execute(
        text(
            "UPDATE memberships SET status = 'active', updated_at = now() "
            "WHERE user_id = :u AND status = 'pending'"
        ),
        {"u": user_id},
    )
    return int(result.rowcount)  # type: ignore[attr-defined]


async def permissions_for_role(session: AsyncSession, role_key: str) -> frozenset[str]:
    rows = await session.execute(
        text(
            "SELECT p.key FROM permissions p JOIN role_permissions rp ON rp.permission_id = p.id "
            "JOIN roles r ON r.id = rp.role_id WHERE r.key = :r"
        ),
        {"r": role_key},
    )
    return frozenset(rows.scalars())


async def upsert_membership(
    session: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str, invited_by: UUID | None
) -> MembershipRow:
    membership_id = (
        await session.execute(
            text(
                """
                INSERT INTO memberships (agency_id, user_id, role_id, status, invited_by)
                VALUES (:a, :u, (SELECT id FROM roles WHERE key = :r), 'pending', :by)
                ON CONFLICT (agency_id, user_id, role_id) DO UPDATE SET
                  status = CASE WHEN memberships.status = 'removed' THEN 'pending'
                                ELSE memberships.status END,
                  invited_by = EXCLUDED.invited_by,
                  updated_at = now()
                RETURNING id
                """
            ),
            {"a": agency_id, "u": user_id, "r": role_key, "by": invited_by},
        )
    ).scalar_one()
    row = await get_membership(session, membership_id)
    assert row is not None
    return row


async def set_membership_status(session: AsyncSession, membership_id: UUID, status: str) -> None:
    await session.execute(
        text("UPDATE memberships SET status = :s, updated_at = now() WHERE id = :id"),
        {"s": status, "id": membership_id},
    )


async def count_active_admins(session: AsyncSession, agency_id: UUID) -> int:
    return int(
        (
            await session.execute(
                text(
                    "SELECT count(*) FROM memberships m JOIN roles r ON r.id = m.role_id "
                    "WHERE m.agency_id = :a AND r.key = 'agency_admin' AND m.status = 'active'"
                ),
                {"a": agency_id},
            )
        ).scalar_one()
    )


async def list_members(
    session: AsyncSession, agency_id: UUID, *, limit: int, after: tuple[datetime, str] | None
) -> list[MemberRow]:
    params: dict[str, Any] = {"a": agency_id, "lim": limit}
    keyset = ""
    if after:
        keyset = "AND (m.created_at, m.id) > (:ts, CAST(:id AS uuid))"
        params.update(ts=after[0], id=after[1])
    rows = await session.execute(
        text(
            f"""
            SELECT m.id, u.id, u.email, u.full_name, r.key, m.status, m.created_at
            FROM memberships m JOIN users u ON u.id = m.user_id JOIN roles r ON r.id = m.role_id
            WHERE m.agency_id = :a AND m.status <> 'removed' {keyset}
            ORDER BY m.created_at, m.id LIMIT :lim
            """  # noqa: S608 - keyset is a fixed string, values are bound
        ),
        params,
    )
    return [MemberRow(*r) for r in rows]


async def insert_audit(
    session: AsyncSession,
    *,
    agency_id: UUID | None,
    actor_user_id: UUID | None,
    action: str,
    outcome: str,
    target_type: str | None = None,
    target_id: str | None = None,
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        text(
            "INSERT INTO audit_log (agency_id, actor_user_id, action, target_type, target_id, "
            "outcome, request_id, metadata) VALUES (:a, :u, :act, :tt, :tid, :o, :rid, "
            "CAST(:meta AS jsonb))"
        ),
        {
            "a": agency_id, "u": actor_user_id, "act": action, "tt": target_type,
            "tid": target_id, "o": outcome, "rid": request_id,
            "meta": json.dumps(metadata or {}),
        },
    )


async def list_audit(
    session: AsyncSession, agency_id: UUID, *, limit: int, after: tuple[datetime, str] | None
) -> list[AuditRow]:
    params: dict[str, Any] = {"a": agency_id, "lim": limit}
    keyset = ""
    if after:
        keyset = "AND (created_at, id) < (:ts, CAST(:id AS bigint))"
        params.update(ts=after[0], id=after[1])
    rows = await session.execute(
        text(
            f"""
            SELECT id, actor_user_id, action, target_type, target_id, outcome, created_at
            FROM audit_log WHERE agency_id = :a {keyset}
            ORDER BY created_at DESC, id DESC LIMIT :lim
            """  # noqa: S608 - keyset is a fixed string, values are bound
        ),
        params,
    )
    return [AuditRow(*r) for r in rows]
```
- [ ] **Step 5: Implement the service**

`backend/app/access/service.py`:
```python
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.access import repository as repo
from app.access.models import MembershipStatus
from app.core.db import set_db_scope
from app.core.request_context import get_request_info


@dataclass(frozen=True)
class LoginResult:
    user: repo.UserRow
    memberships: list[repo.MembershipRow]


@dataclass(frozen=True)
class ActiveMembership:
    membership_id: UUID
    agency_id: UUID
    agency_name: str
    role_key: str
    permissions: frozenset[str]


async def complete_login(
    session: AsyncSession, *, sub: str, email: str, full_name: str
) -> LoginResult:
    user = await repo.upsert_user(session, sub=sub, email=email, full_name=full_name)
    await set_db_scope(session, user_id=user.id)
    await repo.activate_pending(session, user.id)
    memberships = [
        m
        for m in await repo.list_user_memberships(session, user.id)
        if m.status == MembershipStatus.active
    ]
    return LoginResult(user=user, memberships=memberships)


async def load_active_membership(
    session: AsyncSession, *, user_id: UUID, membership_id: UUID
) -> ActiveMembership | None:
    await set_db_scope(session, user_id=user_id)
    m = await repo.get_membership(session, membership_id)
    if m is None or m.user_id != user_id or m.status != MembershipStatus.active:
        return None
    perms = await repo.permissions_for_role(session, m.role_key)
    return ActiveMembership(m.id, m.agency_id, m.agency_name, m.role_key, perms)


async def audit(
    session: AsyncSession,
    *,
    agency_id: UUID | None,
    actor_user_id: UUID | None,
    action: str,
    outcome: str,
    target_type: str | None = None,
    target_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    info = get_request_info()
    await repo.insert_audit(
        session,
        agency_id=agency_id,
        actor_user_id=actor_user_id,
        action=action,
        outcome=outcome,
        target_type=target_type,
        target_id=target_id,
        request_id=info.request_id if info else None,
        metadata=metadata,
    )
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `uv run pytest tests/unit/test_pagination.py tests/integration/test_access_service.py -q`
Expected: all pass.

- [ ] **Step 7: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): access repository and service for login, memberships and audit"
```

---

### Task B9: Identity provider gateway (Cognito admin and TOTP calls)

**Depends on:** B1. **Parallel group:** wave 2.

**Files:**
- Create: `backend/app/auth/idp.py`, `backend/tests/fakes.py`, `backend/tests/unit/test_idp_cognito.py`

**Interfaces:**
- Consumes: `Settings` (B1).
- Produces:
  - `CreatedUser(sub: str, existed: bool)` dataclass.
  - `IdentityProvider` Protocol: `async create_user(email: str, full_name: str) -> CreatedUser`, `async resend_invite(email: str) -> None`, `async totp_enabled(access_token: str) -> bool`, `async start_totp(access_token: str) -> str` (returns the base32 secret), `async verify_totp(access_token: str, code: str) -> bool` (on success also sets TOTP as preferred MFA).
  - `CognitoIdentityProvider(settings: Settings, client: Any | None = None)` implementing it (boto3 `cognito-idp` client, calls run in a worker thread).
  - Test fake `tests/fakes.py::FakeIdentityProvider` implementing the protocol with in-memory state: `.users: dict[str, str]` (email -> sub), `.invites_resent: list[str]`, `.totp_subs: set[str]` (subs with TOTP enabled; read from the access token's unverified `sub`), `.valid_code = "123456"`.

- [ ] **Step 1: Write the failing tests**

`backend/tests/unit/test_idp_cognito.py`:
```python
import boto3
import pytest
from botocore.stub import ANY, Stubber

from app.auth.idp import CognitoIdentityProvider
from app.core.config import Settings

SETTINGS = Settings(cognito_user_pool_id="eu-west-2_pool", cognito_client_id="c")


@pytest.fixture
def stubbed() -> tuple[CognitoIdentityProvider, Stubber]:
    client = boto3.client(
        "cognito-idp", region_name="eu-west-2", aws_access_key_id="x", aws_secret_access_key="x"
    )
    return CognitoIdentityProvider(SETTINGS, client=client), Stubber(client)


async def test_create_user_new(stubbed: tuple[CognitoIdentityProvider, Stubber]) -> None:
    idp, stub = stubbed
    stub.add_response(
        "admin_create_user",
        {"User": {"Username": "u", "Attributes": [{"Name": "sub", "Value": "sub-1"}]}},
        {
            "UserPoolId": "eu-west-2_pool",
            "Username": "a@b.test",
            "UserAttributes": ANY,
            "DesiredDeliveryMediums": ["EMAIL"],
        },
    )
    with stub:
        created = await idp.create_user("a@b.test", "A B")
    assert created.sub == "sub-1" and created.existed is False


async def test_create_user_existing_looks_up_sub(stubbed: tuple[CognitoIdentityProvider, Stubber]) -> None:
    idp, stub = stubbed
    stub.add_client_error("admin_create_user", service_error_code="UsernameExistsException")
    stub.add_response(
        "admin_get_user",
        {"Username": "u", "UserAttributes": [{"Name": "sub", "Value": "sub-9"}]},
        {"UserPoolId": "eu-west-2_pool", "Username": "a@b.test"},
    )
    with stub:
        created = await idp.create_user("a@b.test", "A B")
    assert created.sub == "sub-9" and created.existed is True


async def test_totp_enabled_requires_preferred(stubbed: tuple[CognitoIdentityProvider, Stubber]) -> None:
    idp, stub = stubbed
    stub.add_response(
        "get_user",
        {"Username": "u", "UserAttributes": [], "UserMFASettingList": ["SOFTWARE_TOKEN_MFA"],
         "PreferredMfaSetting": "SOFTWARE_TOKEN_MFA"},
        {"AccessToken": "tok"},
    )
    stub.add_response("get_user", {"Username": "u", "UserAttributes": []}, {"AccessToken": "tok"})
    with stub:
        assert await idp.totp_enabled("tok") is True
        assert await idp.totp_enabled("tok") is False


async def test_verify_totp_sets_preference(stubbed: tuple[CognitoIdentityProvider, Stubber]) -> None:
    idp, stub = stubbed
    stub.add_response("verify_software_token", {"Status": "SUCCESS"},
                      {"AccessToken": "tok", "UserCode": "123456", "FriendlyDeviceName": ANY})
    stub.add_response("set_user_mfa_preference", {},
                      {"AccessToken": "tok",
                       "SoftwareTokenMfaSettings": {"Enabled": True, "PreferredMfa": True}})
    stub.add_client_error("verify_software_token", service_error_code="CodeMismatchException")
    with stub:
        assert await idp.verify_totp("tok", "123456") is True
        assert await idp.verify_totp("tok", "000000") is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_idp_cognito.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.auth.idp'`.

- [ ] **Step 3: Implement**

`backend/app/auth/idp.py`:
```python
import asyncio
from dataclasses import dataclass
from typing import Any, Protocol

import boto3
from botocore.exceptions import ClientError

from app.core.config import Settings

TOTP = "SOFTWARE_TOKEN_MFA"


@dataclass(frozen=True)
class CreatedUser:
    sub: str
    existed: bool


class IdentityProvider(Protocol):
    async def create_user(self, email: str, full_name: str) -> CreatedUser: ...
    async def resend_invite(self, email: str) -> None: ...
    async def totp_enabled(self, access_token: str) -> bool: ...
    async def start_totp(self, access_token: str) -> str: ...
    async def verify_totp(self, access_token: str, code: str) -> bool: ...


def _sub(attributes: list[dict[str, str]]) -> str:
    return next(a["Value"] for a in attributes if a["Name"] == "sub")


class CognitoIdentityProvider:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._pool = settings.cognito_user_pool_id
        self._client = client or boto3.client("cognito-idp", region_name=settings.cognito_region)

    async def _call(self, op: str, **kwargs: Any) -> dict[str, Any]:
        result: dict[str, Any] = await asyncio.to_thread(getattr(self._client, op), **kwargs)
        return result

    async def create_user(self, email: str, full_name: str) -> CreatedUser:
        try:
            r = await self._call(
                "admin_create_user",
                UserPoolId=self._pool,
                Username=email,
                UserAttributes=[
                    {"Name": "email", "Value": email},
                    {"Name": "email_verified", "Value": "true"},
                    {"Name": "name", "Value": full_name},
                ],
                DesiredDeliveryMediums=["EMAIL"],
            )
            return CreatedUser(sub=_sub(r["User"]["Attributes"]), existed=False)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "UsernameExistsException":
                raise
        r = await self._call("admin_get_user", UserPoolId=self._pool, Username=email)
        return CreatedUser(sub=_sub(r["UserAttributes"]), existed=True)

    async def resend_invite(self, email: str) -> None:
        await self._call(
            "admin_create_user",
            UserPoolId=self._pool,
            Username=email,
            MessageAction="RESEND",
            DesiredDeliveryMediums=["EMAIL"],
        )

    async def totp_enabled(self, access_token: str) -> bool:
        r = await self._call("get_user", AccessToken=access_token)
        return TOTP in r.get("UserMFASettingList", []) and r.get("PreferredMfaSetting") == TOTP

    async def start_totp(self, access_token: str) -> str:
        r = await self._call("associate_software_token", AccessToken=access_token)
        return str(r["SecretCode"])

    async def verify_totp(self, access_token: str, code: str) -> bool:
        try:
            r = await self._call(
                "verify_software_token",
                AccessToken=access_token,
                UserCode=code,
                FriendlyDeviceName="Authenticator app",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] in (
                "CodeMismatchException", "EnableSoftwareTokenMFAException"
            ):
                return False
            raise
        if r.get("Status") != "SUCCESS":
            return False
        await self._call(
            "set_user_mfa_preference",
            AccessToken=access_token,
            SoftwareTokenMfaSettings={"Enabled": True, "PreferredMfa": True},
        )
        return True
```

`backend/tests/fakes.py`:
```python
import uuid

import jwt

from app.auth.idp import CreatedUser


def _sub(access_token: str) -> str:
    return str(jwt.decode(access_token, options={"verify_signature": False}).get("sub"))


class FakeIdentityProvider:
    def __init__(self) -> None:
        self.users: dict[str, str] = {}
        self.invites_resent: list[str] = []
        self.totp_subs: set[str] = set()  # users (by sub) with TOTP enabled and preferred
        self.valid_code = "123456"

    async def create_user(self, email: str, full_name: str) -> CreatedUser:
        key = email.lower()
        if key in self.users:
            return CreatedUser(sub=self.users[key], existed=True)
        self.users[key] = f"sub-{uuid.uuid4()}"
        return CreatedUser(sub=self.users[key], existed=False)

    async def resend_invite(self, email: str) -> None:
        self.invites_resent.append(email.lower())

    async def totp_enabled(self, access_token: str) -> bool:
        return _sub(access_token) in self.totp_subs

    async def start_totp(self, access_token: str) -> str:
        return "JBSWY3DPEHPK3PXP"

    async def verify_totp(self, access_token: str, code: str) -> bool:
        if code != self.valid_code:
            return False
        self.totp_subs.add(_sub(access_token))
        return True
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/unit/test_idp_cognito.py -q`
Expected: 4 passed.

- [ ] **Step 5: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): Cognito identity provider gateway with TOTP support"
```

---

### Task B10: Request context, `require()` permissions, CSRF, cookie and bearer auth

**Depends on:** B6, B7, B8, B9. **Parallel group:** wave 7.

**Files:**
- Create: `backend/app/auth/deps.py`, `backend/tests/auth_helpers.py`, `backend/tests/integration/test_deps.py`
- Modify: `backend/app/main.py` (full replacement), `backend/app/access/repository.py` (add `get_user_by_sub`), `backend/tests/oidc_fakes.py` (add `FakeCognito`), `backend/tests/conftest.py` (replace the `app` fixture, add `issuer`, `cognito`, `idp` fixtures)

**Interfaces:**
- Consumes: `SessionStore`/`SessionData` (B6), `OidcClient`, `InvalidToken`, `OidcError` (B7), `load_active_membership`, `audit` (B8), `set_db_scope`, `get_db` (B3/B8), `IdentityProvider`, `CognitoIdentityProvider` (B9), errors (B2).
- Produces:
  - `create_app(settings: Settings | None = None, *, idp: IdentityProvider | None = None, http_transport: httpx.AsyncBaseTransport | None = None) -> FastAPI`. Lifespan also sets `app.state.http` (`httpx.AsyncClient`), `app.state.oidc` (`OidcClient`), `app.state.session_store` (`SessionStore`), `app.state.idp`.
  - `repo.get_user_by_sub(session, sub: str) -> UserRow | None`
  - In `app.auth.deps`: `AuthState` dataclass (`user_id: UUID`, `cognito_sub: str`, `access_token: str`, `session_id: str | None`, `session: SessionData | None`, `membership_id: UUID | None`, `mfa_setup_only: bool`); `Ctx` dataclass (`user_id`, `agency_id`, `agency_name`, `membership_id`, `role_key`, `permissions: frozenset[str]`, `db: AsyncSession`, `auth: AuthState`, method `has(permission) -> bool`); dependencies `get_store(request) -> SessionStore`, `current_auth(...) -> AuthState`, `get_ctx(...) -> Ctx`, `require(permission: str)` (returns a dependency yielding `Ctx`). Constants `UNSAFE_METHODS`, `MEMBERSHIP_HEADER = "X-Membership-Id"`, `CSRF_HEADER = "X-CSRF-Token"`.
  - Behaviour: cookie auth refreshes the access token when it expires within 60 s (failed refresh deletes the session -> 401); every cookie-authenticated unsafe request needs a matching `X-CSRF-Token`; bearer requests skip CSRF and select a membership via `X-Membership-Id`; `get_ctx` rejects `mfa_setup_only` sessions (403 `mfa-setup-required`) and non-active memberships (403), then sets `app.agency_id` + `app.user_id` and fills `RequestInfo.user_id/agency_id`; `require()` audits denials (`outcome="denied"`, committed) and raises 403.
  - Test helpers: `tests.oidc_fakes.FakeCognito(issuer, domain)` with `authorize(*, nonce, sub, email, name="Test User") -> str` (returns a code), `transport() -> httpx.MockTransport`, attrs `fail_refresh: bool`, `token_calls: int`; `tests.auth_helpers.make_session(app, *, user_id, sub, membership_id=None, access_token="at", refresh_token="rt", expires_in=3600, mfa_setup_only=False) -> tuple[str, str]` (session id, csrf token).

- [ ] **Step 1: Add test helpers and fixtures**

Append to `backend/tests/oidc_fakes.py` (add `import uuid` is already present; add `from urllib.parse import parse_qs` and `import httpx` at the top):
```python
class FakeCognito:
    """httpx transport that serves the Cognito JWKS and /oauth2/token endpoints."""

    def __init__(self, issuer: FakeIssuer, domain: str) -> None:
        self.issuer = issuer
        self.domain = domain
        self._codes: dict[str, dict[str, str]] = {}
        self._refresh: dict[str, str] = {}
        self.fail_refresh = False
        self.token_calls = 0

    def authorize(self, *, nonce: str, sub: str, email: str, name: str = "Test User") -> str:
        code = uuid.uuid4().hex
        self._codes[code] = {"nonce": nonce, "sub": sub, "email": email, "name": name}
        return code

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/.well-known/jwks.json"):
            return httpx.Response(200, json=self.issuer.jwks())
        if str(request.url) == f"{self.domain}/oauth2/token":
            self.token_calls += 1
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if form["grant_type"] == "authorization_code":
                c = self._codes.pop(form["code"], None)
                if c is None:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                refresh = uuid.uuid4().hex
                self._refresh[refresh] = c["sub"]
                return httpx.Response(200, json={
                    "access_token": self.issuer.access_token(c["sub"]),
                    "id_token": self.issuer.id_token(c["sub"], c["email"], c["nonce"], name=c["name"]),
                    "refresh_token": refresh,
                    "expires_in": 3600,
                })
            if form["grant_type"] == "refresh_token":
                sub = self._refresh.get(form["refresh_token"])
                if self.fail_refresh or sub is None:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(200, json={
                    "access_token": self.issuer.access_token(sub), "expires_in": 3600,
                })
        return httpx.Response(404)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def register_refresh(self, refresh_token: str, sub: str) -> None:
        self._refresh[refresh_token] = sub
```

`backend/tests/auth_helpers.py`:
```python
import secrets
import time
from uuid import UUID

from fastapi import FastAPI

from app.auth.sessions import SessionData, SessionStore


async def make_session(
    app: FastAPI,
    *,
    user_id: UUID,
    sub: str,
    membership_id: UUID | None = None,
    access_token: str = "at",
    refresh_token: str = "rt",
    expires_in: int = 3600,
    mfa_setup_only: bool = False,
) -> tuple[str, str]:
    store: SessionStore = app.state.session_store
    now = time.time()
    csrf = secrets.token_urlsafe(16)
    sid = await store.create(
        SessionData(
            user_id=str(user_id), cognito_sub=sub, access_token=access_token,
            refresh_token=refresh_token, access_expires_at=now + expires_in, csrf_token=csrf,
            created_at=now, last_seen=now,
            active_membership_id=str(membership_id) if membership_id else None,
            mfa_setup_only=mfa_setup_only,
        )
    )
    return sid, csrf
```

In `backend/tests/conftest.py` replace the `app` fixture with these fixtures (and add imports `from tests.fakes import FakeIdentityProvider`, `from tests.oidc_fakes import FakeCognito, FakeIssuer`):
```python
@pytest.fixture
def issuer(settings: Settings) -> FakeIssuer:
    return FakeIssuer(settings.cognito_issuer, settings.cognito_client_id)


@pytest.fixture
def cognito(issuer: FakeIssuer, settings: Settings) -> FakeCognito:
    return FakeCognito(issuer, settings.cognito_domain)


@pytest.fixture
def idp() -> FakeIdentityProvider:
    return FakeIdentityProvider()


@pytest.fixture
def app(settings: Settings, idp: FakeIdentityProvider, cognito: FakeCognito) -> FastAPI:
    return create_app(settings, idp=idp, http_transport=cognito.transport())
```

- [ ] **Step 2: Write the failing tests**

`backend/tests/integration/test_deps.py`:
```python
import uuid
from collections.abc import AsyncIterator

import pytest
from asgi_lifespan import LifespanManager
from fastapi import APIRouter, Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.deps import Ctx, require
from tests.auth_helpers import make_session
from tests.factories import create_agency, create_membership, create_user
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration

probe = APIRouter()


@probe.get("/probe/view")
async def view(ctx: Ctx = Depends(require("staff.view"))) -> dict[str, str]:
    return {"agency_id": str(ctx.agency_id), "role": ctx.role_key}


@probe.post("/probe/invite")
async def invite(ctx: Ctx = Depends(require("staff.invite"))) -> dict[str, str]:
    return {"ok": "yes"}


@pytest.fixture
async def c(app: FastAPI) -> AsyncIterator[AsyncClient]:
    app.include_router(probe)
    async with LifespanManager(app) as m:
        async with AsyncClient(transport=ASGITransport(app=m.app), base_url="http://test") as client:
            yield client


@pytest.fixture
async def admin(migrator_engine: AsyncEngine) -> dict[str, object]:
    agency = await create_agency(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    m = await create_membership(migrator_engine, agency, user, "agency_admin")
    return {"agency": agency, "user": user, "sub": sub, "membership": m}


async def test_no_cookie_is_401(c: AsyncClient) -> None:
    r = await c.get("/probe/view")
    assert r.status_code == 401 and r.json()["type"] == "session-expired"


async def test_unknown_cookie_is_401(c: AsyncClient) -> None:
    c.cookies.set("session", "nope")
    assert (await c.get("/probe/view")).status_code == 401


async def test_valid_session_reaches_endpoint(c: AsyncClient, app: FastAPI, admin: dict[str, object]) -> None:
    sid, _ = await make_session(app, user_id=admin["user"], sub=admin["sub"], membership_id=admin["membership"])  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    r = await c.get("/probe/view")
    assert r.status_code == 200
    assert r.json() == {"agency_id": str(admin["agency"]), "role": "agency_admin"}


async def test_unsafe_method_needs_csrf(c: AsyncClient, app: FastAPI, admin: dict[str, object]) -> None:
    sid, csrf = await make_session(app, user_id=admin["user"], sub=admin["sub"], membership_id=admin["membership"])  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    r = await c.post("/probe/invite")
    assert r.status_code == 403 and r.json()["type"] == "csrf-failed"
    r = await c.post("/probe/invite", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200


async def test_missing_permission_is_403_and_audited(
    c: AsyncClient, app: FastAPI, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    sub = f"sub-{uuid.uuid4()}"
    user = await create_user(migrator_engine, sub=sub)
    m = await create_membership(migrator_engine, agency, user, "tenant")
    sid, _ = await make_session(app, user_id=user, sub=sub, membership_id=m)
    c.cookies.set("session", sid)
    r = await c.get("/probe/view")
    assert r.status_code == 403 and r.json()["type"] == "forbidden"
    async with migrator_engine.connect() as conn:
        outcome = (await conn.execute(
            text("SELECT outcome FROM audit_log WHERE actor_user_id = :u AND action = 'permission.staff.view'"),
            {"u": user},
        )).scalar_one()
    assert outcome == "denied"


async def test_removed_membership_is_403_on_next_request(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], migrator_engine: AsyncEngine
) -> None:
    sid, _ = await make_session(app, user_id=admin["user"], sub=admin["sub"], membership_id=admin["membership"])  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    assert (await c.get("/probe/view")).status_code == 200
    async with migrator_engine.begin() as conn:
        await conn.execute(text("UPDATE memberships SET status = 'removed' WHERE id = :m"), {"m": admin["membership"]})
    assert (await c.get("/probe/view")).status_code == 403


async def test_mfa_setup_only_session_is_blocked(c: AsyncClient, app: FastAPI, admin: dict[str, object]) -> None:
    sid, _ = await make_session(app, user_id=admin["user"], sub=admin["sub"], membership_id=admin["membership"], mfa_setup_only=True)  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    r = await c.get("/probe/view")
    assert r.status_code == 403 and r.json()["type"] == "mfa-setup-required"


async def test_expiring_access_token_is_refreshed(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], cognito: FakeCognito
) -> None:
    cognito.register_refresh("rt-1", str(admin["sub"]))
    sid, _ = await make_session(app, user_id=admin["user"], sub=admin["sub"], membership_id=admin["membership"], refresh_token="rt-1", expires_in=30)  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    assert (await c.get("/probe/view")).status_code == 200
    assert cognito.token_calls == 1
    data = await app.state.session_store.get(sid)
    assert data.access_token != "at"


async def test_failed_refresh_ends_session(
    c: AsyncClient, app: FastAPI, admin: dict[str, object], cognito: FakeCognito
) -> None:
    cognito.fail_refresh = True
    sid, _ = await make_session(app, user_id=admin["user"], sub=admin["sub"], membership_id=admin["membership"], expires_in=0)  # type: ignore[arg-type]
    c.cookies.set("session", sid)
    assert (await c.get("/probe/view")).status_code == 401
    assert await app.state.session_store.get(sid) is None


async def test_bearer_token_with_membership_header(
    c: AsyncClient, admin: dict[str, object], issuer: FakeIssuer
) -> None:
    token = issuer.access_token(str(admin["sub"]))
    headers = {"Authorization": f"Bearer {token}", "X-Membership-Id": str(admin["membership"])}
    assert (await c.get("/probe/view", headers=headers)).status_code == 200
    # Bearer requests do not need CSRF.
    assert (await c.post("/probe/invite", headers=headers)).status_code == 200


async def test_bearer_token_rejected_when_invalid(c: AsyncClient, issuer: FakeIssuer) -> None:
    token = issuer.access_token("s", token_use="id")
    r = await c.get("/probe/view", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/integration/test_deps.py -q`
Expected: FAIL - `ModuleNotFoundError: No module named 'app.auth.deps'` (and `create_app()` does not accept `idp`).

- [ ] **Step 4: Implement**

Add to `backend/app/access/repository.py`:
```python
async def get_user_by_sub(session: AsyncSession, sub: str) -> UserRow | None:
    row = (
        await session.execute(
            text("SELECT id, cognito_sub, email, full_name FROM users WHERE cognito_sub = :s"),
            {"s": sub},
        )
    ).one_or_none()
    return UserRow(*row) if row else None
```

`backend/app/auth/deps.py`:
```python
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import repository as repo
from app.access.service import audit, load_active_membership
from app.auth.oidc import InvalidToken, OidcClient, OidcError
from app.auth.sessions import SessionData, SessionStore
from app.core.db import get_db, set_db_scope
from app.core.errors import CsrfFailed, Forbidden, MfaSetupRequired, Unauthorized
from app.core.request_context import get_request_info

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
MEMBERSHIP_HEADER = "X-Membership-Id"
CSRF_HEADER = "X-CSRF-Token"
REFRESH_MARGIN_SECONDS = 60


@dataclass
class AuthState:
    user_id: UUID
    cognito_sub: str
    access_token: str
    session_id: str | None
    session: SessionData | None
    membership_id: UUID | None
    mfa_setup_only: bool


@dataclass
class Ctx:
    user_id: UUID
    agency_id: UUID
    agency_name: str
    membership_id: UUID
    role_key: str
    permissions: frozenset[str]
    db: AsyncSession
    auth: AuthState

    def has(self, permission: str) -> bool:
        return permission in self.permissions


def get_store(request: Request) -> SessionStore:
    store: SessionStore = request.app.state.session_store
    return store


def _parse_uuid(value: str | None) -> UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


async def _bearer_auth(request: Request, token: str, db: AsyncSession) -> AuthState:
    oidc: OidcClient = request.app.state.oidc
    try:
        claims = await oidc.validate_access_token(token)
    except InvalidToken as exc:
        raise Unauthorized() from exc
    user = await repo.get_user_by_sub(db, str(claims["sub"]))
    if user is None:
        raise Forbidden("no account for this identity")
    return AuthState(
        user_id=user.id, cognito_sub=user.cognito_sub, access_token=token, session_id=None,
        session=None, membership_id=_parse_uuid(request.headers.get(MEMBERSHIP_HEADER)),
        mfa_setup_only=False,
    )


async def _cookie_auth(request: Request, store: SessionStore) -> AuthState:
    settings = request.app.state.settings
    session_id = request.cookies.get(settings.cookie_name)
    if not session_id:
        raise Unauthorized()
    data = await store.get(session_id)
    if data is None:
        raise Unauthorized()
    if request.method in UNSAFE_METHODS and not secrets.compare_digest(
        request.headers.get(CSRF_HEADER, ""), data.csrf_token
    ):
        raise CsrfFailed()
    if data.access_expires_at - REFRESH_MARGIN_SECONDS <= time.time():
        oidc: OidcClient = request.app.state.oidc
        try:
            tokens = await oidc.refresh(data.refresh_token)
        except OidcError as exc:
            await store.delete(session_id)
            raise Unauthorized() from exc
        data.access_token = tokens.access_token
        data.access_expires_at = time.time() + tokens.expires_in
    await store.save(session_id, data)
    return AuthState(
        user_id=UUID(data.user_id), cognito_sub=data.cognito_sub, access_token=data.access_token,
        session_id=session_id, session=data,
        membership_id=_parse_uuid(data.active_membership_id), mfa_setup_only=data.mfa_setup_only,
    )


async def current_auth(
    request: Request,
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> AuthState:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return await _bearer_auth(request, header[7:].strip(), db)
    return await _cookie_auth(request, store)


async def get_ctx(
    auth: AuthState = Depends(current_auth), db: AsyncSession = Depends(get_db)
) -> Ctx:
    if auth.mfa_setup_only:
        raise MfaSetupRequired()
    if auth.membership_id is None:
        raise Forbidden("no active membership selected")
    active = await load_active_membership(db, user_id=auth.user_id, membership_id=auth.membership_id)
    if active is None:
        raise Forbidden("membership is not active")
    await set_db_scope(db, agency_id=active.agency_id, user_id=auth.user_id)
    info = get_request_info()
    if info is not None:
        info.user_id = str(auth.user_id)
        info.agency_id = str(active.agency_id)
    return Ctx(
        user_id=auth.user_id, agency_id=active.agency_id, agency_name=active.agency_name,
        membership_id=active.membership_id, role_key=active.role_key,
        permissions=active.permissions, db=db, auth=auth,
    )


def require(permission: str) -> Callable[..., Awaitable[Ctx]]:
    async def dependency(ctx: Ctx = Depends(get_ctx)) -> Ctx:
        if permission not in ctx.permissions:
            await audit(
                ctx.db, agency_id=ctx.agency_id, actor_user_id=ctx.user_id,
                action=f"permission.{permission}", outcome="denied",
                target_type="permission", target_id=permission,
            )
            await ctx.db.commit()
            raise Forbidden()
        return ctx

    return dependency
```

`backend/app/main.py` (full replacement):
```python
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.auth.idp import CognitoIdentityProvider, IdentityProvider
from app.auth.oidc import OidcClient
from app.auth.sessions import SessionStore
from app.core.config import Settings, get_settings
from app.core.db import build_engine, build_sessionmaker
from app.core.errors import register_error_handlers
from app.core.health import health_router
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.redis import build_redis


def create_app(
    settings: Settings | None = None,
    *,
    idp: IdentityProvider | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = build_engine(settings.database_url, settings)
        app.state.sessionmaker = build_sessionmaker(app.state.engine)
        app.state.redis = build_redis(settings.redis_url)
        app.state.http = httpx.AsyncClient(transport=http_transport)
        app.state.oidc = OidcClient(settings, app.state.http)
        app.state.session_store = SessionStore(
            app.state.redis, settings.session_idle_seconds, settings.session_absolute_seconds
        )
        app.state.idp = idp or CognitoIdentityProvider(settings)
        try:
            yield
        finally:
            await app.state.http.aclose()
            await app.state.redis.aclose()
            await app.state.engine.dispose()

    app = FastAPI(
        title="Property Platform API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)
    app.include_router(health_router)
    return app
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest -q`
Expected: all tests pass (unit + integration), including the 11 in `test_deps.py`.

- [ ] **Step 6: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): request context with permission checks, CSRF and bearer support"
```

---

### Task B11: Auth routes - login, callback (with MFA rule), me, switch membership, logout

**Depends on:** B10. **Parallel group:** wave 8.

**Files:**
- Create: `backend/app/auth/schemas.py`, `backend/app/auth/service.py`, `backend/app/auth/router.py`, `backend/tests/integration/test_auth_routes.py`
- Modify: `backend/tests/auth_helpers.py` (add `login_as`), `backend/app/main.py` (include the auth router)

**Interfaces:**
- Consumes: everything from B10; `complete_login`, `load_active_membership`, `audit` (B8); `IdentityProvider.totp_enabled` (B9).
- Produces:
  - Endpoints: `GET /api/v1/auth/login` (302 to Cognito), `GET /api/v1/auth/callback` (302 to `{app_base_url}/`, `{app_base_url}/mfa-setup`, or `{app_base_url}/?login_error=<cancelled|expired|failed|no_access>`), `GET /api/v1/auth/me` -> `MeOut`, `POST /api/v1/auth/switch-membership` (body `SwitchMembershipIn`) -> 204, `POST /api/v1/auth/logout` -> `LogoutOut`.
  - Schemas (`app.auth.schemas`): `UserOut(id: UUID, email: str, full_name: str)`, `MembershipOut(id: UUID, agency_id: UUID, agency_name: str, role: str)`, `MeOut(user: UserOut, memberships: list[MembershipOut], active_membership_id: UUID | None, permissions: list[str], csrf_token: str | None, mfa_setup_required: bool)`, `SwitchMembershipIn(membership_id: UUID)`, `LogoutOut(logout_url: str)`.
  - `app.auth.service`: `ELEVATED_ROLES = frozenset({"agency_admin", "agency_staff"})`, `LoginOutcome(user_id: UUID, membership: MembershipRow | None, mfa_setup_only: bool)`, `async finish_login(db, idp, *, id_claims: dict[str, Any], access_token: str) -> LoginOutcome`.
  - `tests.auth_helpers.login_as(client, cognito, *, sub, email, name="Test User") -> httpx.Response` (the callback response; the client keeps the cookie) and `async me(client) -> dict` (GET /me JSON).
  - Audit actions: `auth.login` (allowed/denied), `auth.switch_membership`, `auth.logout`.

- [ ] **Step 1: Add the login helper**

Append to `backend/tests/auth_helpers.py` (add imports `from typing import Any`, `from urllib.parse import parse_qs, urlparse`, `from httpx import AsyncClient, Response`, `from tests.oidc_fakes import FakeCognito`):
```python
async def login_as(
    client: AsyncClient, cognito: FakeCognito, *, sub: str, email: str, name: str = "Test User"
) -> Response:
    r = await client.get("/api/v1/auth/login")
    assert r.status_code == 302, r.text
    q = parse_qs(urlparse(r.headers["location"]).query)
    code = cognito.authorize(nonce=q["nonce"][0], sub=sub, email=email, name=name)
    return await client.get("/api/v1/auth/callback", params={"code": code, "state": q["state"][0]})


async def me(client: AsyncClient) -> dict[str, Any]:
    r = await client.get("/api/v1/auth/me")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body
```

- [ ] **Step 2: Write the failing tests**

`backend/tests/integration/test_auth_routes.py`:
```python
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as, me
from tests.factories import create_agency, create_membership, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration


def _ids() -> tuple[str, str]:
    return f"sub-{uuid.uuid4()}", f"u-{uuid.uuid4().hex[:10]}@example.test"


async def test_login_redirects_to_cognito_with_pkce(client: AsyncClient) -> None:
    r = await client.get("/api/v1/auth/login")
    assert r.status_code == 302
    loc = urlparse(r.headers["location"])
    q = parse_qs(loc.query)
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == "https://auth.test/oauth2/authorize"
    assert q["code_challenge_method"] == ["S256"] and q["state"] and q["nonce"]


async def test_invited_landlord_logs_in_and_membership_activates(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine, "Prime Test")
    user = await create_user(migrator_engine, sub=sub, email=email, full_name="")
    await create_membership(migrator_engine, agency, user, "landlord", status="pending")

    r = await login_as(client, cognito, sub=sub, email=email, name="James Anderson")
    assert r.status_code == 302 and r.headers["location"] == "http://test/"
    assert "session=" in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]

    body = await me(client)
    assert body["user"]["full_name"] == "James Anderson"
    assert [m["role"] for m in body["memberships"]] == ["landlord"]
    assert body["permissions"] == ["profile.view"]
    assert body["csrf_token"] and body["mfa_setup_required"] is False


async def test_state_cannot_be_reused(client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    await create_membership(migrator_engine, agency, await create_user(migrator_engine, sub=sub, email=email), "tenant")
    r = await client.get("/api/v1/auth/login")
    q = parse_qs(urlparse(r.headers["location"]).query)
    code = cognito.authorize(nonce=q["nonce"][0], sub=sub, email=email)
    await client.get("/api/v1/auth/callback", params={"code": code, "state": q["state"][0]})
    code2 = cognito.authorize(nonce=q["nonce"][0], sub=sub, email=email)
    r2 = await client.get("/api/v1/auth/callback", params={"code": code2, "state": q["state"][0]})
    assert r2.headers["location"] == "http://test/?login_error=expired"


async def test_user_without_membership_is_refused_and_audited(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.headers["location"] == "http://test/?login_error=no_access"
    assert "set-cookie" not in r.headers
    async with migrator_engine.connect() as conn:
        outcome = (await conn.execute(text(
            "SELECT a.outcome FROM audit_log a JOIN users u ON u.id = a.actor_user_id "
            "WHERE u.cognito_sub = :s AND a.action = 'auth.login'"), {"s": sub})).scalar_one()
    assert outcome == "denied"


async def test_staff_without_totp_gets_mfa_setup_session(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    await create_membership(migrator_engine, agency, await create_user(migrator_engine, sub=sub, email=email), "agency_staff")
    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.headers["location"] == "http://test/mfa-setup"
    body = await me(client)
    assert body["mfa_setup_required"] is True and body["permissions"] == []


async def test_admin_with_totp_gets_full_session(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    idp.totp_subs.add(sub)
    agency = await create_agency(migrator_engine)
    await create_membership(migrator_engine, agency, await create_user(migrator_engine, sub=sub, email=email), "agency_admin")
    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.headers["location"] == "http://test/"
    assert "staff.invite" in (await me(client))["permissions"]


async def test_switch_membership(client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine) -> None:
    sub, email = _ids()
    a1, a2 = await create_agency(migrator_engine, "A One"), await create_agency(migrator_engine, "B Two")
    user = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, a1, user, "landlord")
    tenant_m = await create_membership(migrator_engine, a2, user, "tenant")
    other = await create_membership(migrator_engine, a2, await create_user(migrator_engine), "tenant")
    await login_as(client, cognito, sub=sub, email=email)
    body = await me(client)
    csrf = {"X-CSRF-Token": body["csrf_token"]}
    assert len(body["memberships"]) == 2

    r = await client.post("/api/v1/auth/switch-membership", json={"membership_id": str(tenant_m)}, headers=csrf)
    assert r.status_code == 204
    assert (await me(client))["active_membership_id"] == str(tenant_m)

    r = await client.post("/api/v1/auth/switch-membership", json={"membership_id": str(other)}, headers=csrf)
    assert r.status_code == 403


async def test_logout_ends_session(client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    await create_membership(migrator_engine, agency, await create_user(migrator_engine, sub=sub, email=email), "tenant")
    await login_as(client, cognito, sub=sub, email=email)
    csrf = (await me(client))["csrf_token"]
    r = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    assert r.json()["logout_url"].startswith("https://auth.test/logout?")
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_login_rotates_existing_session(client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    await create_membership(migrator_engine, agency, await create_user(migrator_engine, sub=sub, email=email), "tenant")
    await login_as(client, cognito, sub=sub, email=email)
    first = client.cookies.get("session")
    await login_as(client, cognito, sub=sub, email=email)
    second = client.cookies.get("session")
    assert first and second and first != second
    client.cookies.set("session", first)
    assert (await client.get("/api/v1/auth/me")).status_code == 401
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/integration/test_auth_routes.py -q`
Expected: FAIL - `/api/v1/auth/login` returns 404.

- [ ] **Step 4: Implement schemas and service**

`backend/app/auth/schemas.py`:
```python
from uuid import UUID

from pydantic import BaseModel


class UserOut(BaseModel):
    id: UUID
    email: str
    full_name: str


class MembershipOut(BaseModel):
    id: UUID
    agency_id: UUID
    agency_name: str
    role: str


class MeOut(BaseModel):
    user: UserOut
    memberships: list[MembershipOut]
    active_membership_id: UUID | None
    permissions: list[str]
    csrf_token: str | None
    mfa_setup_required: bool


class SwitchMembershipIn(BaseModel):
    membership_id: UUID


class LogoutOut(BaseModel):
    logout_url: str
```

`backend/app/auth/service.py`:
```python
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.access.repository import MembershipRow
from app.access.service import audit, complete_login
from app.auth.idp import IdentityProvider
from app.core.db import set_db_scope

ELEVATED_ROLES = frozenset({"agency_admin", "agency_staff"})


@dataclass(frozen=True)
class LoginOutcome:
    user_id: UUID
    membership: MembershipRow | None
    mfa_setup_only: bool


async def finish_login(
    db: AsyncSession, idp: IdentityProvider, *, id_claims: dict[str, Any], access_token: str
) -> LoginOutcome:
    result = await complete_login(
        db,
        sub=str(id_claims["sub"]),
        email=str(id_claims["email"]),
        full_name=str(id_claims.get("name", "")),
    )
    if not result.memberships:
        await audit(
            db, agency_id=None, actor_user_id=result.user.id, action="auth.login",
            outcome="denied", metadata={"reason": "no_membership"},
        )
        return LoginOutcome(result.user.id, None, False)
    chosen = result.memberships[0]
    needs_mfa = any(m.role_key in ELEVATED_ROLES for m in result.memberships)
    mfa_setup_only = needs_mfa and not await idp.totp_enabled(access_token)
    await set_db_scope(db, agency_id=chosen.agency_id)
    await audit(
        db, agency_id=chosen.agency_id, actor_user_id=result.user.id, action="auth.login",
        outcome="allowed", metadata={"mfa_setup_only": mfa_setup_only},
    )
    return LoginOutcome(result.user.id, chosen, mfa_setup_only)
```

- [ ] **Step 5: Implement the router**

`backend/app/auth/router.py`:
```python
import logging
import secrets
import time

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import repository as repo
from app.access.models import MembershipStatus
from app.access.service import audit, load_active_membership
from app.auth.deps import AuthState, current_auth, get_store
from app.auth.oidc import InvalidToken, OidcClient, OidcError, new_pkce
from app.auth.schemas import LogoutOut, MembershipOut, MeOut, SwitchMembershipIn, UserOut
from app.auth.service import finish_login
from app.auth.sessions import SessionData, SessionStore
from app.core.config import Settings
from app.core.db import get_db, set_db_scope
from app.core.errors import BadRequest, Forbidden, Unauthorized

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _oidc(request: Request) -> OidcClient:
    oidc: OidcClient = request.app.state.oidc
    return oidc


def _app_redirect(settings: Settings, path: str = "/") -> RedirectResponse:
    return RedirectResponse(f"{settings.app_base_url}{path}", status_code=302)


@router.get("/login", response_class=RedirectResponse, status_code=302)
async def login(request: Request, store: SessionStore = Depends(get_store)) -> RedirectResponse:
    pkce = new_pkce()
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    await store.put_oauth_state(state, pkce.verifier, nonce)
    return RedirectResponse(_oidc(request).authorize_url(state, pkce.challenge, nonce), 302)


@router.get("/callback", response_class=RedirectResponse, status_code=302)
async def callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    settings, oidc = _settings(request), _oidc(request)
    if error or not code or not state:
        return _app_redirect(settings, "/?login_error=cancelled")
    popped = await store.pop_oauth_state(state)
    if popped is None:
        return _app_redirect(settings, "/?login_error=expired")
    verifier, nonce = popped
    try:
        tokens = await oidc.exchange_code(code, verifier)
        id_claims = await oidc.validate_id_token(tokens.id_token or "", nonce)
        await oidc.validate_access_token(tokens.access_token)
    except (OidcError, InvalidToken) as exc:
        log.warning("login failed", extra={"fields": {"reason": type(exc).__name__}})
        return _app_redirect(settings, "/?login_error=failed")

    outcome = await finish_login(
        db, request.app.state.idp, id_claims=id_claims, access_token=tokens.access_token
    )
    await db.commit()
    if outcome.membership is None:
        return _app_redirect(settings, "/?login_error=no_access")

    old = request.cookies.get(settings.cookie_name)
    if old:
        await store.delete(old)  # rotate: never reuse a pre-login session id
    now = time.time()
    session_id = await store.create(
        SessionData(
            user_id=str(outcome.user_id), cognito_sub=str(id_claims["sub"]),
            access_token=tokens.access_token, refresh_token=tokens.refresh_token or "",
            access_expires_at=now + tokens.expires_in, csrf_token=secrets.token_urlsafe(32),
            created_at=now, last_seen=now, active_membership_id=str(outcome.membership.id),
            mfa_setup_only=outcome.mfa_setup_only,
        )
    )
    response = _app_redirect(settings, "/mfa-setup" if outcome.mfa_setup_only else "/")
    response.set_cookie(
        settings.cookie_name, session_id, max_age=settings.session_absolute_seconds,
        httponly=True, secure=settings.cookie_secure, samesite="lax", path="/",
    )
    return response


@router.get("/me", response_model=MeOut)
async def me(auth: AuthState = Depends(current_auth), db: AsyncSession = Depends(get_db)) -> MeOut:
    user = await repo.get_user(db, auth.user_id)
    if user is None:
        raise Unauthorized()
    await set_db_scope(db, user_id=auth.user_id)
    memberships = [
        m for m in await repo.list_user_memberships(db, auth.user_id)
        if m.status == MembershipStatus.active
    ]
    permissions: list[str] = []
    if auth.membership_id and not auth.mfa_setup_only:
        active = await load_active_membership(db, user_id=auth.user_id, membership_id=auth.membership_id)
        permissions = sorted(active.permissions) if active else []
    return MeOut(
        user=UserOut(id=user.id, email=user.email, full_name=user.full_name),
        memberships=[
            MembershipOut(id=m.id, agency_id=m.agency_id, agency_name=m.agency_name, role=m.role_key)
            for m in memberships
        ],
        active_membership_id=auth.membership_id,
        permissions=permissions,
        csrf_token=auth.session.csrf_token if auth.session else None,
        mfa_setup_required=auth.mfa_setup_only,
    )


@router.post("/switch-membership", status_code=204, response_class=Response)
async def switch_membership(
    body: SwitchMembershipIn,
    auth: AuthState = Depends(current_auth),
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> Response:
    if auth.session is None or auth.session_id is None:
        raise BadRequest("bearer clients select a membership with the X-Membership-Id header")
    active = await load_active_membership(db, user_id=auth.user_id, membership_id=body.membership_id)
    if active is None:
        raise Forbidden("membership is not available")
    auth.session.active_membership_id = str(active.membership_id)
    await store.save(auth.session_id, auth.session)
    await set_db_scope(db, agency_id=active.agency_id)
    await audit(
        db, agency_id=active.agency_id, actor_user_id=auth.user_id,
        action="auth.switch_membership", outcome="allowed",
        target_type="membership", target_id=str(active.membership_id),
    )
    await db.commit()
    return Response(status_code=204)


@router.post("/logout", response_model=LogoutOut)
async def logout(
    request: Request,
    response: Response,
    auth: AuthState = Depends(current_auth),
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> LogoutOut:
    agency_id = None
    if auth.membership_id:
        active = await load_active_membership(db, user_id=auth.user_id, membership_id=auth.membership_id)
        agency_id = active.agency_id if active else None
    if agency_id:
        await set_db_scope(db, agency_id=agency_id)
    await audit(db, agency_id=agency_id, actor_user_id=auth.user_id, action="auth.logout", outcome="allowed")
    await db.commit()
    if auth.session_id:
        await store.delete(auth.session_id)
    settings = _settings(request)
    response.delete_cookie(settings.cookie_name, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax")
    return LogoutOut(logout_url=_oidc(request).logout_url())
```
In `backend/app/main.py` add the import `from app.auth.router import router as auth_router` and, after `app.include_router(health_router)`, add `app.include_router(auth_router)`.

- [ ] **Step 6: Run tests to verify they pass**

Run: `uv run pytest -q`
Expected: all pass, including 9 tests in `test_auth_routes.py`.

- [ ] **Step 7: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): auth routes with PKCE login, MFA rule, me, switch and logout"
```

---

### Task B12: MFA (TOTP) setup and verify endpoints

**Depends on:** B11. **Parallel group:** wave 9.

**Files:**
- Modify: `backend/app/auth/schemas.py` (add MFA schemas), `backend/app/auth/router.py` (add two endpoints)
- Create: `backend/tests/integration/test_mfa.py`

**Interfaces:**
- Consumes: `current_auth`, `AuthState` (B10); `IdentityProvider.start_totp/verify_totp` (B9); `login_as`, `me` (B11).
- Produces:
  - `POST /api/v1/auth/mfa/setup` -> `MfaSetupOut(secret: str, otpauth_uri: str)`; allowed for restricted MFA-setup sessions and full sessions.
  - `POST /api/v1/auth/mfa/verify` (body `MfaVerifyIn(code: str)`, exactly 6 digits) -> `MfaVerifyOut(relogin_required: bool)`. Wrong code -> 400 `bad-request`. If the session was MFA-setup-only, the session is deleted and the cookie cleared (`relogin_required=true`); otherwise the session continues.
  - Audit action `auth.mfa_enabled`.
  - `OTP_ISSUER = "Property Platform"` (label shown in authenticator apps).

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_mfa.py`:
```python
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_as, me
from tests.factories import create_agency, create_membership, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration


async def _user(engine: AsyncEngine, role: str) -> tuple[str, str]:
    sub, email = f"sub-{uuid.uuid4()}", f"m-{uuid.uuid4().hex[:8]}@example.test"
    agency = await create_agency(engine)
    await create_membership(engine, agency, await create_user(engine, sub=sub, email=email), role)
    return sub, email


async def test_staff_enrols_totp_then_relogs_with_full_session(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    sub, email = await _user(migrator_engine, "agency_staff")
    await login_as(client, cognito, sub=sub, email=email)
    csrf = {"X-CSRF-Token": (await me(client))["csrf_token"]}

    r = await client.post("/api/v1/auth/mfa/setup", headers=csrf)
    assert r.status_code == 200
    body = r.json()
    assert body["secret"] == "JBSWY3DPEHPK3PXP"
    assert body["otpauth_uri"].startswith("otpauth://totp/Property%20Platform:")
    assert "secret=JBSWY3DPEHPK3PXP" in body["otpauth_uri"]

    bad = await client.post("/api/v1/auth/mfa/verify", json={"code": "000000"}, headers=csrf)
    assert bad.status_code == 400

    ok = await client.post("/api/v1/auth/mfa/verify", json={"code": "123456"}, headers=csrf)
    assert ok.status_code == 200 and ok.json() == {"relogin_required": True}
    assert (await client.get("/api/v1/auth/me")).status_code == 401

    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.headers["location"] == "http://test/"
    assert (await me(client))["mfa_setup_required"] is False


async def test_landlord_can_opt_in_without_relogin(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = await _user(migrator_engine, "landlord")
    await login_as(client, cognito, sub=sub, email=email)
    csrf = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    await client.post("/api/v1/auth/mfa/setup", headers=csrf)
    ok = await client.post("/api/v1/auth/mfa/verify", json={"code": "123456"}, headers=csrf)
    assert ok.json() == {"relogin_required": False}
    assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_code_must_be_six_digits(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = await _user(migrator_engine, "tenant")
    await login_as(client, cognito, sub=sub, email=email)
    csrf = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    r = await client.post("/api/v1/auth/mfa/verify", json={"code": "12ab"}, headers=csrf)
    assert r.status_code == 422
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/integration/test_mfa.py -q`
Expected: FAIL - `/api/v1/auth/mfa/setup` returns 404.

- [ ] **Step 3: Implement**

Append to `backend/app/auth/schemas.py` (add `from pydantic import Field` to the imports):
```python
class MfaSetupOut(BaseModel):
    secret: str
    otpauth_uri: str


class MfaVerifyIn(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


class MfaVerifyOut(BaseModel):
    relogin_required: bool
```

Append to `backend/app/auth/router.py` (add `from urllib.parse import quote` and the three schemas to the imports):
```python
OTP_ISSUER = "Property Platform"


@router.post("/mfa/setup", response_model=MfaSetupOut)
async def mfa_setup(
    request: Request, auth: AuthState = Depends(current_auth), db: AsyncSession = Depends(get_db)
) -> MfaSetupOut:
    user = await repo.get_user(db, auth.user_id)
    if user is None:
        raise Unauthorized()
    secret = await request.app.state.idp.start_totp(auth.access_token)
    label = quote(f"{OTP_ISSUER}:{user.email}", safe=":@")
    uri = f"otpauth://totp/{label}?secret={secret}&issuer={quote(OTP_ISSUER)}"
    return MfaSetupOut(secret=secret, otpauth_uri=uri)


@router.post("/mfa/verify", response_model=MfaVerifyOut)
async def mfa_verify(
    request: Request,
    response: Response,
    body: MfaVerifyIn,
    auth: AuthState = Depends(current_auth),
    store: SessionStore = Depends(get_store),
    db: AsyncSession = Depends(get_db),
) -> MfaVerifyOut:
    if not await request.app.state.idp.verify_totp(auth.access_token, body.code):
        raise BadRequest("that code did not match; try the next one")
    agency_id = None
    if auth.membership_id:
        active = await load_active_membership(db, user_id=auth.user_id, membership_id=auth.membership_id)
        agency_id = active.agency_id if active else None
    if agency_id:
        await set_db_scope(db, agency_id=agency_id)
    await audit(db, agency_id=agency_id, actor_user_id=auth.user_id, action="auth.mfa_enabled", outcome="allowed")
    await db.commit()
    if auth.mfa_setup_only and auth.session_id:
        await store.delete(auth.session_id)
        settings = _settings(request)
        response.delete_cookie(settings.cookie_name, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax")
        return MfaVerifyOut(relogin_required=True)
    return MfaVerifyOut(relogin_required=False)
```
- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/integration/test_mfa.py -q`
Expected: 3 passed.

- [ ] **Step 5: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): TOTP enrolment endpoints with forced re-login for setup sessions"
```

---

### Task B13: Members and audit API (list, invite, resend, remove)

**Depends on:** B11. **Parallel group:** wave 9.

**Files:**
- Create: `backend/app/access/schemas.py`, `backend/app/access/router.py`, `backend/tests/integration/test_members_api.py`
- Modify: `backend/app/access/service.py` (add member operations), `backend/tests/auth_helpers.py` (add `login_with_role`), `backend/app/main.py` (include the access router)

**Interfaces:**
- Consumes: `require`, `Ctx` (B10); repository functions (B8); `IdentityProvider.create_user/resend_invite` (B9); pagination helpers (B8); `login_as`, `me` (B11).
- Produces:
  - Endpoints: `GET /api/v1/members?limit=&cursor=` (`staff.view`) -> `Page[MemberOut]`; `POST /api/v1/members/invite` (`staff.invite`, body `InviteIn`) -> 201 `MemberOut`; `POST /api/v1/members/{membership_id}/resend-invite` (`staff.invite`) -> 204; `DELETE /api/v1/members/{membership_id}` (`staff.remove`) -> 204; `GET /api/v1/audit?limit=&cursor=` (`audit.view`) -> `Page[AuditOut]`.
  - Schemas: `InviteIn(email: EmailStr, full_name: str (1-200 chars), role: Literal["agency_admin","agency_staff","landlord","tenant"])`, `MemberOut(membership_id: UUID, user_id: UUID, email: str, full_name: str, role: str, status: str, created_at: datetime)`, `AuditOut(id: int, actor_user_id: UUID | None, action: str, target_type: str | None, target_id: str | None, outcome: str, created_at: datetime)`.
  - Service: `async invite_member(ctx: Ctx, idp, *, email, full_name, role_key) -> repo.MemberRow`, `async resend_invite(ctx, idp, membership_id) -> None` (404 if not in agency; 409 unless `pending`), `async remove_member(ctx, membership_id) -> None` (404 if not in agency; 409 when removing the last active `agency_admin`). A membership id from another agency - **including the caller's own membership in another agency** - is always 404.
  - Audit actions: `member.invite`, `member.resend_invite`, `member.remove`.
  - `tests.auth_helpers.login_with_role(client, cognito, idp, engine, role: str, agency_id: UUID | None = None) -> dict[str, Any]` with keys `agency`, `user`, `membership`, `sub`, `email`, `csrf` (sets TOTP for elevated roles so the session is full).

- [ ] **Step 1: Add the role login helper**

Append to `backend/tests/auth_helpers.py` (add imports `import uuid`, `from sqlalchemy.ext.asyncio import AsyncEngine`, `from tests.factories import create_agency, create_membership, create_user`, `from tests.fakes import FakeIdentityProvider`):
```python
async def login_with_role(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    role: str,
    agency_id: UUID | None = None,
) -> dict[str, Any]:
    sub, email = f"sub-{uuid.uuid4()}", f"{role}-{uuid.uuid4().hex[:8]}@example.test"
    agency = agency_id or await create_agency(engine)
    user = await create_user(engine, sub=sub, email=email)
    membership = await create_membership(engine, agency, user, role)
    if role in ("agency_admin", "agency_staff"):
        idp.totp_subs.add(sub)
    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.status_code == 302, r.text
    csrf = (await me(client))["csrf_token"]
    return {"agency": agency, "user": user, "membership": membership, "sub": sub, "email": email, "csrf": csrf}
```

- [ ] **Step 2: Write the failing tests**

`backend/tests/integration/test_members_api.py`:
```python
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import create_membership, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration


async def test_admin_invites_lists_resends_and_removes(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    h = {"X-CSRF-Token": admin["csrf"]}

    r = await client.post("/api/v1/members/invite", headers=h,
                          json={"email": "New.Landlord@Example.test", "full_name": "New Landlord", "role": "landlord"})
    assert r.status_code == 201, r.text
    invited = r.json()
    assert invited["status"] == "pending" and invited["role"] == "landlord"
    assert invited["email"] == "new.landlord@example.test"
    assert "new.landlord@example.test" in idp.users

    again = await client.post("/api/v1/members/invite", headers=h,
                              json={"email": "new.landlord@example.test", "full_name": "New Landlord", "role": "landlord"})
    assert again.status_code == 201 and again.json()["membership_id"] == invited["membership_id"]

    listed = (await client.get("/api/v1/members")).json()
    assert {m["membership_id"] for m in listed["items"]} >= {invited["membership_id"]}

    r = await client.post(f"/api/v1/members/{invited['membership_id']}/resend-invite", headers=h)
    assert r.status_code == 204 and idp.invites_resent == ["new.landlord@example.test"]

    r = await client.delete(f"/api/v1/members/{invited['membership_id']}", headers=h)
    assert r.status_code == 204
    listed = (await client.get("/api/v1/members")).json()
    assert invited["membership_id"] not in {m["membership_id"] for m in listed["items"]}

    actions = [a["action"] for a in (await client.get("/api/v1/audit?limit=100")).json()["items"]]
    assert {"member.invite", "member.resend_invite", "member.remove"} <= set(actions)


async def test_resend_only_for_pending(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    active = await create_membership(migrator_engine, admin["agency"], await create_user(migrator_engine), "tenant")
    r = await client.post(f"/api/v1/members/{active}/resend-invite", headers={"X-CSRF-Token": admin["csrf"]})
    assert r.status_code == 409


async def test_cannot_remove_last_admin(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    r = await client.delete(f"/api/v1/members/{admin['membership']}", headers={"X-CSRF-Token": admin["csrf"]})
    assert r.status_code == 409 and r.json()["type"] == "conflict"


async def test_staff_can_list_but_not_invite(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    staff = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    assert (await client.get("/api/v1/members")).status_code == 200
    r = await client.post("/api/v1/members/invite", headers={"X-CSRF-Token": staff["csrf"]},
                          json={"email": "x@example.test", "full_name": "X", "role": "tenant"})
    assert r.status_code == 403


async def test_tenant_cannot_list_members(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "tenant")
    assert (await client.get("/api/v1/members")).status_code == 403


async def test_members_pagination(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    for _ in range(2):
        await create_membership(migrator_engine, admin["agency"], await create_user(migrator_engine), "tenant")
    first = (await client.get("/api/v1/members?limit=2")).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = (await client.get(f"/api/v1/members?limit=2&cursor={first['next_cursor']}")).json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None


async def test_invalid_role_is_422(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    r = await client.post("/api/v1/members/invite", headers={"X-CSRF-Token": admin["csrf"]},
                          json={"email": "x@example.test", "full_name": "X", "role": "superuser"})
    assert r.status_code == 422
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/integration/test_members_api.py -q`
Expected: FAIL - `/api/v1/members` returns 404.

- [ ] **Step 4: Implement schemas**

`backend/app/access/schemas.py`:
```python
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

RoleKey = Literal["agency_admin", "agency_staff", "landlord", "tenant"]


class InviteIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    role: RoleKey


class MemberOut(BaseModel):
    membership_id: UUID
    user_id: UUID
    email: str
    full_name: str
    role: str
    status: str
    created_at: datetime


class AuditOut(BaseModel):
    id: int
    actor_user_id: UUID | None
    action: str
    target_type: str | None
    target_id: str | None
    outcome: str
    created_at: datetime
```

- [ ] **Step 5: Implement the service operations**

Append to `backend/app/access/service.py` (add imports `from app.auth.idp import IdentityProvider`, `from app.core.errors import Conflict, NotFound`, and `from typing import TYPE_CHECKING` with `if TYPE_CHECKING: from app.auth.deps import Ctx` to avoid an import cycle):
```python
async def _membership_in_agency(ctx: "Ctx", membership_id: UUID) -> repo.MembershipRow:
    m = await repo.get_membership(ctx.db, membership_id)
    # RLS also shows the caller's own memberships in other agencies; never act on those here.
    if m is None or m.agency_id != ctx.agency_id or m.status == MembershipStatus.removed:
        raise NotFound("member not found")
    return m


async def invite_member(
    ctx: "Ctx", idp: IdentityProvider, *, email: str, full_name: str, role_key: str
) -> repo.MemberRow:
    email = email.strip().lower()
    created = await idp.create_user(email, full_name)
    user = await repo.upsert_user(ctx.db, sub=created.sub, email=email, full_name=full_name)
    m = await repo.upsert_membership(
        ctx.db, agency_id=ctx.agency_id, user_id=user.id, role_key=role_key, invited_by=ctx.user_id
    )
    await audit(
        ctx.db, agency_id=ctx.agency_id, actor_user_id=ctx.user_id, action="member.invite",
        outcome="allowed", target_type="membership", target_id=str(m.id),
        metadata={"role": role_key, "existing_identity": created.existed},
    )
    member = await repo.get_member(ctx.db, m.id)
    assert member is not None
    return member


async def resend_invite(ctx: "Ctx", idp: IdentityProvider, membership_id: UUID) -> None:
    m = await _membership_in_agency(ctx, membership_id)
    if m.status != MembershipStatus.pending:
        raise Conflict("only pending invitations can be resent")
    user = await repo.get_user(ctx.db, m.user_id)
    assert user is not None
    await idp.resend_invite(user.email)
    await audit(
        ctx.db, agency_id=ctx.agency_id, actor_user_id=ctx.user_id, action="member.resend_invite",
        outcome="allowed", target_type="membership", target_id=str(m.id),
    )


async def remove_member(ctx: "Ctx", membership_id: UUID) -> None:
    m = await _membership_in_agency(ctx, membership_id)
    if (
        m.role_key == "agency_admin"
        and m.status == MembershipStatus.active
        and await repo.count_active_admins(ctx.db, ctx.agency_id) <= 1
    ):
        raise Conflict("an agency must keep at least one active admin")
    await repo.set_membership_status(ctx.db, m.id, MembershipStatus.removed)
    await audit(
        ctx.db, agency_id=ctx.agency_id, actor_user_id=ctx.user_id, action="member.remove",
        outcome="allowed", target_type="membership", target_id=str(m.id),
    )
```
Add to `backend/app/access/repository.py`:
```python
async def get_member(session: AsyncSession, membership_id: UUID) -> MemberRow | None:
    row = (
        await session.execute(
            text(
                "SELECT m.id, u.id, u.email, u.full_name, r.key, m.status, m.created_at "
                "FROM memberships m JOIN users u ON u.id = m.user_id "
                "JOIN roles r ON r.id = m.role_id WHERE m.id = :id"
            ),
            {"id": membership_id},
        )
    ).one_or_none()
    return MemberRow(*row) if row else None
```

- [ ] **Step 6: Implement the router**

`backend/app/access/router.py`:
```python
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.access import repository as repo
from app.access import service
from app.access.schemas import AuditOut, InviteIn, MemberOut
from app.auth.deps import Ctx, require
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit, decode_cursor, encode_cursor

router = APIRouter(prefix="/api/v1", tags=["members"])


def _member_out(m: repo.MemberRow) -> MemberOut:
    return MemberOut(
        membership_id=m.membership_id, user_id=m.user_id, email=m.email, full_name=m.full_name,
        role=m.role_key, status=m.status, created_at=m.created_at,
    )


@router.get("/members", response_model=Page[MemberOut])
async def list_members(
    limit: int = DEFAULT_LIMIT, cursor: str | None = None, ctx: Ctx = Depends(require("staff.view"))
) -> Page[MemberOut]:
    lim = clamp_limit(limit)
    rows = await repo.list_members(
        ctx.db, ctx.agency_id, limit=lim + 1, after=decode_cursor(cursor) if cursor else None
    )
    more = len(rows) > lim
    rows = rows[:lim]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].membership_id)) if more else None
    return Page[MemberOut](items=[_member_out(r) for r in rows], next_cursor=next_cursor)


@router.post("/members/invite", response_model=MemberOut, status_code=201)
async def invite(
    body: InviteIn, request: Request, ctx: Ctx = Depends(require("staff.invite"))
) -> MemberOut:
    member = await service.invite_member(
        ctx, request.app.state.idp, email=str(body.email), full_name=body.full_name, role_key=body.role
    )
    await ctx.db.commit()
    return _member_out(member)


@router.post("/members/{membership_id}/resend-invite", status_code=204, response_class=Response)
async def resend(
    membership_id: UUID, request: Request, ctx: Ctx = Depends(require("staff.invite"))
) -> Response:
    await service.resend_invite(ctx, request.app.state.idp, membership_id)
    await ctx.db.commit()
    return Response(status_code=204)


@router.delete("/members/{membership_id}", status_code=204, response_class=Response)
async def remove(membership_id: UUID, ctx: Ctx = Depends(require("staff.remove"))) -> Response:
    await service.remove_member(ctx, membership_id)
    await ctx.db.commit()
    return Response(status_code=204)


@router.get("/audit", response_model=Page[AuditOut])
async def list_audit(
    limit: int = DEFAULT_LIMIT, cursor: str | None = None, ctx: Ctx = Depends(require("audit.view"))
) -> Page[AuditOut]:
    lim = clamp_limit(limit)
    rows = await repo.list_audit(
        ctx.db, ctx.agency_id, limit=lim + 1, after=decode_cursor(cursor) if cursor else None
    )
    more = len(rows) > lim
    rows = rows[:lim]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    return Page[AuditOut](
        items=[AuditOut(**r.__dict__) for r in rows], next_cursor=next_cursor
    )
```

In `backend/app/main.py` add `from app.access.router import router as access_router` and `app.include_router(access_router)` after the auth router.

- [ ] **Step 7: Run tests to verify they pass**

Run: `uv run pytest -q`
Expected: all pass, including 7 tests in `test_members_api.py`.

- [ ] **Step 8: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): members and audit API with invite, resend and remove"
```

---

### Task B14: Rate limiting on auth and invite endpoints

**Depends on:** B12, B13. **Parallel group:** wave 10.

**Files:**
- Create: `backend/app/core/ratelimit.py`, `backend/tests/integration/test_ratelimit.py`
- Modify: `backend/app/core/config.py` (two settings), `backend/app/auth/router.py` (`login`, `callback`), `backend/app/access/router.py` (`invite`, `resend`)

**Interfaces:**
- Consumes: `app.state.redis` (B3), `RateLimited` (B2).
- Produces:
  - Settings: `rate_limit_auth_per_minute: int = 30`, `rate_limit_invite_per_minute: int = 20` (both `ge=1`).
  - `rate_limit(bucket: str, setting: str) -> Callable[[Request], Awaitable[None]]` - fixed one-minute window per client IP in Redis (`rl:<bucket>:<ip>:<minute>`); over the limit raises `RateLimited` with `Retry-After: 60`. The client IP is `request.client.host` (uvicorn runs with `--proxy-headers`, see B17).
  - Applied: `login`, `callback` -> bucket `auth` / `rate_limit_auth_per_minute`; `invite`, `resend` -> bucket `invite` / `rate_limit_invite_per_minute`.

- [ ] **Step 1: Write the failing test**

`backend/tests/integration/test_ratelimit.py`:
```python
from collections.abc import AsyncIterator

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration


@pytest.fixture
async def limited(settings: Settings, cognito: FakeCognito) -> AsyncIterator[AsyncClient]:
    s = settings.model_copy(update={"rate_limit_auth_per_minute": 3})
    app = create_app(s, idp=FakeIdentityProvider(), http_transport=cognito.transport())
    async with LifespanManager(app) as m:
        # A distinct client address so other tests' counters do not interfere.
        transport = ASGITransport(app=m.app, client=("10.9.9.9", 1234))
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            await m.app.state.redis.flushdb()
            yield c


async def test_login_is_rate_limited(limited: AsyncClient) -> None:
    codes = [(await limited.get("/api/v1/auth/login")).status_code for _ in range(4)]
    assert codes == [302, 302, 302, 429]
    r = await limited.get("/api/v1/auth/login")
    assert r.headers["retry-after"] == "60" and r.json()["type"] == "rate-limited"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/integration/test_ratelimit.py -q`
Expected: FAIL - the fourth status is 302, not 429 (and `rate_limit_auth_per_minute` is not a known setting).

- [ ] **Step 3: Implement**

Add to `Settings` in `backend/app/core/config.py`:
```python
    rate_limit_auth_per_minute: int = Field(30, ge=1)
    rate_limit_invite_per_minute: int = Field(20, ge=1)
```

`backend/app/core/ratelimit.py`:
```python
import time
from collections.abc import Awaitable, Callable

from fastapi import Request

from app.core.errors import RateLimited

WINDOW_SECONDS = 60


def rate_limit(bucket: str, setting: str) -> Callable[[Request], Awaitable[None]]:
    async def dependency(request: Request) -> None:
        limit: int = getattr(request.app.state.settings, setting)
        ip = request.client.host if request.client else "unknown"
        key = f"rl:{bucket}:{ip}:{int(time.time() // WINDOW_SECONDS)}"
        redis = request.app.state.redis
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, WINDOW_SECONDS)
        if count > limit:
            raise RateLimited(headers={"Retry-After": str(WINDOW_SECONDS)})

    return dependency
```

Apply it (add `from app.core.ratelimit import rate_limit` to both routers):
- `backend/app/auth/router.py`: change the decorators to
  `@router.get("/login", response_class=RedirectResponse, status_code=302, dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_minute"))])`
  and
  `@router.get("/callback", response_class=RedirectResponse, status_code=302, dependencies=[Depends(rate_limit("auth", "rate_limit_auth_per_minute"))])`
- `backend/app/access/router.py`: add `dependencies=[Depends(rate_limit("invite", "rate_limit_invite_per_minute"))]` to the `@router.post("/members/invite", ...)` and `@router.post("/members/{membership_id}/resend-invite", ...)` decorators.
- `backend/tests/conftest.py`: in the `settings` fixture add `rate_limit_auth_per_minute=10_000, rate_limit_invite_per_minute=10_000` to `Settings(...)`, so the rest of the suite (many logins per minute from one address) is never throttled. `test_ratelimit.py` overrides it back down.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): Redis rate limiting for login and invitations"
```

---

### Task B15: Operator CLI (seed agency, set app_user password, export OpenAPI)

**Depends on:** B13. **Parallel group:** wave 10.

**Files:**
- Create: `backend/app/cli.py`, `backend/tests/integration/test_cli.py`, `backend/tests/unit/test_cli_openapi.py`

**Interfaces:**
- Consumes: `Settings`, `create_app` (B10+), `IdentityProvider`/`CognitoIdentityProvider` (B9), `repo.upsert_user`, `repo.upsert_membership` (B8), `set_db_scope` (B8).
- Produces:
  - `python -m app.cli seed-agency --name NAME --admin-email EMAIL --admin-name NAME` - idempotent: reuses an agency with the same name, creates/looks up the Cognito user (Cognito sends the invite email), upserts the user and a **pending** `agency_admin` membership. Runs with `PP_MIGRATOR_DATABASE_URL`.
  - `python -m app.cli set-app-user-password` - reads `PP_APP_USER_PASSWORD`, runs `ALTER ROLE app_user WITH LOGIN PASSWORD <literal>` as the migrator.
  - `python -m app.cli export-openapi --out PATH` - writes the OpenAPI JSON (sorted keys, 2-space indent, trailing newline).
  - Importable async functions: `seed_agency(engine: AsyncEngine, idp: IdentityProvider, *, name: str, admin_email: str, admin_name: str) -> tuple[UUID, UUID]` (agency id, membership id), `set_app_user_password(engine: AsyncEngine, password: str) -> None`; and `export_openapi(path: Path) -> None`.

- [ ] **Step 1: Write the failing tests**

`backend/tests/unit/test_cli_openapi.py`:
```python
import json
from pathlib import Path

from app.cli import export_openapi


def test_export_openapi_writes_paths(tmp_path: Path) -> None:
    out = tmp_path / "openapi.json"
    export_openapi(out)
    spec = json.loads(out.read_text())
    assert "/api/v1/auth/me" in spec["paths"]
    assert "/api/v1/members/invite" in spec["paths"]
    assert out.read_text().endswith("\n")
```

`backend/tests/integration/test_cli.py`:
```python
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.cli import seed_agency, set_app_user_password
from tests.fakes import FakeIdentityProvider

pytestmark = pytest.mark.integration


async def test_seed_agency_is_idempotent(migrator_engine: AsyncEngine) -> None:
    idp = FakeIdentityProvider()
    name = f"Seed Agency {uuid.uuid4().hex[:6]}"
    email = f"admin-{uuid.uuid4().hex[:6]}@example.test"
    a1, m1 = await seed_agency(migrator_engine, idp, name=name, admin_email=email, admin_name="Emma Carter")
    a2, m2 = await seed_agency(migrator_engine, idp, name=name, admin_email=email, admin_name="Emma Carter")
    assert (a1, m1) == (a2, m2)
    async with migrator_engine.connect() as conn:
        status, role = (await conn.execute(text(
            "SELECT m.status, r.key FROM memberships m JOIN roles r ON r.id = m.role_id WHERE m.id = :m"
        ), {"m": m1})).one()
    assert (status, role) == ("pending", "agency_admin")
    assert email in idp.users


async def test_set_app_user_password(migrator_engine: AsyncEngine, migrated_db: dict[str, str]) -> None:
    await set_app_user_password(migrator_engine, "rotated-pass-1")
    try:
        engine = create_async_engine(migrated_db["app"].replace("app_user_test", "rotated-pass-1"))
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT current_user"))).scalar_one() == "app_user"
        await engine.dispose()
    finally:
        await set_app_user_password(migrator_engine, "app_user_test")  # other tests use the original password
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_cli_openapi.py tests/integration/test_cli.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.cli'`.

- [ ] **Step 3: Implement**

`backend/app/cli.py`:
```python
import argparse
import asyncio
import json
import os
import uuid
from pathlib import Path
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.access import repository as repo
from app.auth.idp import CognitoIdentityProvider, IdentityProvider
from app.core.config import Settings, get_settings
from app.core.db import set_db_scope


async def seed_agency(
    engine: AsyncEngine, idp: IdentityProvider, *, name: str, admin_email: str, admin_name: str
) -> tuple[UUID, UUID]:
    admin_email = admin_email.strip().lower()
    created = await idp.create_user(admin_email, admin_name)
    async with engine.begin() as conn:
        session = AsyncSession(bind=conn)
        existing = (
            await session.execute(text("SELECT id FROM agencies WHERE name = :n"), {"n": name})
        ).scalar_one_or_none()
        agency_id = existing or uuid.uuid4()
        await set_db_scope(session, agency_id=agency_id)
        if existing is None:
            await session.execute(
                text("INSERT INTO agencies (id, name) VALUES (:id, :n)"), {"id": agency_id, "n": name}
            )
        user = await repo.upsert_user(session, sub=created.sub, email=admin_email, full_name=admin_name)
        membership = await repo.upsert_membership(
            session, agency_id=agency_id, user_id=user.id, role_key="agency_admin", invited_by=None
        )
        await session.flush()
        return agency_id, membership.id


async def set_app_user_password(engine: AsyncEngine, password: str) -> None:
    async with engine.begin() as conn:
        stmt = (
            await conn.execute(
                text("SELECT format('ALTER ROLE app_user WITH LOGIN PASSWORD %L', CAST(:p AS text))"),
                {"p": password},
            )
        ).scalar_one()
        await conn.execute(text(stmt))


def export_openapi(path: Path) -> None:
    from app.main import create_app

    spec = create_app(Settings()).openapi()
    path.write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n")


async def _run(args: argparse.Namespace, settings: Settings) -> None:
    engine = create_async_engine(settings.migrator_database_url)
    try:
        if args.command == "seed-agency":
            agency_id, membership_id = await seed_agency(
                engine, CognitoIdentityProvider(settings),
                name=args.name, admin_email=args.admin_email, admin_name=args.admin_name,
            )
            print(json.dumps({"agency_id": str(agency_id), "membership_id": str(membership_id)}))
        elif args.command == "set-app-user-password":
            password = os.environ.get("PP_APP_USER_PASSWORD", "")
            if len(password) < 16:
                raise SystemExit("PP_APP_USER_PASSWORD must be set (16+ characters)")
            await set_app_user_password(engine, password)
            print("app_user password updated")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    seed = sub.add_parser("seed-agency")
    seed.add_argument("--name", required=True)
    seed.add_argument("--admin-email", required=True)
    seed.add_argument("--admin-name", required=True)
    sub.add_parser("set-app-user-password")
    exp = sub.add_parser("export-openapi")
    exp.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "export-openapi":
        export_openapi(args.out)
        return
    asyncio.run(_run(args, get_settings()))


if __name__ == "__main__":
    main()
```
The `print` calls are the CLI's intended output.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/unit/test_cli_openapi.py tests/integration/test_cli.py -q`
Expected: 3 passed.

- [ ] **Step 5: Lint, type-check, commit**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy app`
```bash
git add backend
git commit -m "feat(backend): operator CLI for seeding, DB password rotation and OpenAPI export"
```

---

### Task B16: Agency isolation matrix

**Depends on:** B14, B15. **Parallel group:** wave 11.

**Files:**
- Create: `backend/tests/isolation/__init__.py`, `backend/tests/isolation/test_isolation_matrix.py`

**Interfaces:**
- Consumes: `login_with_role` (B13), factories (B4), all Foundation endpoints (B11-B13).
- Produces: a CI gate. Any cross-agency read or write in the Foundation API fails the build.

The matrix: for **every role** logged in to agency A, call **every agency-scoped endpoint** against agency B's resources and check the result is refused or empty. Plus: a user with memberships in both A and B (active in A) cannot act on their own B membership through A's endpoints.

- [ ] **Step 1: Write the tests**

`backend/tests/isolation/__init__.py`: empty.

`backend/tests/isolation/test_isolation_matrix.py`:
```python
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import create_agency, create_membership, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
ROLES = ["agency_admin", "agency_staff", "landlord", "tenant"]


@pytest.fixture
async def other_agency(migrator_engine: AsyncEngine) -> dict[str, UUID]:
    b = await create_agency(migrator_engine, "Agency B")
    admin_b = await create_membership(migrator_engine, b, await create_user(migrator_engine), "agency_admin")
    pending_b = await create_membership(
        migrator_engine, b, await create_user(migrator_engine), "tenant", status="pending"
    )
    return {"agency": b, "admin": admin_b, "pending": pending_b}


@pytest.mark.parametrize("role", ROLES)
async def test_role_cannot_touch_other_agency(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    me_a: dict[str, Any] = await login_with_role(client, cognito, idp, migrator_engine, role)
    h = {"X-CSRF-Token": me_a["csrf"]}
    b_ids = {str(other_agency["admin"]), str(other_agency["pending"])}

    listed = await client.get("/api/v1/members?limit=100")
    if listed.status_code == 200:
        assert b_ids.isdisjoint({m["membership_id"] for m in listed.json()["items"]})
    else:
        assert listed.status_code == 403

    audit = await client.get("/api/v1/audit?limit=100")
    if audit.status_code == 200:
        targets = {a["target_id"] for a in audit.json()["items"]}
        assert b_ids.isdisjoint(targets)
    else:
        assert audit.status_code == 403

    resend = await client.post(f"/api/v1/members/{other_agency['pending']}/resend-invite", headers=h)
    assert resend.status_code in (403, 404)
    remove = await client.delete(f"/api/v1/members/{other_agency['admin']}", headers=h)
    assert remove.status_code in (403, 404)
    switch = await client.post(
        "/api/v1/auth/switch-membership", json={"membership_id": str(other_agency["admin"])}, headers=h
    )
    assert switch.status_code == 403

    # Nothing in agency B changed.
    async with migrator_engine.connect() as conn:
        statuses = dict((await conn.execute(text(
            "SELECT id::text, status FROM memberships WHERE agency_id = :b"), {"b": other_agency["agency"]})).all())
    assert statuses[str(other_agency["admin"])] == "active"
    assert statuses[str(other_agency["pending"])] == "pending"
    assert idp.invites_resent == []


async def test_invite_always_lands_in_callers_agency(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    r = await client.post(
        "/api/v1/members/invite",
        headers={"X-CSRF-Token": admin["csrf"], "X-Agency-Id": str(other_agency["agency"])},
        json={"email": "cross@example.test", "full_name": "Cross", "role": "tenant",
              "agency_id": str(other_agency["agency"])},
    )
    assert r.status_code == 201
    async with migrator_engine.connect() as conn:
        agency_of_new = (await conn.execute(text(
            "SELECT agency_id FROM memberships WHERE id = :m"), {"m": r.json()["membership_id"]})).scalar_one()
    assert agency_of_new == admin["agency"]


async def test_own_membership_in_other_agency_is_not_reachable_from_active_agency(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    other_agency: dict[str, UUID],
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    own_b = await create_membership(migrator_engine, other_agency["agency"], admin["user"], "tenant")
    h = {"X-CSRF-Token": admin["csrf"]}
    assert (await client.delete(f"/api/v1/members/{own_b}", headers=h)).status_code == 404
    listed = (await client.get("/api/v1/members?limit=100")).json()["items"]
    assert str(own_b) not in {m["membership_id"] for m in listed}
```
- [ ] **Step 2: Run the matrix**

Run: `uv run pytest tests/isolation -q`
Expected: all pass (6 tests: 4 roles + 2 scenarios). If any fails, it is a real isolation bug - fix the code, never the test.

- [ ] **Step 3: Prove the matrix can fail**

Temporarily change `_membership_in_agency` in `backend/app/access/service.py` to skip the `m.agency_id != ctx.agency_id` check, run `uv run pytest tests/isolation -q`, and confirm `test_own_membership_in_other_agency_is_not_reachable_from_active_agency` fails. Revert the change and re-run: all pass.

- [ ] **Step 4: Commit**

```bash
git add backend/tests/isolation
git commit -m "test(backend): agency isolation matrix across roles and endpoints"
```

---

### Task B17: Container image, local full stack and coverage gate

**Depends on:** B16. **Parallel group:** wave 12.

**Files:**
- Create: `backend/Dockerfile`, `backend/.dockerignore`, `backend/.env.example`, `docs/runbooks/local-dev.md`
- Modify: `docker-compose.yml` (add `migrate` and `api` services)

**Interfaces:**
- Consumes: the whole backend.
- Produces:
  - Image entrypoint: `uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=*` on port 8000, non-root user `app`, `HEALTHCHECK` on `/api/health/live`.
  - Same image runs migrations: `alembic upgrade head` (used by the ECS migration task in Plan 3).
  - `docker compose up` brings up postgres, redis, a one-shot `migrate`, and `api` on `localhost:8000`.
  - Coverage gate command used by CI: `uv run pytest --cov=app --cov-report=xml --cov-fail-under=85`.

- [ ] **Step 1: Write the image files**

`backend/.dockerignore`:
```
.venv
__pycache__
.pytest_cache
.mypy_cache
.ruff_cache
.coverage
coverage.xml
tests
.env
```

`backend/Dockerfile`:
```dockerfile
# syntax=docker/dockerfile:1.7
FROM python:3.12.8-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./

FROM python:3.12.8-slim-bookworm
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build --chown=app:app /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health/live', timeout=2).status == 200 else 1)"
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
```

`backend/.env.example`:
```bash
PP_ENV=local
PP_DATABASE_URL=postgresql+asyncpg://app_user:app_user_local_password@localhost:5432/pp
PP_MIGRATOR_DATABASE_URL=postgresql+asyncpg://app_migrator:app_migrator_local@localhost:5432/pp
PP_REDIS_URL=redis://localhost:6379/0
PP_APP_BASE_URL=http://localhost:5173
PP_COOKIE_SECURE=false
# From the local-dev Cognito user pool (see docs/runbooks/local-dev.md)
PP_COGNITO_REGION=eu-west-2
PP_COGNITO_USER_POOL_ID=
PP_COGNITO_CLIENT_ID=
PP_COGNITO_DOMAIN=
```

- [ ] **Step 2: Extend docker compose**

Replace `docker-compose.yml` with:
```yaml
services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: pp
      POSTGRES_USER: app_migrator
      POSTGRES_PASSWORD: app_migrator_local
    ports: ["5432:5432"]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U app_migrator -d pp"]
      interval: 5s
      retries: 10
  redis:
    image: redis:7-alpine
    ports: ["6379:6379"]
  migrate:
    build: ./backend
    command: ["sh", "-c", "alembic upgrade head && python -m app.cli set-app-user-password"]
    environment:
      PP_MIGRATOR_DATABASE_URL: postgresql+asyncpg://app_migrator:app_migrator_local@postgres:5432/pp
      PP_APP_USER_PASSWORD: app_user_local_password
    depends_on:
      postgres: { condition: service_healthy }
  api:
    build: ./backend
    env_file: ./backend/.env
    environment:
      PP_DATABASE_URL: postgresql+asyncpg://app_user:app_user_local_password@postgres:5432/pp
      PP_REDIS_URL: redis://redis:6379/0
    ports: ["8000:8000"]
    depends_on:
      migrate: { condition: service_completed_successfully }
      redis: { condition: service_started }
```

- [ ] **Step 3: Write the local-dev runbook**

`docs/runbooks/local-dev.md`:
```markdown
# Local development

1. Install: Docker, `uv`, Node 20.
2. Create a **local-dev Cognito user pool** once (Plan 3 Task I4 deploys one with
   `npx cdk deploy PpLocalDevAuth` from `infra/`; its outputs give the pool id, client id and domain).
   Its callback URL is `http://localhost:5173/api/v1/auth/callback`.
3. `cp backend/.env.example backend/.env` and fill in the three Cognito values.
4. `docker compose up --build` - Postgres, Redis, migrations, API on :8000.
5. Seed yourself as the first admin:
   `docker compose run --rm migrate python -m app.cli seed-agency --name "Demo Agency" --admin-email you@example.com --admin-name "Your Name"`
   (needs AWS credentials for the local-dev account in your shell; Cognito emails a temporary password).
6. Frontend: `cd frontend && npm ci && npm run dev` (Vite on :5173 proxies `/api` to :8000).
7. Open http://localhost:5173 and log in.
```

- [ ] **Step 4: Verify image and stack**

Run (repo root): `docker compose build api && docker compose up -d migrate api`
Run: `curl -s localhost:8000/api/health/ready`
Expected: `{"status":"ok"}`. (Without Cognito values set, `PP_ENV=local` still starts.)
Run: `docker compose down`

- [ ] **Step 5: Verify the coverage gate**

Run (backend): `uv run pytest --cov=app --cov-report=xml --cov-fail-under=85 -q`
Expected: all tests pass and total coverage >= 85%. If below, add tests for the uncovered lines reported by `--cov-report=term-missing` before continuing.

- [ ] **Step 6: Commit**

```bash
git add docker-compose.yml backend/Dockerfile backend/.dockerignore backend/.env.example docs/runbooks/local-dev.md
git commit -m "build(backend): production image, local compose stack and coverage gate"
```
