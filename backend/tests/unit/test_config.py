from pathlib import Path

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


def test_media_settings_defaults() -> None:
    s = Settings(media_public_base_url="https://cdn.test/media/")
    assert s.media_bucket == "" and s.s3_endpoint_url is None
    assert s.media_public_base_url == "https://cdn.test/media"
    assert s.application_retention_days == 180 and s.apply_rate_per_hour == 5


def test_s3_endpoint_override_only_locally() -> None:
    assert Settings(s3_endpoint_url="http://moto:5050").s3_endpoint_url == "http://moto:5050"
    with pytest.raises(ValidationError):
        Settings(
            env="dev",
            cognito_user_pool_id="p",
            cognito_client_id="c",
            cognito_domain="https://auth.test",
            s3_endpoint_url="http://moto:5050",
        )


def test_tests_do_not_read_a_developers_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text("PP_MEDIA_BUCKET=from-dotenv\n")
    monkeypatch.chdir(tmp_path)
    assert Settings().media_bucket == ""


def test_report_ip_salt_is_required_outside_local() -> None:
    cognito = {
        "cognito_user_pool_id": "eu-west-2_abc",
        "cognito_client_id": "client",
        "cognito_domain": "https://auth.example.co.uk",
    }
    with pytest.raises(ValidationError, match="report_ip_salt"):
        Settings(env="dev", **cognito)
    with pytest.raises(ValidationError, match="report_ip_salt"):
        Settings(env="dev", report_ip_salt="too-short", **cognito)
    assert Settings(env="dev", report_ip_salt="s" * 32, **cognito).report_ip_salt == "s" * 32
    assert Settings().report_ip_salt  # local has a default


def test_operator_idle_timeout_defaults_to_thirty_minutes() -> None:
    assert Settings().operator_session_idle_seconds == 1800
    with pytest.raises(ValidationError):
        Settings(operator_session_idle_seconds=60)


def test_the_public_site_is_the_apps_own_host_except_on_one_computer() -> None:
    """Spec 12, D87: empty means "the same host", which is how AWS serves both."""
    cognito = {"cognito_user_pool_id": "p", "cognito_client_id": "c", "cognito_domain": "d"}
    assert Settings().public_site_url == "http://localhost:3000"
    assert Settings(public_site_url="http://localhost:3100/").public_site_url == (
        "http://localhost:3100"
    )
    assert Settings(env="dev", report_ip_salt="s" * 32, **cognito).public_site_url == ""
