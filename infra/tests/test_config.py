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
