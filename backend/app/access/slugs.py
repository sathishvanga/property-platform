import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

SLUG_MAX = 40
SLUG_PATTERN = re.compile(r"[a-z0-9-]{3,40}")
_NON_SLUG = re.compile(r"[^a-z0-9]+")


def slug_base(name: str) -> str:
    """Lowercase, runs of anything outside [a-z0-9] become '-', trimmed to 40 characters."""
    base = _NON_SLUG.sub("-", name.lower()).strip("-")[:SLUG_MAX].strip("-")
    return base if len(base) >= 3 else (base + "-agency").strip("-")


def with_suffix(base: str, n: int) -> str:
    if n <= 1:
        return base
    suffix = f"-{n}"
    return base[: SLUG_MAX - len(suffix)].rstrip("-") + suffix


async def unique_agency_slug(session: AsyncSession, name: str) -> str:
    """First free slug for a new agency: base, base-2, base-3, ...

    Needs a session that can see every agency (the migrator's owner policy).
    """
    base = slug_base(name)
    taken = set(
        (
            await session.execute(
                text("SELECT slug FROM agencies WHERE slug = :b OR slug LIKE :p"),
                {"b": base, "p": base[: SLUG_MAX - 4] + "%"},
            )
        ).scalars()
    )
    n = 1
    while with_suffix(base, n) in taken:
        n += 1
    return with_suffix(base, n)
