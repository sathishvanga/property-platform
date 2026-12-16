"""Transactional email (spec 4, section 6): plain text, one recipient per message.

The sender never logs or stores an address, subject or body. `LoggingEmailSender` (local and
dev without email) logs the message type only; `SesEmailSender` sends through Amazon SES v2.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Protocol

import boto3

from app.core.config import Settings

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    text: str
    type: str  # e.g. "agreement.released"; logged and stored, the rest never is


class EmailSender(Protocol):
    async def send(self, email: Email) -> str | None:
        """Send one message; returns the provider's message id. Raises on failure."""
        ...


class LoggingEmailSender:
    async def send(self, email: Email) -> str | None:
        log.info("email not sent (log sender)", extra={"fields": {"type": email.type}})
        return None


class SesEmailSender:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._from = settings.email_from
        self._client: Any = client or boto3.client("sesv2", region_name=settings.cognito_region)

    async def send(self, email: Email) -> str | None:
        result = await asyncio.to_thread(
            self._client.send_email,
            FromEmailAddress=self._from,
            Destination={"ToAddresses": [email.to]},
            Content={
                "Simple": {
                    "Subject": {"Data": email.subject, "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": email.text, "Charset": "UTF-8"}},
                }
            },
        )
        message_id = result.get("MessageId")
        return str(message_id) if message_id else None


def build_email_sender(settings: Settings) -> EmailSender:
    return SesEmailSender(settings) if settings.email_sender == "ses" else LoggingEmailSender()
