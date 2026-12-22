"""Public "Report this listing" (spec 7.1): abuse controls, storage and retention."""

import argparse
import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import cli
from app.core.config import Settings
from app.main import create_app
from app.marketplace.reports import hash_ip, purge_reports
from tests.factories import (
    create_agency,
    create_listing,
    create_listing_photo,
    create_property,
    create_user,
    random_slug,
    sync_listing,
    take_down_row,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
URL = "/api/v1/public/marketplace/reports"


async def _live(engine: AsyncEngine) -> tuple[UUID, UUID, str]:
    agency = await create_agency(engine)
    slug = random_slug()
    listing = await create_listing(
        engine, agency, await create_property(engine, agency), status="published", slug=slug
    )
    await create_listing_photo(engine, agency, listing)
    await sync_listing(engine, agency, listing)
    return agency, listing, slug


async def _reports(engine: AsyncEngine, listing: UUID) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT * FROM listing_reports WHERE listing_id = :l ORDER BY created_at"),
            {"l": listing},
        )
        return [dict(r._mapping) for r in rows]


@pytest.fixture
async def from_ip(settings: Settings, cognito: FakeCognito) -> AsyncIterator[Any]:
    """Clients that each come from their own address."""
    app = create_app(settings, idp=FakeIdentityProvider(), http_transport=cognito.transport())
    async with LifespanManager(app) as m:
        clients: list[AsyncClient] = []

        def make(ip: str) -> AsyncClient:
            c = AsyncClient(transport=ASGITransport(app=m.app, client=(ip, 1)), base_url="http://t")
            clients.append(c)
            return c

        yield make
        for c in clients:
            await c.aclose()


async def test_a_report_is_stored_with_a_salted_ip_hash(
    from_ip: Any, migrator_engine: AsyncEngine, settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    _, listing, slug = await _live(migrator_engine)
    caplog.set_level(logging.DEBUG)
    r = await from_ip("198.51.100.7").post(
        URL,
        json={
            "slug": slug,
            "reason": "scam",
            "note": "Asked for a deposit by bank transfer before any viewing",
            "contact_email": "reporter@example.com",
            "website": "",
        },
    )
    assert r.status_code == 202, r.text
    assert r.json() == {"received": True}
    assert r.headers["cache-control"] == "no-store"
    (row,) = await _reports(migrator_engine, listing)
    assert (row["reason"], row["listing_slug"], row["contact_email"]) == (
        "scam",
        slug,
        "reporter@example.com",
    )
    assert row["ip_hash"] == hash_ip("198.51.100.7", settings.report_ip_salt)
    assert "198.51.100.7" not in row["ip_hash"]
    assert (row["resolved_at"], row["resolution"]) == (None, None)
    # Notes and emails never reach the logs.
    assert "bank transfer" not in caplog.text and "reporter@example.com" not in caplog.text


async def test_duplicates_and_the_honeypot_answer_alike_without_storing(
    from_ip: Any, migrator_engine: AsyncEngine
) -> None:
    _, listing, slug = await _live(migrator_engine)
    same = from_ip("198.51.100.8")
    first = await same.post(URL, json={"slug": slug, "reason": "misleading"})
    again = await same.post(URL, json={"slug": slug, "reason": "offensive", "note": "Twice"})
    bot = await from_ip("198.51.100.9").post(
        URL, json={"slug": slug, "reason": "other", "website": "http://spam.test"}
    )
    other = await from_ip("198.51.100.10").post(URL, json={"slug": slug, "reason": "already_let"})
    assert [r.status_code for r in (first, again, bot, other)] == [202, 202, 202, 202]
    assert first.json() == again.json() == bot.json() == other.json()
    assert [r["reason"] for r in await _reports(migrator_engine, listing)] == [
        "misleading",
        "already_let",
    ]
    # A day later the same address may report the listing again.
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE listing_reports SET created_at = created_at - interval '25 hours' "
                "WHERE listing_id = :l"
            ),
            {"l": listing},
        )
    await same.post(URL, json={"slug": slug, "reason": "scam"})
    assert len(await _reports(migrator_engine, listing)) == 3


async def test_hidden_closed_or_unknown_listings_cannot_be_reported(
    from_ip: Any, migrator_engine: AsyncEngine
) -> None:
    agency, listing, slug = await _live(migrator_engine)
    await take_down_row(migrator_engine, agency, listing, await create_user(migrator_engine))
    client = from_ip("198.51.100.11")
    for target in (slug, random_slug()):
        r = await client.post(URL, json={"slug": target, "reason": "scam"})
        assert r.status_code == 410, r.text
    assert await _reports(migrator_engine, listing) == []


@pytest.mark.parametrize(
    "body",
    [
        {"slug": "short", "reason": "scam"},
        {"slug": "abcdefABCDEF", "reason": "rude"},
        {"slug": "abcdefABCDEF", "reason": "scam", "note": "x" * 1001},
        {"slug": "abcdefABCDEF", "reason": "scam", "contact_email": "not-an-email"},
        {"slug": "abcdefABCDEF", "reason": "scam", "extra": "field"},
    ],
)
async def test_bad_reports_are_422(client: AsyncClient, body: dict[str, Any]) -> None:
    assert (await client.post(URL, json=body)).status_code == 422


@pytest.fixture
async def limited(settings: Settings, cognito: FakeCognito) -> AsyncIterator[AsyncClient]:
    s = settings.model_copy(update={"rate_limit_reports_per_hour": 5})
    app = create_app(s, idp=FakeIdentityProvider(), http_transport=cognito.transport())
    async with LifespanManager(app) as m:
        transport = ASGITransport(app=m.app, client=("10.9.7.6", 1234))
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


async def test_at_most_five_reports_an_hour_per_ip(
    limited: AsyncClient, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.core.ratelimit._now", lambda: 1_700_003_600.0)
    slugs = [(await _live(migrator_engine))[2] for _ in range(6)]
    codes = [
        (await limited.post(URL, json={"slug": s, "reason": "scam"})).status_code for s in slugs
    ]
    assert codes == [202, 202, 202, 202, 202, 429]
    r = await limited.post(URL, json={"slug": slugs[0], "reason": "scam"})
    assert r.headers["retry-after"] == "3600"
    assert r.json()["detail"] == "Too many reports, please try again later"


async def test_retention_clears_old_ip_hashes_and_deletes_old_resolved_reports(
    from_ip: Any, migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    _, listing, slug = await _live(migrator_engine)
    for n in range(4):
        await from_ip(f"198.51.100.{20 + n}").post(URL, json={"slug": slug, "reason": "scam"})
    rows = await _reports(migrator_engine, listing)
    ids = [r["id"] for r in rows]
    now = datetime.now(UTC)
    async with migrator_engine.begin() as conn:
        for report_id, created, resolved in (
            (ids[0], now - timedelta(days=29), None),  # recent: keeps its hash
            (ids[1], now - timedelta(days=31), None),  # hash cleared, report kept (open)
            (ids[2], now - timedelta(days=400), now - timedelta(days=300)),  # kept (< 12 months)
            (ids[3], now - timedelta(days=500), now - timedelta(days=370)),  # deleted
        ):
            await conn.execute(
                text(
                    "UPDATE listing_reports SET created_at = :c, resolved_at = :r, "
                    "resolution = CASE WHEN CAST(:r AS timestamptz) IS NULL THEN NULL "
                    "ELSE 'dismissed' END WHERE id = :i"
                ),
                {"c": created, "r": resolved, "i": report_id},
            )
    result = await purge_reports(app_engine, now=now)
    assert result.ip_hashes_cleared >= 3 and result.reports_deleted >= 1
    after = {r["id"]: r for r in await _reports(migrator_engine, listing)}
    assert set(after) == {ids[0], ids[1], ids[2]}
    assert after[ids[0]]["ip_hash"] is not None
    assert after[ids[1]]["ip_hash"] is None and after[ids[2]]["ip_hash"] is None
    again = await purge_reports(app_engine, now=now)
    assert (again.ip_hashes_cleared, again.reports_deleted) == (0, 0)


async def test_the_daily_purge_command_also_purges_reports(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    await cli._run(argparse.Namespace(command="purge-applications"), settings)
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {
        "purged",
        "viewings_purged",
        "agreements_purged",
        "conversations_purged",
        "unsent_attachments_purged",
        "notifications_deleted",
        "deliveries_deleted",
        "cases_purged",
        "complaints_purged",
        "staged_evidence_purged",
        "inspections_purged",
        "unused_inspection_files_purged",
        "tenancies_ended",
        "rent_charges_created",
        "rent_accounts_purged",
        "rent_deposits_purged",
        "rent_deductions_purged",
        "rent_reminders_sent",
        "rent_alerts",
        "rent_reminder_emails_failed",
        "tenancies_archived",
        "forwarding_addresses_blanked",
        "move_outs_purged",
        "renewal_reminders_sent",
        "renewal_reminder_emails_failed",
        "report_ip_hashes_cleared",
        "reports_deleted",
    }
