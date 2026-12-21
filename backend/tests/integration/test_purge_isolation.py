"""One agency's failure must not stop the daily purge for the others (final review, item 1)."""

import asyncio
import json
import sys
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app import cli
from app.agreements import retention as agreement_retention
from app.cases import retention as case_retention
from app.cases.retention import CasePurge
from app.core.config import Settings
from app.messages import retention as message_retention
from app.messages.retention import MessagePurge, purge_messages
from app.people import retention as people_retention
from tests.factories import (
    create_agency,
    create_conversation,
    create_membership,
    create_message,
    create_property,
    create_tenancy,
    create_user,
)
from tests.fakes import FakeDocumentStore
from tests.integration.test_messages_erasure_retention import _one

pytestmark = pytest.mark.integration
SECRET = "tenant@example.com SELECT body FROM messages"


async def _three_agencies(engine: AsyncEngine) -> list[UUID]:
    """Three agencies in the order the purge visits them (agencies_for_maintenance sorts by id)."""
    return sorted([await create_agency(engine) for _ in range(3)])


async def test_cli_purge_keeps_going_after_one_agency_fails_in_every_loop(
    migrator_engine: AsyncEngine,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    root_logging: None,
) -> None:
    first, middle, last = await _three_agencies(migrator_engine)
    seen: dict[str, list[UUID]] = {
        "applications": [],
        "viewings": [],
        "agreements": [],
        "messages": [],
        "cases": [],
    }

    def visit(job: str, agency_id: UUID) -> int:
        seen[job].append(agency_id)
        if agency_id == middle:
            raise RuntimeError(SECRET)
        return 1 if agency_id == last else 0

    async def applications(_db: AsyncSession, agency_id: UUID, **_k: Any) -> int:
        return visit("applications", agency_id)

    async def viewings(_db: AsyncSession, agency_id: UUID, **_k: Any) -> int:
        return visit("viewings", agency_id)

    async def agreements(_db: AsyncSession, _store: Any, agency_id: UUID, **_k: Any) -> int:
        return visit("agreements", agency_id)

    async def messages(_db: AsyncSession, _store: Any, agency_id: UUID, **_k: Any) -> MessagePurge:
        return MessagePurge(conversations=visit("messages", agency_id))

    async def cases(_db: AsyncSession, _store: Any, agency_id: UUID, **_k: Any) -> CasePurge:
        return CasePurge(issues=visit("cases", agency_id))

    monkeypatch.setattr(people_retention, "purge_agency", applications)
    monkeypatch.setattr(people_retention, "purge_agency_viewings", viewings)
    monkeypatch.setattr(agreement_retention, "purge_agency_agreements", agreements)
    monkeypatch.setattr(message_retention, "purge_agency_messages", messages)
    monkeypatch.setattr(case_retention, "purge_agency_cases", cases)
    monkeypatch.setattr(cli, "S3DocumentStore", lambda _s: FakeDocumentStore())
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(sys, "argv", ["app.cli", "purge-applications"])

    with pytest.raises(SystemExit) as exc:
        await asyncio.to_thread(cli.main)

    for job, agencies in seen.items():
        assert first in agencies and middle in agencies and last in agencies, job
        assert agencies.index(last) > agencies.index(middle), job
    out = capsys.readouterr()
    counters = json.loads(out.out)
    assert counters["purged"] >= 1 and counters["viewings_purged"] >= 1
    assert counters["agreements_purged"] >= 1 and counters["conversations_purged"] >= 1
    assert counters["cases_purged"] >= 1
    assert exc.value.code == 1
    assert "purge incomplete" in out.err
    # The command logs JSON lines to stderr (its counters stay alone on stdout).
    logged = [json.loads(line) for line in out.err.splitlines() if line.startswith("{")]
    failures = [r for r in logged if r.get("agency_id")]
    assert {r["job"] for r in failures} == set(seen)
    assert {r["agency_id"] for r in failures} == {str(middle)}
    assert {r["error_type"] for r in failures} == {"RuntimeError"}
    assert all(r["level"] == "ERROR" for r in failures)
    assert "tenant@example.com" not in out.err and "SELECT" not in out.err


async def _stale_conversation(engine: AsyncEngine, agency: UUID) -> UUID:
    prop = await create_property(engine, agency)
    author = await create_user(engine, sub=f"sub-{uuid4()}")
    await create_membership(engine, agency, author, "agency_staff")
    tenancy = await create_tenancy(
        engine, agency, prop, status="ended", start_date=date.today() - timedelta(days=7 * 366)
    )
    conversation = await create_conversation(engine, agency, prop, author, tenancy_id=tenancy)
    await create_message(engine, agency, conversation, author, body="Old news")
    return conversation


async def test_a_failing_agency_is_rolled_back_and_the_next_one_is_still_purged(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    agencies = await _three_agencies(migrator_engine)
    conversations = {a: await _stale_conversation(migrator_engine, a) for a in agencies}
    middle = agencies[1]
    real = message_retention.purge_agency_messages

    async def fails_after_writing(
        db: AsyncSession, store: Any, agency_id: UUID, **kw: Any
    ) -> MessagePurge:
        result = await real(db, store, agency_id, **kw)
        if agency_id == middle:
            raise RuntimeError(SECRET)  # after the blanking: it must be rolled back
        return result

    monkeypatch.setattr(message_retention, "purge_agency_messages", fails_after_writing)
    with pytest.raises(Exception) as exc:
        await purge_messages(
            app_engine, FakeDocumentStore(), years=6, cancelled_days=180, notification_days=365
        )

    purged = {}
    for agency, conversation in conversations.items():
        rows = await _one(
            migrator_engine,
            agency,
            "SELECT purged_at IS NOT NULL, subject FROM conversations WHERE id = :c",
            c=conversation,
        )
        purged[agency] = rows[0][0]
    assert purged == {agencies[0]: True, middle: False, agencies[2]: True}
    assert type(exc.value).__name__ == "PurgeIncomplete"
    assert exc.value.failed == [middle]  # type: ignore[attr-defined]
    assert exc.value.partial.conversations >= 2  # type: ignore[attr-defined]
    assert "tenant@example.com" not in str(exc.value)
