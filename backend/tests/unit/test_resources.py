from collections.abc import Iterator
from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Select, column, select, table
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import resources
from app.access.resources import (
    filter_visible,
    register_resolver,
    require_resource,
    visible_ids,
)
from app.auth.deps import AuthState, Ctx
from app.core.errors import NotFound

things = table("things", column("id"), column("owner_id"))


def _ctx(*permissions: str) -> Ctx:
    return Ctx(
        user_id=uuid4(),
        agency_id=uuid4(),
        agency_name="A",
        agency_kind="agency",
        membership_id=uuid4(),
        role_key="x",
        permissions=frozenset(permissions),
        db=cast(AsyncSession, None),
        auth=cast(AuthState, None),
    )


class ThingResolver:
    def __init__(self) -> None:
        self.allowed: set[UUID] = set()

    def visible_ids(self, ctx: Ctx) -> Select[tuple[UUID]] | None:
        if ctx.has("things.manage"):
            return None
        return select(things.c.id).where(things.c.owner_id == ctx.user_id)

    async def can_see(self, ctx: Ctx, resource_id: UUID) -> bool:
        return ctx.has("things.manage") or resource_id in self.allowed


class OtherResolver(ThingResolver):
    pass


@pytest.fixture(autouse=True)
def empty_registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(resources, "_RESOLVERS", {})
    yield


def _sql(stmt: Select[tuple[object, ...]]) -> str:
    return str(stmt.compile(dialect=postgresql.dialect()))


def test_manager_sees_everything_and_query_is_unchanged() -> None:
    register_resolver("thing", ThingResolver())
    ctx = _ctx("things.manage")
    assert visible_ids(ctx, "thing") is None
    stmt = select(things.c.id)
    assert filter_visible(stmt, things.c.id, ctx, "thing") is stmt


def test_others_are_filtered_by_the_resolver_select() -> None:
    register_resolver("thing", ThingResolver())
    stmt = filter_visible(select(things.c.id), things.c.id, _ctx(), "thing")
    sql = _sql(stmt)
    assert "things.id IN (SELECT things.id" in sql and "things.owner_id =" in sql


async def test_require_resource_raises_not_found_when_hidden() -> None:
    resolver = ThingResolver()
    register_resolver("thing", resolver)
    visible, hidden = uuid4(), uuid4()
    resolver.allowed.add(visible)
    await require_resource(_ctx(), "thing", visible)
    with pytest.raises(NotFound) as exc:
        await require_resource(_ctx(), "thing", hidden)
    assert exc.value.status == 404 and exc.value.detail == "thing not found"


def test_unknown_kind_is_a_programming_error() -> None:
    with pytest.raises(LookupError):
        visible_ids(_ctx(), "nope")


def test_reregistering_same_class_replaces_but_other_class_is_refused() -> None:
    first, second = ThingResolver(), ThingResolver()
    register_resolver("thing", first)
    register_resolver("thing", second)
    assert resources._RESOLVERS["thing"] is second
    with pytest.raises(ValueError):
        register_resolver("thing", OtherResolver())
