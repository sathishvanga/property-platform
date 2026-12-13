from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.core.db import build_engine


def test_ssl_require_in_database_url_reaches_asyncpg() -> None:
    # Laptop-against-dev relies on ?ssl=require in PP_DATABASE_URL (RDS: rds.force_ssl=1).
    settings = Settings(
        database_url="postgresql+asyncpg://app_user:pw@db.example.test:5432/pp?ssl=require"
    )
    engine = build_engine(settings.database_url, settings)
    url = engine.url
    assert url.query["ssl"] == "require"
    _, kwargs = engine.dialect.create_connect_args(url)
    assert kwargs["ssl"] == "require"


def test_database_url_without_ssl_has_no_ssl_option() -> None:
    url = make_url("postgresql+asyncpg://app_user:pw@localhost:5432/pp")
    _, kwargs = create_async_engine(url).dialect.create_connect_args(url)
    assert "ssl" not in kwargs
