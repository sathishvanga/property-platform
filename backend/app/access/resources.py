"""Per-record access: which rows of a kind the caller may see.

Each module registers one resolver per resource kind at app start-up (see `create_app`).
List endpoints filter with `filter_visible` / `visible_ids`; detail endpoints call
`require_resource`. Unknown ids and other people's ids both raise `NotFound` (404).
Row-level security still applies underneath: resolvers only narrow within the agency.
"""

from typing import TYPE_CHECKING, Any, Protocol, TypeVar
from uuid import UUID

from sqlalchemy import ColumnElement, Select
from sqlalchemy.orm import InstrumentedAttribute

from app.core.errors import NotFound

if TYPE_CHECKING:
    from app.auth.deps import Ctx

T = TypeVar("T", bound=tuple[Any, ...])


class ResourceResolver(Protocol):
    def visible_ids(self, ctx: "Ctx") -> Select[tuple[UUID]] | None:
        """A SELECT of visible ids, or None when every row in the agency is visible."""
        ...

    async def can_see(self, ctx: "Ctx", resource_id: UUID) -> bool: ...


_RESOLVERS: dict[str, ResourceResolver] = {}


def register_resolver(kind: str, resolver: ResourceResolver) -> None:
    """Register the resolver for `kind`. Re-registering the same resolver class (e.g. when
    `create_app` runs again in tests) replaces it; a different class is a programming error."""
    existing = _RESOLVERS.get(kind)
    if existing is not None and type(existing) is not type(resolver):
        raise ValueError(f"a different resolver is already registered for {kind!r}")
    _RESOLVERS[kind] = resolver


def _resolver(kind: str) -> ResourceResolver:
    try:
        return _RESOLVERS[kind]
    except KeyError:
        raise LookupError(f"no resolver registered for {kind!r}") from None


def visible_ids(ctx: "Ctx", kind: str) -> Select[tuple[UUID]] | None:
    return _resolver(kind).visible_ids(ctx)


def filter_visible(
    stmt: Select[T],
    column: ColumnElement[UUID] | InstrumentedAttribute[UUID],
    ctx: "Ctx",
    kind: str,
) -> Select[T]:
    """Restrict a list query to the rows of `kind` the caller may see."""
    ids = visible_ids(ctx, kind)
    return stmt if ids is None else stmt.where(column.in_(ids))


async def require_resource(ctx: "Ctx", kind: str, resource_id: UUID) -> None:
    if not await _resolver(kind).can_see(ctx, resource_id):
        raise NotFound(f"{kind} not found")
