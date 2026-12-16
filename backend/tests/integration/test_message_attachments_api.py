import hashlib
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.scanning import EICAR, GuardDutyTagScanner
from app.messages.attachments import incoming_key, stored_key
from tests.factories import audit_rows, create_attachment, create_conversation
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
PDF = b"%PDF-1.7\n% a boiler invoice\n"
PNG = b"\x89PNG\r\n\x1a\n a photo of the leak"
DOCX = b"PK\x03\x04 not allowed here"


async def _upload(
    client: AsyncClient,
    documents: FakeDocumentStore,
    w: dict[str, Any],
    conversation: UUID,
    headers: dict[str, str],
    data: bytes = PDF,
    filename: str = "../Invoice #12.pdf",
    declared: int | None = None,
) -> Response:
    r = await client.post(
        f"/api/v1/conversations/{conversation}/attachments/presign",
        headers=headers,
        json={"filename": filename, "size_bytes": declared or len(data)},
    )
    assert r.status_code == 200, r.text
    attachment = UUID(r.json()["attachment_id"])
    documents.objects[incoming_key(w["agency"], conversation, attachment)] = data
    return await client.post(
        f"/api/v1/conversations/{conversation}/attachments/{attachment}/confirm", headers=headers
    )


async def _send(
    client: AsyncClient, conversation: UUID, headers: dict[str, str], ids: list[str]
) -> Response:
    return await client.post(
        f"/api/v1/conversations/{conversation}/messages",
        headers=headers,
        json={"body": "See attached", "attachment_ids": ids},
    )


def _download_url(conversation: UUID, attachment: str) -> str:
    return f"/api/v1/conversations/{conversation}/attachments/{attachment}/download"


async def test_upload_send_and_download_an_attachment(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    r = await _upload(client, documents, w, conversation, w["tenant_h"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["display_filename"] == "Invoice _12.pdf"
    assert out["content_type"] == "application/pdf" and out["size_bytes"] == len(PDF)
    assert out["scan_status"] == "clean"
    key = stored_key(w["agency"], conversation, UUID(out["id"]))
    assert documents.objects[key] == PDF
    assert documents.posts[-1][0] == incoming_key(w["agency"], conversation, UUID(out["id"]))
    assert documents.posts[-1][1] == 10_485_760
    # Unsent files exist only for their uploader.
    r = await client.get(_download_url(conversation, out["id"]), headers=w["staff"])
    assert r.status_code == 404

    sent = await _send(client, conversation, w["tenant_h"], [out["id"]])
    assert sent.status_code == 201, sent.text
    assert [a["id"] for a in sent.json()["attachments"]] == [out["id"]]
    page = await client.get(f"/api/v1/conversations/{conversation}/messages", headers=w["staff"])
    assert page.json()["items"][0]["attachments"] == [out]
    r = await client.get(_download_url(conversation, out["id"]), headers=w["staff"])
    assert r.status_code == 200, r.text
    assert r.json() == {"url": f"https://documents.test/get/{key}?expires=300", "expires_in": 300}
    assert documents.gets[-1] == (key, "Invoice _12.pdf", "application/pdf", 300)
    # Others cannot reach it, even with the ids.
    r = await client.get(_download_url(conversation, out["id"]), headers=w["landlord_h"])
    assert r.status_code == 404 and r.json()["detail"] == "conversation not found"
    audits = await audit_rows(migrator_engine, w["agency"])
    mine = [(a["action"], a["metadata"]) for a in audits if a["target_id"] == str(conversation)]
    assert mine == [
        (
            "message.attachment_upload",
            {"attachment_id": out["id"], "content_type": "application/pdf"},
        ),
        ("message.send", {"message_id": sent.json()["id"], "attachment_count": 1}),
        ("message.attachment_download", {"attachment_id": out["id"]}),
    ]
    assert "Invoice" not in str(audits)


async def test_the_stored_attachment_is_the_file_that_was_checked(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second POST to the incoming key while the confirm runs must not change what is
    stored: the bytes read, sniffed and hashed are the bytes written."""
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    read = documents.get

    async def get_then_replace(key: str, *, max_bytes: int) -> bytes:
        data = await read(key, max_bytes=max_bytes)
        if key.startswith("incoming/"):
            documents.objects[key] = b"MZ\x90\x00 a different file"
        return data

    monkeypatch.setattr(documents, "get", get_then_replace)
    r = await _upload(client, documents, w, conversation, w["tenant_h"])
    assert r.status_code == 200, r.text
    key = stored_key(w["agency"], conversation, UUID(r.json()["id"]))
    assert documents.objects[key] == PDF
    assert documents.put_types[key] == "application/pdf"


async def test_confirm_checks_the_real_format_the_size_and_the_uploader(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    r = await _upload(client, documents, w, conversation, w["tenant_h"], DOCX, "letter.pdf")
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Attach a PDF, JPEG or PNG file"
    r = await _upload(client, documents, w, conversation, w["tenant_h"], PNG, "leak.pdf")
    assert r.json()["content_type"] == "image/png" and r.json()["display_filename"] == "leak.png"
    r = await client.post(
        f"/api/v1/conversations/{conversation}/attachments/presign",
        headers=w["tenant_h"],
        json={"filename": "big.pdf", "size_bytes": 10_485_761},
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Each file must be 10 MB or smaller"
    monkeypatch.setattr(app.state.settings, "message_attachment_max_bytes", 10)
    # The upload is larger than the size declared at presign.
    r = await _upload(
        client, documents, w, conversation, w["tenant_h"], PDF[:5] + b"x" * 20, declared=5
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Each file must be 10 MB or smaller"
    monkeypatch.setattr(app.state.settings, "message_attachment_max_bytes", 10_485_760)
    # Bound to its uploader and conversation; a confirm without an upload is refused.
    r = await client.post(
        f"/api/v1/conversations/{conversation}/attachments/presign",
        headers=w["tenant_h"],
        json={"filename": "a.pdf", "size_bytes": 10},
    )
    attachment = r.json()["attachment_id"]
    confirm = f"/api/v1/conversations/{conversation}/attachments/{attachment}/confirm"
    missing = "We could not find the uploaded file. Upload it again."
    for h in (w["staff"], w["tenant_h"]):  # someone else's upload; no upload yet
        r = await client.post(confirm, headers=h)
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == missing
    documents.objects[incoming_key(w["agency"], conversation, UUID(attachment))] = PDF
    assert (await client.post(confirm, headers=w["staff"])).status_code == 422
    assert (await client.post(confirm, headers=w["tenant_h"])).status_code == 200
    r = await client.post(confirm, headers=w["tenant_h"])  # already confirmed
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == missing


async def test_infected_and_pending_files_are_never_served(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    infected = (
        await _upload(client, documents, w, conversation, w["tenant_h"], PDF + EICAR)
    ).json()
    assert infected["scan_status"] == "infected"
    r = await _send(client, conversation, w["tenant_h"], [infected["id"]])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "One of the attached files cannot be used"
    r = await client.get(_download_url(conversation, infected["id"]), headers=w["tenant_h"])
    assert r.status_code == 410 and r.json()["detail"] == "This file could not be accepted"

    app.state.scanner = GuardDutyTagScanner()
    pending = (await _upload(client, documents, w, conversation, w["tenant_h"])).json()
    assert pending["scan_status"] == "pending"
    sent = await _send(client, conversation, w["tenant_h"], [pending["id"]])
    assert sent.status_code == 201, sent.text
    r = await client.get(_download_url(conversation, pending["id"]), headers=w["staff"])
    assert r.status_code == 409
    assert r.json()["detail"] == "This file is still being checked. Try again in a minute."
    key = stored_key(w["agency"], conversation, UUID(pending["id"]))
    documents.object_tags[key] = {"GuardDutyMalwareScanStatus": "NO_THREATS_FOUND"}
    page = await client.get(f"/api/v1/conversations/{conversation}/messages", headers=w["staff"])
    assert page.json()["items"][0]["attachments"][0]["scan_status"] == "clean"
    r = await client.get(_download_url(conversation, pending["id"]), headers=w["staff"])
    assert r.status_code == 200


async def test_only_own_unsent_files_of_this_conversation_can_be_attached(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    other = await create_conversation(migrator_engine, w["agency"], w["property"], w["staff_user"])
    staff_file = await create_attachment(
        migrator_engine, w["agency"], conversation, w["staff_user"]
    )
    elsewhere = await create_attachment(migrator_engine, w["agency"], other, w["tenant"])
    failed = await create_attachment(
        migrator_engine, w["agency"], conversation, w["tenant"], scan_status="failed"
    )
    for ids in ([str(staff_file)], [str(elsewhere)], [str(failed)], [str(UUID(int=1))]):
        r = await _send(client, conversation, w["tenant_h"], ids)
        assert r.status_code == 422, ids
        assert r.json()["errors"][0]["msg"] == "One of the attached files cannot be used"
    six = [
        str(await create_attachment(migrator_engine, w["agency"], conversation, w["tenant"]))
        for _ in range(6)
    ]
    r = await _send(client, conversation, w["tenant_h"], six)
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "You can attach up to 5 files to a message"
    r = await _send(client, conversation, w["tenant_h"], six[:5] + six[:1])  # duplicates once
    assert r.status_code == 201 and len(r.json()["attachments"]) == 5
    # Already sent.
    r = await _send(client, conversation, w["tenant_h"], six[:1])
    assert r.status_code == 422
    async with migrator_engine.connect() as conn:
        count = (
            await conn.execute(
                text("SELECT count(*) FROM messages WHERE conversation_id = :c"),
                {"c": conversation},
            )
        ).scalar_one()
    assert count == 1  # refused sends left nothing behind


async def test_closed_conversations_take_no_uploads_but_keep_downloads(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["staff_user"]
    )
    out = (await _upload(client, documents, w, conversation, w["staff"])).json()
    assert (await _send(client, conversation, w["staff"], [out["id"]])).status_code == 201
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE properties SET archived_at = now() WHERE id = :p",
        p=w["property"],
    )
    r = await client.post(
        f"/api/v1/conversations/{conversation}/attachments/presign",
        headers=w["staff"],
        json={"filename": "a.pdf", "size_bytes": 10},
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "This conversation is closed because the property is archived"
    r = await client.get(_download_url(conversation, out["id"]), headers=w["landlord_h"])
    assert r.status_code == 200
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE message_attachments SET purged_at = now(), display_filename = '' WHERE id = :i",
        i=UUID(out["id"]),
    )
    r = await client.get(_download_url(conversation, out["id"]), headers=w["staff"])
    assert r.status_code == 410
    assert r.json()["detail"] == "This file was removed under the retention policy"


async def test_attachments_need_document_storage(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["staff_user"]
    )
    monkeypatch.setattr(app.state.settings, "documents_bucket", "")
    r = await client.post(
        f"/api/v1/conversations/{conversation}/attachments/presign",
        headers=w["staff"],
        json={"filename": "a.pdf", "size_bytes": 10},
    )
    assert r.status_code == 503
    # Threads still load without the store.
    r = await client.get(f"/api/v1/conversations/{conversation}/messages", headers=w["staff"])
    assert r.status_code == 200


async def test_a_repeated_confirm_cannot_replace_the_stored_file(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    first = (await _upload(client, documents, w, conversation, w["tenant_h"])).json()
    key = stored_key(w["agency"], conversation, UUID(first["id"]))
    # The presigned POST is reused to put a different file, then the upload is confirmed again.
    documents.objects[incoming_key(w["agency"], conversation, UUID(first["id"]))] = PNG
    r = await client.post(
        f"/api/v1/conversations/{conversation}/attachments/{first['id']}/confirm",
        headers=w["tenant_h"],
    )
    assert r.status_code == 422
    assert documents.objects[key] == PDF
    assert documents.put_types[key] == "application/pdf"
    async with migrator_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT sha256, size_bytes, content_type FROM message_attachments WHERE id = :i"
                ),
                {"i": UUID(first["id"])},
            )
        ).one()
    assert row == (hashlib.sha256(PDF).hexdigest(), len(PDF), "application/pdf")
