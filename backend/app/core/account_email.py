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
    body: str  # `{app}` is the app's address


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
        "invited you and accept: {app}/join The invite can be used for 7 days.",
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


async def send_account_emails(
    sender: EmailSender, type_: str, recipients: Iterable[str], app_base_url: str
) -> tuple[int, int]:
    """Send one message of `type_` to each address; returns (sent, failed). Never raises: the
    action these emails report has already been committed. Erased accounts are skipped."""
    template = TEMPLATES[type_]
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
                    text=template.body.format(app=app_base_url),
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
