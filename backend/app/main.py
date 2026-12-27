import asyncio
from collections.abc import AsyncIterator, MutableMapping
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import Depends, FastAPI
from fastapi.telemetry import TelemetryConfig

from app.access.resources import register_resolver
from app.access.router import router as access_router
from app.activity.router import router as activity_router
from app.agreements.resolver import AgreementResolver
from app.agreements.router import router as agreements_router
from app.applications.resolver import ApplicationResolver
from app.applications.router import router as applications_router
from app.auth.deps import drain_refresh_tasks
from app.auth.idp import CognitoIdentityProvider, IdentityProvider
from app.auth.oidc import OidcClient
from app.auth.router import router as auth_router
from app.auth.sessions import SessionStore
from app.cases.router import router as cases_router
from app.complaints.resolver import ComplaintResolver
from app.complaints.router import router as complaints_router
from app.core.config import Settings, get_settings
from app.core.db import build_engine, build_sessionmaker
from app.core.documents import DocumentStore, S3DocumentStore
from app.core.email import EmailSender, build_email_sender
from app.core.errors import register_error_handlers
from app.core.health import health_router
from app.core.logging import configure_logging
from app.core.media import MediaStore, S3MediaStore
from app.core.middleware import RequestContextMiddleware
from app.core.redis import build_redis
from app.core.request_text import refuse_nul
from app.core.scanning import build_scanner
from app.core.telemetry import QueryHiddenFromTelemetry
from app.evidence.router import router as evidence_router
from app.home.router import router as home_router
from app.inspections.resolver import InspectionResolver
from app.inspections.router import router as inspections_router
from app.issues.resolver import IssueResolver
from app.issues.router import router as issues_router
from app.listings.public_router import router as public_listings_router
from app.listings.resolver import ListingResolver
from app.listings.router import router as listings_router
from app.marketplace.operator_router import router as operator_router
from app.marketplace.public_router import router as marketplace_router
from app.messages.resolver import ConversationResolver
from app.messages.router import router as messages_router
from app.move_out.router import router as move_out_router
from app.notifications.router import router as notifications_router
from app.people.router import router as people_router
from app.platform.router import router as platform_router
from app.properties.resolver import PropertyResolver
from app.properties.router import router as properties_router
from app.rent.router import router as rent_router
from app.tenancies.resolver import TenancyResolver
from app.tenancies.router import router as tenancies_router
from app.viewings.resolver import ViewingResolver
from app.viewings.router import router as viewings_router
from app.workspaces.router import agencies_router
from app.workspaces.router import router as workspaces_router

AUTH_PATH_PREFIX = "/api/v1/auth"


def _exclude_from_telemetry(scope: MutableMapping[str, Any]) -> bool:
    """Skip FastAPI native OpenTelemetry for auth routes (OAuth code/state in the query)."""
    path = str(scope.get("path", ""))
    return path == AUTH_PATH_PREFIX or path.startswith(AUTH_PATH_PREFIX + "/")


# Auth routes are excluded entirely and exception/validation-failure recording (messages,
# original inputs) is disabled. FastAPI has no switch to drop url.query, so the app is built
# from `QueryHiddenFromTelemetry`, which keeps every query string out of the spans.
TELEMETRY_CONFIG: TelemetryConfig = {"exclude": _exclude_from_telemetry, "logs": False}


def create_app(
    settings: Settings | None = None,
    *,
    idp: IdentityProvider | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
    media: MediaStore | None = None,
    documents: DocumentStore | None = None,
    email: EmailSender | None = None,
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
        # Caps concurrent photo decodes (memory); created here so it binds to the serving loop.
        app.state.photo_slots = asyncio.Semaphore(2)
        if media is not None:
            app.state.media = media
        else:
            store = S3MediaStore(settings)
            if settings.env == "local" and settings.s3_endpoint_url and settings.media_bucket:
                await store.ensure_bucket()
            app.state.media = store
        if documents is not None:
            app.state.documents = documents
        else:
            doc_store = S3DocumentStore(settings)
            if settings.env == "local" and settings.s3_endpoint_url and settings.documents_bucket:
                await doc_store.ensure_bucket()
            app.state.documents = doc_store
        app.state.scanner = build_scanner(settings.document_scanner)
        app.state.email = email or build_email_sender(settings)
        try:
            yield
        finally:
            await drain_refresh_tasks()
            await app.state.http.aclose()
            await app.state.redis.aclose()
            await app.state.engine.dispose()

    docs_enabled = settings.env == "local"  # no public API schema outside local development
    app = QueryHiddenFromTelemetry(
        title="Property Platform API",
        version="0.1.0",
        docs_url="/api/docs" if docs_enabled else None,
        redoc_url="/api/redoc" if docs_enabled else None,
        openapi_url="/api/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
        telemetry=TELEMETRY_CONFIG,
        dependencies=[Depends(refuse_nul)],
    )
    app.state.settings = settings
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(access_router)
    app.include_router(workspaces_router)
    app.include_router(agencies_router)
    # One block per module: include its router(s) and register its per-record resolver.
    app.include_router(properties_router)
    register_resolver("property", PropertyResolver())
    app.include_router(tenancies_router)
    register_resolver("tenancy", TenancyResolver())
    app.include_router(listings_router)
    app.include_router(public_listings_router)
    register_resolver("listing", ListingResolver())
    app.include_router(applications_router)
    register_resolver("application", ApplicationResolver())
    app.include_router(viewings_router)
    register_resolver("viewing", ViewingResolver())
    app.include_router(agreements_router)
    register_resolver("agreement", AgreementResolver())
    app.include_router(messages_router)
    register_resolver("conversation", ConversationResolver())
    # Issues and complaints (spec 8a): the resolvers are shared by the evidence files of both.
    app.include_router(issues_router)
    app.include_router(cases_router)
    app.include_router(complaints_router)
    register_resolver("issue", IssueResolver())
    register_resolver("complaint", ComplaintResolver())
    # Inspections (spec 8b): their evidence files use the same router.
    app.include_router(inspections_router)
    register_resolver("inspection", InspectionResolver())
    app.include_router(evidence_router)
    # Rent (spec 6a): access is the tenancy's, so no resolver of its own.
    app.include_router(rent_router)
    app.include_router(move_out_router)
    app.include_router(people_router)
    # Activity (spec 7b): reads the modules above through their resolvers.
    app.include_router(activity_router)
    # Home tasks: reads the modules above through their resolvers.
    app.include_router(home_router)
    # The notification centre and preferences: own rows only, no resolver.
    app.include_router(notifications_router)
    # Public marketplace and platform operators: no agency scope, no resolver.
    app.include_router(marketplace_router)
    app.include_router(operator_router)
    app.include_router(platform_router)
    return app
