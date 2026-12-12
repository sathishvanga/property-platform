import json

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_database_urls_built_from_secret_json() -> None:
    app_secret = {
        "username": "app_user",
        "password": "p@ss/word",
        "host": "db.internal",
        "port": 5432,
        "dbname": "pp",
    }
    mig_secret = {**app_secret, "username": "app_migrator", "password": "m1"}
    s = Settings(
        database_secret=json.dumps(app_secret),
        migrator_database_secret=json.dumps(mig_secret),
    )
    assert s.database_url == (
        "postgresql+asyncpg://app_user:p%40ss%2Fword@db.internal:5432/pp?ssl=require"
    )
    assert s.migrator_database_url == (
        "postgresql+asyncpg://app_migrator:m1@db.internal:5432/pp?ssl=require"
    )


def test_plain_urls_still_work_without_secrets() -> None:
    s = Settings(database_url="postgresql+asyncpg://a:b@h:5432/d")
    assert s.database_url == "postgresql+asyncpg://a:b@h:5432/d"


def test_malformed_secret_error_does_not_echo_secret_value() -> None:
    marker = "SuperSecretMarker123"
    with pytest.raises(ValidationError) as exc:
        Settings(database_secret="{password: " + marker)  # not valid JSON
    assert marker not in str(exc.value)
