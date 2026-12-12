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
    return EnvConfig(**{field: environ[key] for key, field in REQUIRED.items()})
