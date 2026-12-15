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
    return EnvConfig(**values, **extra)  # type: ignore[arg-type]
