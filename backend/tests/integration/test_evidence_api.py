import dataclasses
import hashlib
import json
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from PIL import Image
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.deps import Ctx
from app.cases.retention import purge_cases
from app.core.evidence_images import CleanedImage
from app.core.scanning import EICAR, GuardDutyTagScanner
from app.evidence import files
from app.evidence.files import incoming_key, stored_key
from tests.factories import (
    audit_rows,
    create_complaint,
    create_complaint_update,
    create_evidence,
    create_inspection,
    create_inspection_report,
    create_issue,
)
from tests.fakes import FakeDocumentStore, FakeIdentityProvider
from tests.image_factory import (
    has_gps,
    image_bytes,
    jpeg_with_capture_time,
    jpeg_with_gps_and_orientation,
)
from tests.integration.test_conversations_api import _exec, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
PDF = b"%PDF-1.7\n% a plumber's invoice\n"
UNREADABLE = "This photo could not be read. Try a different photo."
MISSING = "We could not find the uploaded file. Upload it again."


async def stage(
    app: FastAPI,
    documents: FakeDocumentStore,
    w: dict[str, Any],
    user: UUID,
    data: bytes,
    *,
    subject_type: str = "issue",
    filename: str = "../Leak under sink.jpg",
) -> UUID:
    """What a presign leaves behind (the record routes add presign in later tasks): the Redis
    binding and the browser's upload in `incoming/`."""
    file_id = uuid4()
    await app.state.redis.set(
        f"evidence-upload:{file_id}",
        json.dumps(
            {
                "agency_id": str(w["agency"]),
                "user_id": str(user),
                "subject_type": subject_type,
                "property_id": str(w["property"]),
                "tenancy_id": str(w["tenancy"]),
                "record_id": None,
                "filename": filename,
            }
        ),
        ex=3600,
    )
    documents.objects[incoming_key(w["agency"], file_id)] = data
    return file_id


async def confirm(client: AsyncClient, file_id: UUID, headers: dict[str, str]) -> Response:
    return await client.post(f"/api/v1/evidence/{file_id}/confirm", headers=headers)


async def _file_row(engine: AsyncEngine, agency: UUID, file_id: UUID) -> dict[str, Any]:
    async with engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(agency)}
        )
        row = (
            await conn.execute(
                text(
                    "SELECT object_key, thumb_key, sha256, size_bytes, content_type, width, "
                    "height, display_filename, issue_id, tenancy_id FROM evidence_files "
                    "WHERE id = :i"
                ),
                {"i": file_id},
            )
        ).one()
    return dict(row._mapping)


async def test_a_phone_photo_is_cleaned_hashed_and_stored_without_location(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    src = jpeg_with_gps_and_orientation(200, 100)
    file_id = await stage(app, documents, w, w["tenant"], src)
    r = await confirm(client, file_id, w["tenant_h"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out == {
        "id": str(file_id),
        "display_filename": "Leak under sink.jpg",
        "content_type": "image/jpeg",
        "size_bytes": out["size_bytes"],
        "width": 100,  # rotated by the orientation tag
        "height": 200,
        "scan_status": "clean",
        "has_thumbnail": True,
        "captured_at": None,  # kept for inspection photos only (spec 8b, D15)
        "created_at": out["created_at"],
    }
    row = await _file_row(migrator_engine, w["agency"], file_id)
    key = stored_key(w["agency"], "issue", file_id)
    assert row["object_key"] == key and row["thumb_key"] == f"{key}.thumb"
    stored = documents.objects[key]
    assert stored != src and not has_gps(stored) and b"TestCam" not in stored
    assert row["sha256"] == hashlib.sha256(stored).hexdigest()
    assert row["size_bytes"] == len(stored) == out["size_bytes"]
    assert row["tenancy_id"] == w["tenancy"] and row["issue_id"] is None  # staged
    assert documents.put_types[key] == "image/jpeg"
    assert documents.put_types[f"{key}.thumb"] == "image/webp"
    with Image.open(BytesIO(documents.objects[f"{key}.thumb"])) as thumb:
        assert thumb.format == "WEBP" and max(thumb.size) <= 400
    audits = await audit_rows(migrator_engine, w["agency"], "evidence.upload")
    assert [(a["target_type"], a["metadata"]) for a in audits] == [
        ("issue", {"file_id": str(file_id), "content_type": "image/jpeg"})
    ]
    assert "Leak" not in str(audits)


async def test_webp_becomes_jpeg_png_stays_png_and_pdfs_are_kept_as_uploaded(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    for data, name, content_type, thumb in (
        (image_bytes(60, 40, "WEBP"), "photo.webp", "image/jpeg", True),
        (image_bytes(60, 40, "PNG"), "plan.png", "image/png", True),
        (PDF, "invoice.pdf", "application/pdf", False),
    ):
        file_id = await stage(app, documents, w, w["staff_user"], data, filename=name)
        r = await confirm(client, file_id, w["staff"])
        assert r.status_code == 200, r.text
        assert r.json()["content_type"] == content_type
        assert r.json()["has_thumbnail"] is thumb
        stored = documents.objects[stored_key(w["agency"], "issue", file_id)]
        if content_type == "application/pdf":
            assert stored == PDF and r.json()["width"] is None
    big = await stage(app, documents, w, w["staff_user"], image_bytes(5000, 1000))
    r = await confirm(client, big, w["staff"])
    assert (r.json()["width"], r.json()["height"]) == (4096, 819)


async def test_confirm_refuses_spoofed_unreadable_oversized_and_other_peoples_uploads(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    spoofed = await stage(app, documents, w, w["tenant"], b"<html>not a photo</html>")
    r = await confirm(client, spoofed, w["tenant_h"])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Attach a photo (JPEG, PNG or WebP) or a PDF"
    # An unreadable photo stores nothing and keeps the upload, so a retry can still confirm.
    broken = await stage(app, documents, w, w["tenant"], image_bytes(400, 300)[:200])
    r = await confirm(client, broken, w["tenant_h"])
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == UNREADABLE
    assert stored_key(w["agency"], "issue", broken) not in documents.objects
    documents.objects[incoming_key(w["agency"], broken)] = image_bytes(40, 30)
    assert (await confirm(client, broken, w["tenant_h"])).status_code == 200
    monkeypatch.setattr(app.state.settings, "evidence_max_bytes", 10)
    large = await stage(app, documents, w, w["tenant"], PDF)
    r = await confirm(client, large, w["tenant_h"])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Each file must be 10 MB or smaller"
    monkeypatch.setattr(app.state.settings, "evidence_max_bytes", 10_485_760)
    # Bound to its uploader; once confirmed it cannot be confirmed again.
    mine = await stage(app, documents, w, w["tenant"], PDF)
    for headers in (w["staff"], w["other_tenant_h"]):
        r = await confirm(client, mine, headers)
        assert r.status_code == 422 and r.json()["errors"][0]["msg"] == MISSING
    assert (await confirm(client, mine, w["tenant_h"])).status_code == 200
    r = await confirm(client, mine, w["tenant_h"])
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == MISSING
    r = await confirm(client, uuid4(), w["tenant_h"])
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == MISSING


async def test_the_stored_file_is_the_file_that_was_checked(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second POST to the incoming key while the confirm runs, or after it, must not change
    what is stored: the bytes read, sniffed and hashed are the bytes written."""
    w = await _world(issuer, idp, migrator_engine)
    read = documents.get

    async def get_then_replace(key: str, *, max_bytes: int) -> bytes:
        data = await read(key, max_bytes=max_bytes)
        if key.startswith("incoming/"):
            documents.objects[key] = b"MZ\x90\x00 a different file"
        return data

    monkeypatch.setattr(documents, "get", get_then_replace)
    file_id = await stage(app, documents, w, w["tenant"], PDF)
    assert (await confirm(client, file_id, w["tenant_h"])).status_code == 200
    key = stored_key(w["agency"], "issue", file_id)
    assert documents.objects[key] == PDF
    monkeypatch.setattr(documents, "get", read)
    documents.objects[incoming_key(w["agency"], file_id)] = image_bytes(10, 10, "PNG")
    assert (await confirm(client, file_id, w["tenant_h"])).status_code == 422
    assert documents.objects[key] == PDF
    row = await _file_row(migrator_engine, w["agency"], file_id)
    assert (row["sha256"], row["content_type"]) == (
        hashlib.sha256(PDF).hexdigest(),
        "application/pdf",
    )


async def test_issue_files_open_for_whoever_sees_the_issue_once_clean(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    issue = await create_issue(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    photo = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["tenant"],
        tenancy_id=w["tenancy"],
        issue_id=issue,
    )
    key = stored_key(w["agency"], "issue", photo)
    for headers in (w["tenant_h"], w["landlord_h"], w["staff"]):
        r = await client.get(f"/api/v1/evidence/{photo}/download", headers=headers)
        assert r.status_code == 200, r.text
        assert r.json() == {
            "url": f"https://documents.test/get/{key}?expires=300",
            "expires_in": 300,
        }
    assert documents.gets[-1] == (key, "leak.jpg", "image/jpeg", 300)
    r = await client.get(f"/api/v1/evidence/{photo}/thumbnail", headers=w["tenant_h"])
    assert r.status_code == 200
    assert documents.gets[-1] == (f"{key}.thumb", "leak.webp", "image/webp", 300)
    assert documents.inline_gets == [f"{key}.thumb"]
    r = await client.get(f"/api/v1/evidence/{photo}/download", headers=w["other_tenant_h"])
    assert r.status_code == 404 and r.json()["detail"] == "file not found"
    # Each original download is audited; thumbnails are not.
    audits = await audit_rows(migrator_engine, w["agency"], "evidence.download")
    assert [(a["target_type"], a["target_id"], a["metadata"]) for a in audits] == [
        ("issue", str(issue), {"file_id": str(photo), "content_type": "image/jpeg"})
    ] * 3
    pdf = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["tenant"],
        issue_id=issue,
        content_type="application/pdf",
        display_filename="quote.pdf",
    )
    assert (
        await client.get(f"/api/v1/evidence/{pdf}/thumbnail", headers=w["staff"])
    ).status_code == 404
    # Staged files exist only for their uploader.
    staged = await create_evidence(migrator_engine, w["agency"], w["property"], w["tenant"])
    assert (
        await client.get(f"/api/v1/evidence/{staged}/download", headers=w["staff"])
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/evidence/{staged}/download", headers=w["tenant_h"])
    ).status_code == 200


async def test_pending_infected_and_purged_files_are_never_served(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    infected = await stage(app, documents, w, w["tenant"], PDF + EICAR)
    r = await confirm(client, infected, w["tenant_h"])
    assert r.json()["scan_status"] == "infected"
    for path in ("download", "thumbnail"):
        r = await client.get(f"/api/v1/evidence/{infected}/{path}", headers=w["tenant_h"])
        assert r.status_code == 410 and r.json()["detail"] == "This file could not be accepted"
    app.state.scanner = GuardDutyTagScanner()
    pending = await stage(app, documents, w, w["tenant"], image_bytes(30, 30))
    assert (await confirm(client, pending, w["tenant_h"])).json()["scan_status"] == "pending"
    for path in ("download", "thumbnail"):
        r = await client.get(f"/api/v1/evidence/{pending}/{path}", headers=w["tenant_h"])
        assert r.status_code == 409
        assert r.json()["detail"] == "This file is still being checked. Try again in a minute."
    documents.object_tags[stored_key(w["agency"], "issue", pending)] = {
        "GuardDutyMalwareScanStatus": "NO_THREATS_FOUND"
    }
    r = await client.get(f"/api/v1/evidence/{pending}/thumbnail", headers=w["tenant_h"])
    assert r.status_code == 200
    await _exec(
        migrator_engine,
        w["agency"],
        "UPDATE evidence_files SET purged_at = now(), display_filename = '' WHERE id = :i",
        i=pending,
    )
    r = await client.get(f"/api/v1/evidence/{pending}/download", headers=w["tenant_h"])
    assert r.status_code == 410
    assert r.json()["detail"] == "This file was removed under the retention policy"


async def test_complaint_files_follow_the_visibility_level(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """The complainant opens shared files, never internal ones; landlords see a summary only,
    so no complaint file at all (spec D14, D15)."""
    w = await _world(issuer, idp, migrator_engine)
    complaint = await create_complaint(
        migrator_engine, w["agency"], w["property"], w["tenancy"], w["tenant"]
    )
    note = await create_complaint_update(
        migrator_engine, w["agency"], complaint, w["staff_user"], kind="internal_note"
    )
    response = await create_complaint_update(
        migrator_engine, w["agency"], complaint, w["staff_user"]
    )
    files = {}
    for name, update in (("internal", note), ("shared", response)):
        files[name] = await create_evidence(
            migrator_engine,
            w["agency"],
            w["property"],
            w["staff_user"],
            subject_type="complaint",
            complaint_id=complaint,
            complaint_update_id=update,
        )

    async def status(file_id: UUID, headers: dict[str, str]) -> int:
        return (
            await client.get(f"/api/v1/evidence/{file_id}/download", headers=headers)
        ).status_code

    assert await status(files["shared"], w["tenant_h"]) == 200
    assert await status(files["internal"], w["tenant_h"]) == 404
    assert await status(files["shared"], w["landlord_h"]) == 404
    assert await status(files["internal"], w["staff"]) == 200
    # A complainant removed from the tenancy loses access at once.
    await _exec(
        migrator_engine,
        w["agency"],
        "DELETE FROM tenancy_tenants WHERE tenancy_id = :t",
        t=w["tenancy"],
    )
    assert await status(files["shared"], w["tenant_h"]) == 404


async def test_a_cleaned_photo_that_grows_past_the_limit_is_refused_before_anything_is_stored(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Re-encoding can make a file bigger (a palette PNG). The 422 comes while the binding is
    still there, with nothing stored and no row, so a retry is possible."""
    w = await _world(issuer, idp, migrator_engine)
    file_id = await stage(app, documents, w, w["tenant"], image_bytes(40, 30, "PNG"))
    real = files.clean_evidence_image
    source = documents.objects[incoming_key(w["agency"], file_id)]
    limit = len(source) + 10  # the incoming object is within the bound ...

    def grown(data: bytes, source_type: str, *, max_edge: int) -> CleanedImage:
        out = real(data, source_type, max_edge=max_edge)  # ... only the cleaned output is over it
        return dataclasses.replace(out, data=out.data + b"\0" * limit)

    monkeypatch.setattr(files, "clean_evidence_image", grown)
    monkeypatch.setattr(app.state.settings, "evidence_max_bytes", limit)
    r = await confirm(client, file_id, w["tenant_h"])
    assert r.status_code == 422
    assert r.json()["errors"][0]["msg"] == "Each file must be 10 MB or smaller"
    assert await app.state.redis.get(f"evidence-upload:{file_id}") is not None
    assert stored_key(w["agency"], "issue", file_id) not in documents.objects
    assert f"{stored_key(w['agency'], 'issue', file_id)}.thumb" not in documents.objects
    async with migrator_engine.connect() as conn:
        count = (
            await conn.execute(
                text("SELECT count(*) FROM evidence_files WHERE id = :i"), {"i": file_id}
            )
        ).scalar_one()
    assert count == 0


async def test_a_file_needs_the_view_permission_of_its_own_subject(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Holding one view permission opens only that subject's files (the route accepts either)."""
    w = await _world(issuer, idp, migrator_engine)
    issue = await create_issue(
        migrator_engine, w["agency"], w["property"], w["tenant"], tenancy_id=w["tenancy"]
    )
    issue_file = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["tenant"],
        tenancy_id=w["tenancy"],
        issue_id=issue,
    )
    complaint = await create_complaint(
        migrator_engine, w["agency"], w["property"], w["tenancy"], w["tenant"]
    )
    response = await create_complaint_update(
        migrator_engine, w["agency"], complaint, w["staff_user"]
    )
    complaint_file = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        subject_type="complaint",
        complaint_id=complaint,
        complaint_update_id=response,
    )

    async def status(file_id: UUID, kind: str) -> int:
        return (
            await client.get(f"/api/v1/evidence/{file_id}/{kind}", headers=w["staff"])
        ).status_code

    for kind in ("download", "thumbnail"):
        assert await status(issue_file, kind) == 200
    assert await status(complaint_file, "download") == 200
    original = Ctx.has
    monkeypatch.setattr(Ctx, "has", lambda self, p: p != "issues.view" and original(self, p))
    for kind in ("download", "thumbnail"):
        assert await status(issue_file, kind) == 404
    assert await status(complaint_file, "download") == 200
    monkeypatch.setattr(Ctx, "has", lambda self, p: p != "complaints.view" and original(self, p))
    assert await status(issue_file, "download") == 200
    assert await status(complaint_file, "download") == 404


# ---- Inspections (spec 8b, section 8) ----


async def test_an_inspection_photo_keeps_its_device_time_and_an_issue_photo_does_not(
    app: FastAPI,
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    documents: FakeDocumentStore,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    src = jpeg_with_capture_time("2026:12:01 09:30:00", "+01:00")
    photo = await stage(
        app, documents, w, w["staff_user"], src, subject_type="inspection", filename="hall.jpg"
    )
    r = await confirm(client, photo, w["staff"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["captured_at"] == "2026-12-01T08:30:00Z"
    assert datetime.fromisoformat(out["created_at"]) > datetime.now(UTC) - timedelta(minutes=5)
    stored = documents.objects[stored_key(w["agency"], "inspection", photo)]
    assert not has_gps(stored) and b"TestCam" not in stored and b"2026:12:01" not in stored
    async with migrator_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(w["agency"])}
        )
        captured = (
            await conn.execute(
                text("SELECT captured_at FROM evidence_files WHERE id = :f"), {"f": photo}
            )
        ).scalar_one()
    assert captured == datetime(2026, 12, 1, 8, 30, tzinfo=UTC)
    issue_photo = await stage(app, documents, w, w["tenant"], src)
    r = await confirm(client, issue_photo, w["tenant_h"])
    assert r.status_code == 200 and r.json()["captured_at"] is None


async def test_inspection_files_follow_the_report_visibility(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """The managing side opens every file (the draft included); landlords the files of
    published versions; tenants the files of versions shared with them (spec 8b, 8)."""
    w = await _world(issuer, idp, migrator_engine)
    agency, prop = w["agency"], w["property"]
    inspection = await create_inspection(
        migrator_engine, agency, prop, w["staff_user"], tenancy_id=w["tenancy"], status="completed"
    )

    async def photo() -> UUID:
        return await create_evidence(
            migrator_engine,
            agency,
            prop,
            w["staff_user"],
            subject_type="inspection",
            inspection_id=inspection,
        )

    draft_only, published, shared = await photo(), await photo(), await photo()
    await create_inspection_report(
        migrator_engine, agency, inspection, w["staff_user"], file_ids=[published]
    )
    await create_inspection_report(
        migrator_engine,
        agency,
        inspection,
        w["staff_user"],
        version_no=2,
        file_ids=[published, shared],
        shared=True,
    )

    async def status(file_id: UUID, headers: dict[str, str], kind: str = "download") -> int:
        return (await client.get(f"/api/v1/evidence/{file_id}/{kind}", headers=headers)).status_code

    expected = {
        "staff": {draft_only: 200, published: 200, shared: 200},
        "landlord_h": {draft_only: 404, published: 200, shared: 200},
        "tenant_h": {draft_only: 404, published: 200, shared: 200},
        "other_tenant_h": {draft_only: 404, published: 404, shared: 404},
    }
    # v2 is shared and holds `published` as well, so the tenant sees both of its files.
    for who, files_ in expected.items():
        for file_id, code in files_.items():
            for kind in ("download", "thumbnail"):
                assert await status(file_id, w[who], kind) == code, (who, kind)
    # A file only in an unshared version stays closed to the tenant.
    unshared = await photo()
    await create_inspection_report(
        migrator_engine,
        agency,
        inspection,
        w["staff_user"],
        version_no=3,
        file_ids=[unshared],
    )
    assert await status(unshared, w["landlord_h"]) == 200
    assert await status(unshared, w["tenant_h"]) == 404
    audits = await audit_rows(migrator_engine, agency, "evidence.download")
    assert {(a["target_type"], a["target_id"]) for a in audits} == {("inspection", str(inspection))}


async def test_inspection_files_need_the_inspection_view_permission(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    inspection = await create_inspection(
        migrator_engine, w["agency"], w["property"], w["staff_user"]
    )
    photo = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        subject_type="inspection",
        inspection_id=inspection,
    )
    url = f"/api/v1/evidence/{photo}/download"
    assert (await client.get(url, headers=w["staff"])).status_code == 200
    original = Ctx.has
    monkeypatch.setattr(Ctx, "has", lambda self, p: p != "inspections.view" and original(self, p))
    r = await client.get(url, headers=w["staff"])
    assert r.status_code == 404 and r.json()["detail"] == "file not found"


async def test_the_staged_purge_never_touches_a_linked_inspection_photo(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    app_engine: AsyncEngine,
    migrator_engine: AsyncEngine,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    inspection = await create_inspection(
        migrator_engine, w["agency"], w["property"], w["staff_user"]
    )
    old = datetime.now(UTC) - timedelta(days=3)
    linked = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        subject_type="inspection",
        inspection_id=inspection,
        created_at=old,
    )
    staged = await create_evidence(
        migrator_engine,
        w["agency"],
        w["property"],
        w["staff_user"],
        subject_type="inspection",
        created_at=old,
    )
    store = FakeDocumentStore()
    await purge_cases(app_engine, store, issue_years=6, complaint_years=6)
    async with migrator_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, false)"), {"a": str(w["agency"])}
        )
        purged = dict(
            (
                await conn.execute(
                    text(
                        "SELECT id, purged_at IS NOT NULL FROM evidence_files "
                        "WHERE id IN (:l, :s)"
                    ),
                    {"l": linked, "s": staged},
                )
            ).all()
        )
    assert purged == {linked: False, staged: True}
