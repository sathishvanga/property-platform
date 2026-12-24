import json
from functools import lru_cache
from typing import Literal, Self
from urllib.parse import quote

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCAL_PUBLIC_SITE = "http://localhost:3000"  # where docker compose serves the public site
LOCAL_REPORT_IP_SALT = "local-only-report-ip-salt"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PP_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    env: str = "local"
    database_url: str = "postgresql+asyncpg://app_user:app_user_local_password@localhost:5432/pp"
    migrator_database_url: str = (
        "postgresql+asyncpg://app_migrator:app_migrator_local@localhost:5432/pp"
    )
    redis_url: str = "redis://localhost:6379/0"
    # JSON secrets as injected by ECS; when set they override the matching *_url.
    database_secret: str = ""
    migrator_database_secret: str = ""
    app_base_url: str = "http://localhost:5173"

    cognito_region: str = "eu-west-2"
    cognito_user_pool_id: str = ""
    cognito_client_id: str = ""
    cognito_domain: str = ""  # e.g. https://pp-dev.auth.eu-west-2.amazoncognito.com

    cookie_secure: bool = True
    session_idle_seconds: int = Field(28800, ge=300, le=86400)
    session_absolute_seconds: int = Field(43200, ge=600, le=86400)

    rate_limit_auth_per_minute: int = Field(30, ge=1)
    rate_limit_invite_per_minute: int = Field(20, ge=1)
    rate_limit_public_per_minute: int = Field(60, ge=1)  # public listing and marketplace reads
    # GET /public/marketplace/sitemap: its own bucket, so the crawler fetching sitemap.xml (whose
    # address the site forwards) is not refused for having spent the public one on pages.
    rate_limit_sitemap_per_minute: int = Field(10, ge=1)
    rate_limit_reports_per_hour: int = Field(5, ge=1)  # public "Report this listing", per IP
    # Sub-project 12 (agency onboarding, People, operator console).
    rate_limit_agency_create_per_minute: int = Field(5, ge=1)
    rate_limit_account_lookup_per_minute: int = Field(10, ge=1)
    terms_version: str = "2026-12-draft"  # recorded with each agency's acceptance (spec D5)
    # Where the public site is, for the app's links to it (the terms). Empty means the same host
    # as the app, which is how it is served in AWS; local runs have it on its own port.
    public_site_url: str = ""
    support_email: str = ""  # shown where the app says "contact support" (spec D42)
    # Must equal the sign-in pool's temporary password life (infra/pp_infra/auth.py).
    invite_valid_days: int = Field(7, ge=1, le=30)
    invite_daily_cap: int = Field(200, ge=1)  # invites one workspace may send in 24 hours
    invite_resend_gap_minutes: int = Field(10, ge=0, le=1440)
    # Key for the salted hash of a reporter's IP address. Required outside local.
    report_ip_salt: str = LOCAL_REPORT_IP_SALT
    # Platform operators' sessions end after this much inactivity (spec 7.2).
    operator_session_idle_seconds: int = Field(1800, ge=300, le=86400)

    # Number of trusted proxies appending to X-Forwarded-For (CloudFront + ALB = 2).
    trusted_proxy_hops: int = Field(0, ge=0)

    # Listing photos (S3). The endpoint override exists only for local moto and tests.
    media_bucket: str = ""
    media_public_base_url: str = ""  # e.g. https://dev.example.co.uk/media (no trailing /)
    s3_endpoint_url: str | None = None
    application_retention_days: int = Field(180, ge=1, le=3650)
    purge_timeout_seconds: float = Field(900, gt=0)
    apply_rate_per_hour: int = Field(5, ge=1)
    # Successful viewing requests per user per hour (spec 5.3), counted like apply_rate_per_hour.
    viewing_request_rate_per_hour: int = Field(5, ge=1)

    # Agreement documents (spec 4, section 7): a private bucket, never behind CloudFront. The
    # scanner reads GuardDuty's result tag; "fake" (local and tests only) marks every file clean
    # except one holding the EICAR test string.
    documents_bucket: str = ""
    document_scanner: Literal["guardduty", "fake"] = "guardduty"
    # Retention (spec 4, section 8): completed agreements are kept this many years after the
    # tenancy ends, cancelled ones this many days after cancellation.
    agreement_retention_years: int = Field(6, ge=1, le=50)
    cancelled_agreement_retention_days: int = Field(180, ge=1, le=3650)
    # Transactional email: "log" writes the type and recipient id to the log (local and dev
    # without email), "ses" sends through Amazon SES from `email_from`.
    email_sender: Literal["log", "ses"] = "log"
    email_from: str = ""
    # Messages and notifications (spec 7a, section 5.9). Successful messages per user per hour,
    # counted like viewing_request_rate_per_hour; the attachment size limit; how long in-app
    # notifications and delivery logs are kept; how long conversations are kept after their
    # tenancy ends (cancelled tenancies use cancelled_agreement_retention_days).
    message_rate_per_hour: int = Field(60, ge=1)
    message_attachment_max_bytes: int = Field(10_485_760, ge=1, le=10_485_760)
    notification_retention_days: int = Field(365, ge=1, le=3650)
    message_retention_years: int = Field(6, ge=1, le=50)
    # Issues and complaints (spec 8a, section 5.9). New issues and complaints, and updates, per
    # user per hour, counted like message_rate_per_hour; the evidence size limit and the long
    # edge cleaned photos are capped at; how long issues and complaints are kept (section 10.3).
    case_rate_per_hour: int = Field(10, ge=1)
    case_update_rate_per_hour: int = Field(60, ge=1)
    evidence_max_bytes: int = Field(10_485_760, ge=1, le=10_485_760)
    evidence_max_edge: int = Field(4096, ge=400, le=8192)
    issue_retention_years: int = Field(6, ge=1, le=50)
    complaint_retention_years: int = Field(6, ge=1, le=50)
    # Inspections (spec 8b, section 5.12): how long inspections are kept after the tenancy ends
    # (or after the last activity without a tenancy), and the photo and file limits per
    # inspection and per attach call. Rate limits reuse the two case settings above.
    inspection_retention_years: int = Field(6, ge=1, le=50)
    inspection_max_files: int = Field(200, ge=1, le=1000)
    inspection_files_per_batch: int = Field(10, ge=1, le=50)
    # Rent (spec 6a, section 7): references, notes and reasons are blanked this many years after
    # the later of the tenancy's end and the last entry. Subject to legal advice.
    rent_retention_years: int = Field(6, ge=1, le=50)
    # Renewals and move-out (spec 9, D13, D16, D19): an ended tenancy is archived this many days
    # after its last day; a forwarding address is blanked this many days after it; move-out
    # notes, notice notes and deposit deduction text are blanked this many years after the end.
    move_out_archive_days: int = Field(180, ge=30, le=3650)
    move_out_forwarding_days: int = Field(365, ge=30, le=3650)
    move_out_retention_years: int = Field(6, ge=1, le=50)

    db_pool_size: int = Field(5, ge=1, le=50)
    db_max_overflow: int = Field(5, ge=0, le=50)
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _urls_from_secrets(self) -> Self:
        def build(raw: str) -> str:
            s = json.loads(raw)
            user = quote(str(s["username"]), safe="")
            password = quote(str(s["password"]), safe="")
            return (
                f"postgresql+asyncpg://{user}:{password}@{s['host']}:{s['port']}/{s['dbname']}"
                "?ssl=require"
            )

        if self.database_secret:
            self.database_url = build(self.database_secret)
        if self.migrator_database_secret:
            self.migrator_database_url = build(self.migrator_database_secret)
        return self

    @model_validator(mode="after")
    def _require_cognito_outside_local(self) -> Self:
        if self.env != "local":
            missing = [
                name
                for name in ("cognito_user_pool_id", "cognito_client_id", "cognito_domain")
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError(f"missing settings for env={self.env}: {', '.join(missing)}")
        return self

    @model_validator(mode="after")
    def _report_salt_outside_local(self) -> Self:
        if self.env != "local" and (
            self.report_ip_salt == LOCAL_REPORT_IP_SALT or len(self.report_ip_salt) < 32
        ):
            raise ValueError("report_ip_salt must be set (32+ characters) outside local")
        return self

    @model_validator(mode="after")
    def _no_s3_endpoint_override_outside_local(self) -> Self:
        if self.env != "local" and self.s3_endpoint_url:
            raise ValueError("s3_endpoint_url is only allowed when env=local")
        self.media_public_base_url = self.media_public_base_url.rstrip("/")
        return self

    @model_validator(mode="after")
    def _real_scanner_and_email_outside_local(self) -> Self:
        if self.env != "local" and self.document_scanner == "fake":
            raise ValueError("document_scanner=fake is only allowed when env=local")
        if self.email_sender == "ses" and "@" not in self.email_from:
            raise ValueError("email_from must be set when email_sender=ses")
        return self

    @model_validator(mode="after")
    def _public_site(self) -> Self:
        if self.env == "local" and not self.public_site_url:
            self.public_site_url = LOCAL_PUBLIC_SITE
        self.public_site_url = self.public_site_url.rstrip("/")
        return self

    @property
    def cookie_name(self) -> str:
        return "__Host-session" if self.cookie_secure else "session"

    @property
    def oauth_cookie_name(self) -> str:
        return "__Host-oauth" if self.cookie_secure else "oauth"

    @property
    def callback_url(self) -> str:
        return f"{self.app_base_url}/api/v1/auth/callback"

    @property
    def cognito_issuer(self) -> str:
        return (
            f"https://cognito-idp.{self.cognito_region}.amazonaws.com/{self.cognito_user_pool_id}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
