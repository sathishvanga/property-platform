import logging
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
from tests.fakes import (
    FakeDocumentStore,
    FakeEmailSender,
    FakeIdentityProvider,
    FakeMediaStore,
)
from tests.oidc_fakes import FakeCognito, FakeIssuer

# Tests must not read a developer's git-ignored backend/.env (it holds real local or dev values).
# Runtime still reads it: this only changes the class config inside the test process.
Settings.model_config["env_file"] = None

BACKEND = Path(__file__).resolve().parents[1]
MIGRATOR_PASSWORD = "migrator_test"
APP_USER_PASSWORD = "app_user_test"


def _pg_url(pg: PostgresContainer, user: str, password: str, scheme: str) -> str:
    host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
    return f"{scheme}://{user}:{password}@{host}:{port}/pp"


@pytest.fixture
def root_logging() -> Iterator[None]:
    """For tests that run `app.cli.main`, which configures the root logger: put it back."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers, root.level = handlers, level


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
        rate_limit_auth_per_minute=10_000,
        rate_limit_invite_per_minute=10_000,
        rate_limit_public_per_minute=10_000,
        rate_limit_sitemap_per_minute=10_000,
        rate_limit_reports_per_hour=10_000,
        rate_limit_agency_create_per_minute=10_000,
        rate_limit_account_lookup_per_minute=10_000,
        media_bucket="test-media",
        media_public_base_url="https://media.test/media",
        documents_bucket="test-documents",
        document_scanner="fake",
    )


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
def media() -> FakeMediaStore:
    return FakeMediaStore()


@pytest.fixture
def documents() -> FakeDocumentStore:
    return FakeDocumentStore()


@pytest.fixture
def outbox() -> FakeEmailSender:
    return FakeEmailSender()


@pytest.fixture
def app(
    settings: Settings,
    idp: FakeIdentityProvider,
    cognito: FakeCognito,
    media: FakeMediaStore,
    documents: FakeDocumentStore,
    outbox: FakeEmailSender,
) -> FastAPI:
    return create_app(
        settings,
        idp=idp,
        http_transport=cognito.transport(),
        media=media,
        documents=documents,
        email=outbox,
    )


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


@pytest.fixture
async def app_engine(migrated_db: dict[str, str]) -> AsyncIterator[AsyncEngine]:
    """Engine connected as the runtime role (subject to row-level security)."""
    engine = create_async_engine(migrated_db["app"])
    yield engine
    await engine.dispose()
