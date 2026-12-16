from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.email import Email, LoggingEmailSender, SesEmailSender, build_email_sender
from app.core.scanning import (
    EICAR,
    FakeScanner,
    GuardDutyTagScanner,
    build_scanner,
)
from tests.fakes import FakeDocumentStore


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        (None, "pending"),
        ("NO_THREATS_FOUND", "clean"),
        ("THREATS_FOUND", "infected"),
        ("UNSUPPORTED", "failed"),
        ("ACCESS_DENIED", "failed"),
        ("FAILED", "failed"),
        ("SOMETHING_NEW", "failed"),
    ],
)
async def test_guardduty_scanner_reads_the_result_tag(tag: str | None, expected: str) -> None:
    store = FakeDocumentStore()
    if tag is not None:
        store.object_tags["k"] = {"GuardDutyMalwareScanStatus": tag}
    assert await GuardDutyTagScanner().result(store, "k") == expected


async def test_fake_scanner_flags_eicar_only() -> None:
    store = FakeDocumentStore()
    store.objects["clean"] = b"%PDF-1.7 hello"
    store.objects["bad"] = b"%PDF-1.7 " + EICAR
    assert await FakeScanner().result(store, "clean") == "clean"
    assert await FakeScanner().result(store, "bad") == "infected"
    assert isinstance(build_scanner("fake"), FakeScanner)
    assert isinstance(build_scanner("guardduty"), GuardDutyTagScanner)


def test_fake_scanner_and_email_settings_are_checked() -> None:
    cognito = {
        "cognito_user_pool_id": "p",
        "cognito_client_id": "c",
        "cognito_domain": "https://auth.test",
        "report_ip_salt": "s" * 32,
    }
    assert Settings().document_scanner == "guardduty"
    with pytest.raises(ValidationError, match="document_scanner=fake"):
        Settings(env="dev", document_scanner="fake", **cognito)
    with pytest.raises(ValidationError, match="email_from"):
        Settings(email_sender="ses")
    assert Settings(email_sender="ses", email_from="no-reply@example.com").email_from


class _Ses:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def send_email(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"MessageId": "ses-1"}


async def test_ses_sender_sends_plain_text_from_the_configured_address() -> None:
    client = _Ses()
    sender = SesEmailSender(
        Settings(email_sender="ses", email_from="no-reply@example.com"), client=client
    )
    message_id = await sender.send(
        Email(to="t@example.com", subject="Hello", text="Body", type="agreement.released")
    )
    assert message_id == "ses-1"
    assert client.calls == [
        {
            "FromEmailAddress": "no-reply@example.com",
            "Destination": {"ToAddresses": ["t@example.com"]},
            "Content": {
                "Simple": {
                    "Subject": {"Data": "Hello", "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": "Body", "Charset": "UTF-8"}},
                }
            },
        }
    ]


async def test_log_sender_logs_the_type_only(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO")
    assert isinstance(build_email_sender(Settings()), LoggingEmailSender)
    sent = await LoggingEmailSender().send(
        Email(to="secret@example.com", subject="Private", text="Body", type="agreement.completed")
    )
    assert sent is None
    assert "secret@example.com" not in caplog.text and "Private" not in caplog.text
    assert isinstance(
        build_email_sender(Settings(email_sender="ses", email_from="a@example.com")),
        SesEmailSender,
    )
