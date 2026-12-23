import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

REQUIRED = {
    "PP_ENV": "env",
    "PP_AWS_ACCOUNT": "account",
    "PP_DOMAIN_NAME": "domain_name",
    "PP_HOSTED_ZONE_ID": "hosted_zone_id",
    "PP_ALARM_EMAIL": "alarm_email",
    "PP_GITHUB_REPO": "github_repo",
}
# The terms version an agency accepts at sign-up when PP_TERMS_VERSION is not set (spec 12, D5).
# The same value is the default of `terms_version` in backend/app/core/config.py and
# `TERMS_VERSION` in public-site/src/content/terms.ts: tests/test_backend_settings.py fails
# while the three differ.
DEFAULT_TERMS_VERSION = "2026-12-draft"
# One address and nothing around it: no display name, no "mailto:", no list.
_EMAIL_PART = r"[^@\s<>()\[\],;:\"\\]+"


@dataclass(frozen=True)
class EnvConfig:
    env: str
    account: str
    region: str = "eu-west-2"
    domain_name: str = ""
    hosted_zone_id: str = ""
    alarm_email: str = ""
    github_repo: str = ""
    # Laptop app origin (dev only, see load_env_config).
    local_app_origin: str = "http://localhost:5173"
    # Shown where the app says "contact support" (spec 12, D42). Empty until the owner sets
    # PP_SUPPORT_EMAIL; the app then shows the words with no address.
    support_email: str = ""
    # Recorded when an agency signs up (spec 12, D5): the version the page /terms shows.
    terms_version: str = DEFAULT_TERMS_VERSION

    @property
    def web_host(self) -> str:
        return f"{self.env}.{self.domain_name}"

    @property
    def origin_host(self) -> str:
        return f"origin.{self.env}.{self.domain_name}"

    @property
    def prefix(self) -> str:
        return f"pp-{self.env}"

    @property
    def image_tag_param(self) -> str:
        return f"/pp/{self.env}/image-tag"

    @property
    def site_image_tag_param(self) -> str:
        return f"/pp/{self.env}/site-image-tag"

    @property
    def cognito_domain_prefix(self) -> str:
        return f"pp-{self.env}-{self.account}"


def load_env_config(environ: Mapping[str, str] = os.environ) -> EnvConfig:
    missing = [k for k in REQUIRED if not environ.get(k)]
    if missing:
        raise ValueError(f"missing environment variables: {', '.join(missing)}")
    if not re.fullmatch(r"\d{12}", environ["PP_AWS_ACCOUNT"]):
        raise ValueError("PP_AWS_ACCOUNT must be a 12-digit AWS account id")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", environ["PP_GITHUB_REPO"]):
        raise ValueError("PP_GITHUB_REPO must look like owner/name")
    values = {field: environ[key] for key, field in REQUIRED.items()}
    extra: dict[str, object] = {}
    origin = environ.get("PP_LOCAL_APP_ORIGIN")
    if origin is not None:
        if values["env"] != "dev":
            raise ValueError("PP_LOCAL_APP_ORIGIN is only allowed when PP_ENV is dev")
        match = re.fullmatch(r"http://(?:localhost|127\.0\.0\.1):(\d{1,5})", origin)
        if not match or not 1 <= int(match.group(1)) <= 65535:
            raise ValueError("PP_LOCAL_APP_ORIGIN must be http://localhost:<port> or http://127.0.0.1:<port>")
        extra["local_app_origin"] = origin
    # Optional, and an empty value counts as not set: the deploy workflow passes each repository
    # variable whether or not it exists.
    support_email = environ.get("PP_SUPPORT_EMAIL", "").strip()
    if support_email:
        looks_right = re.fullmatch(rf"{_EMAIL_PART}@{_EMAIL_PART}\.{_EMAIL_PART}", support_email)
        if not looks_right or len(support_email) > 254:
            raise ValueError("PP_SUPPORT_EMAIL must be one email address, such as help@example.com")
        extra["support_email"] = support_email
    terms_version = environ.get("PP_TERMS_VERSION", "").strip()
    if terms_version:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}", terms_version):
            raise ValueError("PP_TERMS_VERSION must be 1 to 40 letters, digits, dots, dashes or underscores")
        extra["terms_version"] = terms_version
    return EnvConfig(**values, **extra)  # type: ignore[arg-type]
