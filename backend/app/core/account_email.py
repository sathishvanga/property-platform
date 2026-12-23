"""Account emails (spec 12, section 10): fixed text, no names, no free text, sent after the
transaction commits. They ignore notification preferences and are not stored."""

import logging
from collections.abc import Iterable
from dataclasses import dataclass

from app.core.email import Email, EmailSender

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Template:
    subject: str
    # `{app}` is the app's address; `{days}` is how long an invite lasts ("7 days"), from
    # the setting `invite_valid_days`, so the email never promises more than is true.
    body: str


TEMPLATES: dict[str, Template] = {
    "agency.welcome": Template(
        "Your agency is set up on Property Platform",
        "Your agency is ready to use. You can invite your team, add landlords and properties "
        "and create tenancies now. Listings can be published once we have looked at your "
        "agency; we will email you. Sign in: {app}",
    ),
    "access.invite": Template(
        "You have been invited to a workspace on Property Platform",
        "You have been invited to a workspace on Property Platform. Sign in to see who "
        "invited you and accept: {app}/join The invite can be used for {days}.",
    ),
    "advertising.approved": Template(
        "You can now advertise on Property Platform",
        "Your listings can now be published on Property Platform. Sign in: {app}",
    ),
    "advertising.refused": Template(
        "Your advertising on Property Platform needs attention",
        "We could not switch on advertising for your workspace. Sign in to read why and what "
        "to change: {app}",
    ),
    "workspace.suspended": Template(
        "Your workspace on Property Platform is suspended",
        "Your workspace has been suspended. You can sign in and read your records but cannot "
        "change anything. Sign in to read why: {app}",
    ),
    "workspace.reinstated": Template(
        "Your workspace on Property Platform is working again",
        "Your workspace has been reinstated. Sign in: {app}",
    ),
    "workspace.admin_invited": Template(
        "An admin was invited to your agency",
        "Property Platform support invited a new admin to your agency. Sign in to see who "
        "under People: {app}",
    ),
    "workspace.made_admin": Template(
        "You are now an admin of your agency",
        "Property Platform support has made you an admin of your agency. Sign in: {app}",
    ),
    "operator.granted": Template(
        "You are now a Property Platform operator",
        "You have been given access to the operator console. Sign in: {app}/operator",
    ),
    "operator.revoked": Template(
        "Your operator access has been removed",
        "Your access to the Property Platform operator console has been removed.",
    ),
}


def days_text(days: int) -> str:
    return "1 day" if days == 1 else f"{days} days"


async def send_account_emails(
    sender: EmailSender,
    type_: str,
    recipients: Iterable[str],
    app_base_url: str,
    *,
    invite_valid_days: int | None = None,
) -> tuple[int, int]:
    """Send one message of `type_` to each address; returns (sent, failed). A failed send
    never raises: the action these emails report has already been committed. Erased accounts
    are skipped. A text that states how long an invite lasts needs `invite_valid_days`: a
    caller that leaves it out is a mistake in the code and fails every time, in any test."""
    template = TEMPLATES[type_]
    if "{days}" in template.body and invite_valid_days is None:
        raise ValueError(f"{type_} needs invite_valid_days")
    text = template.body.format(app=app_base_url, days=days_text(invite_valid_days or 0))
    sent = failed = 0
    addresses = dict.fromkeys(r.strip().lower() for r in recipients if r)
    for to in addresses:
        if "@" not in to or to.endswith("@invalid"):
            continue
        try:
            await sender.send(
                Email(
                    to=to,
                    subject=template.subject,
                    text=text,
                    type=type_,
                )
            )
            sent += 1
        except Exception as exc:  # noqa: BLE001 - an email must never undo a committed action
            failed += 1
            log.warning(
                "account email failed",
                extra={"fields": {"type": type_, "error_type": type(exc).__name__}},
            )
    return sent, failed
