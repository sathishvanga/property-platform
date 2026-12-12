from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.access.router import router as access_router
from app.auth.idp import CognitoIdentityProvider, IdentityProvider
from app.auth.oidc import OidcClient
from app.auth.router import router as auth_router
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
    app.include_router(auth_router)
    app.include_router(access_router)
    return app
