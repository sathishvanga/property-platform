from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.cases.retention import purge_cases
from tests.factories import audit_rows, create_deposit, create_evidence, create_tenancy
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.integration.test_conversations_api import _exec, _world
from tests.integration.test_evidence_api import PDF, confirm, stage
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def _attach(client: AsyncClient, w: dict[str, Any], ids: list[UUID]) -> Any:
    return await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/deposit/files",
        headers=w["staff"],
        json={"file_ids": [str(i) for i in ids]},
    )


async def test_certificates_are_uploaded_linked_and_opened_by_whoever_sees_the_deposit(
    app: FastAPI,
    client: AsyncClient,
    documents: FakeDocumentStore,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/deposit/files/presign"
    body = {"filename": "certificate.pdf", "size_bytes": 1000}
    r = await client.post(url, headers=w["staff"], json=body)
    assert (r.status_code, r.json()["detail"]) == (409, "Record the deposit first")

    deposit = await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    r = await client.post(url, headers=w["staff"], json=body)
    assert r.status_code == 200, r.text
    assert r.json()["max_bytes"] > 0
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await client.post(url, headers=h, json=body)).status_code == 403

    file_id = await stage(app, documents, w, w["staff_user"], PDF, subject_type="deposit")
    confirmed = await confirm(client, file_id, w["staff"])
    assert confirmed.status_code == 200, confirmed.text
    r = await _attach(client, w, [file_id])
    assert r.status_code == 200, r.text
    [f] = r.json()["files"]
    assert f["id"] == str(file_id) and f["content_type"] == "application/pdf"
    [row] = await audit_rows(migrator_engine, w["agency"], "rent.deposit_files")
    assert row["metadata"] == {"deposit_id": str(deposit), "files": 1}

    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE evidence_files SET scan_status = 'clean' WHERE id = :f",
        f=file_id,
    )
    for h in (w["staff"], w["tenant_h"], w["landlord_h"]):
        seen = (await client.get(f"/api/v1/tenancies/{w['tenancy']}/deposit", headers=h)).json()
        assert [x["id"] for x in seen["files"]] == [str(file_id)]
        r = await client.get(f"/api/v1/evidence/{file_id}/download", headers=h)
        assert r.status_code == 200, r.text
    r = await client.get(f"/api/v1/evidence/{file_id}/download", headers=w["other_tenant_h"])
    assert (r.status_code, r.json()["detail"]) == (404, "file not found")


async def test_file_limits_and_unusable_files(
    app: FastAPI,
    client: AsyncClient,
    documents: FakeDocumentStore,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    deposit = await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    six = [
        await create_evidence(
            migrator_engine,
            w["agency"],
            w["property"],
            w["staff_user"],
            subject_type="deposit",
            tenancy_id=w["tenancy"],
            content_type="application/pdf",
        )
        for _ in range(6)
    ]
    r = await _attach(client, w, six)
    assert r.json()["errors"][0]["msg"] == "You can add up to 5 files at a time"
    issue_file = await create_evidence(
        migrator_engine, w["agency"], w["property"], w["staff_user"], tenancy_id=w["tenancy"]
    )
    r = await _attach(client, w, [issue_file])
    assert r.json()["errors"][0]["msg"] == "One of the attached files cannot be used"
    assert (await _attach(client, w, six[:5])).status_code == 200
    for _ in range(5):
        await create_evidence(
            migrator_engine,
            w["agency"],
            w["property"],
            w["staff_user"],
            subject_type="deposit",
            tenancy_id=w["tenancy"],
            deposit_id=deposit,
            content_type="application/pdf",
        )
    r = await _attach(client, w, [six[5]])
    assert r.json()["errors"][0]["msg"] == "This deposit already has the maximum of 10 files"
    out = (await client.get(f"/api/v1/tenancies/{w['tenancy']}/deposit", headers=w["staff"])).json()
    assert len(out["files"]) == 10 and out["can_add_files"] is False


async def test_a_file_staged_for_one_tenancy_cannot_be_attached_to_another_on_the_same_property(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    earlier = await create_tenancy(
        migrator_engine,
        w["agency"],
        w["property"],
        status="ended",
        start_date=date(2020, 1, 1),
        end_date=date(2020, 12, 31),
    )
    await create_deposit(migrator_engine, w["agency"], earlier, w["staff_user"])
    mine = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        subject_type="deposit",
        tenancy_id=w["tenancy"],
        content_type="application/pdf",
    )
    r = await client.post(
        f"/api/v1/tenancies/{earlier}/deposit/files",
        headers=w["staff"],
        json={"file_ids": [str(mine)]},
    )
    assert r.status_code == 422, r.text
    assert r.json()["errors"][0]["msg"] == "One of the attached files cannot be used"
    assert (await _attach(client, w, [mine])).status_code == 200


async def test_the_staged_purge_never_deletes_a_linked_deposit_file(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    app_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    deposit = await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    old = datetime.now(UTC) - timedelta(days=2)
    linked = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        subject_type="deposit",
        tenancy_id=w["tenancy"],
        deposit_id=deposit,
        created_at=old,
    )
    staged = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        subject_type="deposit",
        tenancy_id=w["tenancy"],
        created_at=old,
    )
    store = FakeDocumentStore()
    await purge_cases(app_engine, store, issue_years=6, complaint_years=6)
    assert f"evidence/{w['agency']}/deposit/{staged}" in store.deleted
    assert f"evidence/{w['agency']}/deposit/{linked}" not in store.deleted
