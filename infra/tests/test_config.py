import pytest

from pp_infra.config import EnvConfig, load_env_config

GOOD = {
    "PP_ENV": "dev",
    "PP_AWS_ACCOUNT": "111122223333",
    "PP_DOMAIN_NAME": "example.com",
    "PP_HOSTED_ZONE_ID": "Z0123456789ABC",
    "PP_ALARM_EMAIL": "alerts@example.com",
    "PP_GITHUB_REPO": "owner/property-platform",
}


def test_loads_and_derives_names() -> None:
    cfg = load_env_config(GOOD)
    assert cfg == EnvConfig(
        "dev",
        "111122223333",
        "eu-west-2",
        "example.com",
        "Z0123456789ABC",
        "alerts@example.com",
        "owner/property-platform",
    )
    assert cfg.web_host == "dev.example.com"
    assert cfg.origin_host == "origin.dev.example.com"
    assert cfg.prefix == "pp-dev"
    assert cfg.image_tag_param == "/pp/dev/image-tag"
    assert cfg.cognito_domain_prefix == "pp-dev-111122223333"


def test_missing_variables_are_all_named() -> None:
    with pytest.raises(ValueError, match="PP_DOMAIN_NAME.*PP_ALARM_EMAIL"):
        load_env_config({k: v for k, v in GOOD.items() if k not in ("PP_DOMAIN_NAME", "PP_ALARM_EMAIL")})


@pytest.mark.parametrize(("key", "value"), [("PP_AWS_ACCOUNT", "1234"), ("PP_GITHUB_REPO", "no-slash")])
def test_invalid_values(key: str, value: str) -> None:
    with pytest.raises(ValueError, match=key):
        load_env_config({**GOOD, key: value})


def test_laptop_access_defaults_to_none() -> None:
    cfg = load_env_config(GOOD)
    assert cfg.db_allowed_cidrs == ()
    assert cfg.local_app_origin == "http://localhost:5173"


def test_db_allowed_cidrs_parsed_and_stripped_in_dev() -> None:
    cfg = load_env_config({**GOOD, "PP_DB_ALLOWED_CIDRS": " 203.0.113.7/32 , 198.51.100.0/24 "})
    assert cfg.db_allowed_cidrs == ("203.0.113.7/32", "198.51.100.0/24")


@pytest.mark.parametrize("value", ["", "   ", " , "])
def test_empty_db_allowed_cidrs_means_no_access(value: str) -> None:
    assert load_env_config({**GOOD, "PP_DB_ALLOWED_CIDRS": value}).db_allowed_cidrs == ()


@pytest.mark.parametrize(
    "value",
    [
        "0.0.0.0/0",
        "10.0.0.0/16",
        "203.0.113.0/23",
        "203.0.113.7",
        "not-a-cidr",
        "::1/128",
        "203.0.113.7/32,0.0.0.0/0",
    ],
)
def test_db_allowed_cidrs_rejects_broad_or_invalid(value: str) -> None:
    with pytest.raises(ValueError, match="PP_DB_ALLOWED_CIDRS"):
        load_env_config({**GOOD, "PP_DB_ALLOWED_CIDRS": value})


def test_db_allowed_cidrs_rejects_host_bits() -> None:
    with pytest.raises(ValueError, match="PP_DB_ALLOWED_CIDRS"):
        load_env_config({**GOOD, "PP_DB_ALLOWED_CIDRS": "203.0.113.7/24"})


def test_db_allowed_cidrs_only_in_dev() -> None:
    with pytest.raises(ValueError, match="PP_DB_ALLOWED_CIDRS.*dev"):
        load_env_config({**GOOD, "PP_ENV": "prod", "PP_DB_ALLOWED_CIDRS": "203.0.113.7/32"})


def test_local_app_origin_accepts_localhost_and_loopback() -> None:
    assert load_env_config({**GOOD, "PP_LOCAL_APP_ORIGIN": "http://127.0.0.1:3000"}).local_app_origin == (
        "http://127.0.0.1:3000"
    )
    assert load_env_config({**GOOD, "PP_LOCAL_APP_ORIGIN": "http://localhost:4173"}).local_app_origin == (
        "http://localhost:4173"
    )


@pytest.mark.parametrize(
    "value",
    [
        "https://localhost:5173",
        "http://localhost",
        "http://evil.example.com:5173",
        "http://localhost:5173/",
        "http://localhost:5173/x",
        "*",
    ],
)
def test_local_app_origin_rejects_other_values(value: str) -> None:
    with pytest.raises(ValueError, match="PP_LOCAL_APP_ORIGIN"):
        load_env_config({**GOOD, "PP_LOCAL_APP_ORIGIN": value})


def test_local_app_origin_only_in_dev() -> None:
    with pytest.raises(ValueError, match="PP_LOCAL_APP_ORIGIN.*dev"):
        load_env_config({**GOOD, "PP_ENV": "prod", "PP_LOCAL_APP_ORIGIN": "http://localhost:5173"})
