import hashlib
import io
import uuid
import zipfile
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.agreements.files import incoming_key, stored_key
from app.core.scanning import EICAR, GuardDutyTagScanner
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_landlord_link,
    create_membership,
    create_property,
    create_self_managed_workspace,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeDocumentStore, FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
PDF = b"%PDF-1.7\n% a tenancy agreement\n"
JPEG = b"\xff\xd8\xff\xe0 signed scan"
UNSIGNED = {
    "title": "Assured shorthold tenancy",
    "document_type": "tenancy_agreement",
    "jurisdiction": "england",
    "version_label": "v1",
    "signing_deadline": "2027-02-01",
    "responsibility_confirmed": True,
}


def _docx() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<document/>")
    return buffer.getvalue()


async def _headers(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    role: str,
    agency: UUID,
    user: UUID,
) -> dict[str, str]:
    caller = await bearer_for_role(issuer, idp, engine, role, agency, user)
    headers: dict[str, str] = caller["headers"]
    return headers


async def _world(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    *,
    authority: str = "landlord",
    tenants: int = 1,
    invite: bool = False,
) -> dict[str, Any]:
    """An agency property with a landlord, a draft tenancy with `tenants` applicant members
    (and an invite row when `invite`), its agreement, and bearer headers for everyone."""
    agency = await create_agency(engine)
    prop = await create_property(engine, agency, approval_authority=authority)
    landlord = await create_user(engine, sub=f"sub-{uuid.uuid4()}", full_name="Lorna Landlord")
    await create_membership(engine, agency, landlord, "landlord")
    await create_landlord_link(engine, agency, prop, landlord)
    tenancy = await create_tenancy(engine, agency, prop, approval_required=authority == "landlord")
    people = []
    for i in range(tenants):
        user = await create_user(engine, sub=f"sub-{uuid.uuid4()}", full_name=f"Tenant {i}")
        await create_membership(engine, agency, user, "applicant")
        await add_tenancy_tenant(engine, agency, tenancy, user_id=user, is_lead=i == 0)
        people.append(user)
    if invite:
        await add_tenancy_tenant(
            engine, agency, tenancy, invite_full_name="Ivy Invite", invite_email="ivy@example.com"
        )
    staff = await bearer_for_role(issuer, idp, engine, "agency_staff", agency)
    async with engine.connect() as conn:
        agreement = (
            await conn.execute(
                text("SELECT id FROM agreements WHERE tenancy_id = :t"), {"t": tenancy}
            )
        ).scalar_one()
    return {
        "agency": agency,
        "property": prop,
        "tenancy": tenancy,
        "agreement": agreement,
        "landlord": landlord,
        "tenants": people,
        "staff_user": staff["user"],
        "staff": staff["headers"],
        "landlord_h": await _headers(issuer, idp, engine, "landlord", agency, landlord),
        "tenant_h": [
            await _headers(issuer, idp, engine, "applicant", agency, user) for user in people
        ],
    }


async def _upload(
    client: AsyncClient,
    documents: FakeDocumentStore,
    w: dict[str, Any],
    headers: dict[str, str],
    kind: str,
    data: bytes = PDF,
    *,
    signer: str | None = None,
    extra: dict[str, Any] | None = None,
    filename: str = "agreement.pdf",
) -> Response:
    r = await client.post(
        f"/api/v1/agreements/{w['agreement']}/files/presign",
        headers=headers,
        json={"kind": kind, "signer_id": signer},
    )
    assert r.status_code == 200, r.text
    upload_id = r.json()["upload_id"]
    documents.objects[incoming_key(w["agency"], w["agreement"], UUID(upload_id))] = data
    body = {"upload_id": upload_id, "kind": kind, "filename": filename, "signer_id": signer}
    body.update(UNSIGNED if kind == "unsigned" else {})
    body.update(extra or {})
    return await client.post(
        f"/api/v1/agreements/{w['agreement']}/files", headers=headers, json=body
    )


async def _get(client: AsyncClient, w: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    r = await client.get(f"/api/v1/tenancies/{w['tenancy']}/agreement", headers=headers)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def _post(
    client: AsyncClient, w: dict[str, Any], headers: dict[str, str], path: str, json: Any = None
) -> Response:
    return await client.post(
        f"/api/v1/agreements/{w['agreement']}{path}", headers=headers, json=json
    )


async def _released(
    client: AsyncClient, documents: FakeDocumentStore, w: dict[str, Any], **release: Any
) -> dict[str, Any]:
    """Upload, approve where required and release (with `release` as the body)."""
    assert (await _upload(client, documents, w, w["staff"], "unsigned")).status_code == 201
    body = await _get(client, w, w["staff"])
    if body["landlord_approval_required"]:
        assert (await _post(client, w, w["landlord_h"], "/approve")).status_code == 200
    r = await _post(client, w, w["staff"], "/release", release or {})
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def _signer(body: dict[str, Any], party: str = "tenant", index: int = 0) -> dict[str, Any]:
    return [s for s in body["signers"] if s["party"] == party][index]


async def _download(
    client: AsyncClient, w: dict[str, Any], headers: dict[str, str], file_id: str
) -> Response:
    return await client.get(
        f"/api/v1/agreements/{w['agreement']}/files/{file_id}/download", headers=headers
    )


async def _log(engine: AsyncEngine, agency: UUID) -> list[tuple[Any, ...]]:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        rows = await conn.execute(
            text(
                "SELECT recipient_user_id, type, status FROM notification_log "
                "WHERE agency_id = :a ORDER BY created_at, type"
            ),
            {"a": agency},
        )
        return [tuple(r) for r in rows]


async def test_the_whole_flow_with_landlord_approval_and_a_landlord_signature(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    staff, landlord_h, tenant_h = w["staff"], w["landlord_h"], w["tenant_h"][0]
    landlord, tenant = str(w["landlord"]), str(w["tenants"][0])

    r = await _upload(client, documents, w, staff, "unsigned", filename="AST 2027.pdf")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "agency_draft_uploaded" and body["waiting_for_landlord"] is True
    unsigned = body["files"][0]
    assert (unsigned["display_filename"], unsigned["scan_status"]) == ("AST 2027.pdf", "clean")
    assert body["can_release"] is False and body["title"] == "Assured shorthold tenancy"
    assert body["ready_to_release"] is False
    assert [e.type for e in outbox.sent] == ["agreement.approval_needed"]
    stored = stored_key(w["agency"], w["agreement"], UUID(unsigned["id"]))
    assert documents.objects[stored] == PDF

    # Before release the tenant cannot see or fetch the unsigned file; the landlord can.
    assert (await _get(client, w, tenant_h))["files"] == []
    assert (await _download(client, w, tenant_h, unsigned["id"])).status_code == 404
    got = await _download(client, w, landlord_h, unsigned["id"])
    assert got.status_code == 200 and got.json()["expires_in"] == 300
    assert documents.gets[-1] == (stored, "AST 2027.pdf", "application/pdf", 300)
    refused = await _post(client, w, staff, "/release", {})
    assert refused.status_code == 409 and "landlord must approve" in refused.json()["detail"]

    approved = await _post(client, w, landlord_h, "/approve")
    assert approved.json()["ready_to_release"] is True
    [listed] = (await client.get("/api/v1/agreements", headers=staff)).json()["items"]
    assert listed["ready_to_release"] is True
    assert approved.status_code == 200 and approved.json()["waiting_for_landlord"] is False
    assert approved.json()["can_approve"] is False

    r = await _post(client, w, staff, "/release", {"landlord_user_ids": [landlord]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "awaiting_tenant_signature"
    assert [(s["party"], s["status"]) for s in body["signers"]] == [
        ("tenant", "awaiting"),
        ("landlord", "awaiting"),
    ]
    released = outbox.of_type("agreement.released")
    assert len(released) == 2

    mine = await _get(client, w, tenant_h)
    assert [f["id"] for f in mine["files"]] == [unsigned["id"]]
    assert _signer(mine)["is_me"] is True and _signer(mine)["can_upload"] is True
    assert (await _download(client, w, tenant_h, unsigned["id"])).status_code == 200

    tenant_signer = _signer(body)["id"]
    r = await _upload(client, documents, w, tenant_h, "signed", JPEG, signer=tenant_signer)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "signed_document_received"
    assert [e.type for e in outbox.sent][-1] == "agreement.signed_received"

    assert (await _post(client, w, staff, "/review")).json()["status"] == "under_agency_review"
    landlord_signer = _signer(body, "landlord")["id"]
    r = await _upload(client, documents, w, landlord_h, "signed", signer=landlord_signer)
    assert r.status_code == 201, r.text

    r = await _post(client, w, staff, f"/signers/{tenant_signer}/accept")
    assert r.json()["status"] == "awaiting_other_signature"
    r = await _post(client, w, staff, f"/signers/{landlord_signer}/accept")
    assert r.status_code == 200 and r.json()["can_complete"] is True
    tenant_copy = _signer(r.json())["current_file_id"]

    r = await _post(client, w, staff, "/complete", {"executed_file_id": tenant_copy})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed" and r.json()["executed_file_id"] == tenant_copy
    completed = outbox.of_type("agreement.completed")
    assert len(completed) == 2  # the tenant and the landlord, once each

    done = await _get(client, w, tenant_h)
    assert done["status"] == "completed"
    assert (await _download(client, w, tenant_h, tenant_copy)).status_code == 200

    log = await _log(migrator_engine, w["agency"])
    assert {(str(u), t, s) for u, t, s in log} >= {
        (landlord, "agreement.approval_needed", "sent"),
        (tenant, "agreement.released", "sent"),
        (landlord, "agreement.released", "sent"),
        (str(w["staff_user"]), "agreement.signed_received", "sent"),
        (tenant, "agreement.completed", "sent"),
        (landlord, "agreement.completed", "sent"),
    }
    actions = [a["action"] for a in await audit_rows(migrator_engine, w["agency"])]
    for action in (
        "agreement.upload_unsigned",
        "agreement.landlord_approve",
        "agreement.release",
        "agreement.download",
        "agreement.upload_signed",
        "agreement.upload_other_signature",
        "agreement.start_review",
        "agreement.accept",
        "agreement.complete",
    ):
        assert action in actions
    for row in await audit_rows(migrator_engine, w["agency"]):
        assert "AST" not in str(row["metadata"]) and "Tenant" not in str(row["metadata"])

    activated = await client.post(f"/api/v1/tenancies/{w['tenancy']}/activate", headers=staff)
    assert activated.status_code == 200, activated.text


@pytest.mark.parametrize("workspace", ["agency_decides", "self_managed"])
async def test_no_landlord_approval_when_the_agency_decides_or_the_landlord_runs_it(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    outbox: FakeEmailSender,
    workspace: str,
) -> None:
    if workspace == "agency_decides":
        w = await _world(issuer, idp, migrator_engine, authority="agency")
        manager = w["staff"]
    else:
        owner = await create_user(migrator_engine, sub=f"sub-{uuid.uuid4()}")
        agency, _ = await create_self_managed_workspace(migrator_engine, owner)
        prop = await create_property(migrator_engine, agency)
        await create_landlord_link(migrator_engine, agency, prop, owner)
        tenancy = await create_tenancy(migrator_engine, agency, prop)
        tenant = await create_user(migrator_engine)
        await create_membership(migrator_engine, agency, tenant, "applicant")
        await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
        manager = (await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord", agency))[
            "headers"
        ]
        async with migrator_engine.connect() as conn:
            agreement = (
                await conn.execute(
                    text("SELECT id FROM agreements WHERE tenancy_id = :t"), {"t": tenancy}
                )
            ).scalar_one()
        w = {"agency": agency, "tenancy": tenancy, "agreement": agreement, "staff": manager}
    r = await _upload(client, documents, w, manager, "unsigned", _docx(), filename="ast.docx")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["landlord_approval_required"] is False and body["can_release"] is True
    assert body["files"][0]["content_type"].endswith("wordprocessingml.document")
    assert outbox.of_type("agreement.approval_needed") == []
    r = await _post(client, w, manager, "/release", {})
    assert r.status_code == 200 and r.json()["status"] == "awaiting_tenant_signature"


@pytest.mark.parametrize(
    ("kind", "data", "filename", "message"),
    [
        ("unsigned", b"just some text", "agreement.pdf", "PDF or Word"),
        ("unsigned", JPEG, "agreement.jpg", "PDF or Word"),
        ("unsigned", b"PK\x03\x04broken zip", "agreement.docx", "PDF or Word"),
        ("unsigned", b"<html>%PDF-</html>", "agreement.pdf", "PDF or Word"),
        ("unsigned", b"%PDF" + b"x" * (20 * 1024 * 1024), "big.pdf", "20 MB or smaller"),
    ],
)
async def test_wrong_corrupted_spoofed_and_oversized_files_are_refused(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    kind: str,
    data: bytes,
    filename: str,
    message: str,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await _upload(client, documents, w, w["staff"], kind, data, filename=filename)
    assert r.status_code == 422, r.text
    assert message in r.json()["errors"][0]["msg"]
    body = await _get(client, w, w["staff"])
    assert body["files"] == [] and body["status"] == "awaiting_agency_upload"


async def test_signed_copies_must_be_pdf_jpeg_or_png(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine, authority="agency")
    body = await _released(client, documents, w)
    signer = _signer(body)["id"]
    r = await _upload(client, documents, w, w["tenant_h"][0], "signed", _docx(), signer=signer)
    assert r.status_code == 422 and "PDF, JPEG or PNG" in r.json()["errors"][0]["msg"]
    png = b"\x89PNG\r\n\x1a\n signed"
    r = await _upload(client, documents, w, w["tenant_h"][0], "signed", png, signer=signer)
    assert r.status_code == 201, r.text


async def test_confirm_needs_a_bound_existing_upload_and_the_responsibility_tick(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/agreements/{w['agreement']}"
    presign = await client.post(
        f"{url}/files/presign", headers=w["staff"], json={"kind": "unsigned"}
    )
    upload_id = presign.json()["upload_id"]
    assert presign.json()["max_bytes"] == 20 * 1024 * 1024
    assert documents.posts[-1][0] == incoming_key(w["agency"], w["agreement"], UUID(upload_id))
    base = {"upload_id": upload_id, "kind": "unsigned", "filename": "a.pdf", **UNSIGNED}

    missing = await client.post(f"{url}/files", headers=w["staff"], json=base)
    assert missing.status_code == 422 and "could not find" in missing.json()["errors"][0]["msg"]
    documents.objects[incoming_key(w["agency"], w["agreement"], UUID(upload_id))] = PDF
    unticked = await client.post(
        f"{url}/files", headers=w["staff"], json={**base, "responsibility_confirmed": False}
    )
    assert unticked.status_code == 422
    assert unticked.json()["errors"][0]["loc"] == ["body", "responsibility_confirmed"]
    no_title = await client.post(f"{url}/files", headers=w["staff"], json={**base, "title": None})
    assert no_title.status_code == 422
    stranger = await client.post(
        f"{url}/files", headers=w["staff"], json={**base, "upload_id": str(uuid.uuid4())}
    )
    assert stranger.status_code == 422
    other_staff = (
        await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", w["agency"])
    )["headers"]
    not_theirs = await client.post(f"{url}/files", headers=other_staff, json=base)
    assert not_theirs.status_code == 422  # the upload is bound to the person who asked for it
    ok = await client.post(f"{url}/files", headers=w["staff"], json=base)
    assert ok.status_code == 201
    again = await client.post(f"{url}/files", headers=w["staff"], json=base)
    assert again.status_code == 422  # an upload is confirmed once


async def test_the_stored_file_is_the_one_that_was_checked(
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
    read = documents.get

    async def get_then_replace(key: str, *, max_bytes: int) -> bytes:
        data = await read(key, max_bytes=max_bytes)
        if key.startswith("incoming/"):
            documents.objects[key] = b"MZ\x90\x00 a different file"
        return data

    monkeypatch.setattr(documents, "get", get_then_replace)
    r = await _upload(client, documents, w, w["staff"], "unsigned")
    assert r.status_code == 201, r.text
    file_id = UUID(r.json()["files"][0]["id"])
    assert documents.objects[stored_key(w["agency"], w["agreement"], file_id)] == PDF
    assert documents.put_types[stored_key(w["agency"], w["agreement"], file_id)] == (
        "application/pdf"
    )
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(w["agency"])}
        )
        sha, size = (
            await conn.execute(
                text("SELECT sha256, size_bytes FROM agreement_files WHERE id = :f"),
                {"f": file_id},
            )
        ).one()
    assert (sha, size) == (hashlib.sha256(PDF).hexdigest(), len(PDF))


async def test_an_infected_file_is_never_served_or_released(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine, authority="agency")
    r = await _upload(client, documents, w, w["staff"], "unsigned", PDF + EICAR)
    assert r.status_code == 201
    f = r.json()["files"][0]
    assert f["scan_status"] == "infected" and f["can_download"] is False
    assert r.json()["can_release"] is False
    got = await _download(client, w, w["staff"], f["id"])
    assert got.status_code == 409 and got.json()["detail"] == "This file could not be accepted"
    refused = await _post(client, w, w["staff"], "/release", {})
    assert refused.status_code == 409 and refused.json()["detail"] == REJECTED


REJECTED = (
    "The agreement file was rejected by the security check. A new version needs to be uploaded."
)


async def test_a_rejected_file_waiting_for_the_landlord_says_so(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await _upload(client, documents, w, w["staff"], "unsigned", PDF + EICAR)
    assert r.status_code == 201
    assert r.json()["file_rejected"] is True and r.json()["can_approve"] is False
    refused = await _post(client, w, w["landlord_h"], "/approve")
    assert refused.status_code == 409 and refused.json()["detail"] == REJECTED

    async def listed(who: str) -> tuple[bool, bool]:
        (item,) = (await client.get("/api/v1/agreements", headers=w[who])).json()["items"]
        return item["file_rejected"], item["action_needed"]

    # The landlord has nothing to approve; the agency has a new version to upload.
    assert await listed("landlord_h") == (True, False)
    assert await listed("staff") == (True, True)
    # A clean new version puts it back to the landlord.
    r = await _upload(client, documents, w, w["staff"], "unsigned")
    assert r.json()["file_rejected"] is False and r.json()["waiting_for_landlord"] is True
    assert await listed("landlord_h") == (False, True)


async def test_a_pending_scan_blocks_downloads_until_guardduty_tags_the_file(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    app.state.scanner = GuardDutyTagScanner()
    w = await _world(issuer, idp, migrator_engine, authority="agency")
    r = await _upload(client, documents, w, w["staff"], "unsigned")
    f = r.json()["files"][0]
    assert f["scan_status"] == "pending" and r.json()["can_release"] is False
    waiting = await _download(client, w, w["staff"], f["id"])
    assert waiting.status_code == 409 and "still being checked" in waiting.json()["detail"]
    key = stored_key(w["agency"], w["agreement"], UUID(f["id"]))
    documents.object_tags[key] = {"GuardDutyMalwareScanStatus": "NO_THREATS_FOUND"}
    body = await _get(client, w, w["staff"])
    assert body["files"][0]["scan_status"] == "clean" and body["can_release"] is True


async def test_a_new_version_resets_the_signers_and_keeps_the_history(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    body = await _released(client, documents, w)
    first = body["files"][0]["id"]
    signer = _signer(body)["id"]
    signed = await _upload(client, documents, w, w["tenant_h"][0], "signed", signer=signer)
    assert signed.status_code == 201
    r = await _upload(client, documents, w, w["staff"], "unsigned", extra={"version_label": "v2"})
    body = r.json()
    assert body["status"] == "agency_draft_uploaded" and body["waiting_for_landlord"] is True
    assert body["signers"] == []
    unsigned = [f for f in body["files"] if f["kind"] == "unsigned"]
    assert [(f["version_no"], f["version_label"], f["is_current"]) for f in unsigned] == [
        (1, "v1", False),
        (2, "v2", True),
    ]
    copy = next(f for f in body["files"] if f["kind"] == "signed")
    assert copy["signed_against_file_id"] == first
    assert (await _download(client, w, w["staff"], first)).status_code == 200
    assert len(outbox.of_type("agreement.approval_needed")) == 2
    # Between versions the tenant sees nothing to download.
    assert (await _get(client, w, w["tenant_h"][0]))["files"] == [copy | {"is_current": False}]
    assert (await _post(client, w, w["landlord_h"], "/approve")).status_code == 200
    body = (await _post(client, w, w["staff"], "/release", {})).json()
    assert [s["status"] for s in body["signers"]] == ["awaiting"]


async def test_a_correction_round_keeps_both_uploads(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine, authority="agency")
    body = await _released(client, documents, w)
    signer = _signer(body)["id"]
    tenant_h = w["tenant_h"][0]
    await _upload(client, documents, w, tenant_h, "signed", signer=signer)
    early = await _post(client, w, w["staff"], f"/signers/{signer}/correction", {"reason": "x"})
    assert early.status_code == 409  # review has not started
    await _post(client, w, w["staff"], "/review")
    r = await _post(
        client, w, w["staff"], f"/signers/{signer}/correction", {"reason": "Page 3 is not signed"}
    )
    assert r.status_code == 200 and r.json()["status"] == "correction_requested"
    email = outbox.of_type("agreement.correction_requested")[0]
    assert "Page 3 is not signed" in email.text
    mine = _signer(await _get(client, w, tenant_h))
    assert (mine["status"], mine["correction_reason"]) == (
        "correction_requested",
        "Page 3 is not signed",
    )
    r = await _upload(client, documents, w, tenant_h, "signed", JPEG, signer=signer)
    assert r.json()["status"] == "signed_document_received"
    copies = [f for f in r.json()["files"] if f["kind"] == "signed"]
    assert [f["version_no"] for f in copies] == [1, 2]
    events = (
        await client.get(f"/api/v1/agreements/{w['agreement']}/events", headers=tenant_h)
    ).json()
    correction = next(e for e in events if e["action"] == "request_correction")
    assert correction["reason"] == "Page 3 is not signed"


async def test_staff_upload_on_behalf_of_a_tenant_without_an_account(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine, authority="agency", invite=True)
    body = await _released(client, documents, w)
    invitee = _signer(body, index=1)
    assert (invitee["name"], invitee["has_account"], invitee["can_upload"]) == (
        "Ivy Invite",
        False,
        True,
    )
    no_reason = await _upload(client, documents, w, w["staff"], "signed", signer=invitee["id"])
    assert no_reason.status_code == 422
    assert no_reason.json()["errors"][0]["loc"] == ["body", "on_behalf_reason"]
    r = await _upload(
        client,
        documents,
        w,
        w["staff"],
        "signed",
        signer=invitee["id"],
        extra={"on_behalf_reason": "Signed on paper at the office"},
    )
    assert r.status_code == 201
    copy = next(f for f in r.json()["files"] if f["kind"] == "signed")
    assert copy["on_behalf"] is True and copy["on_behalf_reason"] == "Signed on paper at the office"
    tenant_view = await _get(client, w, w["tenant_h"][0])
    assert all(f["kind"] != "signed" for f in tenant_view["files"])
    assert _signer(tenant_view, index=1)["current_file_id"] is None


async def test_a_tenant_never_sees_the_staff_on_behalf_reason_in_the_history(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine, authority="agency")
    body = await _released(client, documents, w)
    signer = _signer(body)["id"]
    reason = "Tenant posted a paper copy"
    r = await _upload(
        client,
        documents,
        w,
        w["staff"],
        "signed",
        signer=signer,
        extra={"on_behalf_reason": reason},
    )
    assert r.status_code == 201, r.text
    url = f"/api/v1/agreements/{w['agreement']}/events"
    staff_events = (await client.get(url, headers=w["staff"])).json()
    assert reason in [e["reason"] for e in staff_events]
    tenant_events = (await client.get(url, headers=w["tenant_h"][0])).json()
    upload = next(e for e in tenant_events if e["action"] == "upload_signed")
    assert upload["signer_id"] == signer and upload["reason"] is None
    assert reason not in [e["reason"] for e in tenant_events]


async def test_tenants_see_only_their_own_signed_copies_and_events(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine, authority="agency", tenants=2)
    body = await _released(client, documents, w)
    first, second = _signer(body, index=0)["id"], _signer(body, index=1)["id"]
    a = await _upload(client, documents, w, w["tenant_h"][0], "signed", signer=first)
    assert a.json()["status"] == "awaiting_tenant_signature"
    wrong = await client.post(
        f"/api/v1/agreements/{w['agreement']}/files/presign",
        headers=w["tenant_h"][0],
        json={"kind": "signed", "signer_id": second},
    )
    assert wrong.status_code == 404  # not their signer record
    b = await _upload(client, documents, w, w["tenant_h"][1], "signed", signer=second)
    assert b.json()["status"] == "signed_document_received"
    seen = await _get(client, w, w["tenant_h"][0])
    signed = [f for f in seen["files"] if f["kind"] == "signed"]
    assert [f["signer_id"] for f in signed] == [first]
    other_copy = next(f["id"] for f in b.json()["files"] if f["signer_id"] == second)
    assert (await _download(client, w, w["tenant_h"][0], other_copy)).status_code == 404
    assert (await _download(client, w, w["landlord_h"], other_copy)).status_code == 200
    events = (
        await client.get(f"/api/v1/agreements/{w['agreement']}/events", headers=w["tenant_h"][0])
    ).json()
    assert {e["action"] for e in events} == {"upload_unsigned", "release", "upload_signed"}
    assert all(e["signer_id"] in (None, first) for e in events)


async def test_roles_and_records_are_enforced(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    tenant_h, landlord_h, staff = w["tenant_h"][0], w["landlord_h"], w["staff"]
    for path, body in (
        ("/release", {}),
        ("/review", None),
        ("/complete", {"executed_file_id": str(uuid.uuid4())}),
        ("/cancel", {"reason": "x"}),
    ):
        r = await _post(client, w, tenant_h, path, body)
        assert r.status_code == 403, (path, r.text)
    presign = await client.post(
        f"/api/v1/agreements/{w['agreement']}/files/presign",
        headers=tenant_h,
        json={"kind": "unsigned"},
    )
    assert presign.status_code == 403
    assert (await _post(client, w, staff, "/approve")).status_code == 403  # no approve permission
    assert (await _post(client, w, landlord_h, "/approve")).status_code == 409  # nothing uploaded

    # Another tenancy's tenant and another property's landlord see nothing.
    other = await _world(issuer, idp, migrator_engine)
    for h in (other["tenant_h"][0], other["landlord_h"]):
        assert (
            await client.get(f"/api/v1/agreements/{w['agreement']}", headers=h)
        ).status_code == 404
        assert (
            await client.get(f"/api/v1/tenancies/{w['tenancy']}/agreement", headers=h)
        ).status_code == 404
    denied = [r for r in await audit_rows(migrator_engine, w["agency"]) if r["outcome"] == "denied"]
    assert len(denied) >= 6


async def test_a_tenant_removed_from_the_draft_loses_access(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine, tenants=2)
    assert (
        await client.get(f"/api/v1/agreements/{w['agreement']}", headers=w["tenant_h"][1])
    ).status_code == 200
    r = await client.put(
        f"/api/v1/tenancies/{w['tenancy']}/tenants",
        headers=w["staff"],
        json={"tenants": [{"user_id": str(w["tenants"][0]), "is_lead": True}]},
    )
    assert r.status_code == 200, r.text
    gone = await client.get(f"/api/v1/agreements/{w['agreement']}", headers=w["tenant_h"][1])
    assert gone.status_code == 404


async def test_executed_upload_completion_and_its_rules(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine, authority="agency")
    body = await _released(client, documents, w)
    early = await client.post(
        f"/api/v1/agreements/{w['agreement']}/files/presign",
        headers=w["staff"],
        json={"kind": "executed"},
    )
    assert early.status_code == 409
    signer = _signer(body)["id"]
    await _upload(client, documents, w, w["tenant_h"][0], "signed", signer=signer)
    await _post(client, w, w["staff"], "/review")
    not_yet = await _post(
        client, w, w["staff"], "/complete", {"executed_file_id": body["files"][0]["id"]}
    )
    assert not_yet.status_code == 409
    await _post(client, w, w["staff"], f"/signers/{signer}/accept")
    r = await _upload(client, documents, w, w["staff"], "executed", filename="final.pdf")
    assert r.status_code == 201
    executed = next(f for f in r.json()["files"] if f["kind"] == "executed")
    # The unsigned draft is not an executed copy.
    bad = await _post(
        client, w, w["staff"], "/complete", {"executed_file_id": body["files"][0]["id"]}
    )
    assert bad.status_code == 422
    # Before completion the tenant does not see the executed upload.
    assert all(f["kind"] != "executed" for f in (await _get(client, w, w["tenant_h"][0]))["files"])
    done = await _post(client, w, w["staff"], "/complete", {"executed_file_id": executed["id"]})
    assert done.status_code == 200 and done.json()["status"] == "completed"
    tenant_files = (await _get(client, w, w["tenant_h"][0]))["files"]
    assert executed["id"] in {f["id"] for f in tenant_files}
    closed = await _post(client, w, w["staff"], "/cancel", {"reason": "Too late"})
    assert closed.status_code == 409


async def test_cancelling_opens_a_fresh_agreement_for_the_draft(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _upload(client, documents, w, w["staff"], "unsigned")
    r = await _post(client, w, w["staff"], "/cancel", {"reason": "Wrong template"})
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["cancel_reason"]) == ("cancelled", "Wrong template")
    fresh = await _get(client, w, w["staff"])
    assert fresh["id"] != str(w["agreement"]) and fresh["status"] == "awaiting_agency_upload"
    assert fresh["landlord_approval_required"] is True
    old = (await client.get(f"/api/v1/agreements/{w['agreement']}", headers=w["staff"])).json()
    assert old["status"] == "cancelled" and len(old["files"]) == 1
    assert (await _get(client, w, w["tenant_h"][0]))["cancel_reason"] is None


async def test_lists_summary_and_action_needed(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    listed = (await client.get("/api/v1/agreements", headers=w["staff"])).json()["items"]
    assert [(i["id"], i["action_needed"]) for i in listed] == [(str(w["agreement"]), True)]
    await _upload(client, documents, w, w["staff"], "unsigned")
    summary = (await client.get("/api/v1/agreements/summary", headers=w["staff"])).json()
    assert summary["awaiting_approval"] == 1 and summary["ready_to_release"] == 0
    landlord_items = (await client.get("/api/v1/agreements", headers=w["landlord_h"])).json()[
        "items"
    ]
    assert [i["action_needed"] for i in landlord_items] == [True]
    assert (await client.get("/api/v1/agreements", headers=w["staff"])).json()["items"][0][
        "action_needed"
    ] is False
    only_needed = "/api/v1/agreements?action_needed=true&limit=1"
    staff_needed = (await client.get(only_needed, headers=w["staff"])).json()
    assert staff_needed["items"] == [] and staff_needed["next_cursor"] is None
    landlord_needed = (await client.get(only_needed, headers=w["landlord_h"])).json()["items"]
    assert [i["id"] for i in landlord_needed] == [str(w["agreement"])]
    assert (
        await client.get("/api/v1/agreements/summary", headers=w["tenant_h"][0])
    ).status_code == 403
    await _post(client, w, w["landlord_h"], "/approve")
    await _post(client, w, w["staff"], "/release", {})
    tenant_items = (await client.get("/api/v1/agreements", headers=w["tenant_h"][0])).json()[
        "items"
    ]
    assert [(i["status"], i["action_needed"]) for i in tenant_items] == [
        ("awaiting_tenant_signature", True)
    ]
    tenant_needed = (await client.get(only_needed, headers=w["tenant_h"][0])).json()["items"]
    assert [i["id"] for i in tenant_needed] == [str(w["agreement"])]
    assert (await client.get(only_needed, headers=w["staff"])).json()["items"] == []
    filtered = await client.get(
        "/api/v1/agreements?status=completed&include_closed=true", headers=w["staff"]
    )
    assert filtered.json()["items"] == []
    bad = await client.get("/api/v1/agreements?cursor=bm90LWEtY3Vyc29y", headers=w["staff"])
    assert bad.status_code == 400


async def test_a_failed_email_is_logged_and_does_not_undo_the_action(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    outbox: FakeEmailSender,
) -> None:
    w = await _world(issuer, idp, migrator_engine, authority="agency")
    await _upload(client, documents, w, w["staff"], "unsigned")
    outbox.fail_next = 1
    r = await _post(client, w, w["staff"], "/release", {})
    assert r.status_code == 200 and r.json()["status"] == "awaiting_tenant_signature"
    assert await _log(migrator_engine, w["agency"]) == [
        (w["tenants"][0], "agreement.released", "failed")
    ]


async def test_one_failed_log_insert_keeps_the_records_of_emails_already_sent(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    outbox: FakeEmailSender,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine, authority="agency", tenants=2)
    await _upload(client, documents, w, w["staff"], "unsigned")
    send = outbox.send

    async def second_id_too_long(email: Any) -> str | None:
        message_id = await send(email)
        # The second id breaks the log's length check, so that row's insert fails.
        return "x" * 201 if len(outbox.sent) == 2 else message_id

    monkeypatch.setattr(outbox, "send", second_id_too_long)
    r = await _post(client, w, w["staff"], "/release", {})
    assert r.status_code == 200, r.text
    assert len(outbox.of_type("agreement.released")) == 2
    log = await _log(migrator_engine, w["agency"])
    assert len(log) == 1 and log[0][1:] == ("agreement.released", "sent")
    assert log[0][0] in w["tenants"]


async def test_a_landlords_accepted_copy_can_be_the_executed_copy_and_tenants_see_only_it(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine, authority="agency", tenants=2)
    body = await _released(client, documents, w, landlord_user_ids=[str(w["landlord"])])
    first, second = _signer(body, index=0)["id"], _signer(body, index=1)["id"]
    landlord_signer = _signer(body, "landlord")["id"]
    await _upload(client, documents, w, w["tenant_h"][0], "signed", signer=first)
    await _upload(client, documents, w, w["tenant_h"][1], "signed", signer=second)
    landlord_up = await _upload(
        client, documents, w, w["landlord_h"], "signed", signer=landlord_signer
    )
    landlord_copy = next(
        f["id"] for f in landlord_up.json()["files"] if f["signer_id"] == landlord_signer
    )
    await _post(client, w, w["staff"], "/review")
    for s in (first, second, landlord_signer):
        assert (await _post(client, w, w["staff"], f"/signers/{s}/accept")).status_code == 200
    done = await _post(client, w, w["staff"], "/complete", {"executed_file_id": landlord_copy})
    assert done.status_code == 200, done.text
    seen = await _get(client, w, w["tenant_h"][0])
    signed = {f["id"]: f for f in seen["files"] if f["kind"] == "signed"}
    assert landlord_copy in signed and signed[landlord_copy]["can_download"] is True
    own = next(f["id"] for f in done.json()["files"] if f["signer_id"] == first)
    other = next(f["id"] for f in done.json()["files"] if f["signer_id"] == second)
    assert set(signed) == {landlord_copy, own}
    assert (await _download(client, w, w["tenant_h"][0], landlord_copy)).status_code == 200
    assert (await _download(client, w, w["tenant_h"][0], other)).status_code == 404


async def test_deleting_a_draft_whose_cancelled_agreement_has_history_cancels_it(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await _upload(client, documents, w, w["staff"], "unsigned")
    assert (await _post(client, w, w["staff"], "/cancel", {"reason": "Wrong"})).status_code == 200
    r = await client.delete(f"/api/v1/tenancies/{w['tenancy']}", headers=w["staff"])
    assert r.status_code in (200, 204), r.text
    async with migrator_engine.connect() as conn:
        status = (
            await conn.execute(
                text("SELECT status FROM tenancies WHERE id = :t"), {"t": w["tenancy"]}
            )
        ).scalar_one()
        statuses = sorted(
            (
                await conn.execute(
                    text("SELECT status FROM agreements WHERE tenancy_id = :t"),
                    {"t": w["tenancy"]},
                )
            ).scalars()
        )
    assert status == "cancelled" and statuses == ["cancelled", "cancelled"]


async def test_two_simultaneous_confirms_of_one_upload_cannot_both_succeed(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    import asyncio

    w = await _world(issuer, idp, migrator_engine, authority="agency")
    url = f"/api/v1/agreements/{w['agreement']}"
    presign = await client.post(
        f"{url}/files/presign", headers=w["staff"], json={"kind": "unsigned"}
    )
    upload_id = presign.json()["upload_id"]
    documents.objects[incoming_key(w["agency"], w["agreement"], UUID(upload_id))] = PDF
    body = {"upload_id": upload_id, "kind": "unsigned", "filename": "a.pdf", **UNSIGNED}
    results = await asyncio.gather(
        client.post(f"{url}/files", headers=w["staff"], json=body),
        client.post(f"{url}/files", headers=w["staff"], json=body),
    )
    assert sorted(r.status_code for r in results) == [201, 422]
