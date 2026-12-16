# Agreements (Sub-project 4) Part 02: Agreements API, Tenancy Integration, Erasure and Retention

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Read `2026-12-16-agreements-00-overview.md` first: its Global Constraints, owner decisions, plan-writer notes and shared contracts apply to every task here.

**Spec:** `docs/superpowers/specs/2026-12-13-agreements-design.md` (binding).

### Task B-3: Agreements API: uploads, downloads, workflow, emails and the isolation matrix

The `app/agreements` module and its 13 routes (shared contracts, "API"). Uploads go browser to S3 (`incoming/`) by presigned POST, then a confirm call reads at most 20 MiB, sniffs the real format, hashes it, copies it to `agreements/` under a key from server ids only and records it with its scan state; downloads are 5-minute attachment URLs for clean files only, each a `download` event. Every action locks property, tenancy, agreement (in that order), writes an event and an ids-only audit row, and returns emails that the route sends after its commit, logging each attempt in `notification_log`. `delete_draft` now cancels a draft whose agreement has files or history instead of deleting it (the rest of the tenancy integration is B-4; this part moves here because the isolation world's agreement has files). Every new route joins the isolation matrix.

**Files:**

- Create: `backend/app/agreements/files.py`
- Create: `backend/app/agreements/notifications.py`
- Create: `backend/app/agreements/repository.py`
- Create: `backend/app/agreements/resolver.py`
- Create: `backend/app/agreements/router.py`
- Create: `backend/app/agreements/schemas.py`
- Create: `backend/app/agreements/service.py`
- Create: `backend/app/agreements/uploads.py`
- Create: `backend/app/agreements/workflow.py`
- Modify: `backend/app/main.py`
- Modify: `backend/app/tenancies/repository.py`
- Modify: `backend/app/tenancies/service.py`
- Create: `backend/tests/integration/test_agreements_api.py`
- Modify: `backend/tests/isolation/test_isolation_matrix.py`
- Create: `backend/tests/unit/test_agreement_files.py`

**Interfaces:**

- Resolver `"agreement"`: `AgreementResolver` (manage: the agency; otherwise tenancies the caller is a tenant of, plus properties the caller is a landlord of).
- `app.agreements.service`: `View`, `view_for`, `released`, `waiting_for_landlord`, `current_unsigned`, `can_download`, `signer_can_upload`, `all_accepted`, `build_out`, `visible_row`, `locked_row`, `get_detail`, `get_for_tenancy`, `list_events`, `list_agreements`, `get_summary`, `create_for_tenancy(ctx, *, tenancy_id, jurisdiction, approval_authority) -> UUID`.
- `app.agreements.workflow`: `approve`, `release`, `start_review`, `accept`, `request_correction`, `complete`, `cancel` (each returns `list[Notice]`), `after_signed_upload`, `close_agreement(ctx, row, reason)`.
- `app.agreements.uploads`: `presign`, `confirm`, `refresh_scans`, `download`.
- `app.agreements.notifications`: `Notice(user_id, type, agreement_id, reason=None)`, `landlord_notices`, `signer_notices`, `compose`, `deliver(ctx, sender, app_url, notices)`.
- `app.agreements.files`: `MAX_FILE_BYTES`, `ALLOWED_TYPES`, `incoming_key`, `stored_key`, `sniff`, `display_filename`.
- `app.agreements.repository`: `AgreementRow`, `SignerRow`, `FileRow`, `EventRow`, `AgreementListRow` and the queries listed in the module.
- `app.tenancies.repository`: `TenancyRow.cancelled_at`, `mark_cancelled(db, tenancy_id, actor)`.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_agreements_api.py`:

````python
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
    assert refused.status_code == 409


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
````

Diff for `backend/tests/isolation/test_isolation_matrix.py`:

````diff
diff --git a/backend/tests/isolation/test_isolation_matrix.py b/backend/tests/isolation/test_isolation_matrix.py
index 0d62f49..f186458 100644
--- a/backend/tests/isolation/test_isolation_matrix.py
+++ b/backend/tests/isolation/test_isolation_matrix.py
@@ -26,6 +26,7 @@ from tests.factories import (
     create_user,
     create_viewing,
     make_operator,
+    set_agreement_state,
     sync_listing,
     workspace_owner,
 )
@@ -340,8 +341,9 @@ async def _lettings_world(
     engine: AsyncEngine, agency: UUID | None = None, approval_authority: str | None = None
 ) -> dict[str, UUID]:
     """One agency's records: a property with a landlord, a draft tenancy with a tenant, a
-    published listing with a photo, an application whose lead is an applicant member, and that
-    applicant's viewing request for the listing.
+    published listing with a photo, an application whose lead is an applicant member, that
+    applicant's viewing request for the listing, and the draft's agreement under review (its
+    unsigned file and the tenant's received signed copy).
     In a self-managed workspace the authority is `landlord` and the owner is a co-landlord
     (as on every property they create)."""
     agency = agency or await create_agency(engine)
@@ -373,6 +375,7 @@ async def _lettings_world(
         ).scalar_one()
     await create_application_check(engine, agency, person, "affordability")  # apply makes these
     viewing = await create_viewing(engine, agency, listing, applicant)
+    agreement = await set_agreement_state(engine, agency, tenancy, "under_agency_review")
     return {
         "agency": agency,
         "property": prop,
@@ -385,6 +388,9 @@ async def _lettings_world(
         "application": application,
         "person": person,
         "viewing": viewing,
+        "agreement": agreement["agreement"],
+        "agreement_file": agreement["unsigned"],
+        "signer": agreement["signers"][0],
     }
 
 
@@ -493,6 +499,44 @@ RECORD_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     ("POST", "/api/v1/viewings/{viewing}/confirm", None, "viewings.request"),
     ("POST", "/api/v1/viewings/{viewing}/cancel", {"reason": "other"}, "viewings.manage"),
     ("POST", "/api/v1/viewings/{viewing}/outcome", {"outcome": "attended"}, "viewings.manage"),
+    ("GET", "/api/v1/tenancies/{tenancy}/agreement", None, "agreements.view"),
+    ("GET", "/api/v1/agreements/{agreement}", None, "agreements.view"),
+    ("GET", "/api/v1/agreements/{agreement}/events", None, "agreements.view"),
+    (
+        "POST",
+        "/api/v1/agreements/{agreement}/files/presign",
+        {"kind": "unsigned"},
+        "agreements.manage",
+    ),
+    (
+        "POST",
+        "/api/v1/agreements/{agreement}/files",
+        {"upload_id": "{agreement_file}", "kind": "unsigned", "filename": "a.pdf"},
+        "agreements.manage",
+    ),
+    (
+        "GET",
+        "/api/v1/agreements/{agreement}/files/{agreement_file}/download",
+        None,
+        "agreements.view",
+    ),
+    ("POST", "/api/v1/agreements/{agreement}/approve", None, "agreements.approve"),
+    ("POST", "/api/v1/agreements/{agreement}/release", {}, "agreements.manage"),
+    ("POST", "/api/v1/agreements/{agreement}/review", None, "agreements.manage"),
+    ("POST", "/api/v1/agreements/{agreement}/signers/{signer}/accept", None, "agreements.manage"),
+    (
+        "POST",
+        "/api/v1/agreements/{agreement}/signers/{signer}/correction",
+        {"reason": "Unsigned"},
+        "agreements.manage",
+    ),
+    (
+        "POST",
+        "/api/v1/agreements/{agreement}/complete",
+        {"executed_file_id": "{agreement_file}"},
+        "agreements.manage",
+    ),
+    ("POST", "/api/v1/agreements/{agreement}/cancel", {"reason": "Wrong"}, "agreements.manage"),
 ]
 
 # Record routes answered only for a landlord of the property (agency roles get 404 too).
@@ -513,8 +557,13 @@ OWN_ROUTES = {
 
 
 # Routes that accept a second permission besides their own: the requester cancels their own
-# viewing with viewings.request (spec 2026-12-16 viewings, 6.2).
-ALSO_ACCEPTS = {("POST", "/api/v1/viewings/{viewing}/cancel"): "viewings.request"}
+# viewing with viewings.request (spec 2026-12-16 viewings, 6.2); a signer uploads their own
+# signed copy with agreements.sign (spec 2026-12-13 agreements, section 5).
+ALSO_ACCEPTS = {
+    ("POST", "/api/v1/viewings/{viewing}/cancel"): "viewings.request",
+    ("POST", "/api/v1/agreements/{agreement}/files/presign"): "agreements.sign",
+    ("POST", "/api/v1/agreements/{agreement}/files"): "agreements.sign",
+}
 
 
 def _accepted(method: str, path: str, permission: str) -> set[str]:
@@ -535,6 +584,7 @@ LIST_ENDPOINTS: list[tuple[str, str, str]] = [
     ("/api/v1/listings", "listings.manage", "property_id"),
     ("/api/v1/applications", "applications.view", "property_id"),
     ("/api/v1/viewings", "viewings.view", "property_id"),
+    ("/api/v1/agreements", "agreements.view", "property_id"),
 ]
 CREATE_ENDPOINTS: list[tuple[str, str, Any, str]] = [
     (
@@ -587,6 +637,9 @@ AGENCY_SCOPED_EXEMPT = {
     # Counts for the active agency only (viewings.manage, which sees the whole agency anyway).
     # Tested in test_viewings_api.py.
     ("GET", "/api/v1/viewings/summary"),
+    # Counts for the active agency only (agreements.manage sees the whole agency anyway).
+    # Tested in test_agreements_api.py.
+    ("GET", "/api/v1/agreements/summary"),
 }
 # Sign-in and session routes: no agency records (part A tests cover them).
 AUTH_EXEMPT = {
@@ -778,6 +831,14 @@ SNAPSHOT_SQL: list[tuple[str, str]] = [
         "FROM viewings WHERE id = :id",
         "viewing",
     ),
+    (
+        "SELECT status, title, landlord_approved_at, cancel_reason FROM agreements WHERE id = :id",
+        "agreement",
+    ),
+    ("SELECT count(*) FROM agreement_files WHERE agreement_id = :id", "agreement"),
+    ("SELECT count(*) FROM agreement_events WHERE agreement_id = :id", "agreement"),
+    ("SELECT status, correction_reason FROM agreement_signers WHERE id = :id", "signer"),
+    ("SELECT count(*) FROM agreements WHERE tenancy_id = :id", "tenancy"),
 ]
 
 
@@ -990,6 +1051,7 @@ async def test_matrix_requests_work_in_the_callers_own_agency(
                     "properties.set_approval": "landlord",
                     "applications.apply": "applicant",
                     "viewings.request": "applicant",
+                    "agreements.approve": "landlord",
                 }[permission]
             )
             h = await _as_user(
@@ -1157,6 +1219,7 @@ async def test_lettings_lists_never_show_other_agency(
         "/api/v1/listings": "listing",
         "/api/v1/applications": "application",
         "/api/v1/viewings": "viewing",
+        "/api/v1/agreements": "agreement",
     }
     for path, permission, filter_name in LIST_ENDPOINTS:
         plain, filtered = path + "?limit=100", f"{path}?{filter_name}={world_b['property']}"
@@ -1193,8 +1256,12 @@ async def test_resolvers_keep_people_to_their_own_records(
             f"/api/v1/tenancies/{world_a['tenancy']}",
             f"/api/v1/applications/{world_a['application']}",
             f"/api/v1/viewings/{world_a['viewing']}",
+            f"/api/v1/agreements/{world_a['agreement']}",
+        ],
+        "tenant": [
+            f"/api/v1/tenancies/{world_a['tenancy']}",
+            f"/api/v1/agreements/{world_a['agreement']}",
         ],
-        "tenant": [f"/api/v1/tenancies/{world_a['tenancy']}"],
         "applicant": [
             f"/api/v1/applications/{world_a['application']}",
             f"/api/v1/viewings/{world_a['viewing']}",
@@ -1206,8 +1273,9 @@ async def test_resolvers_keep_people_to_their_own_records(
             "/api/v1/tenancies",
             "/api/v1/applications",
             "/api/v1/viewings",
+            "/api/v1/agreements",
         ],
-        "tenant": ["/api/v1/tenancies"],
+        "tenant": ["/api/v1/tenancies", "/api/v1/agreements"],
         "applicant": ["/api/v1/applications", "/api/v1/viewings"],
     }
     for role, paths in own.items():
@@ -1307,8 +1375,20 @@ async def test_resolvers_refuse_writes_on_other_peoples_records(
     )
     assert _problem(r) == FORBIDDEN, r.text
 
-    # Tenant A holds no tenancy write permission, on B's tenancy or its own.
+    # Tenant A uploads only to its own signer record, never to B's agreement.
     h = await login("tenant", world_a)
+    presign = "/api/v1/agreements/{}/files/presign"
+    signed = {"kind": "signed", "signer_id": str(world_b["signer"])}
+    r = await client.post(presign.format(world_b["agreement"]), headers=h, json=signed)
+    assert _problem(r) == NOT_FOUND, r.text
+    r = await client.post(
+        presign.format(world_a["agreement"]),
+        headers=h,
+        json={"kind": "signed", "signer_id": str(world_a["signer"])},
+    )
+    assert r.status_code == 200, r.text  # its own signer record
+
+    # Tenant A holds no tenancy write permission, on B's tenancy or its own.
     refusals = 0
     for tenancy in (world_b["tenancy"], world_a["tenancy"]):
         for method, suffix, body in [
@@ -1334,6 +1414,7 @@ def _kind(path: str) -> str:
         "tenancies": "tenancy",
         "applications": "application",
         "viewings": "viewing",
+        "agreements": "agreement",
     }[path.split("/")[3]]
 
 
````

New file `backend/tests/unit/test_agreement_files.py`:

````python
import io
import uuid
import zipfile

import pytest

from app.agreements.files import (
    DOCX,
    JPEG,
    PDF,
    PNG,
    display_filename,
    incoming_key,
    sniff,
    stored_key,
)


def _zip(names: list[str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in names:
            archive.writestr(name, "<x/>")
    return buffer.getvalue()


DOCX_BYTES = _zip(["[Content_Types].xml", "word/document.xml"])


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"%PDF-1.7\n...", PDF),
        (b"\xff\xd8\xff\xe0JFIF", JPEG),
        (b"\x89PNG\r\n\x1a\n....", PNG),
        (DOCX_BYTES, DOCX),
        (_zip(["[Content_Types].xml", "xl/workbook.xml"]), None),  # a spreadsheet
        (b"PK\x03\x04 not really a zip", None),
        (b"<html>%PDF-</html>", None),  # spoofed: the signature must come first
        (b"", None),
    ],
)
def test_sniff_reads_the_real_format(data: bytes, expected: str | None) -> None:
    assert sniff(data) == expected


@pytest.mark.parametrize(
    ("raw", "content_type", "expected"),
    [
        ("Tenancy agreement v2.pdf", PDF, "Tenancy agreement v2.pdf"),
        ("C:\\Users\\me\\signed.PDF", PDF, "signed.pdf"),
        ("../../etc/passwd", PDF, "passwd.pdf"),
        ("photo.exe", JPEG, "photo.jpg"),
        ("Caf\u00e9 <agreement>.docx", DOCX, "Cafe _agreement.docx"),
        ("....", PNG, "document.png"),
        ("a" * 300 + ".pdf", PDF, "a" * 116 + ".pdf"),
    ],
)
def test_display_filename_is_safe_and_matches_the_format(
    raw: str, content_type: str, expected: str
) -> None:
    assert display_filename(raw, content_type) == expected


def test_keys_are_built_from_ids_only() -> None:
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    assert incoming_key(a, b, c) == f"incoming/{a}/{b}/{c}"
    assert stored_key(a, b, c) == f"agreements/{a}/{b}/{c}"
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/unit/test_agreement_files.py tests/integration/test_agreements_api.py tests/isolation/test_isolation_matrix.py -q
```

Expected: `ModuleNotFoundError: No module named 'app.agreements.files'`; the API tests and the matrix get 404 for every `/api/v1/agreements` route, and `test_matrix_covers_every_route` fails on the stale entries.

- [ ] **Step 3: Implement**

New file `backend/app/agreements/files.py`:

````python
"""File rules for agreement documents (spec 4, section 7): object keys from server ids only,
formats sniffed from the bytes, display names sanitised, the 20 MiB limit."""

import io
import re
import unicodedata
import zipfile
from uuid import UUID

MAX_FILE_BYTES = 20 * 1024 * 1024
PDF = "application/pdf"
JPEG = "image/jpeg"
PNG = "image/png"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# Unsigned and executed copies: PDF or DOCX. Signed copies: PDF, JPEG or PNG (spec 12).
ALLOWED_TYPES: dict[str, tuple[str, ...]] = {
    "unsigned": (PDF, DOCX),
    "executed": (PDF, DOCX),
    "signed": (PDF, JPEG, PNG),
}
EXTENSIONS = {PDF: ".pdf", JPEG: ".jpg", PNG: ".png", DOCX: ".docx"}
MAX_DISPLAY_NAME = 120
_UNSAFE = re.compile(r"[^A-Za-z0-9 ._()-]+")


def incoming_key(agency_id: UUID, agreement_id: UUID, upload_id: UUID) -> str:
    """Where the browser uploads (presigned POST). Expired by a bucket lifecycle rule."""
    return f"incoming/{agency_id}/{agreement_id}/{upload_id}"


def stored_key(agency_id: UUID, agreement_id: UUID, file_id: UUID) -> str:
    """Where a confirmed file lives; the prefix GuardDuty protects."""
    return f"agreements/{agency_id}/{agreement_id}/{file_id}"


def _is_docx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
    except (zipfile.BadZipFile, ValueError):
        return False
    return "[Content_Types].xml" in names and "word/document.xml" in names


def sniff(data: bytes) -> str | None:
    """The real format from the file's first bytes (never the browser's claim), or None."""
    if data.startswith(b"%PDF-"):
        return PDF
    if data.startswith(b"\xff\xd8\xff"):
        return JPEG
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if data.startswith(b"PK\x03\x04") and _is_docx(data):
        return DOCX
    return None


def display_filename(raw: str, content_type: str) -> str:
    """A safe display name: no path, no control or unusual characters, at most 120 characters,
    ending in the extension of the sniffed format. Display only: never part of a key."""
    base = raw.replace("\\", "/").rsplit("/", 1)[-1]
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    stem = base.rsplit(".", 1)[0] if "." in base else base
    stem = _UNSAFE.sub("_", stem).strip(" ._") or "document"
    ext = EXTENSIONS[content_type]
    return stem[: MAX_DISPLAY_NAME - len(ext)] + ext
````

New file `backend/app/agreements/notifications.py`:

````python
"""Agreement emails (spec section 6) and the notification log (section 4).

Actions collect `Notice`s inside their transaction; the route delivers them after its commit,
so an email never goes out for a change that was rolled back, and a failed send never undoes
one. Each attempt is logged with its type and status only: no address, subject or body."""

import logging
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import insert, select

from app.access.models import User
from app.agreements import repository as repo
from app.agreements.models import NotificationLog
from app.agreements.service import current_unsigned
from app.auth.deps import Ctx
from app.core.db import set_db_scope
from app.core.email import Email, EmailSender
from app.properties import repository as property_repo

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Notice:
    user_id: UUID
    type: str
    agreement_id: UUID
    reason: str | None = None  # the correction reason, for that email only


async def landlord_notices(ctx: Ctx, row: repo.AgreementRow, type_: str) -> list[Notice]:
    landlords = await property_repo.list_landlords(ctx.db, row.property_id)
    return [Notice(lo.user_id, type_, row.id) for lo in landlords if not lo.erased]


def signer_notices(
    signers: list[repo.SignerRow], row: repo.AgreementRow, type_: str, *, tenants_only: bool
) -> list[Notice]:
    return [
        Notice(s.user_id, type_, row.id)
        for s in signers
        if s.user_id is not None and (s.party == "tenant" or not tenants_only)
    ]


def _dedupe(notices: list[Notice]) -> list[Notice]:
    seen: set[tuple[UUID, str, UUID]] = set()
    out = []
    for n in notices:
        key = (n.user_id, n.type, n.agreement_id)
        if key not in seen:
            seen.add(key)
            out.append(n)
    return out


def compose(
    notice: Notice, row: repo.AgreementRow, version: int | None, app_url: str
) -> tuple[str, str]:
    """Subject and plain-text body. Names of other people are never included."""
    link = f"{app_url}/agreements"
    doc = f"Document: {row.title or 'Tenancy agreement'}\nVersion: {version or 1}\n"
    place = f"the tenancy at {row.property_address}"
    if notice.type == "agreement.approval_needed":
        return (
            "A tenancy agreement is waiting for your approval",
            f"An agreement for {place} has been uploaded and needs your approval before it is "
            f"sent to the tenants.\n\n{doc}\nSign in to review and approve it: {link}\n",
        )
    if notice.type == "agreement.released":
        deadline = (
            row.signing_deadline.strftime("%d %B %Y") if row.signing_deadline else "No deadline"
        )
        return (
            "Your tenancy agreement is ready to sign",
            f"The agreement for {place} is ready. Download it, sign it the way the agent or "
            f"landlord asked, then upload the signed copy.\n\n{doc}Sign by: {deadline}\n\n"
            "Uploading a signed copy does not complete the agreement: it is checked first.\n\n"
            f"Sign in to download it: {link}\n",
        )
    if notice.type == "agreement.signed_received":
        return (
            "Signed agreement copies are ready to review",
            f"Every tenant has uploaded a signed copy of the agreement for {place}.\n\n{doc}\n"
            f"Sign in to review them: {link}\n",
        )
    if notice.type == "agreement.correction_requested":
        return (
            "Your signed agreement needs a correction",
            f"The signed copy you uploaded for {place} needs a correction:\n\n"
            f"{notice.reason or ''}\n\nPlease upload a new signed copy. Your earlier upload is "
            f"kept.\n\n{doc}\nSign in to upload it: {link}\n",
        )
    return (
        "Your tenancy agreement is complete",
        f"The agreement for {place} is complete. You can download the final signed copy.\n\n"
        f"{doc}\nSign in to download it: {link}\n",
    )


async def deliver(ctx: Ctx, sender: EmailSender, app_url: str, notices: list[Notice]) -> None:
    """After the action's commit: send each email and log it, in a transaction of its own.
    Never raises: the action has already happened."""
    if not notices:
        return
    try:
        await set_db_scope(ctx.db, agency_id=ctx.agency_id, user_id=ctx.user_id)
        rows = []
        for notice in _dedupe(notices):
            rows.append(await _send_one(ctx, sender, app_url, notice))
        await ctx.db.execute(insert(NotificationLog).values(rows))
        await ctx.db.commit()
    except Exception as exc:  # noqa: BLE001 - delivery is best effort after the commit
        log.error(
            "agreement notification delivery failed",
            extra={"fields": {"error_type": type(exc).__name__}},
        )
        await ctx.db.rollback()


async def _send_one(
    ctx: Ctx, sender: EmailSender, app_url: str, notice: Notice
) -> dict[str, object]:
    base: dict[str, object] = {
        "agency_id": ctx.agency_id,
        "recipient_user_id": notice.user_id,
        "type": notice.type,
    }
    user = (
        await ctx.db.execute(
            select(User.email, User.erased_at.is_not(None)).where(User.id == notice.user_id)
        )
    ).one_or_none()
    row = await repo.get_agreement(ctx.db, notice.agreement_id)
    if user is None or user[1] or row is None:
        return {**base, "status": "skipped", "provider_message_id": None}
    current = current_unsigned(await repo.list_files(ctx.db, row.id))
    subject, text = compose(notice, row, current.version_no if current else None, app_url)
    try:
        message_id = await sender.send(
            Email(to=str(user[0]), subject=subject, text=text, type=notice.type)
        )
    except Exception as exc:  # noqa: BLE001 - one failed send must not stop the others
        log.warning(
            "agreement email failed",
            extra={"fields": {"type": notice.type, "error_type": type(exc).__name__}},
        )
        return {**base, "status": "failed", "provider_message_id": None}
    return {**base, "status": "sent", "provider_message_id": message_id}
````

New file `backend/app/agreements/repository.py`:

````python
"""Agreement queries. Every query runs under the caller's agency scope (row-level security)."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, case, delete, exists, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.access.models import User
from app.agreements.models import (
    CLOSED_STATUSES,
    Agreement,
    AgreementEvent,
    AgreementFile,
    AgreementSigner,
)
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import Tenancy, TenancyTenant


@dataclass(frozen=True)
class AgreementRow:
    id: UUID
    agency_id: UUID
    tenancy_id: UUID
    status: str
    title: str | None
    document_type: str | None
    jurisdiction: str
    signing_deadline: date | None
    landlord_approval_required: bool
    landlord_approved_at: datetime | None
    released_at: datetime | None
    released_by: UUID | None
    completed_at: datetime | None
    executed_file_id: UUID | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    files_purged_at: datetime | None
    created_at: datetime
    updated_at: datetime
    property_id: UUID
    property_address: str
    tenancy_status: str


_AGREEMENT_COLUMNS = (
    Agreement.id,
    Agreement.agency_id,
    Agreement.tenancy_id,
    Agreement.status,
    Agreement.title,
    Agreement.document_type,
    Agreement.jurisdiction,
    Agreement.signing_deadline,
    Agreement.landlord_approval_required,
    Agreement.landlord_approved_at,
    Agreement.released_at,
    Agreement.released_by,
    Agreement.completed_at,
    Agreement.executed_file_id,
    Agreement.cancelled_at,
    Agreement.cancel_reason,
    Agreement.files_purged_at,
    Agreement.created_at,
    Agreement.updated_at,
    Tenancy.property_id,
    property_address_expr(),
    Tenancy.status,
)


def _agreements() -> Select[Any]:
    return (
        select(*_AGREEMENT_COLUMNS)
        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
        .join(Property, Property.id == Tenancy.property_id)
    )


@dataclass(frozen=True)
class SignerRow:
    id: UUID
    party: str
    tenancy_tenant_id: UUID | None
    user_id: UUID | None
    label: str | None
    status: str
    current_file_id: UUID | None
    correction_reason: str | None
    accepted_at: datetime | None
    created_at: datetime
    user_name: str | None
    user_erased: bool
    invite_name: str | None


@dataclass(frozen=True)
class FileRow:
    id: UUID
    kind: str
    version_no: int
    version_label: str | None
    supersedes_file_id: UUID | None
    signed_against_file_id: UUID | None
    signer_id: UUID | None
    uploaded_by: UUID
    uploaded_on_behalf_of_signer_id: UUID | None
    on_behalf_reason: str | None
    object_key: str
    display_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    scan_status: str
    purged_at: datetime | None
    created_at: datetime
    uploader_name: str
    uploader_erased: bool


@dataclass(frozen=True)
class EventRow:
    id: UUID
    action: str
    actor_user_id: UUID | None
    file_id: UUID | None
    signer_id: UUID | None
    reason: str | None
    created_at: datetime
    actor_name: str | None
    actor_erased: bool


async def insert_agreement(
    db: AsyncSession,
    *,
    agency_id: UUID,
    tenancy_id: UUID,
    jurisdiction: str,
    approval_required: bool,
) -> UUID:
    stmt = (
        insert(Agreement)
        .values(
            agency_id=agency_id,
            tenancy_id=tenancy_id,
            jurisdiction=jurisdiction,
            landlord_approval_required=approval_required,
        )
        .returning(Agreement.id)
    )
    agreement_id: UUID = (await db.execute(stmt)).scalar_one()
    return agreement_id


async def get_agreement(
    db: AsyncSession, agreement_id: UUID, *, for_update: bool = False
) -> AgreementRow | None:
    stmt = _agreements().where(Agreement.id == agreement_id)
    if for_update:
        stmt = stmt.with_for_update(of=Agreement)
    row = (await db.execute(stmt)).one_or_none()
    return AgreementRow(*row) if row else None


async def tenancy_of(db: AsyncSession, agreement_id: UUID) -> tuple[UUID, UUID] | None:
    """(tenancy id, property id) of an agreement, without locks."""
    stmt = (
        select(Agreement.tenancy_id, Tenancy.property_id)
        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
        .where(Agreement.id == agreement_id)
    )
    row = (await db.execute(stmt)).one_or_none()
    return (row[0], row[1]) if row else None


async def open_agreement_id(db: AsyncSession, tenancy_id: UUID) -> UUID | None:
    """The tenancy's agreement that is not cancelled (at most one), or None."""
    stmt = select(Agreement.id).where(
        Agreement.tenancy_id == tenancy_id, Agreement.status != "cancelled"
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def latest_for_tenancy(db: AsyncSession, tenancy_id: UUID) -> UUID | None:
    """The open agreement, else the most recently cancelled one."""
    stmt = (
        select(Agreement.id)
        .where(Agreement.tenancy_id == tenancy_id)
        .order_by((Agreement.status == "cancelled").asc(), Agreement.created_at.desc())
        .limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def statuses_for_tenancies(db: AsyncSession, tenancy_ids: list[UUID]) -> dict[UUID, str]:
    """The open agreement's status per tenancy (cancelled-only tenancies are absent)."""
    if not tenancy_ids:
        return {}
    stmt = select(Agreement.tenancy_id, Agreement.status).where(
        Agreement.tenancy_id.in_(tenancy_ids), Agreement.status != "cancelled"
    )
    return {r[0]: r[1] for r in await db.execute(stmt)}


async def update_agreement(db: AsyncSession, agreement_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Agreement)
        .where(Agreement.id == agreement_id)
        .values(**values, updated_at=func.now())
    )


async def has_files_or_events(db: AsyncSession, agreement_id: UUID) -> bool:
    stmt = select(
        or_(
            exists().where(AgreementFile.agreement_id == agreement_id),
            exists().where(AgreementEvent.agreement_id == agreement_id),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def delete_agreement(db: AsyncSession, agreement_id: UUID) -> None:
    await db.execute(delete(Agreement).where(Agreement.id == agreement_id))


# --- Signers ------------------------------------------------------------------------------------

_SignerUser = aliased(User)


async def list_signers(db: AsyncSession, agreement_id: UUID) -> list[SignerRow]:
    """The current signer set (removed ones are history only), tenants first."""
    stmt = (
        select(
            AgreementSigner.id,
            AgreementSigner.party,
            AgreementSigner.tenancy_tenant_id,
            AgreementSigner.user_id,
            AgreementSigner.label,
            AgreementSigner.status,
            AgreementSigner.current_file_id,
            AgreementSigner.correction_reason,
            AgreementSigner.accepted_at,
            AgreementSigner.created_at,
            _SignerUser.full_name,
            _SignerUser.erased_at.is_not(None),
            TenancyTenant.invite_full_name,
        )
        .outerjoin(_SignerUser, _SignerUser.id == AgreementSigner.user_id)
        .outerjoin(TenancyTenant, TenancyTenant.id == AgreementSigner.tenancy_tenant_id)
        .where(AgreementSigner.agreement_id == agreement_id, AgreementSigner.removed_at.is_(None))
        .order_by(
            case(
                (AgreementSigner.party == "tenant", 0),
                (AgreementSigner.party == "landlord", 1),
                else_=2,
            ),
            TenancyTenant.is_lead.desc().nulls_last(),
            TenancyTenant.created_at,
            AgreementSigner.created_at,
            AgreementSigner.label,
            AgreementSigner.id,
        )
    )
    return [SignerRow(*r) for r in await db.execute(stmt)]


async def insert_signer(db: AsyncSession, values: dict[str, Any]) -> UUID:
    stmt = insert(AgreementSigner).values(**values).returning(AgreementSigner.id)
    signer_id: UUID = (await db.execute(stmt)).scalar_one()
    return signer_id


async def update_signer(db: AsyncSession, signer_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(AgreementSigner)
        .where(AgreementSigner.id == signer_id)
        .values(**values, updated_at=func.now())
    )


async def remove_signers(db: AsyncSession, agreement_id: UUID) -> int:
    """Retire the current signer set (a new unsigned version, spec section 3). Their files and
    events stay as history; the next release creates a fresh set, all awaiting."""
    rows = await db.execute(
        update(AgreementSigner)
        .where(AgreementSigner.agreement_id == agreement_id, AgreementSigner.removed_at.is_(None))
        .values(removed_at=func.now(), updated_at=func.now())
        .returning(AgreementSigner.id)
    )
    return len(rows.all())


# --- Files --------------------------------------------------------------------------------------

_Uploader = aliased(User)
_FILE_COLUMNS = (
    AgreementFile.id,
    AgreementFile.kind,
    AgreementFile.version_no,
    AgreementFile.version_label,
    AgreementFile.supersedes_file_id,
    AgreementFile.signed_against_file_id,
    AgreementFile.signer_id,
    AgreementFile.uploaded_by,
    AgreementFile.uploaded_on_behalf_of_signer_id,
    AgreementFile.on_behalf_reason,
    AgreementFile.object_key,
    AgreementFile.display_filename,
    AgreementFile.content_type,
    AgreementFile.size_bytes,
    AgreementFile.sha256,
    AgreementFile.scan_status,
    AgreementFile.purged_at,
    AgreementFile.created_at,
    _Uploader.full_name,
    _Uploader.erased_at.is_not(None),
)


async def list_files(db: AsyncSession, agreement_id: UUID) -> list[FileRow]:
    stmt = (
        select(*_FILE_COLUMNS)
        .join(_Uploader, _Uploader.id == AgreementFile.uploaded_by)
        .where(AgreementFile.agreement_id == agreement_id)
        .order_by(AgreementFile.created_at, AgreementFile.id)
    )
    return [FileRow(*r) for r in await db.execute(stmt)]


async def get_file(db: AsyncSession, agreement_id: UUID, file_id: UUID) -> FileRow | None:
    stmt = (
        select(*_FILE_COLUMNS)
        .join(_Uploader, _Uploader.id == AgreementFile.uploaded_by)
        .where(AgreementFile.agreement_id == agreement_id, AgreementFile.id == file_id)
    )
    row = (await db.execute(stmt)).one_or_none()
    return FileRow(*row) if row else None


async def next_version(db: AsyncSession, agreement_id: UUID, kind: str) -> int:
    stmt = select(func.coalesce(func.max(AgreementFile.version_no), 0) + 1).where(
        AgreementFile.agreement_id == agreement_id, AgreementFile.kind == kind
    )
    version: int = (await db.execute(stmt)).scalar_one()
    return version


async def insert_file(db: AsyncSession, values: dict[str, Any]) -> None:
    await db.execute(insert(AgreementFile).values(**values))


async def set_scan_status(db: AsyncSession, file_id: UUID, status: str) -> bool:
    """Record a scan result once; False when another request recorded it first."""
    rows = await db.execute(
        update(AgreementFile)
        .where(AgreementFile.id == file_id, AgreementFile.scan_status == "pending")
        .values(scan_status=status)
        .returning(AgreementFile.id)
    )
    return rows.first() is not None


# --- Events -------------------------------------------------------------------------------------

_Actor = aliased(User)


async def insert_event(
    db: AsyncSession,
    *,
    agency_id: UUID,
    agreement_id: UUID,
    actor_user_id: UUID | None,
    action: str,
    file_id: UUID | None = None,
    signer_id: UUID | None = None,
    reason: str | None = None,
) -> None:
    await db.execute(
        insert(AgreementEvent).values(
            agency_id=agency_id,
            agreement_id=agreement_id,
            actor_user_id=actor_user_id,
            action=action,
            file_id=file_id,
            signer_id=signer_id,
            reason=reason,
        )
    )


async def list_events(db: AsyncSession, agreement_id: UUID) -> list[EventRow]:
    stmt = (
        select(
            AgreementEvent.id,
            AgreementEvent.action,
            AgreementEvent.actor_user_id,
            AgreementEvent.file_id,
            AgreementEvent.signer_id,
            AgreementEvent.reason,
            AgreementEvent.created_at,
            _Actor.full_name,
            _Actor.erased_at.is_not(None),
        )
        .outerjoin(_Actor, _Actor.id == AgreementEvent.actor_user_id)
        .where(AgreementEvent.agreement_id == agreement_id)
        .order_by(AgreementEvent.created_at, AgreementEvent.id)
    )
    return [EventRow(*r) for r in await db.execute(stmt)]


async def signer_ids_of_user(db: AsyncSession, agreement_id: UUID, user_id: UUID) -> set[UUID]:
    """Every signer row (current or removed) of the agreement that is this person."""
    stmt = select(AgreementSigner.id).where(
        AgreementSigner.agreement_id == agreement_id, AgreementSigner.user_id == user_id
    )
    return set((await db.execute(stmt)).scalars())


# --- Lists --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AgreementListRow:
    id: UUID
    tenancy_id: UUID
    property_id: UUID
    property_address: str
    status: str
    title: str | None
    signing_deadline: date | None
    landlord_approval_required: bool
    landlord_approved_at: datetime | None
    created_at: datetime
    updated_at: datetime


async def list_agreements(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    property_id: UUID | None,
    statuses: tuple[str, ...] | None,
    include_closed: bool,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[AgreementListRow]:
    """Oldest change first, so the agreement waiting longest leads the list."""
    stmt = (
        select(
            Agreement.id,
            Agreement.tenancy_id,
            Tenancy.property_id,
            property_address_expr(),
            Agreement.status,
            Agreement.title,
            Agreement.signing_deadline,
            Agreement.landlord_approval_required,
            Agreement.landlord_approved_at,
            Agreement.created_at,
            Agreement.updated_at,
        )
        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
        .join(Property, Property.id == Tenancy.property_id)
        .order_by(Agreement.updated_at, Agreement.id)
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Agreement.id.in_(visible))
    if property_id is not None:
        stmt = stmt.where(Tenancy.property_id == property_id)
    if statuses is not None:
        stmt = stmt.where(Agreement.status.in_(statuses))
    elif not include_closed:
        stmt = stmt.where(Agreement.status.not_in(CLOSED_STATUSES))
    if after is not None:
        stmt = stmt.where(
            or_(
                Agreement.updated_at > after[0],
                and_(Agreement.updated_at == after[0], Agreement.id > after[1]),
            )
        )
    return [AgreementListRow(*r) for r in await db.execute(stmt)]


async def status_counts(db: AsyncSession) -> dict[str, int]:
    """Open agreements per status, plus `awaiting_approval`: uploaded drafts that still need
    the landlord's approval (counted out of agency_draft_uploaded)."""
    rows = await db.execute(
        select(Agreement.status, func.count())
        .where(Agreement.status.not_in(CLOSED_STATUSES))
        .group_by(Agreement.status)
    )
    counts = {r[0]: int(r[1]) for r in rows}
    waiting = await db.execute(
        select(func.count()).where(
            Agreement.status == "agency_draft_uploaded",
            Agreement.landlord_approval_required.is_(True),
            Agreement.landlord_approved_at.is_(None),
        )
    )
    counts["awaiting_approval"] = int(waiting.scalar_one())
    return counts


async def my_open_signers(db: AsyncSession, user_id: UUID) -> dict[UUID, str]:
    """agreement id -> signer status for the caller's current signer rows."""
    stmt = select(AgreementSigner.agreement_id, AgreementSigner.status).where(
        AgreementSigner.user_id == user_id, AgreementSigner.removed_at.is_(None)
    )
    return {r[0]: r[1] for r in await db.execute(stmt)}
````

New file `backend/app/agreements/resolver.py`:

````python
from uuid import UUID

from sqlalchemy import Select, or_, select

from app.agreements.models import Agreement
from app.auth.deps import Ctx
from app.properties.models import PropertyLandlord
from app.tenancies.models import Tenancy, TenancyTenant


class AgreementResolver:
    """Agency-wide for `agreements.manage`; otherwise the agreements of tenancies the caller is
    a tenant of (so a removed tenant loses access at once), plus those of properties the caller
    is a landlord of (spec section 5)."""

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("agreements.manage"):
            return None
        as_tenant = select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == ctx.user_id)
        as_landlord = select(Tenancy.id).where(
            Tenancy.property_id.in_(
                select(PropertyLandlord.property_id).where(PropertyLandlord.user_id == ctx.user_id)
            )
        )
        return select(Agreement.id).where(
            or_(Agreement.tenancy_id.in_(as_tenant), Agreement.tenancy_id.in_(as_landlord))
        )

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        stmt = select(Agreement.id).where(Agreement.id == resource_id)
        ids = self.visible_ids(ctx)
        if ids is not None:
            stmt = stmt.where(Agreement.id.in_(ids))
        return (await ctx.db.execute(stmt)).first() is not None
````

New file `backend/app/agreements/router.py`:

````python
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.agreements import service, uploads, workflow
from app.agreements.notifications import Notice, deliver
from app.agreements.schemas import (
    AgreementEventOut,
    AgreementListItem,
    AgreementOut,
    AgreementStatus,
    AgreementSummaryOut,
    CancelIn,
    CompleteIn,
    ConfirmIn,
    CorrectionIn,
    DownloadOut,
    PresignIn,
    PresignOut,
    ReleaseIn,
)
from app.auth.deps import Ctx, require
from app.core.documents import DocumentStore, get_documents
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit

router = APIRouter(prefix="/api/v1", tags=["agreements"])


async def _finish(
    request: Request, ctx: Ctx, agreement_id: UUID, notices: list[Notice]
) -> AgreementOut:
    """Read the result, commit, then send the emails (never before the commit)."""
    out = await service.get_detail(ctx, agreement_id)
    await ctx.db.commit()
    settings = request.app.state.settings
    await deliver(ctx, request.app.state.email, settings.app_base_url, notices)
    return out


@router.get("/tenancies/{tenancy_id}/agreement", response_model=AgreementOut)
async def get_tenancy_agreement(
    tenancy_id: UUID,
    request: Request,
    ctx: Ctx = Depends(require("agreements.view")),
) -> AgreementOut:
    out = await service.get_for_tenancy(ctx, tenancy_id)
    if (
        any(f.scan_status == "pending" for f in out.files)
        and request.app.state.settings.documents_bucket
    ):
        store: DocumentStore = request.app.state.documents
        if await uploads.refresh_scans(ctx, store, request.app.state.scanner, out.id):
            out = await service.get_detail(ctx, out.id)
            await ctx.db.commit()
    return out


@router.get("/agreements", response_model=Page[AgreementListItem])
async def list_agreements(
    property_id: UUID | None = None,
    status: AgreementStatus | None = None,
    include_closed: bool = False,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(require("agreements.view")),
) -> Page[AgreementListItem]:
    return await service.list_agreements(
        ctx,
        property_id=property_id,
        status=status,
        include_closed=include_closed,
        limit=clamp_limit(limit),
        cursor=cursor,
    )


# Declared before /agreements/{agreement_id} so "summary" is never read as an id.
@router.get("/agreements/summary", response_model=AgreementSummaryOut)
async def agreements_summary(
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementSummaryOut:
    return await service.get_summary(ctx)


@router.get("/agreements/{agreement_id}", response_model=AgreementOut)
async def get_agreement(
    agreement_id: UUID, ctx: Ctx = Depends(require("agreements.view"))
) -> AgreementOut:
    return await service.get_detail(ctx, agreement_id)


@router.get("/agreements/{agreement_id}/events", response_model=list[AgreementEventOut])
async def agreement_events(
    agreement_id: UUID, ctx: Ctx = Depends(require("agreements.view"))
) -> list[AgreementEventOut]:
    return await service.list_events(ctx, agreement_id)


@router.post("/agreements/{agreement_id}/files/presign", response_model=PresignOut)
async def presign_agreement_file(
    agreement_id: UUID,
    body: PresignIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(require("agreements.manage", "agreements.sign")),
) -> PresignOut:
    return await uploads.presign(ctx, request, store, agreement_id, body)


@router.post("/agreements/{agreement_id}/files", response_model=AgreementOut, status_code=201)
async def confirm_agreement_file(
    agreement_id: UUID,
    body: ConfirmIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(require("agreements.manage", "agreements.sign")),
) -> AgreementOut:
    notices = await uploads.confirm(
        ctx, request, store, request.app.state.scanner, agreement_id, body
    )
    return await _finish(request, ctx, agreement_id, notices)


@router.get("/agreements/{agreement_id}/files/{file_id}/download", response_model=DownloadOut)
async def download_agreement_file(
    agreement_id: UUID,
    file_id: UUID,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(require("agreements.view")),
) -> DownloadOut:
    out = await uploads.download(ctx, store, request.app.state.scanner, agreement_id, file_id)
    await ctx.db.commit()
    return out


@router.post("/agreements/{agreement_id}/approve", response_model=AgreementOut)
async def approve_agreement(
    agreement_id: UUID, request: Request, ctx: Ctx = Depends(require("agreements.approve"))
) -> AgreementOut:
    return await _finish(request, ctx, agreement_id, await workflow.approve(ctx, agreement_id))


@router.post("/agreements/{agreement_id}/release", response_model=AgreementOut)
async def release_agreement(
    agreement_id: UUID,
    body: ReleaseIn,
    request: Request,
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementOut:
    notices = await workflow.release(ctx, agreement_id, body)
    return await _finish(request, ctx, agreement_id, notices)


@router.post("/agreements/{agreement_id}/review", response_model=AgreementOut)
async def start_agreement_review(
    agreement_id: UUID, request: Request, ctx: Ctx = Depends(require("agreements.manage"))
) -> AgreementOut:
    notices = await workflow.start_review(ctx, agreement_id)
    return await _finish(request, ctx, agreement_id, notices)


@router.post("/agreements/{agreement_id}/signers/{signer_id}/accept", response_model=AgreementOut)
async def accept_signed_copy(
    agreement_id: UUID,
    signer_id: UUID,
    request: Request,
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementOut:
    notices = await workflow.accept(ctx, agreement_id, signer_id)
    return await _finish(request, ctx, agreement_id, notices)


@router.post(
    "/agreements/{agreement_id}/signers/{signer_id}/correction", response_model=AgreementOut
)
async def request_signed_copy_correction(
    agreement_id: UUID,
    signer_id: UUID,
    body: CorrectionIn,
    request: Request,
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementOut:
    notices = await workflow.request_correction(ctx, agreement_id, signer_id, body)
    return await _finish(request, ctx, agreement_id, notices)


@router.post("/agreements/{agreement_id}/complete", response_model=AgreementOut)
async def complete_agreement(
    agreement_id: UUID,
    body: CompleteIn,
    request: Request,
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementOut:
    notices = await workflow.complete(ctx, agreement_id, body)
    return await _finish(request, ctx, agreement_id, notices)


@router.post("/agreements/{agreement_id}/cancel", response_model=AgreementOut)
async def cancel_agreement(
    agreement_id: UUID,
    body: CancelIn,
    request: Request,
    ctx: Ctx = Depends(require("agreements.manage")),
) -> AgreementOut:
    notices = await workflow.cancel(ctx, agreement_id, body)
    return await _finish(request, ctx, agreement_id, notices)
````

New file `backend/app/agreements/schemas.py`:

````python
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.listings.schemas import PresignedPostOut
from app.properties.schemas import Jurisdiction, TenancyStatus

AgreementStatus = Literal[
    "awaiting_agency_upload",
    "agency_draft_uploaded",
    "awaiting_tenant_signature",
    "signed_document_received",
    "under_agency_review",
    "correction_requested",
    "awaiting_other_signature",
    "completed",
    "cancelled",
]
DocumentType = Literal["tenancy_agreement", "addendum", "other"]
FileKind = Literal["unsigned", "signed", "executed"]
ScanStatus = Literal["pending", "clean", "infected", "failed"]
Party = Literal["tenant", "landlord", "other"]
SignerStatus = Literal["awaiting", "received", "accepted", "correction_requested"]
EventAction = Literal[
    "upload_unsigned",
    "landlord_approve",
    "release",
    "download",
    "upload_signed",
    "start_review",
    "accept",
    "request_correction",
    "upload_other_signature",
    "complete",
    "cancel",
    "upload_executed",
]
MAX_OTHER_PARTIES = 5


class Reason(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=500)


class CorrectionIn(Reason):
    pass


class CancelIn(Reason):
    pass


class PresignIn(BaseModel):
    kind: FileKind
    signer_id: UUID | None = None


class PresignOut(BaseModel):
    upload_id: UUID
    upload: PresignedPostOut
    max_bytes: int


class ConfirmIn(BaseModel):
    """Confirm an upload. Unsigned versions carry the agreement details and the responsibility
    confirmation; signed copies name their signer (and a reason when sent on someone's behalf)."""

    model_config = ConfigDict(str_strip_whitespace=True)
    upload_id: UUID
    kind: FileKind
    filename: str = Field(min_length=1, max_length=255)
    signer_id: UUID | None = None
    on_behalf_reason: str | None = Field(None, min_length=1, max_length=500)
    title: str | None = Field(None, min_length=1, max_length=200)
    document_type: DocumentType | None = None
    jurisdiction: Jurisdiction | None = None
    version_label: str | None = Field(None, min_length=1, max_length=50)
    signing_deadline: date | None = None
    responsibility_confirmed: bool = False


class ReleaseIn(BaseModel):
    """Who signs besides the tenants: landlords of the property and named other parties."""

    model_config = ConfigDict(str_strip_whitespace=True)
    landlord_user_ids: list[UUID] = Field(default_factory=list, max_length=10)
    other_parties: list[str] = Field(default_factory=list, max_length=MAX_OTHER_PARTIES)


class CompleteIn(BaseModel):
    executed_file_id: UUID


class DownloadOut(BaseModel):
    url: str
    expires_in: int


class AgreementSignerOut(BaseModel):
    id: UUID
    party: Party
    name: str
    has_account: bool
    is_me: bool
    status: SignerStatus
    correction_reason: str | None
    current_file_id: UUID | None
    accepted_at: datetime | None
    can_upload: bool
    can_accept: bool
    can_request_correction: bool


class AgreementFileOut(BaseModel):
    id: UUID
    kind: FileKind
    version_no: int
    version_label: str | None
    display_filename: str
    content_type: str
    size_bytes: int
    scan_status: ScanStatus
    created_at: datetime
    uploaded_by_name: str
    signer_id: UUID | None
    on_behalf: bool
    on_behalf_reason: str | None
    signed_against_file_id: UUID | None
    is_current: bool
    purged: bool
    can_download: bool


class AgreementEventOut(BaseModel):
    id: UUID
    action: EventAction
    actor_name: str | None
    file_id: UUID | None
    signer_id: UUID | None
    reason: str | None
    created_at: datetime


class LandlordChoiceOut(BaseModel):
    user_id: UUID
    name: str


class AgreementOut(BaseModel):
    id: UUID
    tenancy_id: UUID
    property_id: UUID
    property_address: str
    tenancy_status: TenancyStatus
    status: AgreementStatus
    title: str | None
    document_type: DocumentType | None
    jurisdiction: Jurisdiction
    signing_deadline: date | None
    landlord_approval_required: bool
    landlord_approved_at: datetime | None
    waiting_for_landlord: bool
    released_at: datetime | None
    completed_at: datetime | None
    executed_file_id: UUID | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    files_purged: bool
    created_at: datetime
    signers: list[AgreementSignerOut]
    files: list[AgreementFileOut]
    can_upload_unsigned: bool
    can_approve: bool
    can_release: bool
    can_start_review: bool
    can_complete: bool
    can_cancel: bool
    # Landlords of the property, offered as signers at release (managers only).
    landlord_choices: list[LandlordChoiceOut]


class AgreementListItem(BaseModel):
    id: UUID
    tenancy_id: UUID
    property_id: UUID
    property_address: str
    status: AgreementStatus
    title: str | None
    signing_deadline: date | None
    waiting_for_landlord: bool
    action_needed: bool
    updated_at: datetime


class AgreementSummaryOut(BaseModel):
    awaiting_upload: int
    awaiting_approval: int
    ready_to_release: int
    awaiting_signature: int
    ready_for_review: int
    under_review: int
    awaiting_other_signature: int
````

New file `backend/app/agreements/service.py`:

````python
"""Agreements: who may see and do what (spec section 5), the read side and the lifecycle hooks
used by tenancies. The workflow actions are in `workflow.py`, files in `uploads.py`."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.agreements import repository as repo
from app.agreements.models import CLOSED_STATUSES, RELEASED_STATUSES
from app.agreements.schemas import (
    AgreementEventOut,
    AgreementFileOut,
    AgreementListItem,
    AgreementOut,
    AgreementSignerOut,
    AgreementSummaryOut,
    LandlordChoiceOut,
)
from app.auth.deps import Ctx
from app.core.display import display_name
from app.core.errors import BadRequest, NotFound
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.properties import repository as property_repo
from app.tenancies import repository as tenancy_repo

KIND = "agreement"
# Actions every viewer of the agreement sees; anything else a tenant sees only when it is
# their own (their signer record or their own action), spec 9.
SHARED_EVENTS = frozenset({"upload_unsigned", "release", "complete", "cancel"})


@dataclass(frozen=True)
class View:
    """What the caller may see and do on one agreement."""

    manage: bool  # agreements.manage: the agency (or the owner of the workspace)
    landlord: bool  # a landlord of the property
    approver: bool  # agreements.approve and a landlord of the property
    can_sign: bool  # agreements.sign
    user_id: UUID

    @property
    def full(self) -> bool:
        """Sees every file, signer detail and reason."""
        return self.manage or self.landlord


async def view_for(ctx: Ctx, row: repo.AgreementRow) -> View:
    landlord = await property_repo.is_landlord_of(ctx.db, row.property_id, ctx.user_id)
    return View(
        manage=ctx.has("agreements.manage"),
        landlord=landlord,
        approver=landlord and ctx.has("agreements.approve"),
        can_sign=ctx.has("agreements.sign"),
        user_id=ctx.user_id,
    )


def released(row: repo.AgreementRow) -> bool:
    return row.status in RELEASED_STATUSES or row.status == "completed"


def waiting_for_landlord(row: repo.AgreementRow) -> bool:
    return (
        row.status == "agency_draft_uploaded"
        and row.landlord_approval_required
        and row.landlord_approved_at is None
    )


def current_unsigned(files: list[repo.FileRow]) -> repo.FileRow | None:
    unsigned = [f for f in files if f.kind == "unsigned"]
    return max(unsigned, key=lambda f: f.version_no) if unsigned else None


def signer_name(s: repo.SignerRow) -> str:
    if s.party == "other":
        return s.label or ""
    if s.user_id is None:
        return display_name(s.invite_name, erased=s.invite_name == "")
    return display_name(s.user_name, erased=s.user_erased)


def file_visible(
    view: View, row: repo.AgreementRow, f: repo.FileRow, own_signers: set[UUID]
) -> bool:
    if view.full:
        return True
    if f.kind == "unsigned":
        return released(row)
    if f.kind == "signed":
        return f.signer_id in own_signers
    return row.status == "completed" and f.id == row.executed_file_id


def can_download(
    view: View, row: repo.AgreementRow, f: repo.FileRow, own_signers: set[UUID]
) -> bool:
    """Section 5's download rules; only clean, unpurged files are ever served (section 7)."""
    if f.purged_at is not None or f.scan_status != "clean":
        return False
    if view.manage:
        return True
    if row.status == "cancelled":
        return False
    if f.kind == "unsigned":
        return released(row) or (view.approver and row.landlord_approval_required)
    if f.kind == "signed":
        return view.landlord or f.signer_id in own_signers
    return row.status == "completed" and f.id == row.executed_file_id


def signer_can_upload(view: View, row: repo.AgreementRow, s: repo.SignerRow) -> bool:
    if row.status not in RELEASED_STATUSES or s.status == "accepted":
        return False
    return view.manage or (s.user_id == view.user_id and view.can_sign)


def all_accepted(signers: list[repo.SignerRow]) -> bool:
    return bool(signers) and all(s.status == "accepted" for s in signers)


def _file_out(
    view: View, row: repo.AgreementRow, f: repo.FileRow, current: UUID | None, own: set[UUID]
) -> AgreementFileOut:
    return AgreementFileOut(
        id=f.id,
        kind=f.kind,
        version_no=f.version_no,
        version_label=f.version_label,
        display_filename=f.display_filename if f.purged_at is None else "",
        content_type=f.content_type,
        size_bytes=f.size_bytes,
        scan_status=f.scan_status,
        created_at=f.created_at,
        uploaded_by_name=display_name(f.uploader_name, erased=f.uploader_erased),
        signer_id=f.signer_id,
        on_behalf=f.uploaded_on_behalf_of_signer_id is not None,
        on_behalf_reason=f.on_behalf_reason if view.full else None,
        signed_against_file_id=f.signed_against_file_id,
        is_current=f.id == current,
        purged=f.purged_at is not None,
        can_download=can_download(view, row, f, own),
    )


async def build_out(ctx: Ctx, row: repo.AgreementRow) -> AgreementOut:
    view = await view_for(ctx, row)
    signers = await repo.list_signers(ctx.db, row.id)
    files = await repo.list_files(ctx.db, row.id)
    own = await repo.signer_ids_of_user(ctx.db, row.id, ctx.user_id)
    current = current_unsigned(files)
    clean_current = current is not None and current.scan_status == "clean"
    is_open = row.status not in CLOSED_STATUSES
    by_file = {f.id: f for f in files}
    review = row.status in ("under_agency_review", "awaiting_other_signature")

    def signer_out(s: repo.SignerRow) -> AgreementSignerOut:
        mine = s.user_id == ctx.user_id
        file = by_file.get(s.current_file_id) if s.current_file_id else None
        return AgreementSignerOut(
            id=s.id,
            party=s.party,
            name=signer_name(s),
            has_account=s.user_id is not None,
            is_me=mine,
            status=s.status,
            correction_reason=s.correction_reason if view.full or mine else None,
            current_file_id=s.current_file_id if view.full or mine else None,
            accepted_at=s.accepted_at,
            can_upload=signer_can_upload(view, row, s),
            can_accept=view.manage
            and review
            and s.status == "received"
            and file is not None
            and file.scan_status == "clean",
            can_request_correction=view.manage and review and s.status == "received",
        )

    landlords = await property_repo.list_landlords(ctx.db, row.property_id) if view.manage else []
    return AgreementOut(
        id=row.id,
        tenancy_id=row.tenancy_id,
        property_id=row.property_id,
        property_address=row.property_address,
        tenancy_status=row.tenancy_status,
        status=row.status,
        title=row.title,
        document_type=row.document_type,
        jurisdiction=row.jurisdiction,
        signing_deadline=row.signing_deadline,
        landlord_approval_required=row.landlord_approval_required,
        landlord_approved_at=row.landlord_approved_at,
        waiting_for_landlord=waiting_for_landlord(row),
        released_at=row.released_at,
        completed_at=row.completed_at,
        executed_file_id=row.executed_file_id if released(row) or view.full else None,
        cancelled_at=row.cancelled_at,
        cancel_reason=row.cancel_reason if view.full else None,
        files_purged=row.files_purged_at is not None,
        created_at=row.created_at,
        signers=[signer_out(s) for s in signers],
        files=[
            _file_out(view, row, f, current.id if current else None, own)
            for f in files
            if file_visible(view, row, f, own)
        ],
        can_upload_unsigned=view.manage and is_open,
        can_approve=view.approver and waiting_for_landlord(row) and clean_current,
        can_release=view.manage
        and row.status == "agency_draft_uploaded"
        and clean_current
        and not waiting_for_landlord(row),
        can_start_review=view.manage and row.status == "signed_document_received",
        can_complete=view.manage and review and all_accepted(signers),
        can_cancel=view.manage and is_open,
        landlord_choices=[
            LandlordChoiceOut(user_id=lo.user_id, name=display_name(lo.full_name, erased=lo.erased))
            for lo in landlords
            if not lo.erased
        ],
    )


async def visible_row(ctx: Ctx, agreement_id: UUID) -> repo.AgreementRow:
    await require_resource(ctx, KIND, agreement_id)
    row = await repo.get_agreement(ctx.db, agreement_id)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    return row


async def locked_row(ctx: Ctx, agreement_id: UUID) -> repo.AgreementRow:
    """Resolver check, then lock the property, the tenancy and the agreement (always in that
    order, spec section 3)."""
    await require_resource(ctx, KIND, agreement_id)
    ids = await repo.tenancy_of(ctx.db, agreement_id)
    if ids is None:  # pragma: no cover - the resolver just saw it
        raise NotFound(f"{KIND} not found")
    tenancy_id, property_id = ids
    await property_repo.lock_property(ctx.db, property_id)
    await tenancy_repo.get_tenancy(ctx.db, tenancy_id, for_update=True)
    row = await repo.get_agreement(ctx.db, agreement_id, for_update=True)
    if row is None:  # pragma: no cover - agreements are never deleted while visible
        raise NotFound(f"{KIND} not found")
    return row


async def get_detail(ctx: Ctx, agreement_id: UUID) -> AgreementOut:
    return await build_out(ctx, await visible_row(ctx, agreement_id))


async def get_for_tenancy(ctx: Ctx, tenancy_id: UUID) -> AgreementOut:
    """The tenancy's open agreement, or its latest cancelled one. The tenancy must be visible
    as an agreement record: unknown, other people's and agreement-less tenancies are 404."""
    agreement_id = await repo.latest_for_tenancy(ctx.db, tenancy_id)
    if agreement_id is None:
        raise NotFound(f"{KIND} not found")
    return await get_detail(ctx, agreement_id)


async def list_events(ctx: Ctx, agreement_id: UUID) -> list[AgreementEventOut]:
    row = await visible_row(ctx, agreement_id)
    view = await view_for(ctx, row)
    own = await repo.signer_ids_of_user(ctx.db, agreement_id, ctx.user_id)
    events = await repo.list_events(ctx.db, agreement_id)
    return [
        AgreementEventOut(
            id=e.id,
            action=e.action,
            actor_name=display_name(e.actor_name, erased=e.actor_erased)
            if e.actor_user_id
            else None,
            file_id=e.file_id,
            signer_id=e.signer_id,
            reason=e.reason if view.full or e.signer_id in own else None,
            created_at=e.created_at,
        )
        for e in events
        if view.full
        or e.action in SHARED_EVENTS
        or e.actor_user_id == ctx.user_id
        or e.signer_id in own
    ]


def _cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    try:
        return ts, UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc


def _action_needed(
    ctx: Ctx, r: repo.AgreementListRow, mine: dict[UUID, str], landlord_of: set[UUID]
) -> bool:
    waiting = (
        r.status == "agency_draft_uploaded"
        and r.landlord_approval_required
        and r.landlord_approved_at is None
    )
    if ctx.has("agreements.manage") and (
        r.status in ("awaiting_agency_upload", "signed_document_received", "under_agency_review")
        or (r.status == "agency_draft_uploaded" and not waiting)
    ):
        return True
    if waiting and ctx.has("agreements.approve") and r.property_id in landlord_of:
        return True
    return r.status in RELEASED_STATUSES and mine.get(r.id) in ("awaiting", "correction_requested")


async def list_agreements(
    ctx: Ctx,
    *,
    property_id: UUID | None,
    status: str | None,
    include_closed: bool,
    limit: int,
    cursor: str | None,
) -> Page[AgreementListItem]:
    rows = await repo.list_agreements(
        ctx.db,
        visible=visible_ids(ctx, KIND),
        property_id=property_id,
        statuses=(status,) if status else None,
        include_closed=include_closed,
        limit=limit + 1,
        after=_cursor(cursor),
    )
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].updated_at, str(rows[-1].id)) if more else None
    mine = await repo.my_open_signers(ctx.db, ctx.user_id)
    landlord_of = {
        r.property_id
        for r in rows
        if await property_repo.is_landlord_of(ctx.db, r.property_id, ctx.user_id)
    }
    items = [
        AgreementListItem(
            id=r.id,
            tenancy_id=r.tenancy_id,
            property_id=r.property_id,
            property_address=r.property_address,
            status=r.status,
            title=r.title,
            signing_deadline=r.signing_deadline,
            waiting_for_landlord=r.status == "agency_draft_uploaded"
            and r.landlord_approval_required
            and r.landlord_approved_at is None,
            action_needed=_action_needed(ctx, r, mine, landlord_of),
            updated_at=r.updated_at,
        )
        for r in rows
    ]
    return Page[AgreementListItem](items=items, next_cursor=next_cursor)


async def get_summary(ctx: Ctx) -> AgreementSummaryOut:
    counts = await repo.status_counts(ctx.db)
    waiting = counts["awaiting_approval"]
    return AgreementSummaryOut(
        awaiting_upload=counts.get("awaiting_agency_upload", 0),
        awaiting_approval=waiting,
        ready_to_release=counts.get("agency_draft_uploaded", 0) - waiting,
        awaiting_signature=counts.get("awaiting_tenant_signature", 0),
        ready_for_review=counts.get("signed_document_received", 0),
        under_review=counts.get("under_agency_review", 0) + counts.get("correction_requested", 0),
        awaiting_other_signature=counts.get("awaiting_other_signature", 0),
    )


# --- Lifecycle hooks used by tenancies --------------------------------------------------------


async def create_for_tenancy(
    ctx: Ctx, *, tenancy_id: UUID, jurisdiction: str, approval_authority: str
) -> UUID:
    """Every draft tenancy gets one agreement, awaiting the agency's upload (spec section 2).
    Landlord approval is required, and fixed now, when the landlord decides for the property
    in an agency; never in a self-managed workspace."""
    required = ctx.agency_kind == "agency" and approval_authority == "landlord"
    agreement_id = await repo.insert_agreement(
        ctx.db,
        agency_id=ctx.agency_id,
        tenancy_id=tenancy_id,
        jurisdiction=jurisdiction,
        approval_required=required,
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="agreement.create",
        outcome="allowed",
        target_type=KIND,
        target_id=str(agreement_id),
        metadata={"tenancy_id": str(tenancy_id), "landlord_approval_required": required},
    )
    return agreement_id
````

New file `backend/app/agreements/uploads.py`:

````python
"""Agreement files (spec section 7): presigned upload into `incoming/`, a confirm call that
sniffs, hashes and stores the file under a key built from server ids, and short-lived
downloads of clean files only."""

import dataclasses
import hashlib
import json
import uuid
from uuid import UUID

from fastapi import Request
from sqlalchemy import func

from app.access.service import audit
from app.agreements import repository as repo
from app.agreements.files import (
    ALLOWED_TYPES,
    MAX_FILE_BYTES,
    display_filename,
    incoming_key,
    sniff,
    stored_key,
)
from app.agreements.models import CLOSED_STATUSES, RELEASED_STATUSES
from app.agreements.notifications import Notice, landlord_notices
from app.agreements.schemas import ConfirmIn, DownloadOut, PresignIn, PresignOut
from app.agreements.service import (
    KIND,
    can_download,
    current_unsigned,
    locked_row,
    signer_can_upload,
    view_for,
    visible_row,
)
from app.agreements.workflow import after_signed_upload
from app.auth.deps import Ctx
from app.core.documents import DocumentStore
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.media import MediaNotFound, MediaTooLarge
from app.core.scanning import Scanner
from app.listings.schemas import PresignedPostOut
from app.viewings.rules import invalid

UPLOAD_TTL_SECONDS = 3600
DOWNLOAD_SECONDS = 300
NOT_ACCEPTED = "This file could not be accepted"
TOO_LARGE = "The file must be 20 MB or smaller"
NOT_FOUND_UPLOAD = "We could not find the uploaded file. Upload it again."
WRONG_FORMAT = {
    "unsigned": "Upload the agreement as a PDF or Word (DOCX) file",
    "executed": "Upload the agreement as a PDF or Word (DOCX) file",
    "signed": "Upload the signed copy as a PDF, JPEG or PNG file",
}
RESPONSIBILITY = "Confirm that you are responsible for choosing a suitable agreement"


def _upload_key(upload_id: UUID) -> str:
    return f"agreement-upload:{upload_id}"


async def _audit(ctx: Ctx, action: str, agreement_id: UUID, **metadata: object) -> None:
    """Ids and statuses only: never names, file names or free text (spec section 4)."""
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(agreement_id),
        metadata=dict(metadata) or None,
    )


async def _check_may_upload(
    ctx: Ctx, row: repo.AgreementRow, kind: str, signer_id: UUID | None
) -> repo.SignerRow | None:
    """Who may upload what (spec section 5); returns the signer for a signed copy."""
    view = await view_for(ctx, row)
    if kind in ("unsigned", "executed"):
        if not view.manage:
            await audit(
                ctx.db,
                agency_id=ctx.agency_id,
                actor_user_id=ctx.user_id,
                action="agreement.upload",
                outcome="denied",
                target_type=KIND,
                target_id=str(row.id),
                metadata={"kind": kind},
            )
            await ctx.db.commit()
            raise Forbidden("Only the agency can upload this kind of file")
        if row.status in CLOSED_STATUSES:
            raise Conflict("This agreement is closed")
        if kind == "executed" and row.status not in (
            "under_agency_review",
            "awaiting_other_signature",
        ):
            raise Conflict("Upload the executed copy once every signed copy is accepted")
        return None
    if signer_id is None:
        raise invalid("signer_id", "Choose whose signed copy this is", None)
    signer = next((s for s in await repo.list_signers(ctx.db, row.id) if s.id == signer_id), None)
    if signer is None:
        raise NotFound("signer not found")
    if not view.manage and signer.user_id != ctx.user_id:
        raise NotFound("signer not found")
    if row.status not in RELEASED_STATUSES:
        raise Conflict("Signed copies can be uploaded once the agreement is released")
    if not signer_can_upload(view, row, signer):
        raise Conflict("This signed copy has already been accepted")
    return signer


async def presign(
    ctx: Ctx, request: Request, store: DocumentStore, agreement_id: UUID, body: PresignIn
) -> PresignOut:
    row = await visible_row(ctx, agreement_id)
    await _check_may_upload(ctx, row, body.kind, body.signer_id)
    upload_id = uuid.uuid4()
    post = store.presign_post(
        incoming_key(ctx.agency_id, agreement_id, upload_id), max_bytes=MAX_FILE_BYTES
    )
    # Binds the upload to this caller, agreement, kind and signer for the confirm call.
    await request.app.state.redis.set(
        _upload_key(upload_id),
        json.dumps(
            {
                "agreement_id": str(agreement_id),
                "user_id": str(ctx.user_id),
                "kind": body.kind,
                "signer_id": str(body.signer_id) if body.signer_id else None,
            }
        ),
        ex=UPLOAD_TTL_SECONDS,
    )
    return PresignOut(
        upload_id=upload_id,
        upload=PresignedPostOut(url=post.url, fields=post.fields),
        max_bytes=MAX_FILE_BYTES,
    )


async def _bound(request: Request, ctx: Ctx, agreement_id: UUID, body: ConfirmIn) -> None:
    raw = await request.app.state.redis.get(_upload_key(body.upload_id))
    expected = {
        "agreement_id": str(agreement_id),
        "user_id": str(ctx.user_id),
        "kind": body.kind,
        "signer_id": str(body.signer_id) if body.signer_id else None,
    }
    if raw is None or json.loads(raw) != expected:
        # Unknown, expired, already confirmed, or asked for by someone else.
        raise invalid("upload_id", NOT_FOUND_UPLOAD, None)


def _check_unsigned_details(body: ConfirmIn) -> None:
    for field in ("title", "document_type", "jurisdiction"):
        if getattr(body, field) is None:
            raise invalid(field, "This field is required for the agreement", None)
    if not body.responsibility_confirmed:
        raise invalid("responsibility_confirmed", RESPONSIBILITY, False)


async def confirm(
    ctx: Ctx,
    request: Request,
    store: DocumentStore,
    scanner: Scanner,
    agreement_id: UUID,
    body: ConfirmIn,
) -> list[Notice]:
    """Read the upload (at most 20 MiB), check its real format, store it under a server key,
    record it with its hash and scan state, and move the workflow on. The caller commits."""
    await visible_row(ctx, agreement_id)
    await _bound(request, ctx, agreement_id, body)
    if body.kind == "unsigned":
        _check_unsigned_details(body)
    source = incoming_key(ctx.agency_id, agreement_id, body.upload_id)
    try:
        data = await store.get(source, max_bytes=MAX_FILE_BYTES)
    except MediaTooLarge as exc:
        raise invalid("upload_id", TOO_LARGE, None) from exc
    except MediaNotFound as exc:
        raise invalid("upload_id", NOT_FOUND_UPLOAD, None) from exc
    content_type = sniff(data)
    if content_type is None or content_type not in ALLOWED_TYPES[body.kind]:
        raise invalid("upload_id", WRONG_FORMAT[body.kind], None)
    if body.kind == "signed" and body.signer_id is None:  # pragma: no cover - bound at presign
        raise invalid("signer_id", "Choose whose signed copy this is", None)

    row = await locked_row(ctx, agreement_id)
    signer = await _check_may_upload(ctx, row, body.kind, body.signer_id)
    on_behalf = signer is not None and signer.user_id != ctx.user_id
    if on_behalf and not body.on_behalf_reason:
        raise invalid(
            "on_behalf_reason", "Say why you are uploading this on the signer's behalf", None
        )
    files = await repo.list_files(ctx.db, agreement_id)
    current = current_unsigned(files)
    file_id = uuid.uuid4()
    key = stored_key(ctx.agency_id, agreement_id, file_id)
    await store.copy(source, key)
    await repo.insert_file(
        ctx.db,
        {
            "id": file_id,
            "agency_id": ctx.agency_id,
            "agreement_id": agreement_id,
            "kind": body.kind,
            "version_no": await repo.next_version(ctx.db, agreement_id, body.kind),
            "version_label": body.version_label if body.kind == "unsigned" else None,
            "supersedes_file_id": current.id if body.kind == "unsigned" and current else None,
            "signed_against_file_id": current.id if body.kind == "signed" and current else None,
            "signer_id": signer.id if signer else None,
            "uploaded_by": ctx.user_id,
            "uploaded_on_behalf_of_signer_id": signer.id if signer and on_behalf else None,
            "on_behalf_reason": body.on_behalf_reason if on_behalf else None,
            "object_key": key,
            "display_filename": display_filename(body.filename, content_type),
            "content_type": content_type,
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        },
    )
    await request.app.state.redis.delete(_upload_key(body.upload_id))
    scan = await scanner.result(store, key)
    if scan != "pending":
        await repo.set_scan_status(ctx.db, file_id, scan)

    notices: list[Notice] = []
    if body.kind == "unsigned":
        notices = await _new_version(ctx, row, file_id, body)
    elif body.kind == "signed" and signer is not None:
        action = "upload_signed" if signer.party == "tenant" else "upload_other_signature"
        await repo.insert_event(
            ctx.db,
            agency_id=ctx.agency_id,
            agreement_id=agreement_id,
            actor_user_id=ctx.user_id,
            action=action,
            file_id=file_id,
            signer_id=signer.id,
            reason=body.on_behalf_reason if on_behalf else None,
        )
        await repo.update_signer(
            ctx.db,
            signer.id,
            {"status": "received", "current_file_id": file_id, "correction_reason": None},
        )
        await _audit(
            ctx,
            f"agreement.{action}",
            agreement_id,
            file_id=str(file_id),
            signer_id=str(signer.id),
            on_behalf=on_behalf,
        )
        notices = await after_signed_upload(ctx, row)
    else:
        await repo.insert_event(
            ctx.db,
            agency_id=ctx.agency_id,
            agreement_id=agreement_id,
            actor_user_id=ctx.user_id,
            action="upload_executed",
            file_id=file_id,
        )
        await _audit(ctx, "agreement.upload_executed", agreement_id, file_id=str(file_id))
    return notices


async def _new_version(
    ctx: Ctx, row: repo.AgreementRow, file_id: UUID, body: ConfirmIn
) -> list[Notice]:
    """A new unsigned version (spec section 3): it supersedes the last, retires the signers
    (a fresh set comes with the next release), goes back to agency_draft_uploaded and needs
    the landlord's approval again where required."""
    retired = await repo.remove_signers(ctx.db, row.id)
    await repo.update_agreement(
        ctx.db,
        row.id,
        {
            "status": "agency_draft_uploaded",
            "title": body.title,
            "document_type": body.document_type,
            "jurisdiction": body.jurisdiction,
            "signing_deadline": body.signing_deadline,
            "responsibility_confirmed_at": func.now(),
            "responsibility_confirmed_by": ctx.user_id,
            "landlord_approved_at": None,
            "landlord_approved_by": None,
        },
    )
    await repo.insert_event(
        ctx.db,
        agency_id=ctx.agency_id,
        agreement_id=row.id,
        actor_user_id=ctx.user_id,
        action="upload_unsigned",
        file_id=file_id,
    )
    await _audit(
        ctx,
        "agreement.upload_unsigned",
        row.id,
        file_id=str(file_id),
        from_status=row.status,
        signers_reset=retired,
    )
    if row.landlord_approval_required:
        return await landlord_notices(ctx, row, "agreement.approval_needed")
    return []


async def refresh_scans(
    ctx: Ctx, store: DocumentStore, scanner: Scanner, agreement_id: UUID
) -> bool:
    """Record GuardDuty results for files still pending (read on view and on download, so no
    event wiring is needed). Returns True when anything changed. The caller commits."""
    changed = False
    for f in await repo.list_files(ctx.db, agreement_id):
        if f.scan_status != "pending" or f.purged_at is not None:
            continue
        result = await scanner.result(store, f.object_key)
        if result != "pending" and await repo.set_scan_status(ctx.db, f.id, result):
            changed = True
    return changed


async def download(
    ctx: Ctx, store: DocumentStore, scanner: Scanner, agreement_id: UUID, file_id: UUID
) -> DownloadOut:
    """A 5-minute attachment URL, only after the permission check; each issue is a `download`
    event. Files the caller may not see are 404; visible but not yet clean ones are 409."""
    row = await visible_row(ctx, agreement_id)
    f = await repo.get_file(ctx.db, agreement_id, file_id)
    if f is None:
        raise NotFound("file not found")
    if f.scan_status == "pending" and f.purged_at is None:
        result = await scanner.result(store, f.object_key)
        if result != "pending":
            await repo.set_scan_status(ctx.db, f.id, result)
            f = dataclasses.replace(f, scan_status=result)
    view = await view_for(ctx, row)
    own = await repo.signer_ids_of_user(ctx.db, agreement_id, ctx.user_id)
    # Visibility first (as if clean), so a file the caller may never have is a plain 404.
    if not can_download(
        view, row, dataclasses.replace(f, scan_status="clean", purged_at=None), own
    ):
        raise NotFound("file not found")
    if f.purged_at is not None:
        raise Conflict("This file was removed under the retention policy")
    if f.scan_status == "pending":
        raise Conflict("This file is still being checked. Try again in a minute.")
    if f.scan_status != "clean":
        raise Conflict(NOT_ACCEPTED)
    url = store.presign_get(
        f.object_key,
        filename=f.display_filename,
        content_type=f.content_type,
        expires=DOWNLOAD_SECONDS,
    )
    await repo.insert_event(
        ctx.db,
        agency_id=ctx.agency_id,
        agreement_id=agreement_id,
        actor_user_id=ctx.user_id,
        action="download",
        file_id=file_id,
    )
    await _audit(ctx, "agreement.download", agreement_id, file_id=str(file_id))
    return DownloadOut(url=url, expires_in=DOWNLOAD_SECONDS)
````

New file `backend/app/agreements/workflow.py`:

````python
"""The agreement workflow (spec sections 3 and 6). Every action runs in the request's
transaction with the property, tenancy and agreement locked (in that order) and returns the
emails to send after the commit."""

from uuid import UUID

from sqlalchemy import func

from app.access.service import audit
from app.agreements import repository as repo
from app.agreements.models import CLOSED_STATUSES
from app.agreements.notifications import Notice, landlord_notices, signer_notices
from app.agreements.schemas import CancelIn, CompleteIn, CorrectionIn, ReleaseIn
from app.agreements.service import (
    KIND,
    all_accepted,
    create_for_tenancy,
    current_unsigned,
    locked_row,
    view_for,
    waiting_for_landlord,
)
from app.auth.deps import Ctx
from app.core.errors import Conflict, NotFound
from app.properties import repository as property_repo
from app.tenancies import repository as tenancy_repo
from app.viewings.rules import invalid

REVIEW_STATUSES = ("under_agency_review", "awaiting_other_signature")
CLOSED = "This agreement is closed"


async def _audit(ctx: Ctx, action: str, agreement_id: UUID, **metadata: object) -> None:
    """Ids and statuses only: never names, file names or free text (spec section 4)."""
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(agreement_id),
        metadata=dict(metadata) or None,
    )


async def _event(
    ctx: Ctx,
    agreement_id: UUID,
    action: str,
    *,
    file_id: UUID | None = None,
    signer_id: UUID | None = None,
    reason: str | None = None,
) -> None:
    await repo.insert_event(
        ctx.db,
        agency_id=ctx.agency_id,
        agreement_id=agreement_id,
        actor_user_id=ctx.user_id,
        action=action,
        file_id=file_id,
        signer_id=signer_id,
        reason=reason,
    )


async def _set_status(ctx: Ctx, row: repo.AgreementRow, status: str, **values: object) -> None:
    await repo.update_agreement(ctx.db, row.id, {"status": status, **values})


async def approve(ctx: Ctx, agreement_id: UUID) -> list[Notice]:
    """The landlord of the property approves the uploaded version (where required)."""
    row = await locked_row(ctx, agreement_id)
    view = await view_for(ctx, row)
    if not view.approver:
        raise NotFound(f"{KIND} not found")
    if not waiting_for_landlord(row):
        raise Conflict("This agreement is not waiting for your approval")
    current = current_unsigned(await repo.list_files(ctx.db, agreement_id))
    if current is None or current.scan_status != "clean":
        raise Conflict("The agreement file is still being checked")
    await repo.update_agreement(
        ctx.db,
        agreement_id,
        {"landlord_approved_at": func.now(), "landlord_approved_by": ctx.user_id},
    )
    await _event(ctx, agreement_id, "landlord_approve", file_id=current.id)
    await _audit(ctx, "agreement.landlord_approve", agreement_id, file_id=str(current.id))
    return []


async def release(ctx: Ctx, agreement_id: UUID, body: ReleaseIn) -> list[Notice]:
    """Create the signers (every tenant, plus the chosen landlords and other parties) and send
    the agreement for signature."""
    row = await locked_row(ctx, agreement_id)
    if row.status != "agency_draft_uploaded":
        raise Conflict("Only an uploaded agreement that is not yet released can be released")
    if waiting_for_landlord(row):
        raise Conflict("The landlord must approve this agreement before it is released")
    current = current_unsigned(await repo.list_files(ctx.db, agreement_id))
    if current is None or current.scan_status != "clean":
        raise Conflict("The agreement file is still being checked")
    tenants = await tenancy_repo.list_tenants(ctx.db, row.tenancy_id)
    if not tenants:
        raise Conflict("Add the tenants to the tenancy before releasing the agreement")
    landlord_ids = {
        lo.user_id for lo in await property_repo.list_landlords(ctx.db, row.property_id)
    }
    chosen = list(dict.fromkeys(body.landlord_user_ids))
    if set(chosen) - landlord_ids:
        raise invalid("landlord_user_ids", "Choose landlords of this property", None)
    others = [p for p in body.other_parties if p]
    if any(len(p) > 120 for p in others):
        raise invalid("other_parties", "Each name must be 120 characters or fewer", None)
    await repo.remove_signers(ctx.db, agreement_id)
    for t in tenants:
        await repo.insert_signer(
            ctx.db,
            {
                "agency_id": ctx.agency_id,
                "agreement_id": agreement_id,
                "party": "tenant",
                "tenancy_tenant_id": t.id,
                "user_id": t.user_id,
            },
        )
    for user_id in chosen:
        await repo.insert_signer(
            ctx.db,
            {
                "agency_id": ctx.agency_id,
                "agreement_id": agreement_id,
                "party": "landlord",
                "user_id": user_id,
            },
        )
    for label in others:
        await repo.insert_signer(
            ctx.db,
            {
                "agency_id": ctx.agency_id,
                "agreement_id": agreement_id,
                "party": "other",
                "label": label,
            },
        )
    await _set_status(
        ctx, row, "awaiting_tenant_signature", released_at=func.now(), released_by=ctx.user_id
    )
    await _event(ctx, agreement_id, "release", file_id=current.id)
    await _audit(
        ctx,
        "agreement.release",
        agreement_id,
        file_id=str(current.id),
        tenant_signers=len(tenants),
        landlord_signers=len(chosen),
        other_signers=len(others),
    )
    signers = await repo.list_signers(ctx.db, agreement_id)
    return signer_notices(signers, row, "agreement.released", tenants_only=False)


async def after_signed_upload(ctx: Ctx, row: repo.AgreementRow) -> list[Notice]:
    """When every tenant signer has a current upload, the agreement is
    signed_document_received and the agency is told (spec 6, step 6)."""
    if row.status not in ("awaiting_tenant_signature", "correction_requested"):
        return []
    signers = await repo.list_signers(ctx.db, row.id)
    tenants = [s for s in signers if s.party == "tenant"]
    if not tenants or any(s.status not in ("received", "accepted") for s in tenants):
        return []
    await _set_status(ctx, row, "signed_document_received")
    await _audit(
        ctx, "agreement.status", row.id, from_status=row.status, to="signed_document_received"
    )
    return [Notice(row.released_by, "agreement.signed_received", row.id)] if row.released_by else []


async def start_review(ctx: Ctx, agreement_id: UUID) -> list[Notice]:
    row = await locked_row(ctx, agreement_id)
    if row.status != "signed_document_received":
        raise Conflict("Review can start once every tenant has uploaded a signed copy")
    await _set_status(ctx, row, "under_agency_review")
    await _event(ctx, agreement_id, "start_review")
    await _audit(ctx, "agreement.start_review", agreement_id)
    return []


async def _signer(ctx: Ctx, agreement_id: UUID, signer_id: UUID) -> repo.SignerRow:
    signer = next(
        (s for s in await repo.list_signers(ctx.db, agreement_id) if s.id == signer_id), None
    )
    if signer is None:
        raise NotFound("signer not found")
    return signer


async def _after_review_step(ctx: Ctx, row: repo.AgreementRow) -> None:
    """All tenant copies accepted and someone else still to sign: awaiting_other_signature."""
    signers = await repo.list_signers(ctx.db, row.id)
    tenants = [s for s in signers if s.party == "tenant"]
    others = [s for s in signers if s.party != "tenant"]
    if (
        row.status == "under_agency_review"
        and all_accepted(tenants)
        and others
        and not all_accepted(others)
    ):
        await _set_status(ctx, row, "awaiting_other_signature")
        await _audit(
            ctx, "agreement.status", row.id, from_status=row.status, to="awaiting_other_signature"
        )


async def accept(ctx: Ctx, agreement_id: UUID, signer_id: UUID) -> list[Notice]:
    row = await locked_row(ctx, agreement_id)
    signer = await _signer(ctx, agreement_id, signer_id)
    if row.status not in REVIEW_STATUSES:
        raise Conflict("Start the review before accepting signed copies")
    if signer.status != "received" or signer.current_file_id is None:
        raise Conflict("Only a received signed copy can be accepted")
    f = await repo.get_file(ctx.db, agreement_id, signer.current_file_id)
    if f is None or f.scan_status != "clean":
        raise Conflict("This file could not be accepted")
    await repo.update_signer(
        ctx.db,
        signer_id,
        {"status": "accepted", "accepted_at": func.now(), "accepted_by": ctx.user_id},
    )
    await _event(ctx, agreement_id, "accept", file_id=f.id, signer_id=signer_id)
    await _audit(ctx, "agreement.accept", agreement_id, signer_id=str(signer_id), file_id=str(f.id))
    await _after_review_step(ctx, row)
    return []


async def request_correction(
    ctx: Ctx, agreement_id: UUID, signer_id: UUID, body: CorrectionIn
) -> list[Notice]:
    row = await locked_row(ctx, agreement_id)
    signer = await _signer(ctx, agreement_id, signer_id)
    if row.status not in REVIEW_STATUSES:
        raise Conflict("Start the review before asking for a correction")
    if signer.status != "received":
        raise Conflict("Only a received signed copy can be sent back for correction")
    await repo.update_signer(
        ctx.db, signer_id, {"status": "correction_requested", "correction_reason": body.reason}
    )
    await _event(
        ctx,
        agreement_id,
        "request_correction",
        file_id=signer.current_file_id,
        signer_id=signer_id,
        reason=body.reason,
    )
    await _audit(ctx, "agreement.request_correction", agreement_id, signer_id=str(signer_id))
    if signer.party == "tenant":
        await _set_status(ctx, row, "correction_requested")
    if signer.user_id is None:
        return []
    return [Notice(signer.user_id, "agreement.correction_requested", agreement_id, body.reason)]


async def complete(ctx: Ctx, agreement_id: UUID, body: CompleteIn) -> list[Notice]:
    """Mark the executed copy: an uploaded executed file, or an accepted signed copy."""
    row = await locked_row(ctx, agreement_id)
    if row.status not in REVIEW_STATUSES:
        raise Conflict("An agreement can be completed once every signed copy is accepted")
    signers = await repo.list_signers(ctx.db, agreement_id)
    if not all_accepted(signers):
        raise Conflict("Accept every signed copy before completing the agreement")
    f = await repo.get_file(ctx.db, agreement_id, body.executed_file_id)
    accepted_files = {s.current_file_id for s in signers}
    if f is None or not (f.kind == "executed" or f.id in accepted_files):
        raise invalid(
            "executed_file_id", "Choose an uploaded executed copy or an accepted signed copy", None
        )
    if f.scan_status != "clean":
        raise Conflict("This file could not be accepted")
    await _set_status(ctx, row, "completed", completed_at=func.now(), executed_file_id=f.id)
    await _event(ctx, agreement_id, "complete", file_id=f.id)
    await _audit(ctx, "agreement.complete", agreement_id, file_id=str(f.id))
    notices = signer_notices(signers, row, "agreement.completed", tenants_only=False)
    return notices + await landlord_notices(ctx, row, "agreement.completed")


async def cancel(ctx: Ctx, agreement_id: UUID, body: CancelIn) -> list[Notice]:
    """Close the agreement with a reason. While the tenancy is still a draft a fresh agreement
    is opened at once, so the draft can still reach activation with a new document."""
    row = await locked_row(ctx, agreement_id)
    if row.status in CLOSED_STATUSES:
        raise Conflict(CLOSED)
    await close_agreement(ctx, row, body.reason)
    if row.tenancy_status == "draft":
        prop = await property_repo.get_property(ctx.db, row.property_id)
        if prop is None:  # pragma: no cover - the property row is locked above
            raise NotFound("property not found")
        await create_for_tenancy(
            ctx,
            tenancy_id=row.tenancy_id,
            jurisdiction=prop.jurisdiction,
            approval_authority=prop.approval_authority,
        )
    return []


async def close_agreement(ctx: Ctx, row: repo.AgreementRow, reason: str) -> None:
    await _set_status(
        ctx,
        row,
        "cancelled",
        cancelled_at=func.now(),
        cancelled_by=ctx.user_id,
        cancel_reason=reason,
    )
    await _event(ctx, row.id, "cancel", reason=reason)
    await _audit(ctx, "agreement.cancel", row.id, from_status=row.status)
````

Diff for `backend/app/main.py`:

````diff
diff --git a/backend/app/main.py b/backend/app/main.py
index 38717ba..cfccd13 100644
--- a/backend/app/main.py
+++ b/backend/app/main.py
@@ -9,6 +9,8 @@ from fastapi.telemetry import TelemetryConfig
 
 from app.access.resources import register_resolver
 from app.access.router import router as access_router
+from app.agreements.resolver import AgreementResolver
+from app.agreements.router import router as agreements_router
 from app.applications.resolver import ApplicationResolver
 from app.applications.router import router as applications_router
 from app.auth.deps import drain_refresh_tasks
@@ -133,6 +135,8 @@ def create_app(
     register_resolver("application", ApplicationResolver())
     app.include_router(viewings_router)
     register_resolver("viewing", ViewingResolver())
+    app.include_router(agreements_router)
+    register_resolver("agreement", AgreementResolver())
     app.include_router(people_router)
     # Public marketplace and platform operators: no agency scope, no resolver.
     app.include_router(marketplace_router)
````

Diff for `backend/app/tenancies/repository.py`:

````diff
diff --git a/backend/app/tenancies/repository.py b/backend/app/tenancies/repository.py
index 09a48eb..714637b 100644
--- a/backend/app/tenancies/repository.py
+++ b/backend/app/tenancies/repository.py
@@ -41,6 +41,7 @@ class TenancyRow:
     ended_on: date | None
     end_reason: str | None
     created_at: datetime
+    cancelled_at: datetime | None
 
 
 _TENANCY_COLUMNS = (
@@ -57,6 +58,7 @@ _TENANCY_COLUMNS = (
     Tenancy.ended_on,
     Tenancy.end_reason,
     Tenancy.created_at,
+    Tenancy.cancelled_at,
 )
 
 
@@ -244,6 +246,12 @@ async def mark_ended(db: AsyncSession, tenancy_id: UUID, ended_on: date, reason:
     )
 
 
+async def mark_cancelled(db: AsyncSession, tenancy_id: UUID, actor: UUID) -> None:
+    await update_tenancy(
+        db, tenancy_id, {"status": "cancelled", "cancelled_at": func.now(), "cancelled_by": actor}
+    )
+
+
 async def has_other_active_tenancy(
     db: AsyncSession, *, user_id: UUID, exclude_tenancy_id: UUID
 ) -> bool:
````

Diff for `backend/app/tenancies/service.py`:

````diff
diff --git a/backend/app/tenancies/service.py b/backend/app/tenancies/service.py
index 73bd38b..e57fe1e 100644
--- a/backend/app/tenancies/service.py
+++ b/backend/app/tenancies/service.py
@@ -3,12 +3,12 @@ from dataclasses import dataclass, field
 from datetime import date, datetime
 from uuid import UUID
 
-from sqlalchemy import delete
 from sqlalchemy.exc import IntegrityError
 
 from app.access.resources import require_resource, visible_ids
 from app.access.service import audit, grant_membership, invite_member, remove_role_membership
-from app.agreements.models import Agreement
+from app.agreements import repository as agreements_repo
+from app.agreements.workflow import close_agreement
 from app.auth.deps import Ctx
 from app.auth.idp import IdentityProvider
 from app.core.display import display_email, display_name
@@ -36,6 +36,7 @@ log = logging.getLogger(__name__)
 KIND = "tenancy"
 FROZEN_WHEN_ACTIVE = ("start_date", "end_date", "rent_pence", "rent_frequency")
 OVERLAP_MESSAGE = "This tenancy overlaps another active tenancy on the property"
+DRAFT_CANCEL_REASON = "The draft tenancy was cancelled"
 
 
 @dataclass(frozen=True)
@@ -354,12 +355,33 @@ async def end(ctx: Ctx, tenancy_id: UUID, body: TenancyEndIn) -> None:
 
 
 async def delete_draft(ctx: Ctx, tenancy_id: UUID) -> None:
-    """Cancel a draft: its tenant rows and the tenancy go in one transaction."""
+    """Remove a draft. If its agreement has any file or history, the draft is cancelled
+    instead (kept, with its tenants, for the record) and the agreement is cancelled with the
+    reason (spec section 2). Otherwise the agreement, the tenant rows and the tenancy go in one
+    transaction, as before."""
     row = await _locked(ctx, tenancy_id)
     if row.status != "draft":
         raise Conflict("Only a draft tenancy can be deleted")
-    # Its agreement (migration 0015) has no uploads before the agreements API exists: it goes too.
-    await ctx.db.execute(delete(Agreement).where(Agreement.tenancy_id == tenancy_id))
+    agreement_id = await agreements_repo.latest_for_tenancy(ctx.db, tenancy_id)
+    agreement = (
+        await agreements_repo.get_agreement(ctx.db, agreement_id, for_update=True)
+        if agreement_id
+        else None
+    )
+    if agreement is not None and await agreements_repo.has_files_or_events(ctx.db, agreement.id):
+        if agreement.status != "cancelled":
+            await close_agreement(ctx, agreement, DRAFT_CANCEL_REASON)
+        await repo.mark_cancelled(ctx.db, tenancy_id, ctx.user_id)
+        await _audit(
+            ctx,
+            "tenancy.cancel",
+            tenancy_id,
+            property_id=str(row.property_id),
+            agreement_id=str(agreement.id),
+        )
+        return
+    if agreement is not None:
+        await agreements_repo.delete_agreement(ctx.db, agreement.id)
     await repo.delete_tenants(ctx.db, tenancy_id)
     await repo.delete_tenancy(ctx.db, tenancy_id)
     await _audit(
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/agreements/files.py backend/app/agreements/notifications.py backend/app/agreements/repository.py backend/app/agreements/resolver.py backend/app/agreements/router.py backend/app/agreements/schemas.py backend/app/agreements/service.py backend/app/agreements/uploads.py backend/app/agreements/workflow.py backend/app/main.py backend/app/tenancies/repository.py backend/app/tenancies/service.py backend/tests/integration/test_agreements_api.py backend/tests/isolation/test_isolation_matrix.py backend/tests/unit/test_agreement_files.py
git commit -m "feat(agreements): agreements API with uploads, downloads, workflow, emails and the isolation matrix" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-4: Tenancy integration: every draft gets its agreement, activation waits for it

Creating a draft tenancy (by hand or by approving an application) creates its agreement, awaiting the agency's upload, with landlord approval fixed at creation (spec section 2). Activation is refused until that agreement is completed; the tenants of a draft cannot change once the agreement is out for signing; a cancelled tenancy cannot be edited. `TenancyOut` and `TenancyListItem` carry the agreement status, `TenancyOut` the cancellation time, and `TenancyStatus` gains `cancelled`. Existing activation tests complete the draft's agreement first.

**Files:**

- Modify: `backend/app/properties/schemas.py`
- Modify: `backend/app/tenancies/schemas.py`
- Modify: `backend/app/tenancies/service.py`
- Create: `backend/tests/integration/test_agreements_tenancy.py`
- Modify: `backend/tests/integration/test_tenancies_api.py`
- Modify: `backend/tests/integration/test_viewings_lifecycle.py`

**Interfaces:**

- `app.tenancies.service`: messages `CANCELLED_MESSAGE`, `AGREEMENT_NOT_COMPLETED`, `TENANTS_LOCKED`, `DRAFT_CANCEL_REASON` (verbatim in the overview).
- `TenancyOut.agreement_status`, `TenancyOut.cancelled_at`, `TenancyListItem.agreement_status`; `TenancyStatus` = `draft`, `active`, `ended`, `cancelled`.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_agreements_tenancy.py`:

````python
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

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
    set_agreement_state,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
START = (date.today() + timedelta(days=30)).isoformat()


async def _staff(
    issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine, agency: UUID
) -> dict[str, str]:
    headers: dict[str, str] = (await bearer_for_role(issuer, idp, engine, "agency_staff", agency))[
        "headers"
    ]
    return headers


async def _agreements(engine: AsyncEngine, tenancy: UUID) -> list[tuple[Any, ...]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT status, landlord_approval_required, jurisdiction, cancel_reason "
                "FROM agreements WHERE tenancy_id = :t ORDER BY created_at"
            ),
            {"t": tenancy},
        )
        return [tuple(r) for r in rows]


@pytest.mark.parametrize(("authority", "required"), [("landlord", True), ("agency", False)])
async def test_creating_a_draft_creates_its_agreement(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    authority: str,
    required: bool,
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(
        migrator_engine, agency, approval_authority=authority, jurisdiction="wales"
    )
    h = await _staff(issuer, idp, migrator_engine, agency)
    r = await client.post(
        "/api/v1/tenancies",
        headers=h,
        json={
            "property_id": str(prop),
            "start_date": START,
            "rent_pence": 100000,
            "rent_frequency": "monthly",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["agreement_status"] == "awaiting_agency_upload"
    tenancy = UUID(r.json()["id"])
    assert await _agreements(migrator_engine, tenancy) == [
        ("awaiting_agency_upload", required, "wales", None)
    ]
    assert "agreement.create" in [a["action"] for a in await audit_rows(migrator_engine, agency)]
    listed = (await client.get(f"/api/v1/tenancies?property_id={prop}", headers=h)).json()
    assert [i["agreement_status"] for i in listed["items"]] == ["awaiting_agency_upload"]


async def test_a_self_managed_draft_never_needs_landlord_approval(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    prop = await create_property(migrator_engine, workspace)
    await create_landlord_link(migrator_engine, workspace, prop, owner)
    h = (await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord", workspace))[
        "headers"
    ]
    r = await client.post(
        "/api/v1/tenancies",
        headers=h,
        json={
            "property_id": str(prop),
            "start_date": START,
            "rent_pence": 90000,
            "rent_frequency": "monthly",
        },
    )
    assert r.status_code == 201, r.text
    assert (await _agreements(migrator_engine, UUID(r.json()["id"])))[0][1] is False


async def test_activation_waits_for_the_completed_agreement(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, tenant, "applicant")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    h = await _staff(issuer, idp, migrator_engine, agency)
    for status in ("awaiting_agency_upload", "awaiting_other_signature"):
        if status != "awaiting_agency_upload":
            await set_agreement_state(migrator_engine, agency, tenancy, status)
        r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=h)
        assert r.status_code == 409
        assert r.json()["detail"] == (
            "The tenancy agreement must be completed before the tenancy can start"
        )
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        executed = (
            await conn.execute(
                text(
                    "SELECT current_file_id FROM agreement_signers s JOIN agreements a "
                    "ON a.id = s.agreement_id WHERE a.tenancy_id = :t"
                ),
                {"t": tenancy},
            )
        ).scalar_one()
        await conn.execute(
            text(
                "UPDATE agreements SET status = 'completed', completed_at = now(), "
                "executed_file_id = :f WHERE tenancy_id = :t"
            ),
            {"f": executed, "t": tenancy},
        )
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["agreement_status"] == "completed"


async def test_an_untouched_draft_is_deleted_with_its_agreement(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    h = await _staff(issuer, idp, migrator_engine, agency)
    r = await client.delete(f"/api/v1/tenancies/{tenancy}", headers=h)
    assert r.status_code == 204
    assert await _agreements(migrator_engine, tenancy) == []
    assert (await client.get(f"/api/v1/tenancies/{tenancy}", headers=h)).status_code == 404


async def test_a_draft_whose_agreement_has_files_is_cancelled_instead(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    tenancy = await create_tenancy(migrator_engine, agency, prop)
    tenant = await create_user(migrator_engine)
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    await set_agreement_state(migrator_engine, agency, tenancy, "awaiting_tenant_signature")
    h = await _staff(issuer, idp, migrator_engine, agency)
    r = await client.delete(f"/api/v1/tenancies/{tenancy}", headers=h)
    assert r.status_code == 204
    body = (await client.get(f"/api/v1/tenancies/{tenancy}", headers=h)).json()
    assert body["status"] == "cancelled" and body["cancelled_at"] is not None
    assert body["agreement_status"] == "cancelled" and len(body["tenants"]) == 1
    assert await _agreements(migrator_engine, tenancy) == [
        ("cancelled", False, "england", "The draft tenancy was cancelled")
    ]
    actions = [a["action"] for a in await audit_rows(migrator_engine, agency)]
    assert "tenancy.cancel" in actions and "agreement.cancel" in actions
    for method, suffix, json in (
        ("PATCH", "", {"rent_pence": 5}),
        ("PUT", "/tenants", {"tenants": []}),
        ("POST", "/activate", None),
        ("DELETE", "", None),
    ):
        refused = await client.request(
            method, f"/api/v1/tenancies/{tenancy}{suffix}", headers=h, json=json
        )
        assert refused.status_code == 409, (method, suffix)
    # The property can take a new draft (a cancelled tenancy blocks nothing).
    listed = (await client.get("/api/v1/tenancies?status=cancelled", headers=h)).json()
    assert [i["id"] for i in listed["items"]] == [str(tenancy)]


async def test_the_tenants_are_locked_once_the_agreement_is_out_for_signing(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    tenancy = await create_tenancy(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, tenant, "applicant")
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    h = await _staff(issuer, idp, migrator_engine, agency)
    body = {"tenants": [{"user_id": str(tenant), "is_lead": True}]}
    assert (
        await client.put(f"/api/v1/tenancies/{tenancy}/tenants", headers=h, json=body)
    ).status_code == 200
    await set_agreement_state(migrator_engine, agency, tenancy, "awaiting_tenant_signature")
    r = await client.put(f"/api/v1/tenancies/{tenancy}/tenants", headers=h, json=body)
    assert r.status_code == 409 and "sent for signing" in r.json()["detail"]
````

Diff for `backend/tests/integration/test_tenancies_api.py`:

````diff
diff --git a/backend/tests/integration/test_tenancies_api.py b/backend/tests/integration/test_tenancies_api.py
index 61acdbc..b580868 100644
--- a/backend/tests/integration/test_tenancies_api.py
+++ b/backend/tests/integration/test_tenancies_api.py
@@ -11,6 +11,7 @@ from tests.auth_helpers import bearer_for_role, login_with_role
 from tests.factories import (
     add_tenancy_tenant,
     audit_rows,
+    complete_agreement,
     create_agency,
     create_application,
     create_landlord_link,
@@ -282,6 +283,7 @@ async def test_activate_invites_grants_and_closes_listing(
     for size in ("large", "thumb"):
         await media.put(f"public/{slug}/{photo}/{size}.webp", b"x", "image/webp")
 
+    await complete_agreement(migrator_engine, agency, tenancy)
     r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
     assert r.status_code == 200, r.text
     body = r.json()
@@ -323,6 +325,7 @@ async def test_activate_removes_the_closed_listing_from_the_marketplace(
     await sync_listing(migrator_engine, agency, listing)
     assert await marketplace_row(migrator_engine, listing) is not None
 
+    await complete_agreement(migrator_engine, agency, tenancy)
     r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
     assert r.status_code == 200, r.text
     assert await marketplace_row(migrator_engine, listing) is None
@@ -348,6 +351,7 @@ async def test_activate_overlap_is_409_and_sends_no_invites(
         invite_email="cy@example.com",
         is_lead=True,
     )
+    await complete_agreement(migrator_engine, agency, tenancy)
     r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
     assert r.status_code == 409
     assert "overlaps" in r.json()["detail"]
@@ -385,6 +389,7 @@ async def test_activate_refusals(
             user_id=await _member(migrator_engine, agency),
             is_lead=True,
         )
+    await complete_agreement(migrator_engine, agency, tenancy)
     r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
     assert r.status_code == 409
     async with migrator_engine.connect() as conn:
@@ -613,6 +618,7 @@ async def test_invite_blanked_by_erasure_shows_erased_and_blocks_activation(
     )
     body = (await client.get(f"/api/v1/tenancies/{tenancy}")).json()
     assert [(t["full_name"], t["email"]) for t in body["tenants"]] == [("Erased person", None)]
+    await complete_agreement(migrator_engine, agency, tenancy)
     r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
     assert r.status_code == 409
 
@@ -745,6 +751,7 @@ async def test_activate_refuses_member_removed_since_the_draft(
         migrator_engine, agency, tenancy, invite_full_name="Ben", invite_email="ben@example.com"
     )
     await _set_membership_removed(migrator_engine, agency, member)
+    await complete_agreement(migrator_engine, agency, tenancy)
     r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
     assert r.status_code == 409
     assert "no longer have access" in r.json()["detail"]
@@ -861,6 +868,7 @@ async def test_refused_second_invite_commits_no_tenancy_writes(
         )
     idp.users["bo@example.com"] = "sub-existing"
     idp.existing_attrs["bo@example.com"] = ("other@example.com", True)
+    await complete_agreement(migrator_engine, agency, tenancy)
     r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
     assert r.status_code == 409
     async with migrator_engine.connect() as conn:
@@ -894,6 +902,7 @@ async def test_activate_refuses_archived_property(
         user_id=await _member(migrator_engine, agency),
         is_lead=True,
     )
+    await complete_agreement(migrator_engine, agency, tenancy)
     r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
     assert r.status_code == 409 and "archived" in r.json()["detail"]
 
@@ -908,6 +917,7 @@ async def test_activate_refuses_erased_linked_user(
         migrator_engine, agency, await create_property(migrator_engine, agency)
     )
     await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=member, is_lead=True)
+    await complete_agreement(migrator_engine, agency, tenancy)
     r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
     assert r.status_code == 409 and "erased" in r.json()["detail"]
 
@@ -945,6 +955,7 @@ async def test_invite_matching_listed_user_keeps_one_row_and_moves_lead(
         invite_email="same@example.com",
         is_lead=True,
     )
+    await complete_agreement(migrator_engine, agency, tenancy)
     r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["h"])
     assert r.status_code == 200, r.text
     assert [(t["user_id"], t["is_lead"]) for t in r.json()["tenants"]] == [(str(member), True)]
````

Diff for `backend/tests/integration/test_viewings_lifecycle.py`:

````diff
diff --git a/backend/tests/integration/test_viewings_lifecycle.py b/backend/tests/integration/test_viewings_lifecycle.py
index 65a0cf7..3bb20e0 100644
--- a/backend/tests/integration/test_viewings_lifecycle.py
+++ b/backend/tests/integration/test_viewings_lifecycle.py
@@ -13,6 +13,7 @@ from tests.factories import (
     add_application_person,
     add_tenancy_tenant,
     audit_rows,
+    complete_agreement,
     create_agency,
     create_application,
     create_landlord_link,
@@ -95,6 +96,7 @@ async def test_activating_a_tenancy_cancels_the_viewings_of_the_listing_it_close
     )
     await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
     staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency)
+    await complete_agreement(migrator_engine, agency, tenancy)
     r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["headers"])
     assert r.status_code == 200, r.text
     rows = await _statuses(migrator_engine, agency, [v["requested"], v["scheduled"]])
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_agreements_tenancy.py tests/integration/test_tenancies_api.py -q
```

Expected: `test_agreements_tenancy.py` fails: POST /tenancies writes no agreement, activation succeeds without one, and `agreement_status` is missing from the responses.

- [ ] **Step 3: Implement**

Diff for `backend/app/properties/schemas.py`:

````diff
diff --git a/backend/app/properties/schemas.py b/backend/app/properties/schemas.py
index 29e0408..89fb918 100644
--- a/backend/app/properties/schemas.py
+++ b/backend/app/properties/schemas.py
@@ -10,7 +10,7 @@ PropertyType = Literal["flat", "house", "maisonette", "bungalow", "studio", "roo
 Furnishing = Literal["furnished", "part_furnished", "unfurnished"]
 ApprovalAuthority = Literal["landlord", "agency"]
 Occupancy = Literal["occupied", "vacant"]
-TenancyStatus = Literal["draft", "active", "ended"]
+TenancyStatus = Literal["draft", "active", "ended", "cancelled"]
 RentFrequency = Literal["monthly", "weekly"]
 MembershipStatusOut = Literal["pending", "active", "removed"]
 AccessRole = Literal["agency_admin", "agency_staff"]
````

Diff for `backend/app/tenancies/schemas.py`:

````diff
diff --git a/backend/app/tenancies/schemas.py b/backend/app/tenancies/schemas.py
index c24acf3..98d791c 100644
--- a/backend/app/tenancies/schemas.py
+++ b/backend/app/tenancies/schemas.py
@@ -1,9 +1,10 @@
-from datetime import date
+from datetime import date, datetime
 from typing import Literal, Self
 from uuid import UUID
 
 from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator
 
+from app.agreements.schemas import AgreementStatus
 from app.properties.schemas import Jurisdiction, PropertyType, RentFrequency, TenancyStatus
 
 EndReason = Literal[
@@ -123,6 +124,10 @@ class TenancyOut(BaseModel):
     landlord_names: list[str]
     agency_name: str
     can_manage: bool
+    # The open agreement's status, else the latest cancelled one's; None only for tenancies
+    # that were active before agreements existed.
+    agreement_status: AgreementStatus | None
+    cancelled_at: datetime | None
 
 
 class TenancyListItem(BaseModel):
@@ -135,3 +140,4 @@ class TenancyListItem(BaseModel):
     rent_pence: int
     rent_frequency: RentFrequency
     lead_tenant_name: str | None
+    agreement_status: AgreementStatus | None
````

Diff for `backend/app/tenancies/service.py`:

````diff
diff --git a/backend/app/tenancies/service.py b/backend/app/tenancies/service.py
index e57fe1e..9e31cdb 100644
--- a/backend/app/tenancies/service.py
+++ b/backend/app/tenancies/service.py
@@ -8,6 +8,8 @@ from sqlalchemy.exc import IntegrityError
 from app.access.resources import require_resource, visible_ids
 from app.access.service import audit, grant_membership, invite_member, remove_role_membership
 from app.agreements import repository as agreements_repo
+from app.agreements.models import RELEASED_STATUSES
+from app.agreements.service import create_for_tenancy
 from app.agreements.workflow import close_agreement
 from app.auth.deps import Ctx
 from app.auth.idp import IdentityProvider
@@ -36,6 +38,12 @@ log = logging.getLogger(__name__)
 KIND = "tenancy"
 FROZEN_WHEN_ACTIVE = ("start_date", "end_date", "rent_pence", "rent_frequency")
 OVERLAP_MESSAGE = "This tenancy overlaps another active tenancy on the property"
+CANCELLED_MESSAGE = "This draft tenancy was cancelled and cannot be changed"
+AGREEMENT_NOT_COMPLETED = "The tenancy agreement must be completed before the tenancy can start"
+TENANTS_LOCKED = (
+    "The tenants cannot change once the agreement has been sent for signing. Upload a new "
+    "version of the agreement, or cancel a completed one, first."
+)
 DRAFT_CANCEL_REASON = "The draft tenancy was cancelled"
 
 
@@ -131,6 +139,12 @@ async def create_draft_tenancy(
         },
     )
     await _insert_tenants(ctx, tenancy_id, tenants)
+    await create_for_tenancy(
+        ctx,
+        tenancy_id=tenancy_id,
+        jurisdiction=prop.jurisdiction,
+        approval_authority=prop.approval_authority,
+    )
     await _audit(
         ctx,
         "tenancy.create",
@@ -163,6 +177,8 @@ async def update_tenancy(ctx: Ctx, tenancy_id: UUID, body: TenancyUpdate) -> Non
         return
     if row.status == "ended":
         raise Conflict("This tenancy has ended and cannot be changed")
+    if row.status == "cancelled":
+        raise Conflict(CANCELLED_MESSAGE)
     frozen = sorted(set(changed) & set(FROZEN_WHEN_ACTIVE))
     if row.status == "active" and frozen:
         raise Conflict(
@@ -186,7 +202,19 @@ async def set_tenants(ctx: Ctx, tenancy_id: UUID, tenants: list[TenantSpec]) ->
     row = await _locked(ctx, tenancy_id)
     if row.status == "ended":
         raise Conflict("This tenancy has ended and cannot be changed")
+    if row.status == "cancelled":
+        raise Conflict(CANCELLED_MESSAGE)
     if row.status == "draft":
+        agreement_id = await agreements_repo.open_agreement_id(ctx.db, tenancy_id)
+        agreement = (
+            await agreements_repo.get_agreement(ctx.db, agreement_id, for_update=True)
+            if agreement_id
+            else None
+        )
+        if agreement is not None and (
+            agreement.status in RELEASED_STATUSES or agreement.status == "completed"
+        ):
+            raise Conflict(TENANTS_LOCKED)
         await _check_tenants(ctx, tenants)
         await repo.delete_tenants(ctx.db, tenancy_id)
         await _insert_tenants(ctx, tenancy_id, tenants)
@@ -222,6 +250,14 @@ async def activate(ctx: Ctx, idp: IdentityProvider, tenancy_id: UUID) -> Activat
     row = await _locked(ctx, tenancy_id)
     if row.status != "draft":
         raise Conflict("Only a draft tenancy can be activated")
+    agreement_id = await agreements_repo.open_agreement_id(ctx.db, tenancy_id)
+    agreement = (
+        await agreements_repo.get_agreement(ctx.db, agreement_id, for_update=True)
+        if agreement_id
+        else None
+    )
+    if agreement is None or agreement.status != "completed":
+        raise Conflict(AGREEMENT_NOT_COMPLETED)
     prop = await property_repo.get_property(ctx.db, row.property_id)
     if prop is None or prop.archived_at is not None:
         raise Conflict("This property is archived")
@@ -418,6 +454,8 @@ async def get_tenancy_detail(ctx: Ctx, tenancy_id: UUID) -> TenancyOut:
     if row is None or prop is None:  # deleted concurrently
         raise NotFound(f"{KIND} not found")
     landlords = await property_repo.list_landlords(ctx.db, row.property_id)
+    agreement_id = await agreements_repo.latest_for_tenancy(ctx.db, tenancy_id)
+    agreement = await agreements_repo.get_agreement(ctx.db, agreement_id) if agreement_id else None
     return TenancyOut(
         id=row.id,
         property_id=row.property_id,
@@ -439,6 +477,8 @@ async def get_tenancy_detail(ctx: Ctx, tenancy_id: UUID) -> TenancyOut:
         landlord_names=[display_name(lo.full_name, erased=lo.erased) for lo in landlords],
         agency_name=ctx.agency_name,
         can_manage=ctx.has("tenancies.manage"),
+        agreement_status=agreement.status if agreement else None,
+        cancelled_at=row.cancelled_at,
     )
 
 
@@ -471,6 +511,7 @@ async def list_tenancies(
     more = len(rows) > limit
     rows = rows[:limit]
     next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
+    agreement_statuses = await agreements_repo.statuses_for_tenancies(ctx.db, [r.id for r in rows])
     items = [
         TenancyListItem(
             id=r.id,
@@ -482,6 +523,7 @@ async def list_tenancies(
             rent_pence=r.rent_pence,
             rent_frequency=r.rent_frequency,
             lead_tenant_name=r.lead_tenant_name,
+            agreement_status=agreement_statuses.get(r.id),
         )
         for r in rows
     ]
````

- [ ] **Step 4: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest tests/integration/test_agreements_tenancy.py tests/integration/test_tenancies_api.py tests/integration/test_viewings_lifecycle.py tests/integration/test_decisions_api.py tests/integration/test_agreements_api.py tests/isolation -q
```

Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add backend/app/properties/schemas.py backend/app/tenancies/schemas.py backend/app/tenancies/service.py backend/tests/integration/test_agreements_tenancy.py backend/tests/integration/test_tenancies_api.py backend/tests/integration/test_viewings_lifecycle.py
git commit -m "feat(tenancies): every draft gets its agreement; activation waits for it; drafts with uploads are cancelled" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```


### Task B-5: Erasure keeps signed agreements; the daily purge deletes expired agreement files; client types

Spec section 8. A person signing an agreement still in progress cannot be erased (blocker `open_agreement`); otherwise erasure goes ahead, leaves every agreement record and file untouched, and the person page says until when the signed agreement is kept (`erase_notice`). The daily `purge-applications` job gains a third pass that deletes the files of completed agreements 6 years after the tenancy ended and of cancelled ones 180 days after cancellation, then clears the free text that was kept with them. The client types are regenerated once, here, for the whole of B-3 to B-5.

**Files:**

- Create: `backend/app/agreements/retention.py`
- Modify: `backend/app/cli.py`
- Modify: `backend/app/people/erasure.py`
- Modify: `backend/app/people/repository.py`
- Modify: `backend/app/people/router.py`
- Modify: `backend/app/people/schemas.py`
- Modify: `backend/app/people/service.py`
- Create: `backend/tests/integration/test_agreements_erasure_retention.py`
- Modify: `backend/tests/integration/test_marketplace_reports.py`
- Modify: `backend/tests/integration/test_people_api.py`
- Modify: `backend/tests/integration/test_retention.py`
- Regenerate: `frontend/openapi.json`
- Regenerate: `frontend/src/api/schema.d.ts`
- Regenerate: `public-site/src/api/schema.d.ts`

**Interfaces:**

- `app.agreements.retention`: `kept_until(*, status, tenancy_status, ended_on, cancelled_at, years, cancelled_days) -> date | None`, `purge_agency_agreements`, `purge_agreements(engine, store, *, years, cancelled_days, now=None) -> int`.
- `app.people.repository`: `has_open_agreement`, `KeptAgreement`, `kept_agreements`; `app.people.erasure.erase_notice(db, user_id, settings) -> str | None`; `get_person_detail(ctx, user_id, settings)`.
- `PersonOut.erase_notice`; `EraseBlocker` gains `open_agreement`; `person.erase` metadata gains `agreements_kept`.
- `app.cli._run(..., documents=None)`; `purge-applications` output gains `agreements_purged`.

- [ ] **Step 1: Write the tests**

New file `backend/tests/integration/test_agreements_erasure_retention.py`:

````python
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.agreements.retention import kept_until, purge_agreements
from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_tenancy_tenant,
    audit_rows,
    create_agency,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    set_agreement_state,
)
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def _scoped(engine: AsyncEngine, agency: UUID, sql: str, **params: object) -> Any:
    """Run one statement in the agency's scope; the rows for a SELECT, else None."""
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        result = await conn.execute(text(sql), params)
        return [tuple(r) for r in result] if result.returns_rows else None


async def _agreement(
    engine: AsyncEngine, status: str, *, ended_on: date | None = None, cancelled_days_ago: int = 0
) -> dict[str, Any]:
    """A tenant (applicant member) and their agreement in `status`; a completed one's tenancy
    is activated and, with `ended_on`, ended; a cancelled one was cancelled that long ago."""
    agency = await create_agency(engine)
    prop = await create_property(engine, agency)
    start = (ended_on or date.today()) - timedelta(days=400)
    tenancy = await create_tenancy(engine, agency, prop, start_date=start)
    tenant = await create_user(engine, full_name="Tess Tenant")
    await create_membership(engine, agency, tenant, "applicant")
    await add_tenancy_tenant(engine, agency, tenancy, user_id=tenant, is_lead=True)
    target = "completed" if status == "completed" else "awaiting_tenant_signature"
    ids = await set_agreement_state(engine, agency, tenancy, target)
    await _scoped(
        engine,
        agency,
        "INSERT INTO agreement_events (agency_id, agreement_id, action, reason) "
        "VALUES (:a, :ag, 'request_correction', 'Unsigned page')",
        a=agency,
        ag=ids["agreement"],
    )
    await _scoped(
        engine,
        agency,
        "INSERT INTO agreement_signers (agency_id, agreement_id, party, label, status) "
        "VALUES (:a, :ag, 'other', 'Guarantor Gail', 'awaiting')",
        a=agency,
        ag=ids["agreement"],
    )
    if status == "completed":
        await _scoped(
            engine,
            agency,
            "UPDATE tenancies SET status = 'active', activated_at = now() WHERE id = :t",
            t=tenancy,
        )
        if ended_on is not None:
            await _scoped(
                engine,
                agency,
                "UPDATE tenancies SET status = 'ended', ended_on = :e, end_reason = 'other' "
                "WHERE id = :t",
                e=ended_on,
                t=tenancy,
            )
    if status == "cancelled":
        await _scoped(
            engine,
            agency,
            "UPDATE agreements SET status = 'cancelled', cancelled_at = :c, "
            "cancel_reason = 'Tenant withdrew' WHERE id = :ag",
            c=datetime.now(UTC) - timedelta(days=cancelled_days_ago),
            ag=ids["agreement"],
        )
    return {"agency": agency, "tenancy": tenancy, "tenant": tenant, **ids}


async def _admin(
    issuer: FakeIssuer, idp: FakeIdentityProvider, engine: AsyncEngine, agency: UUID
) -> dict[str, str]:
    headers: dict[str, str] = (await bearer_for_role(issuer, idp, engine, "agency_admin", agency))[
        "headers"
    ]
    return headers


async def test_a_signer_of_an_agreement_in_progress_cannot_be_erased(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _agreement(migrator_engine, "open")
    h = await _admin(issuer, idp, migrator_engine, w["agency"])
    person = (await client.get(f"/api/v1/people/{w['tenant']}", headers=h)).json()
    assert person["erase_blockers"] == ["open_agreement"] and person["can_erase"] is False
    r = await client.post(
        f"/api/v1/people/{w['tenant']}/erase", headers=h, json={"confirm_name": "Tess Tenant"}
    )
    assert r.status_code == 409
    assert "signing a tenancy agreement that is still in progress" in r.json()["detail"]


async def test_erasure_keeps_a_signed_agreement_and_says_until_when(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    ended = date(2026, 3, 1)
    w = await _agreement(migrator_engine, "completed", ended_on=ended)
    h = await _admin(issuer, idp, migrator_engine, w["agency"])
    person = (await client.get(f"/api/v1/people/{w['tenant']}", headers=h)).json()
    assert person["erase_blockers"] == [] and person["can_erase"] is True
    assert person["erase_notice"] == "A signed agreement must be kept until 1 March 2032"
    before = await _scoped(
        migrator_engine,
        w["agency"],
        "SELECT id, display_filename, object_key, signer_id FROM agreement_files "
        "WHERE agreement_id = :ag ORDER BY id",
        ag=w["agreement"],
    )
    r = await client.post(
        f"/api/v1/people/{w['tenant']}/erase", headers=h, json={"confirm_name": "Tess Tenant"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["erased"] is True
    after = await _scoped(
        migrator_engine,
        w["agency"],
        "SELECT id, display_filename, object_key, signer_id FROM agreement_files "
        "WHERE agreement_id = :ag ORDER BY id",
        ag=w["agreement"],
    )
    assert after == before
    erase = (await audit_rows(migrator_engine, w["agency"], "person.erase"))[0]
    assert erase["metadata"]["agreements_kept"] == 1


async def test_the_notice_for_a_cancelled_agreement_and_a_running_tenancy(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _agreement(migrator_engine, "cancelled", cancelled_days_ago=10)
    h = await _admin(issuer, idp, migrator_engine, w["agency"])
    until = (datetime.now(UTC) - timedelta(days=10) + timedelta(days=180)).date()
    person = (await client.get(f"/api/v1/people/{w['tenant']}", headers=h)).json()
    assert person["erase_notice"] == (
        f"A signed agreement must be kept until {until.day} {until:%B %Y}"
    )
    running = await _agreement(migrator_engine, "completed")
    h = await _admin(issuer, idp, migrator_engine, running["agency"])
    person = (await client.get(f"/api/v1/people/{running['tenant']}", headers=h)).json()
    assert person["erase_notice"] == (
        "A signed agreement must be kept until 6 years after the tenancy ends"
    )


def test_kept_until_handles_leap_days() -> None:
    args = {"cancelled_at": None, "years": 6, "cancelled_days": 180}
    assert kept_until(
        status="completed", tenancy_status="ended", ended_on=date(2028, 2, 29), **args
    ) == date(2034, 2, 28)
    assert kept_until(status="completed", tenancy_status="active", ended_on=None, **args) is None


async def test_the_daily_purge_deletes_expired_agreement_files_only(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    today = date.today()
    old = await _agreement(migrator_engine, "completed", ended_on=today - timedelta(days=7 * 366))
    recent = await _agreement(
        migrator_engine, "completed", ended_on=today - timedelta(days=5 * 365)
    )
    stale = await _agreement(migrator_engine, "cancelled", cancelled_days_ago=200)
    fresh = await _agreement(migrator_engine, "cancelled", cancelled_days_ago=10)
    store = FakeDocumentStore()
    store.delete_failures = 1  # the first agreement's first delete fails: retried next run
    first = await purge_agreements(app_engine, store, years=6, cancelled_days=180)
    second = await purge_agreements(app_engine, store, years=6, cancelled_days=180)
    third = await purge_agreements(app_engine, store, years=6, cancelled_days=180)
    assert (first, second, third) == (1, 1, 0)
    for w, purged in ((old, True), (stale, True), (recent, False), (fresh, False)):
        rows = await _scoped(
            migrator_engine,
            w["agency"],
            "SELECT purged_at IS NOT NULL, display_filename, object_key FROM agreement_files "
            "WHERE agreement_id = :ag",
            ag=w["agreement"],
        )
        assert all(r[0] is purged for r in rows), w
        if purged:
            assert {r[1] for r in rows} == {""}
            assert {r[2] for r in rows} <= set(store.deleted)
            signers = await _scoped(
                migrator_engine,
                w["agency"],
                "SELECT label FROM agreement_signers WHERE agreement_id = :ag AND party = 'other'",
                ag=w["agreement"],
            )
            assert signers == [("",)]
            reasons = await _scoped(
                migrator_engine,
                w["agency"],
                "SELECT count(*) FROM agreement_events WHERE agreement_id = :ag "
                "AND reason IS NOT NULL",
                ag=w["agreement"],
            )
            assert reasons == [(0,)]
            assert [a["action"] for a in await audit_rows(migrator_engine, w["agency"])].count(
                "agreement.purge"
            ) == 1
    h = await _admin(issuer, idp, migrator_engine, old["agency"])
    body = (await client.get(f"/api/v1/agreements/{old['agreement']}", headers=h)).json()
    assert body["files_purged"] is True
    assert all(f["purged"] and f["display_filename"] == "" for f in body["files"])
    r = await client.get(
        f"/api/v1/agreements/{old['agreement']}/files/{old['executed']}/download", headers=h
    )
    assert r.status_code == 409 and "retention" in r.json()["detail"]
````

Diff for `backend/tests/integration/test_marketplace_reports.py`:

````diff
diff --git a/backend/tests/integration/test_marketplace_reports.py b/backend/tests/integration/test_marketplace_reports.py
index 8bb3d09..ab239f5 100644
--- a/backend/tests/integration/test_marketplace_reports.py
+++ b/backend/tests/integration/test_marketplace_reports.py
@@ -222,4 +222,10 @@ async def test_the_daily_purge_command_also_purges_reports(
 ) -> None:
     await cli._run(argparse.Namespace(command="purge-applications"), settings)
     out = json.loads(capsys.readouterr().out)
-    assert set(out) == {"purged", "viewings_purged", "report_ip_hashes_cleared", "reports_deleted"}
+    assert set(out) == {
+        "purged",
+        "viewings_purged",
+        "agreements_purged",
+        "report_ip_hashes_cleared",
+        "reports_deleted",
+    }
````

Diff for `backend/tests/integration/test_people_api.py`:

````diff
diff --git a/backend/tests/integration/test_people_api.py b/backend/tests/integration/test_people_api.py
index 32e702d..b593d9b 100644
--- a/backend/tests/integration/test_people_api.py
+++ b/backend/tests/integration/test_people_api.py
@@ -308,6 +308,7 @@ async def test_erase_blanks_every_listed_field(
     assert erase["metadata"] == {
         "applications_erased": 2,
         "viewings_erased": 0,
+        "agreements_kept": 0,
         "invites_erased": 1,
         "memberships_removed": 1,
     }
````

Diff for `backend/tests/integration/test_retention.py`:

````diff
diff --git a/backend/tests/integration/test_retention.py b/backend/tests/integration/test_retention.py
index b4578e5..b3e8c41 100644
--- a/backend/tests/integration/test_retention.py
+++ b/backend/tests/integration/test_retention.py
@@ -232,6 +232,7 @@ async def test_cli_purge_applications_runs_as_app_user(
     assert json.loads(capsys.readouterr().out) == {
         "purged": 0,
         "viewings_purged": 0,
+        "agreements_purged": 0,
         "report_ip_hashes_cleared": 0,
         "reports_deleted": 0,
     }
````

- [ ] **Step 2: Run them and see them fail**

```bash
cd backend && uv run pytest tests/integration/test_agreements_erasure_retention.py tests/integration/test_people_api.py tests/integration/test_retention.py -q
```

Expected: `ModuleNotFoundError: No module named 'app.agreements.retention'`; the people and retention tests fail on the missing `agreements_kept` and `agreements_purged` keys.

- [ ] **Step 3: Implement**

New file `backend/app/agreements/retention.py`:

````python
"""Agreement retention (spec section 8), run by the daily `purge-applications` job.

Completed agreements are kept until `agreement_retention_years` after the tenancy ended;
cancelled ones until `cancelled_agreement_retention_days` after cancellation. Then every file
is deleted from storage (only the job's role may delete) and the rows keep only ids, kinds,
dates and hashes: display names, on-behalf and correction reasons, other parties' names and
event reasons are cleared. Idempotent: purged agreements are skipped. A storage failure skips
that agreement until the next run.
"""

import logging
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.service import audit
from app.agreements.models import Agreement, AgreementEvent, AgreementFile, AgreementSigner
from app.core.db import set_db_scope
from app.core.documents import DocumentStore
from app.tenancies.models import Tenancy

log = logging.getLogger(__name__)


def kept_until(
    *,
    status: str,
    tenancy_status: str,
    ended_on: date | None,
    cancelled_at: datetime | None,
    years: int,
    cancelled_days: int,
) -> date | None:
    """The last day an agreement's files are kept, or None while the tenancy runs."""
    if status == "cancelled" and cancelled_at is not None:
        return (cancelled_at + timedelta(days=cancelled_days)).date()
    if tenancy_status == "ended" and ended_on is not None:
        try:
            return ended_on.replace(year=ended_on.year + years)
        except ValueError:  # 29 February
            return ended_on.replace(year=ended_on.year + years, day=28)
    return None


async def _expired(
    db: AsyncSession, agency_id: UUID, *, now: datetime, years: int, cancelled_days: int
) -> list[UUID]:
    today = now.date()
    try:
        ended_before = today.replace(year=today.year - years)
    except ValueError:  # 29 February
        ended_before = today.replace(year=today.year - years, day=28)
    stmt = (
        select(Agreement.id)
        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
        .where(
            Agreement.agency_id == agency_id,
            Agreement.files_purged_at.is_(None),
            or_(
                and_(
                    Agreement.status == "cancelled",
                    Agreement.cancelled_at < now - timedelta(days=cancelled_days),
                ),
                and_(
                    Agreement.status == "completed",
                    Tenancy.status == "ended",
                    Tenancy.ended_on < ended_before,
                ),
            ),
        )
        .order_by(Agreement.id)
    )
    return list((await db.execute(stmt)).scalars())


async def _purge_one(
    db: AsyncSession, store: DocumentStore, agency_id: UUID, agreement_id: UUID
) -> bool:
    keys = (
        await db.execute(
            select(AgreementFile.object_key).where(
                AgreementFile.agreement_id == agreement_id, AgreementFile.purged_at.is_(None)
            )
        )
    ).scalars()
    try:
        for key in keys:
            await store.delete(key)
    except Exception as exc:  # noqa: BLE001 - retried on the next daily run
        log.error(
            "agreement file delete failed",
            extra={"fields": {"agreement_id": str(agreement_id), "error_type": type(exc).__name__}},
        )
        return False
    await db.execute(
        update(AgreementFile)
        .where(AgreementFile.agreement_id == agreement_id, AgreementFile.purged_at.is_(None))
        .values(purged_at=func.now(), display_filename="", on_behalf_reason=None)
    )
    await db.execute(
        update(AgreementSigner)
        .where(AgreementSigner.agreement_id == agreement_id)
        .values(
            label=case((AgreementSigner.party == "other", ""), else_=None),
            correction_reason=case(
                (AgreementSigner.status == "correction_requested", ""), else_=None
            ),
            updated_at=func.now(),
        )
    )
    await db.execute(
        update(AgreementEvent)
        .where(AgreementEvent.agreement_id == agreement_id, AgreementEvent.reason.is_not(None))
        .values(reason=None)
    )
    await db.execute(
        update(Agreement)
        .where(Agreement.id == agreement_id)
        .values(
            files_purged_at=func.now(),
            cancel_reason=case((Agreement.status == "cancelled", ""), else_=None),
            updated_at=func.now(),
        )
    )
    await audit(
        db,
        agency_id=agency_id,
        actor_user_id=None,
        action="agreement.purge",
        outcome="allowed",
        target_type="agreement",
        target_id=str(agreement_id),
    )
    return True


async def purge_agency_agreements(
    db: AsyncSession,
    store: DocumentStore,
    agency_id: UUID,
    *,
    now: datetime,
    years: int,
    cancelled_days: int,
) -> int:
    await set_db_scope(db, agency_id=agency_id)
    purged = 0
    for agreement_id in await _expired(
        db, agency_id, now=now, years=years, cancelled_days=cancelled_days
    ):
        if await _purge_one(db, store, agency_id, agreement_id):
            purged += 1
    return purged


async def purge_agreements(
    engine: AsyncEngine,
    store: DocumentStore,
    *,
    years: int,
    cancelled_days: int,
    now: datetime | None = None,
) -> int:
    """One transaction per agency; returns the number of agreements purged."""
    moment = now or datetime.now(UTC)
    async with AsyncSession(engine) as db:
        async with db.begin():
            agencies = list((await db.execute(text("SELECT agencies_for_maintenance()"))).scalars())
    total = 0
    for agency_id in agencies:
        async with AsyncSession(engine) as db:
            async with db.begin():
                purged = await purge_agency_agreements(
                    db, store, agency_id, now=moment, years=years, cancelled_days=cancelled_days
                )
        total += purged
        if purged:
            log.info("retention purged %d agreements for agency %s", purged, agency_id)
    return total
````

Diff for `backend/app/cli.py`:

````diff
diff --git a/backend/app/cli.py b/backend/app/cli.py
index c7b72e9..501be5b 100644
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -14,9 +14,11 @@ from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engin
 from app.access import repository as repo
 from app.access.service import identity_matches_email
 from app.access.slugs import unique_agency_slug
+from app.agreements.retention import purge_agreements
 from app.auth.idp import CognitoIdentityProvider, IdentityProvider
 from app.core.config import Settings, get_settings
 from app.core.db import set_db_scope
+from app.core.documents import DocumentStore, S3DocumentStore
 from app.marketplace.operators import (
     OperatorRefused,
     grant_operator,
@@ -119,7 +121,10 @@ APP_USER_COMMANDS = frozenset(
 
 
 async def _run(
-    args: argparse.Namespace, settings: Settings, idp: IdentityProvider | None = None
+    args: argparse.Namespace,
+    settings: Settings,
+    idp: IdentityProvider | None = None,
+    documents: DocumentStore | None = None,
 ) -> None:
     url = (
         settings.database_url
@@ -159,11 +164,20 @@ async def _run(
                     engine, retention_days=settings.application_retention_days
                 )
                 reports = await purge_reports(engine)
+                agreements = 0
+                if settings.documents_bucket:
+                    agreements = await purge_agreements(
+                        engine,
+                        documents or S3DocumentStore(settings),
+                        years=settings.agreement_retention_years,
+                        cancelled_days=settings.cancelled_agreement_retention_days,
+                    )
             print(
                 json.dumps(
                     {
                         "purged": purged,
                         "viewings_purged": viewings,
+                        "agreements_purged": agreements,
                         "report_ip_hashes_cleared": reports.ip_hashes_cleared,
                         "reports_deleted": reports.reports_deleted,
                     }
````

Diff for `backend/app/people/erasure.py`:

````diff
diff --git a/backend/app/people/erasure.py b/backend/app/people/erasure.py
index 0ca7e94..d4c15a0 100644
--- a/backend/app/people/erasure.py
+++ b/backend/app/people/erasure.py
@@ -14,6 +14,9 @@ Confirmation: the exact current name, or the email (case-insensitive) when the n
   invite_email -> ''. The draft then shows "Erased person" and cannot be activated until the
   row is replaced.
 - memberships in this agency: removed.
+Agreements are not touched (agreements spec section 8): signer records and every stored file
+stay until the agreement's retention ends, and the person page says until when. A person who is
+signing an agreement still in progress cannot be erased.
 After the commit the identity-provider user is disabled (retried); a final failure is audited
 as `person.erase.idp_disable` (denied) for `python -m app.cli retry-erasure-disable <user_id>`.
 """
@@ -28,9 +31,11 @@ from sqlalchemy.ext.asyncio import AsyncSession
 
 from app.access.models import Membership, User
 from app.access.service import audit
+from app.agreements.retention import kept_until
 from app.applications.models import Application, ApplicationCheck, ApplicationPerson
 from app.auth.deps import Ctx
 from app.auth.idp import IdentityProvider
+from app.core.config import Settings
 from app.core.db import set_db_scope
 from app.core.errors import BadRequest, Conflict, NotFound
 from app.people import repository as repo
@@ -47,6 +52,7 @@ BLOCKER_TEXT = {
     "active_tenancy": "they have an active tenancy",
     "open_application": "they have an open application",
     "open_viewing": "they have an open viewing",
+    "open_agreement": "they are signing a tenancy agreement that is still in progress",
     "other_agency": "they have access to another agency",
     "staff_member": "they are a member of agency staff",
     "already_erased": "their personal data has already been erased",
@@ -137,6 +143,8 @@ async def erase_blockers(ctx: Ctx, user: repo.UserRecord) -> list[str]:
         blockers.append("open_application")
     if await repo.has_open_viewing(ctx.db, user.id):
         blockers.append("open_viewing")
+    if await repo.has_open_agreement(ctx.db, user.id):
+        blockers.append("open_agreement")
     if await repo.has_other_agency_membership(ctx.db, user.id):
         blockers.append("other_agency")
     if await repo.is_staff_member(ctx.db, ctx.agency_id, user.id):
@@ -146,6 +154,30 @@ async def erase_blockers(ctx: Ctx, user: repo.UserRecord) -> list[str]:
     return blockers
 
 
+async def erase_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
+    """Why some of the person's data stays after erasure, in plain words (spec section 8)."""
+    dates = []
+    for k in await repo.kept_agreements(db, user_id):
+        until = kept_until(
+            status=k.status,
+            tenancy_status=k.tenancy_status,
+            ended_on=k.ended_on,
+            cancelled_at=k.cancelled_at,
+            years=settings.agreement_retention_years,
+            cancelled_days=settings.cancelled_agreement_retention_days,
+        )
+        if until is None:
+            return (
+                "A signed agreement must be kept until "
+                f"{settings.agreement_retention_years} years after the tenancy ends"
+            )
+        dates.append(until)
+    if not dates:
+        return None
+    last = max(dates)
+    return f"A signed agreement must be kept until {last.day} {last:%B %Y}"
+
+
 async def disable_identity(idp: IdentityProvider, sub: str) -> bool:
     """Disable the identity-provider user: one attempt plus retries. True on success."""
     for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
@@ -251,6 +283,7 @@ async def erase_person(
             "viewings_erased": len(viewings),
             "invites_erased": len(invites),
             "memberships_removed": len(removed),
+            "agreements_kept": len(await repo.kept_agreements(ctx.db, user_id)),
         },
     )
     await ctx.db.commit()
````

Diff for `backend/app/people/repository.py`:

````diff
diff --git a/backend/app/people/repository.py b/backend/app/people/repository.py
index 7633035..73297b7 100644
--- a/backend/app/people/repository.py
+++ b/backend/app/people/repository.py
@@ -3,13 +3,14 @@ only this agency's rows are seen; other agencies are reached only through the bo
 `person_other_agency_membership` function."""
 
 from dataclasses import dataclass
-from datetime import datetime
+from datetime import date, datetime
 from uuid import UUID
 
 from sqlalchemy import exists, func, or_, select, text
 from sqlalchemy.ext.asyncio import AsyncSession
 
 from app.access.models import Agency, Membership, Permission, Role, User, role_permissions
+from app.agreements.models import CLOSED_STATUSES, Agreement, AgreementSigner
 from app.applications.models import OPEN_APPLICATION_STATUSES, Application, ApplicationPerson
 from app.properties.address import property_address_expr
 from app.properties.models import Property, PropertyLandlord
@@ -133,6 +134,43 @@ async def has_open_viewing(db: AsyncSession, user_id: UUID) -> bool:
     return bool((await db.execute(stmt)).scalar_one())
 
 
+async def has_open_agreement(db: AsyncSession, user_id: UUID) -> bool:
+    """A current signer record on an agreement still in progress (scoped agency)."""
+    stmt = select(
+        exists().where(
+            AgreementSigner.user_id == user_id,
+            AgreementSigner.removed_at.is_(None),
+            AgreementSigner.agreement_id == Agreement.id,
+            Agreement.status.not_in(CLOSED_STATUSES),
+        )
+    )
+    return bool((await db.execute(stmt)).scalar_one())
+
+
+@dataclass(frozen=True)
+class KeptAgreement:
+    status: str
+    tenancy_status: str
+    ended_on: date | None
+    cancelled_at: datetime | None
+
+
+async def kept_agreements(db: AsyncSession, user_id: UUID) -> list[KeptAgreement]:
+    """Closed agreements the person signed (any signer record) whose files are still kept."""
+    stmt = (
+        select(Agreement.status, Tenancy.status, Tenancy.ended_on, Agreement.cancelled_at)
+        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
+        .where(
+            Agreement.files_purged_at.is_(None),
+            Agreement.status.in_(CLOSED_STATUSES),
+            Agreement.id.in_(
+                select(AgreementSigner.agreement_id).where(AgreementSigner.user_id == user_id)
+            ),
+        )
+    )
+    return [KeptAgreement(*r) for r in await db.execute(stmt)]
+
+
 async def has_other_agency_membership(db: AsyncSession, user_id: UUID) -> bool:
     stmt = text("SELECT person_other_agency_membership(:u)")
     return bool((await db.execute(stmt, {"u": user_id})).scalar_one())
````

Diff for `backend/app/people/router.py`:

````diff
diff --git a/backend/app/people/router.py b/backend/app/people/router.py
index 79ab2f7..bd3c45b 100644
--- a/backend/app/people/router.py
+++ b/backend/app/people/router.py
@@ -10,8 +10,10 @@ router = APIRouter(prefix="/api/v1/people", tags=["people"])
 
 
 @router.get("/{user_id}", response_model=PersonOut)
-async def get_person(user_id: UUID, ctx: Ctx = Depends(require("people.view"))) -> PersonOut:
-    return await service.get_person_detail(ctx, user_id)
+async def get_person(
+    user_id: UUID, request: Request, ctx: Ctx = Depends(require("people.view"))
+) -> PersonOut:
+    return await service.get_person_detail(ctx, user_id, request.app.state.settings)
 
 
 @router.post("/{user_id}/erase", response_model=PersonOut)
@@ -25,4 +27,4 @@ async def erase_person(
     await erasure.erase_person(
         ctx, request.app.state.idp, user_id=user_id, confirm_name=body.confirm_name
     )
-    return await service.get_person_detail(ctx, user_id)
+    return await service.get_person_detail(ctx, user_id, request.app.state.settings)
````

Diff for `backend/app/people/schemas.py`:

````diff
diff --git a/backend/app/people/schemas.py b/backend/app/people/schemas.py
index 30686ec..773a70f 100644
--- a/backend/app/people/schemas.py
+++ b/backend/app/people/schemas.py
@@ -10,6 +10,7 @@ EraseBlocker = Literal[
     "active_tenancy",
     "open_application",
     "open_viewing",
+    "open_agreement",
     "other_agency",
     "staff_member",
     "already_erased",
@@ -49,6 +50,9 @@ class PersonOut(BaseModel):
     erase_blockers: list[EraseBlocker]
     # What the erase dialog asks the admin to type: the name, or the email when it is blank.
     erase_confirm_with: Literal["full_name", "email"]
+    # Data that erasure keeps, in plain words, e.g. "A signed agreement must be kept until
+    # 1 March 2033" (agreements spec section 8). None when nothing is kept.
+    erase_notice: str | None
 
 
 class EraseIn(BaseModel):
````

Diff for `backend/app/people/service.py`:

````diff
diff --git a/backend/app/people/service.py b/backend/app/people/service.py
index 8f9ddc9..f5c2061 100644
--- a/backend/app/people/service.py
+++ b/backend/app/people/service.py
@@ -1,10 +1,11 @@
 from uuid import UUID
 
 from app.auth.deps import Ctx
+from app.core.config import Settings
 from app.core.display import display_email, display_name
 from app.core.errors import NotFound
 from app.people import repository as repo
-from app.people.erasure import erase_blockers, erase_confirm_with
+from app.people.erasure import erase_blockers, erase_confirm_with, erase_notice
 from app.people.schemas import (
     PersonApplicationOut,
     PersonMembershipOut,
@@ -13,7 +14,7 @@ from app.people.schemas import (
 )
 
 
-async def get_person_detail(ctx: Ctx, user_id: UUID) -> PersonOut:
+async def get_person_detail(ctx: Ctx, user_id: UUID, settings: Settings) -> PersonOut:
     if not await repo.is_known_to_agency(ctx.db, ctx.agency_id, user_id):
         raise NotFound("person not found")
     user = await repo.get_user_record(ctx.db, user_id)
@@ -42,4 +43,5 @@ async def get_person_detail(ctx: Ctx, user_id: UUID) -> PersonOut:
         can_erase=ctx.has("personal_data.erase") and not blockers,
         erase_blockers=blockers,
         erase_confirm_with=erase_confirm_with(user),
+        erase_notice=await erase_notice(ctx.db, user_id, settings),
     )
````

- [ ] **Step 4: Regenerate the client types**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)
```

Expected: `frontend/openapi.json`, `frontend/src/api/schema.d.ts` and `public-site/src/api/schema.d.ts` change (never edit them by hand).

- [ ] **Step 5: Run the tests and the gate**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled
```

Expected: the full backend suite passes with the coverage gate (85%). The regenerated files are part of this commit. The frontend type-check fails until F-1 updates its fixtures; that is expected between B-5 and F-1.

- [ ] **Step 6: Commit**

```bash
git add backend/app/agreements/retention.py backend/app/cli.py backend/app/people/erasure.py backend/app/people/repository.py backend/app/people/router.py backend/app/people/schemas.py backend/app/people/service.py backend/tests/integration/test_agreements_erasure_retention.py backend/tests/integration/test_marketplace_reports.py backend/tests/integration/test_people_api.py backend/tests/integration/test_retention.py frontend/openapi.json frontend/src/api/schema.d.ts public-site/src/api/schema.d.ts
git commit -m "feat(agreements): erasure keeps signed agreements, daily purge of agreement files, regenerated client types" --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```
