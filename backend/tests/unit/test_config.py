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


def test_engine_hides_sql_parameters() -> None:
    from app.core.config import Settings
    from app.core.db import build_engine

    engine = build_engine("postgresql+asyncpg://u:p@localhost/db", Settings())
    assert engine.sync_engine.hide_parameters is True
