# Public Marketplace Part 01: Backend Data Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The data layer of the public marketplace: migration `0013` with every new table, the public copy of published listings kept in step in the same transaction as every change that affects it, the `rebuild-marketplace` and `import-postcodes` commands, and the optional listing deposit with the England cap.

**Architecture:** `app/marketplace/` is a new module. `rules.py` holds the pure rules (postcode district and sector, monthly rent, deposit cap). `sync.py` recomputes one `marketplace_listings` row from the source tables under the caller's row-level security scope, and is called from the listing, property and workspace services; `rebuild_marketplace` runs it for every agency. `postcodes.py` loads an ONSPD extract into `postcodes` and `postcode_sectors` and then rebuilds the copy. The deposit is a nullable `listings.deposit_pence` checked by `check_deposit` in the listing service.

**Tech Stack:** Python 3.12, uv, FastAPI, SQLAlchemy 2 async + asyncpg, Alembic, Pydantic v2; pytest, testcontainers. The React app only gets its regenerated types and two fixture fields.

**Spec:** `docs/superpowers/specs/2026-12-16-public-marketplace-design.md`, sections 3 (items 1, 2, 5), 5.1 to 5.4, 10 (deposit row), 11 (backend data items). Overview, contracts and plan-writer notes: `docs/superpowers/plans/2026-12-16-marketplace-00-overview.md`.

## Global Constraints

Everything in the overview's "Global Constraints" applies. In addition, for this part:

- Migration file `backend/migrations/versions/0013_public_marketplace.py`, revision `"0013"`, down_revision `"0012"`, one statement per `op.execute` (asyncpg); the downgrade removes everything it adds.
- The copy holds public fields only (spec 5.1); its column set is pinned by `MARKETPLACE_COLUMNS` in `tests/integration/test_marketplace_schema.py`.
- `sync_marketplace_listing` never commits; the caller's transaction includes it, so a sync failure rolls the triggering change back (spec 5.2).
- Deposit message, verbatim: `The deposit cannot be more than {n} weeks' rent (£{cap}) for a property in England.`

## Plan-writer notes

The overview's notes 6, 7, 10 to 13 and 15 apply to this part. Specific to it:

1. **All of 0013 lands in D-1**, including the moderation, report and operator tables and the `published_listing_agency` change, so there is one migration for the sub-project. Their behaviour is built in part 02; D-1 only proves the schema, the grants, the role trigger and the function.
2. **Test factories bypass the API**, so a factory-made published listing is not in the copy until `sync_listing` (a new factory) is called. Sync tests go through the API wherever a trigger is an API route, so they prove the real wiring.
3. **Postcode test data.** Tests use outward codes starting with `Q` (no real UK postcode area does), unique within the run (`new_sector()`), so they never collide in the shared database. The ONSPD-shaped fixture under `backend/tests/fixtures/` covers live England, Wales and Scotland rows, a terminated row, Northern Ireland, the Channel Islands and a row without a grid reference. `import-postcodes` replaces both tables, which is safe because every other test inserts its own sectors when it starts.

## File Structure

| File | Responsibility | Task |
|---|---|---|
| `backend/migrations/versions/0013_public_marketplace.py` (create) | Every table, grant, role, trigger and function change of 5a | D-1 |
| `backend/app/marketplace/__init__.py`, `models.py` (create) | ORM models for the new tables | D-1 |
| `backend/app/models_registry.py` (modify) | Registers the marketplace models | D-1 |
| `backend/tests/integration/test_marketplace_schema.py` (create) | Public-only columns, no RLS, grants, deposit check, operator role trigger, `published_listing_agency`, downgrade and upgrade | D-1 |
| `backend/tests/integration/test_access_schema.py`, `test_reference_data.py` (modify) | The new role and its permissions | D-1 |
| `backend/app/marketplace/rules.py` (create) | District, sector, monthly rent, England deposit cap and message | D-2 |
| `backend/app/listings/models.py`, `schemas.py`, `repository.py`, `service.py` (modify) | `deposit_pence` in, out and checked; public payload shows it | D-2 (service also D-3) |
| `backend/tests/unit/test_marketplace_rules.py`, `backend/tests/integration/test_listing_deposit.py` (create) | Rules and the deposit through the API | D-2 |
| `backend/tests/integration/test_public_listings_api.py` (modify) | Public payload field set gains `deposit_pence` | D-2 |
| `frontend/openapi.json`, `frontend/src/api/schema.d.ts` (regenerate), `frontend/src/test/fixtures.ts` (modify) | New fields typed; fixtures complete | D-2 |
| `backend/app/marketplace/sync.py` (create) | Sync, property and agency sync, rebuild | D-3 |
| `backend/app/properties/service.py`, `backend/app/workspaces/service.py` (modify) | Property and public-label triggers | D-3 |
| `backend/tests/factories.py` (modify) | `new_sector`, `postcode_in`, `create_postcode_sector`, `sync_listing`, `marketplace_row` | D-3 |
| `backend/tests/integration/test_marketplace_sync.py` (create) | The copy after every trigger, rollback, scope safety, rebuild | D-3 |
| `backend/app/marketplace/postcodes.py` (create) | ONSPD import | D-4 |
| `backend/app/cli.py` (modify) | `rebuild-marketplace`, `import-postcodes` | D-4 |
| `backend/tests/fixtures/onspd_sample.csv`, `onspd_names.csv` (create) | Small ONSPD-shaped fixture | D-4 |
| `backend/tests/integration/test_postcode_import.py` (create) | Import, replace, reposition, refusal, CLI roles | D-4 |

## Task graph

| ID | Task | Depends on |
|---|---|---|
| D-1 | Migration 0013 and the marketplace models | - |
| D-2 | Listing deposit with the England cap | D-1 |
| D-3 | `sync_marketplace_listing` and every trigger | D-2 |
| D-4 | `rebuild-marketplace` and `import-postcodes` | D-3 |
| D-5 | Part 01 verification | D-4 |

---

### Task D-1: Migration 0013 and the marketplace models

**Depends on:** nothing (branch `public-marketplace` at `main`).

**Files:**
- Create: `backend/app/marketplace/__init__.py`, `backend/app/marketplace/models.py`, `backend/migrations/versions/0013_public_marketplace.py`, `backend/tests/integration/test_marketplace_schema.py`
- Modify: `backend/app/models_registry.py`, `backend/tests/integration/test_access_schema.py`, `backend/tests/integration/test_reference_data.py`

**Interfaces:**
- Consumes: migrations 0001 to 0012; `app.access.models.Base`; factories `create_agency`, `create_property`, `create_listing`, `create_user`, `random_slug`.
- Produces: the database objects in the overview's "Database" contract; ORM classes `PostcodeSector`, `Postcode`, `MarketplaceListing`, `ListingModeration`, `ListingReport`, `PlatformOperator` and the constant `REPORT_REASONS` in `app.marketplace.models`.

What this task proves: the copy has exactly the public columns of spec 5.1 and no private one; the six new tables have no row-level security and the runtime role can read them but not write the reference tables; a negative deposit is refused; the operator role holds exactly its three permissions and can never be a membership; a listing with an open take-down no longer resolves through `published_listing_agency` and resolves again once restored; the downgrade removes all of 0013 and the upgrade restores it.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_access_schema.py` (change):
```diff
diff --git a/backend/tests/integration/test_access_schema.py b/backend/tests/integration/test_access_schema.py
index 2897698..4e9f1b2 100644
--- a/backend/tests/integration/test_access_schema.py
+++ b/backend/tests/integration/test_access_schema.py
@@ -44,6 +44,7 @@ async def test_roles_and_permissions_seeded(migrator_engine: AsyncEngine) -> Non
         "tenant",
         "applicant",
         "owner_landlord",
+        "platform_operator",  # migration 0013: held through platform_operators only
     ]
     assert set(admin_perms) >= {
         "audit.view",
```

`backend/tests/integration/test_marketplace_schema.py` (new file):
```python
"""Migration 0013: the public copy, postcode reference data, moderation, reports, operators."""

import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import (
    create_agency,
    create_listing,
    create_property,
    create_user,
    random_slug,
)

pytestmark = pytest.mark.integration
BACKEND = Path(__file__).resolve().parents[2]

# Spec 5.1, exactly. A new column must be added here on purpose, after checking it is public.
MARKETPLACE_COLUMNS = {
    "listing_id",
    "slug",
    "agency_id",
    "headline",
    "description",
    "area_label",
    "postcode_district",
    "postcode_sector",
    "sector_lat",
    "sector_lng",
    "town",
    "property_type",
    "bedrooms",
    "bathrooms",
    "furnishing",
    "rent_pence",
    "rent_frequency",
    "rent_pcm_pence",
    "deposit_pence",
    "available_from",
    "accepting_applications",
    "published_at",
    "advertiser_label",
    "photos",
    "hidden_at",
    "hidden_reason",
    "updated_at",
}
PRIVATE_COLUMNS = {
    "address_line1",
    "address_line2",
    "postcode",
    "reference",
    "full_name",
    "email",
    "phone",
    "property_id",
    "approval_authority",
    "status",
}
NEW_TABLES = (
    "marketplace_listings",
    "postcode_sectors",
    "postcodes",
    "listing_moderation",
    "listing_reports",
    "platform_operators",
)


async def _columns(engine: AsyncEngine, table: str) -> set[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :t"
            ),
            {"t": table},
        )
        return {r[0] for r in rows}


async def test_the_copy_holds_public_columns_only(migrator_engine: AsyncEngine) -> None:
    columns = await _columns(migrator_engine, "marketplace_listings")
    assert columns == MARKETPLACE_COLUMNS
    assert columns.isdisjoint(PRIVATE_COLUMNS)


async def test_new_tables_have_no_row_level_security(migrator_engine: AsyncEngine) -> None:
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT relname, relrowsecurity FROM pg_class WHERE relname = ANY(:t)"),
                {"t": list(NEW_TABLES)},
            )
        ).all()
    assert dict(rows) == {t: False for t in NEW_TABLES}


async def test_runtime_role_grants(app_engine: AsyncEngine, migrator_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        for table in NEW_TABLES:
            await conn.execute(text(f"SELECT count(*) FROM {table}"))  # noqa: S608 - constants
    for stmt in (
        "INSERT INTO postcode_sectors (sector, district, town, lat, lng) "
        "VALUES ('QQ9 9', 'QQ9', 'X', 0, 0)",
        "DELETE FROM postcodes",
        "INSERT INTO platform_operators (user_id, created_by) "
        "VALUES ('00000000-0000-0000-0000-000000000000', 'x')",
        "DELETE FROM listing_moderation",
    ):
        with pytest.raises(DBAPIError):
            async with app_engine.begin() as conn:
                await conn.execute(text(stmt))


async def test_listing_deposit_column(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency)
    )
    with pytest.raises(DBAPIError):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
            await conn.execute(
                text("UPDATE listings SET deposit_pence = -1 WHERE id = :l"), {"l": listing}
            )


async def test_operator_role_and_permissions_cannot_be_a_membership(
    migrator_engine: AsyncEngine,
) -> None:
    async with migrator_engine.connect() as conn:
        perms = set(
            (
                await conn.execute(
                    text(
                        "SELECT p.key FROM permissions p JOIN role_permissions rp "
                        "ON rp.permission_id = p.id JOIN roles r ON r.id = rp.role_id "
                        "WHERE r.key = 'platform_operator'"
                    )
                )
            ).scalars()
        )
    assert perms == {
        "marketplace.reports.view",
        "marketplace.listings.view",
        "marketplace.listings.moderate",
    }
    agency = await create_agency(migrator_engine)
    user = await create_user(migrator_engine)
    with pytest.raises(DBAPIError, match="platform_operator is held through platform_operators"):
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
            )
            await conn.execute(
                text(
                    "INSERT INTO memberships (agency_id, user_id, role_id, status) VALUES "
                    "(:a, :u, (SELECT id FROM roles WHERE key = 'platform_operator'), 'active')"
                ),
                {"a": agency, "u": user},
            )


async def test_published_listing_agency_skips_taken_down_listings(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    slug = random_slug()
    listing = await create_listing(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="published",
        slug=slug,
    )
    operator = await create_user(migrator_engine)

    async def lookup() -> object:
        async with app_engine.connect() as conn:
            return (
                await conn.execute(text("SELECT published_listing_agency(:s)"), {"s": slug})
            ).scalar_one()

    assert await lookup() == agency
    async with migrator_engine.begin() as conn:
        moderation = (
            await conn.execute(
                text(
                    "INSERT INTO listing_moderation (listing_id, slug, agency_id, reason, note, "
                    "operator_user_id) VALUES (:l, :s, :a, 'scam', 'Fake', :o) RETURNING id"
                ),
                {"l": listing, "s": slug, "a": agency, "o": operator},
            )
        ).scalar_one()
    assert await lookup() is None
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE listing_moderation SET restored_at = now(), restored_by = :o, "
                "restore_note = 'Checked' WHERE id = :m"
            ),
            {"o": operator, "m": moderation},
        )
    assert await lookup() == agency


async def test_downgrade_removes_0013_and_upgrade_restores_it(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", migrated_db["migrator"])
    await asyncio.to_thread(command.downgrade, cfg, "0012")
    assert await _columns(migrator_engine, "marketplace_listings") == set()
    assert "deposit_pence" not in await _columns(migrator_engine, "listings")
    async with migrator_engine.connect() as conn:
        role = (
            await conn.execute(text("SELECT count(*) FROM roles WHERE key = 'platform_operator'"))
        ).scalar_one()
    assert role == 0
    await asyncio.to_thread(command.upgrade, cfg, "head")
    assert await _columns(migrator_engine, "marketplace_listings") == MARKETPLACE_COLUMNS
```

`backend/tests/integration/test_reference_data.py` (change):
```diff
diff --git a/backend/tests/integration/test_reference_data.py b/backend/tests/integration/test_reference_data.py
index 66a324a..6318ae3 100644
--- a/backend/tests/integration/test_reference_data.py
+++ b/backend/tests/integration/test_reference_data.py
@@ -70,6 +70,12 @@ EXPECTED = {
         "personal_data.erase",
         "workspace.manage",
     },
+    # Migration 0013: the platform operator (never a membership role).
+    "platform_operator": {
+        "marketplace.reports.view",
+        "marketplace.listings.view",
+        "marketplace.listings.moderate",
+    },
 }
 
 
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/integration/test_marketplace_schema.py tests/integration/test_access_schema.py tests/integration/test_reference_data.py`
Expected: FAIL: the new tables, columns, role and permissions do not exist yet (`MARKETPLACE_COLUMNS` comparison against an empty set, missing `platform_operator`).

- [ ] **Step 3: Write migration 0013, the models and the registry entry**

`backend/app/marketplace/__init__.py` (new file):
```python

```

`backend/app/marketplace/models.py` (new file):
```python
import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

REPORT_REASONS = ("scam", "discriminatory", "misleading", "already_let", "offensive", "other")


class PostcodeSector(Base):
    __tablename__ = "postcode_sectors"
    sector: Mapped[str] = mapped_column(Text, primary_key=True)
    district: Mapped[str] = mapped_column(Text)
    town: Mapped[str] = mapped_column(Text)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)


class Postcode(Base):
    __tablename__ = "postcodes"
    postcode: Mapped[str] = mapped_column(Text, primary_key=True)
    sector: Mapped[str] = mapped_column(Text, ForeignKey("postcode_sectors.sector"))
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)


class MarketplaceListing(Base):
    """The public copy of a published listing (spec 5.1). Public fields only."""

    __tablename__ = "marketplace_listings"
    listing_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("listings.id"), primary_key=True
    )
    slug: Mapped[str] = mapped_column(Text, unique=True)
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    headline: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    area_label: Mapped[str] = mapped_column(Text)
    postcode_district: Mapped[str] = mapped_column(Text)
    postcode_sector: Mapped[str] = mapped_column(Text)
    sector_lat: Mapped[float | None] = mapped_column(Float)
    sector_lng: Mapped[float | None] = mapped_column(Float)
    town: Mapped[str] = mapped_column(Text)
    property_type: Mapped[str] = mapped_column(Text)
    bedrooms: Mapped[int] = mapped_column(SmallInteger)
    bathrooms: Mapped[int] = mapped_column(SmallInteger)
    furnishing: Mapped[str] = mapped_column(Text)
    rent_pence: Mapped[int] = mapped_column(BigInteger)
    rent_frequency: Mapped[str] = mapped_column(Text)
    rent_pcm_pence: Mapped[int] = mapped_column(BigInteger)
    deposit_pence: Mapped[int | None] = mapped_column(BigInteger)
    available_from: Mapped[date] = mapped_column(Date)
    accepting_applications: Mapped[bool] = mapped_column(Boolean)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    advertiser_label: Mapped[str] = mapped_column(Text)
    photos: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hidden_reason: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ListingModeration(Base):
    """An operator take-down. Open while `restored_at` is null (at most one per listing)."""

    __tablename__ = "listing_moderation"
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    listing_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("listings.id"))
    slug: Mapped[str] = mapped_column(Text)
    agency_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agencies.id"))
    hidden_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reason: Mapped[str] = mapped_column(Text)
    note: Mapped[str] = mapped_column(Text)
    operator_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    restored_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    restore_note: Mapped[str | None] = mapped_column(Text)


class ListingReport(Base):
    __tablename__ = "listing_reports"
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    listing_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("listings.id"))
    listing_slug: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    contact_email: Mapped[str | None] = mapped_column(Text)
    ip_hash: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution: Mapped[str | None] = mapped_column(Text)


class PlatformOperator(Base):
    __tablename__ = "platform_operators"
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(Text)
```

`backend/app/models_registry.py` (change):
```diff
diff --git a/backend/app/models_registry.py b/backend/app/models_registry.py
index 99182c9..c2c44e7 100644
--- a/backend/app/models_registry.py
+++ b/backend/app/models_registry.py
@@ -7,6 +7,7 @@ from app.access import models as access_models
 from app.access.models import Base
 from app.applications import models as applications_models
 from app.listings import models as listings_models
+from app.marketplace import models as marketplace_models
 from app.properties import models as properties_models
 from app.tenancies import models as tenancies_models
 
@@ -15,6 +16,7 @@ __all__ = [
     "access_models",
     "applications_models",
     "listings_models",
+    "marketplace_models",
     "properties_models",
     "tenancies_models",
 ]
```

`backend/migrations/versions/0013_public_marketplace.py` (new file):
```python
"""public marketplace: public copy of listings, postcode reference data, moderation, reports,
platform operators and the listing deposit

Revision ID: 0013
Revises: 0012
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

REASONS = "('scam', 'discriminatory', 'misleading', 'already_let', 'offensive', 'other')"
OPERATOR_PERMISSIONS = (
    "marketplace.reports.view",
    "marketplace.listings.view",
    "marketplace.listings.moderate",
)
OUTWARD = "[A-Z]{1,2}[0-9][A-Z0-9]?"

UPGRADE = [
    """
    ALTER TABLE listings ADD COLUMN deposit_pence bigint
      CONSTRAINT listings_deposit_not_negative CHECK (deposit_pence IS NULL OR deposit_pence >= 0)
    """,
    # Reference data from the ONS Postcode Directory (import-postcodes). No personal data and
    # no row-level security: every role may read it, only the owner writes it.
    f"""
    CREATE TABLE postcode_sectors (
      sector text PRIMARY KEY CHECK (sector ~ '^{OUTWARD} [0-9]$'),
      district text NOT NULL CHECK (district ~ '^{OUTWARD}$'),
      town text NOT NULL CHECK (char_length(town) BETWEEN 1 AND 100),
      lat double precision NOT NULL CHECK (lat BETWEEN -90 AND 90),
      lng double precision NOT NULL CHECK (lng BETWEEN -180 AND 180)
    )
    """,
    "CREATE INDEX postcode_sectors_district_idx ON postcode_sectors (district)",
    "CREATE INDEX postcode_sectors_town_idx ON postcode_sectors (lower(town))",
    f"""
    CREATE TABLE postcodes (
      postcode text PRIMARY KEY CHECK (postcode ~ '^{OUTWARD} [0-9][A-Z]{{2}}$'),
      sector text NOT NULL REFERENCES postcode_sectors (sector),
      lat double precision NOT NULL CHECK (lat BETWEEN -90 AND 90),
      lng double precision NOT NULL CHECK (lng BETWEEN -180 AND 180)
    )
    """,
    "CREATE INDEX postcodes_sector_idx ON postcodes (sector)",
    # The public copy: one row per published listing (hidden rows stay, flagged). Public
    # fields only; agency_id and listing_id are for the sync and are never exposed.
    f"""
    CREATE TABLE marketplace_listings (
      listing_id uuid PRIMARY KEY REFERENCES listings (id),
      slug text NOT NULL UNIQUE CHECK (slug ~ '^[A-Za-z0-9]{{12}}$'),
      agency_id uuid NOT NULL REFERENCES agencies (id),
      headline text NOT NULL,
      description text NOT NULL,
      area_label text NOT NULL,
      postcode_district text NOT NULL,
      postcode_sector text NOT NULL,
      sector_lat double precision,
      sector_lng double precision,
      town text NOT NULL,
      property_type text NOT NULL,
      bedrooms smallint NOT NULL,
      bathrooms smallint NOT NULL,
      furnishing text NOT NULL,
      rent_pence bigint NOT NULL,
      rent_frequency text NOT NULL CHECK (rent_frequency IN ('monthly', 'weekly')),
      rent_pcm_pence bigint NOT NULL,
      deposit_pence bigint,
      available_from date NOT NULL,
      accepting_applications boolean NOT NULL,
      published_at timestamptz NOT NULL,
      advertiser_label text NOT NULL,
      photos jsonb NOT NULL DEFAULT '[]'::jsonb,
      hidden_at timestamptz,
      hidden_reason text CHECK (hidden_reason IS NULL OR hidden_reason IN {REASONS}),
      updated_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT marketplace_position_pair CHECK ((sector_lat IS NULL) = (sector_lng IS NULL)),
      CONSTRAINT marketplace_hidden_pair CHECK ((hidden_at IS NULL) = (hidden_reason IS NULL))
    )
    """,
    "CREATE INDEX marketplace_agency_idx ON marketplace_listings (agency_id)",
    "CREATE INDEX marketplace_town_idx ON marketplace_listings (lower(town))",
    "CREATE INDEX marketplace_district_idx ON marketplace_listings (postcode_district)",
    """
    CREATE INDEX marketplace_live_newest_idx ON marketplace_listings (published_at DESC, listing_id)
      WHERE hidden_at IS NULL
    """,
    # Take-downs. One open record per listing; a restore closes it (kept for review).
    f"""
    CREATE TABLE listing_moderation (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      listing_id uuid NOT NULL REFERENCES listings (id),
      slug text NOT NULL,
      agency_id uuid NOT NULL REFERENCES agencies (id),
      hidden_at timestamptz NOT NULL DEFAULT now(),
      reason text NOT NULL CHECK (reason IN {REASONS}),
      note text NOT NULL CHECK (char_length(note) BETWEEN 1 AND 1000),
      operator_user_id uuid NOT NULL REFERENCES users (id),
      restored_at timestamptz,
      restored_by uuid REFERENCES users (id),
      restore_note text
        CHECK (restore_note IS NULL OR char_length(restore_note) BETWEEN 1 AND 1000),
      CONSTRAINT listing_moderation_restored CHECK (
        (restored_at IS NULL) = (restored_by IS NULL)
        AND (restored_at IS NULL) = (restore_note IS NULL)
      )
    )
    """,
    """
    CREATE UNIQUE INDEX listing_moderation_one_open
      ON listing_moderation (listing_id) WHERE restored_at IS NULL
    """,
    "CREATE INDEX listing_moderation_slug_idx ON listing_moderation (slug)",
    f"""
    CREATE TABLE listing_reports (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      listing_id uuid NOT NULL REFERENCES listings (id),
      listing_slug text NOT NULL,
      reason text NOT NULL CHECK (reason IN {REASONS}),
      note text CHECK (note IS NULL OR char_length(note) <= 1000),
      contact_email text CHECK (contact_email IS NULL OR char_length(contact_email) <= 320),
      ip_hash text,
      created_at timestamptz NOT NULL DEFAULT now(),
      resolved_at timestamptz,
      resolution text CHECK (resolution IS NULL OR resolution IN ('taken_down', 'dismissed')),
      CONSTRAINT listing_reports_resolved CHECK ((resolved_at IS NULL) = (resolution IS NULL))
    )
    """,
    """
    CREATE INDEX listing_reports_open_idx ON listing_reports (listing_id, created_at)
      WHERE resolved_at IS NULL
    """,
    "CREATE INDEX listing_reports_dedupe_idx ON listing_reports (listing_id, ip_hash, created_at)",
    "CREATE INDEX listing_reports_slug_idx ON listing_reports (listing_slug)",
    """
    CREATE TABLE platform_operators (
      user_id uuid PRIMARY KEY REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT now(),
      created_by text NOT NULL CHECK (char_length(created_by) BETWEEN 1 AND 200)
    )
    """,
    "GRANT SELECT ON postcode_sectors, postcodes, platform_operators TO app_user",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON marketplace_listings TO app_user",
    "GRANT SELECT, INSERT, UPDATE ON listing_moderation TO app_user",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON listing_reports TO app_user",
    # The operator role: held through platform_operators, never through a membership.
    "INSERT INTO roles (id, key, name) VALUES (7, 'platform_operator', 'Platform operator')",
    """
    INSERT INTO permissions (id, key, description) VALUES
      (21, 'marketplace.reports.view', 'View reports about marketplace listings'),
      (22, 'marketplace.listings.view', 'Look up marketplace listings (public fields only)'),
      (23, 'marketplace.listings.moderate', 'Take down and restore marketplace listings')
    """,
    f"""
    INSERT INTO role_permissions (role_id, permission_id)
      SELECT 7, p.id FROM permissions p WHERE p.key IN {OPERATOR_PERMISSIONS!r}
    """,  # noqa: S608 - constants only, no user input
    """
    CREATE FUNCTION memberships_no_platform_role() RETURNS trigger
      LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $fn$
    BEGIN
      IF NEW.role_id = (SELECT id FROM roles WHERE key = 'platform_operator') THEN
        RAISE EXCEPTION 'platform_operator is held through platform_operators only'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END
    $fn$
    """,
    """
    CREATE TRIGGER memberships_no_platform_role BEFORE INSERT ON memberships
      FOR EACH ROW EXECUTE FUNCTION memberships_no_platform_role()
    """,
    # A listing taken down by an operator stops resolving for the single-listing public route
    # and for apply links (the same 404 as a closed listing; existing applications untouched).
    """
    CREATE OR REPLACE FUNCTION published_listing_agency(p_slug text) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT l.agency_id FROM listings l
        WHERE l.slug = p_slug AND l.status = 'published'
          AND NOT EXISTS (
            SELECT 1 FROM listing_moderation m
            WHERE m.listing_id = l.id AND m.restored_at IS NULL
          )
    $fn$
    """,
]

DOWNGRADE = [
    """
    CREATE OR REPLACE FUNCTION published_listing_agency(p_slug text) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT agency_id FROM listings WHERE slug = p_slug AND status = 'published'
    $fn$
    """,
    "DROP TRIGGER memberships_no_platform_role ON memberships",
    "DROP FUNCTION memberships_no_platform_role()",
    "DELETE FROM role_permissions WHERE role_id = 7",
    f"DELETE FROM permissions WHERE key IN {OPERATOR_PERMISSIONS!r}",  # noqa: S608 - constants
    "DELETE FROM roles WHERE key = 'platform_operator'",
    "REVOKE ALL ON platform_operators, listing_reports, listing_moderation FROM app_user",
    "REVOKE ALL ON marketplace_listings, postcodes, postcode_sectors FROM app_user",
    "DROP TABLE platform_operators",
    "DROP TABLE listing_reports",
    "DROP TABLE listing_moderation",
    "DROP TABLE marketplace_listings",
    "DROP TABLE postcodes",
    "DROP TABLE postcode_sectors",
    "ALTER TABLE listings DROP COLUMN deposit_pence",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/integration/test_marketplace_schema.py tests/integration/test_access_schema.py tests/integration/test_reference_data.py tests/integration/test_models_match_schema.py tests/integration/test_lettings_schema.py tests/integration/test_migrations_roundtrip.py`
Expected: PASS (62 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/marketplace/__init__.py backend/app/marketplace/models.py backend/app/models_registry.py backend/migrations/versions/0013_public_marketplace.py backend/tests/integration/test_access_schema.py backend/tests/integration/test_marketplace_schema.py backend/tests/integration/test_reference_data.py
git commit -m "feat(backend): migration 0013 for the public marketplace" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task D-2: Listing deposit with the England cap

**Depends on:** D-1.

**Files:**
- Create: `backend/app/marketplace/rules.py`, `backend/tests/integration/test_listing_deposit.py`, `backend/tests/unit/test_marketplace_rules.py`
- Modify: `backend/app/listings/models.py`, `backend/app/listings/repository.py`, `backend/app/listings/schemas.py`, `backend/app/listings/service.py`, `backend/tests/integration/test_public_listings_api.py`, `frontend/src/test/fixtures.ts`
- Regenerate (commands in the steps, never edited by hand): `frontend/openapi.json`, `frontend/src/api/schema.d.ts`

**Interfaces:**
- Consumes: `listings.deposit_pence` (D-1); `app.properties.repository.get_property` (jurisdiction); `get_property_for_update`.
- Produces:
  - `app.marketplace.rules`: `postcode_district(postcode) -> str`, `postcode_sector(postcode) -> str`, `rent_pcm_pence(rent_pence, frequency) -> int`, `DepositCap(weeks, cap_pence).allows(deposit, rent, frequency)`, `england_deposit_cap(rent_pence, frequency) -> DepositCap`, `format_pounds(pence) -> str`, `deposit_cap_message(cap) -> str`.
  - `app.listings.service.check_deposit(jurisdiction, deposit_pence, rent_pence, rent_frequency) -> None` (raises `RequestValidationError`, `loc ("body", "deposit_pence")`).
  - `ListingIn.deposit_pence: int | None` (0..100,000,000), `ListingUpdate.deposit_pence` (the only field that may be sent as null), `ListingOut.deposit_pence`, `PublicListingOut.deposit_pence`, `ListingRow.deposit_pence`, `PublicListingRow.deposit_pence`.

What this task proves: a deposit is optional, can be removed with null, is never negative, and in England is at most 5 weeks' rent below £50,000 a year and 6 weeks from there, with the exact message; a rent change that leaves the deposit too high is refused on the deposit field; other nations only check it is not negative; the apply page payload shows the deposit.

- [ ] **Step 1: Write the failing tests**

`backend/tests/integration/test_listing_deposit.py` (new file):
```python
"""Listing deposit (spec 5.4): optional, not negative, England cap of 5 or 6 weeks' rent."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import create_listing, create_listing_photo, create_property, random_slug
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
FIVE_WEEKS = "The deposit cannot be more than 5 weeks' rent (£1,673.07) for a property in England."


@pytest.fixture
async def staff(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


def _body(**overrides: Any) -> dict[str, Any]:
    return {
        "headline": "Flat",
        "description": "A flat.",
        "area_label": "Bow",
        "rent_pence": 145000,
        "rent_frequency": "monthly",
        "available_from": "2027-01-15",
        **overrides,
    }


def _errors(r: Any) -> list[dict[str, Any]]:
    assert r.status_code == 422, r.text
    errors: list[dict[str, Any]] = r.json()["errors"]
    return errors


async def test_deposit_is_optional_and_shown_on_the_listing(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"])
    r = await client.post(f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body())
    assert r.status_code == 201, r.text
    assert r.json()["deposit_pence"] is None
    listing = r.json()["id"]
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"deposit_pence": 167307}
    )
    assert r.status_code == 200 and r.json()["deposit_pence"] == 167307
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"deposit_pence": None}
    )
    assert r.status_code == 200 and r.json()["deposit_pence"] is None  # null removes it
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"headline": None}
    )
    assert r.status_code == 422  # every other field still refuses null


async def test_england_cap_on_create_and_update(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    prop = await create_property(migrator_engine, staff["agency"], jurisdiction="england")
    over = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body(deposit_pence=167308)
    )
    assert _errors(over) == [{"loc": ["body", "deposit_pence"], "msg": FIVE_WEEKS}]
    negative = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body(deposit_pence=-1)
    )
    assert _errors(negative)[0]["loc"] == ["body", "deposit_pence"]
    ok = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body(deposit_pence=167307)
    )
    assert ok.status_code == 201, ok.text
    listing = ok.json()["id"]
    # Lowering the rent below what the deposit allows is refused on the deposit field.
    lower = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"rent_pence": 100000}
    )
    assert _errors(lower) == [
        {
            "loc": ["body", "deposit_pence"],
            "msg": "The deposit cannot be more than 5 weeks' rent (£1,153.84) "
            "for a property in England.",
        }
    ]
    # Weekly rent at £52,000 a year: six weeks.
    weekly = await client.patch(
        f"/api/v1/listings/{listing}",
        headers=staff["h"],
        json={"rent_pence": 100000, "rent_frequency": "weekly", "deposit_pence": 600001},
    )
    assert _errors(weekly)[0]["msg"] == (
        "The deposit cannot be more than 6 weeks' rent (£6,000) for a property in England."
    )
    six = await client.patch(
        f"/api/v1/listings/{listing}",
        headers=staff["h"],
        json={"rent_pence": 100000, "rent_frequency": "weekly", "deposit_pence": 600000},
    )
    assert six.status_code == 200, six.text


@pytest.mark.parametrize("jurisdiction", ["wales", "scotland", "northern_ireland"])
async def test_outside_england_only_not_negative_is_checked(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine, jurisdiction: str
) -> None:
    prop = await create_property(migrator_engine, staff["agency"], jurisdiction=jurisdiction)
    r = await client.post(
        f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=_body(deposit_pence=900000)
    )
    assert r.status_code == 201, r.text


async def test_public_listing_payload_shows_the_deposit(
    client: AsyncClient, migrator_engine: AsyncEngine, staff: dict[str, Any]
) -> None:
    agency = staff["agency"]
    slug = random_slug()
    listing = await create_listing(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status="published",
        slug=slug,
    )
    await create_listing_photo(migrator_engine, agency, listing)
    r = await client.get(f"/api/v1/public/listings/{slug}")
    assert r.status_code == 200 and r.json()["deposit_pence"] is None
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"deposit_pence": 100000}
    )
    assert r.status_code == 200, r.text
    assert (await client.get(f"/api/v1/public/listings/{slug}")).json()["deposit_pence"] == 100000
```

`backend/tests/integration/test_public_listings_api.py` (change):
```diff
diff --git a/backend/tests/integration/test_public_listings_api.py b/backend/tests/integration/test_public_listings_api.py
index 7943911..d552f9a 100644
--- a/backend/tests/integration/test_public_listings_api.py
+++ b/backend/tests/integration/test_public_listings_api.py
@@ -38,6 +38,7 @@ SPEC_FIELDS = {
     "furnishing",
     "rent_pence",
     "rent_frequency",
+    "deposit_pence",  # spec 2026-12-16, 5.4
     "available_from",
     "accepting_applications",
     "photos",
```

`backend/tests/unit/test_marketplace_rules.py` (new file):
```python
import pytest

from app.marketplace.rules import (
    deposit_cap_message,
    england_deposit_cap,
    format_pounds,
    postcode_district,
    postcode_sector,
    rent_pcm_pence,
)


@pytest.mark.parametrize(
    ("postcode", "district", "sector"),
    [("LS6 2AB", "LS6", "LS6 2"), ("E14 5AB", "E14", "E14 5"), ("SW1A 1AA", "SW1A", "SW1A 1")],
)
def test_district_and_sector(postcode: str, district: str, sector: str) -> None:
    assert postcode_district(postcode) == district
    assert postcode_sector(postcode) == sector


@pytest.mark.parametrize(
    ("rent", "frequency", "pcm"),
    [
        (145000, "monthly", 145000),
        (30000, "weekly", 130000),  # 300 x 52 / 12 = 1300 exactly
        (100, "weekly", 433),  # 433.33 -> 433
        (23, "weekly", 100),  # 99.67 -> 100
        (34999, "weekly", 151662),  # 151662.33 -> 151662
    ],
)
def test_rent_per_month(rent: int, frequency: str, pcm: int) -> None:
    assert rent_pcm_pence(rent, frequency) == pcm


def test_england_cap_is_five_weeks_under_fifty_thousand_a_year() -> None:
    cap = england_deposit_cap(145000, "monthly")  # £17,400 a year
    assert cap.weeks == 5
    assert cap.cap_pence == 145000 * 12 * 5 // 52  # £1,673.07
    assert cap.allows(167307, 145000, "monthly")
    assert not cap.allows(167308, 145000, "monthly")
    assert deposit_cap_message(cap) == (
        "The deposit cannot be more than 5 weeks' rent (£1,673.07) for a property in England."
    )


def test_england_cap_is_six_weeks_from_fifty_thousand_a_year() -> None:
    under = england_deposit_cap(416666, "monthly")  # £49,999.92 a year
    at = england_deposit_cap(416667, "monthly")  # £50,000.04 a year
    assert (under.weeks, at.weeks) == (5, 6)
    weekly = england_deposit_cap(100000, "weekly")  # £52,000 a year
    assert (weekly.weeks, weekly.cap_pence) == (6, 600000)
    assert weekly.allows(600000, 100000, "weekly") and not weekly.allows(600001, 100000, "weekly")
    assert deposit_cap_message(weekly) == (
        "The deposit cannot be more than 6 weeks' rent (£6,000) for a property in England."
    )


def test_format_pounds() -> None:
    assert format_pounds(150000) == "£1,500"
    assert format_pounds(167307) == "£1,673.07"
    assert format_pounds(5) == "£0.05"
```

`frontend/src/test/fixtures.ts` (change):
```diff
diff --git a/frontend/src/test/fixtures.ts b/frontend/src/test/fixtures.ts
index c86d74f..6e2da72 100644
--- a/frontend/src/test/fixtures.ts
+++ b/frontend/src/test/fixtures.ts
@@ -231,6 +231,7 @@ export function listingFixture(overrides: Partial<Schemas["ListingOut"]> = {}):
     area_label: "Canary Wharf",
     rent_pence: 145000,
     rent_frequency: "monthly",
+    deposit_pence: null,
     available_from: "2027-01-15",
     accepting_applications: true,
     published_at: null,
@@ -255,6 +256,7 @@ export const PUBLIC_LISTING: Schemas["PublicListingOut"] = {
   furnishing: "furnished",
   rent_pence: 145000,
   rent_frequency: "monthly",
+  deposit_pence: null,
   available_from: "2027-01-15",
   accepting_applications: true,
   photos: [
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/unit/test_marketplace_rules.py tests/integration/test_listing_deposit.py tests/integration/test_public_listings_api.py`
Expected: FAIL: `ModuleNotFoundError: app.marketplace.rules`, and `deposit_pence` missing from the listing responses and the public payload.

- [ ] **Step 3: Add the rules module and the deposit to listings**

`backend/app/listings/models.py` (change):
```diff
diff --git a/backend/app/listings/models.py b/backend/app/listings/models.py
index bffa3f2..f2e5ddc 100644
--- a/backend/app/listings/models.py
+++ b/backend/app/listings/models.py
@@ -42,6 +42,7 @@ class Listing(Base):
     area_label: Mapped[str] = mapped_column(Text)
     rent_pence: Mapped[int] = mapped_column(BigInteger)
     rent_frequency: Mapped[str] = mapped_column(Text)
+    deposit_pence: Mapped[int | None] = mapped_column(BigInteger)
     available_from: Mapped[date] = mapped_column(Date)
     accepting_applications: Mapped[bool] = mapped_column(Boolean, server_default="true")
     published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
```

`backend/app/listings/repository.py` (change):
```diff
diff --git a/backend/app/listings/repository.py b/backend/app/listings/repository.py
index d2a65bb..9f8fbc2 100644
--- a/backend/app/listings/repository.py
+++ b/backend/app/listings/repository.py
@@ -38,6 +38,7 @@ class ListingRow:
     area_label: str
     rent_pence: int
     rent_frequency: str
+    deposit_pence: int | None
     available_from: date
     accepting_applications: bool
     published_at: datetime | None
@@ -57,6 +58,7 @@ _LISTING_COLUMNS = (
     Listing.area_label,
     Listing.rent_pence,
     Listing.rent_frequency,
+    Listing.deposit_pence,
     Listing.available_from,
     Listing.accepting_applications,
     Listing.published_at,
@@ -90,6 +92,7 @@ class PublicListingRow:
     furnishing: str
     rent_pence: int
     rent_frequency: str
+    deposit_pence: int | None
     available_from: date
     accepting_applications: bool
     listing_id: UUID
@@ -280,6 +283,7 @@ async def get_public_listing(db: AsyncSession, slug: str) -> PublicListingRow |
             Property.furnishing,
             Listing.rent_pence,
             Listing.rent_frequency,
+            Listing.deposit_pence,
             Listing.available_from,
             Listing.accepting_applications,
             Listing.id,
```

`backend/app/listings/schemas.py` (change):
```diff
diff --git a/backend/app/listings/schemas.py b/backend/app/listings/schemas.py
index 0366d18..700199f 100644
--- a/backend/app/listings/schemas.py
+++ b/backend/app/listings/schemas.py
@@ -18,12 +18,18 @@ class ListingIn(BaseModel):
     area_label: str = Field(min_length=1, max_length=80)
     rent_pence: int = Field(gt=0, le=MAX_RENT_PENCE)
     rent_frequency: RentFrequency
+    # Optional (spec 2026-12-16, 5.4); the England cap is checked by the service.
+    deposit_pence: int | None = Field(None, ge=0, le=MAX_RENT_PENCE)
     available_from: date
     accepting_applications: bool = True
 
 
+# The only listing field that may be sent as null (to remove the deposit).
+NULLABLE_ON_UPDATE = frozenset({"deposit_pence"})
+
+
 class ListingUpdate(BaseModel):
-    """Only the fields sent are changed; none of them may be null."""
+    """Only the fields sent are changed; none of them may be null except the deposit."""
 
     model_config = ConfigDict(str_strip_whitespace=True)
     headline: str | None = Field(None, min_length=1, max_length=120)
@@ -31,12 +37,17 @@ class ListingUpdate(BaseModel):
     area_label: str | None = Field(None, min_length=1, max_length=80)
     rent_pence: int | None = Field(None, gt=0, le=MAX_RENT_PENCE)
     rent_frequency: RentFrequency | None = None
+    deposit_pence: int | None = Field(None, ge=0, le=MAX_RENT_PENCE)
     available_from: date | None = None
     accepting_applications: bool | None = None
 
     @model_validator(mode="after")
     def _not_null(self) -> Self:
-        nulled = [f for f in self.model_fields_set if getattr(self, f) is None]
+        nulled = [
+            f
+            for f in self.model_fields_set
+            if getattr(self, f) is None and f not in NULLABLE_ON_UPDATE
+        ]
         if nulled:
             raise ValueError(f"These fields cannot be empty: {', '.join(sorted(nulled))}")
         return self
@@ -63,6 +74,7 @@ class ListingOut(BaseModel):
     area_label: str
     rent_pence: int
     rent_frequency: RentFrequency
+    deposit_pence: int | None
     available_from: date
     accepting_applications: bool
     published_at: datetime | None
@@ -100,7 +112,8 @@ class PublicPhoto(BaseModel):
 
 
 class PublicListingOut(BaseModel):
-    """Spec section 8, exactly. Never add address, landlord, tenant or internal fields."""
+    """Spec section 8, exactly, plus the deposit (2026-12-16 spec 5.4). Never add address,
+    landlord, tenant or internal fields."""
 
     model_config = ConfigDict(extra="forbid")
     slug: str
@@ -115,6 +128,7 @@ class PublicListingOut(BaseModel):
     furnishing: Furnishing
     rent_pence: int
     rent_frequency: RentFrequency
+    deposit_pence: int | None
     available_from: date
     accepting_applications: bool
     photos: list[PublicPhoto]
```

`backend/app/listings/service.py` (change):
```diff
diff --git a/backend/app/listings/service.py b/backend/app/listings/service.py
index c067647..a94efd6 100644
--- a/backend/app/listings/service.py
+++ b/backend/app/listings/service.py
@@ -5,6 +5,7 @@ import string
 from datetime import datetime
 from uuid import UUID
 
+from fastapi.exceptions import RequestValidationError
 from sqlalchemy import func
 
 from app.access.own import require_own_resource
@@ -30,6 +31,7 @@ from app.listings.schemas import (
     PublicListingOut,
     PublicPhoto,
 )
+from app.marketplace.rules import deposit_cap_message, england_deposit_cap
 from app.properties import repository as property_repo
 from app.properties.service import get_property_for_update
 
@@ -59,6 +61,27 @@ def postcode_district(postcode: str) -> str:
     return postcode.split(" ", 1)[0]
 
 
+def check_deposit(
+    jurisdiction: str, deposit_pence: int | None, rent_pence: int, rent_frequency: str
+) -> None:
+    """England: at most 5 weeks' rent (6 weeks at £50,000 a year or more). Elsewhere the
+    schema's not-negative check is the only rule (spec 5.4)."""
+    if deposit_pence is None or jurisdiction != "england":
+        return
+    cap = england_deposit_cap(rent_pence, rent_frequency)
+    if not cap.allows(deposit_pence, rent_pence, rent_frequency):
+        raise RequestValidationError(
+            [
+                {
+                    "type": "value_error",
+                    "loc": ("body", "deposit_pence"),
+                    "msg": deposit_cap_message(cap),
+                    "input": deposit_pence,
+                }
+            ]
+        )
+
+
 async def _audit(ctx: Ctx, action: str, listing_id: UUID, **metadata: object) -> None:
     await audit(
         ctx.db,
@@ -97,6 +120,7 @@ async def create_listing(ctx: Ctx, property_id: UUID, body: ListingIn) -> UUID:
     prop = await get_property_for_update(ctx, property_id)
     if prop.archived_at is not None:
         raise Conflict("This property is archived")
+    check_deposit(prop.jurisdiction, body.deposit_pence, body.rent_pence, body.rent_frequency)
     if await repo.has_open_listing(ctx.db, property_id):
         raise Conflict("This property already has a listing. Close it to start a new one.")
     listing_id = await repo.insert_listing(
@@ -117,6 +141,16 @@ async def update_listing(ctx: Ctx, listing_id: UUID, body: ListingUpdate) -> Non
     values = {k: v for k, v in body.model_dump(exclude_unset=True).items() if getattr(row, k) != v}
     if not values:
         return
+    if values.keys() & {"deposit_pence", "rent_pence", "rent_frequency"}:
+        prop = await property_repo.get_property(ctx.db, row.property_id)
+        if prop is None:  # pragma: no cover - locked by _locked above
+            raise NotFound("property not found")
+        check_deposit(
+            prop.jurisdiction,
+            values.get("deposit_pence", row.deposit_pence),
+            values.get("rent_pence", row.rent_pence),
+            values.get("rent_frequency", row.rent_frequency),
+        )
     if (
         row.status == "published"
         and "available_from" in values
@@ -264,7 +298,7 @@ async def complete_photo(
     await repo.set_photo_ready(ctx.db, photo_id, processed.width, processed.height)
     if row.status == "published":
         await _copy_public(media, row, photo_id)
-    await _audit(ctx, "listing.photo_add", listing_id, photo_id=str(photo_id))
+        await _audit(ctx, "listing.photo_add", listing_id, photo_id=str(photo_id))
     await delete_objects(media, [source])
     ready = repo.PhotoRow(
         photo_id, listing_id, current.position, "ready", processed.width, processed.height
@@ -350,6 +384,7 @@ def _listing_out(
         area_label=row.area_label,
         rent_pence=row.rent_pence,
         rent_frequency=row.rent_frequency,
+        deposit_pence=row.deposit_pence,
         available_from=row.available_from,
         accepting_applications=row.accepting_applications,
         published_at=row.published_at,
@@ -424,6 +459,7 @@ def to_public(
         furnishing=row.furnishing,
         rent_pence=row.rent_pence,
         rent_frequency=row.rent_frequency,
+        deposit_pence=row.deposit_pence,
         available_from=row.available_from,
         accepting_applications=row.accepting_applications,
         photos=[
```

`backend/app/marketplace/rules.py` (new file):
```python
"""Pure rules shared by the marketplace copy, the listing deposit check and search."""

from dataclasses import dataclass

# Annual rent threshold for the deposit cap (Tenant Fees Act 2019): under £50,000 a year the
# cap is 5 weeks' rent, otherwise 6 weeks' rent.
DEPOSIT_THRESHOLD_ANNUAL_PENCE = 5_000_000


def postcode_district(postcode: str) -> str:
    """Outward code only: "LS6 2AB" -> "LS6" (postcodes are stored normalised)."""
    return postcode.split(" ", 1)[0]


def postcode_sector(postcode: str) -> str:
    """Outward code plus the first digit of the inward code: "LS6 2AB" -> "LS6 2"."""
    outward, inward = postcode.split(" ", 1)
    return f"{outward} {inward[0]}"


def rent_pcm_pence(rent_pence: int, frequency: str) -> int:
    """Monthly equivalent: monthly as is; weekly times 52 divided by 12, to the nearest penny
    (halves round up)."""
    if frequency == "monthly":
        return rent_pence
    return (rent_pence * 52 * 2 + 12) // 24


@dataclass(frozen=True)
class DepositCap:
    weeks: int
    cap_pence: int  # rounded down to the penny, so the figure shown is never above the cap

    def allows(self, deposit_pence: int, rent_pence: int, frequency: str) -> bool:
        """Exact comparison in whole pence: deposit <= weeks x weekly rent."""
        if frequency == "weekly":
            return deposit_pence <= self.weeks * rent_pence
        return deposit_pence * 52 <= self.weeks * rent_pence * 12


def england_deposit_cap(rent_pence: int, frequency: str) -> DepositCap:
    """Weekly rent is the monthly rent times 12 divided by 52 when the listing is monthly."""
    annual = rent_pence * (52 if frequency == "weekly" else 12)
    weeks = 5 if annual < DEPOSIT_THRESHOLD_ANNUAL_PENCE else 6
    if frequency == "weekly":
        return DepositCap(weeks, weeks * rent_pence)
    return DepositCap(weeks, weeks * rent_pence * 12 // 52)


def format_pounds(pence: int) -> str:
    """£1,500 for whole pounds, £1,673.07 otherwise (as the app shows money)."""
    if pence % 100 == 0:
        return f"£{pence // 100:,}"
    return f"£{pence / 100:,.2f}"


def deposit_cap_message(cap: DepositCap) -> str:
    return (
        f"The deposit cannot be more than {cap.weeks} weeks' rent "
        f"({format_pounds(cap.cap_pence)}) for a property in England."
    )
```

- [ ] **Step 4: Regenerate the client types (the schema changed)**

Run (from the repository root): `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api)`
Expected: `frontend/openapi.json` and `frontend/src/api/schema.d.ts` gain `deposit_pence`; with the fixture change above, `cd frontend && npm run typecheck && npm run lint && npm test` passes (294 tests).

- [ ] **Step 5: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/unit/test_marketplace_rules.py tests/integration/test_listing_deposit.py tests/integration/test_public_listings_api.py tests/integration/test_listings_api.py`
Expected: PASS (38 tests).

- [ ] **Step 6: Commit**

```bash
git add backend/app/listings/models.py backend/app/listings/repository.py backend/app/listings/schemas.py backend/app/listings/service.py backend/app/marketplace/rules.py backend/tests/integration/test_listing_deposit.py backend/tests/integration/test_public_listings_api.py backend/tests/unit/test_marketplace_rules.py frontend/src/test/fixtures.ts frontend/openapi.json frontend/src/api/schema.d.ts
git commit -m "feat(backend): optional listing deposit with the England cap" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task D-3: `sync_marketplace_listing` and every trigger

**Depends on:** D-2.

**Files:**
- Create: `backend/app/marketplace/sync.py`, `backend/tests/integration/test_marketplace_sync.py`
- Modify: `backend/app/listings/service.py`, `backend/app/properties/service.py`, `backend/app/workspaces/service.py`, `backend/tests/factories.py`

**Interfaces:**
- Consumes: `app.marketplace.rules`; `Listing`, `ListingPhoto`, `Property`, `Agency`, `PostcodeSector`, `ListingModeration`; `set_db_scope`; the `agencies_for_maintenance()` function (migration 0009).
- Produces:
  - `app.marketplace.sync`: `sync_marketplace_listing(db, listing_id)`, `sync_property_listings(db, property_id)`, `sync_agency_listings(db, agency_id)`, `RebuildResult(added, updated, removed)` with `as_dict()`, `rebuild_agency(db, agency_id)`, `rebuild_marketplace(engine)`, `CONTENT_COLUMNS`, `SCOPED_AGENCY`.
  - Calls: listing update, publish, close, photo complete (when published), photo reorder and delete; property update when `postcode`, `town`, `property_type`, `bedrooms`, `bathrooms` or `furnishing` changed (`MARKETPLACE_FIELDS`) and archive; workspace update when `public_label` changed.
  - Factories: `new_sector() -> str`, `postcode_in(sector, unit="AA") -> str`, `create_postcode_sector(engine, sector, *, town, lat=53.8, lng=-1.55, postcodes=())`, `sync_listing(engine, agency_id, listing_id)`, `marketplace_row(engine, listing_id) -> dict | None`.

What this task proves: publishing copies the public fields only (sector centre, the sector's town over the property's, monthly rent, deposit, advertiser label, ready photos in order); an unknown sector keeps the property town and no position; edits, photo add, reorder and removal, and close keep the copy in step; property edits and the workspace label change update every affected row and a non-public edit leaves the row untouched; a failing sync rolls the change back; a sync scoped to another agency never deletes a row; the rebuild adds, updates and removes, is idempotent and keeps a take-down.

- [ ] **Step 1: Write the failing tests**

`backend/tests/factories.py` (change):
```diff
diff --git a/backend/tests/factories.py b/backend/tests/factories.py
index 932d0c2..891b0fd 100644
--- a/backend/tests/factories.py
+++ b/backend/tests/factories.py
@@ -5,7 +5,9 @@ from typing import Any
 from uuid import UUID
 
 from sqlalchemy import text
-from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
+from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession
+
+from app.marketplace.sync import sync_marketplace_listing
 
 
 async def create_agency(
@@ -467,3 +469,76 @@ async def set_user_erased(engine: AsyncEngine, user_id: UUID) -> None:
             ),
             {"u": user_id},
         )
+
+
+# ---- Marketplace (sub-project 5a) ----
+# Test sectors use outward codes starting with Q (no real UK postcode area does), unique in the
+# test run, so tests sharing the session database never collide.
+_USED_SECTORS: set[str] = set()
+
+
+def new_sector() -> str:
+    """A fresh postcode sector such as "QB4X 3"."""
+    letters = "ABCDEFGHJKLMNPRSTUWXYZ"
+    while True:
+        outward = (
+            "Q" + secrets.choice(letters) + secrets.choice("0123456789") + secrets.choice(letters)
+        )
+        sector = f"{outward} {secrets.choice('0123456789')}"
+        if sector not in _USED_SECTORS:
+            _USED_SECTORS.add(sector)
+            return sector
+
+
+def postcode_in(sector: str, unit: str = "AA") -> str:
+    """A full postcode inside `sector`: ("QB4X 3", "AB") -> "QB4X 3AB"."""
+    return f"{sector}{unit}"
+
+
+async def create_postcode_sector(
+    engine: AsyncEngine,
+    sector: str,
+    *,
+    town: str,
+    lat: float = 53.8,
+    lng: float = -1.55,
+    postcodes: tuple[str, ...] = (),
+) -> None:
+    """A postcode sector (and optionally full postcodes in it at the sector centre)."""
+    async with engine.begin() as conn:
+        await conn.execute(
+            text(
+                "INSERT INTO postcode_sectors (sector, district, town, lat, lng) "
+                "VALUES (:s, :d, :t, :lat, :lng) ON CONFLICT (sector) DO UPDATE "
+                "SET district = :d, town = :t, lat = :lat, lng = :lng"
+            ),
+            {"s": sector, "d": sector.split(" ")[0], "t": town, "lat": lat, "lng": lng},
+        )
+        for postcode in postcodes:
+            await conn.execute(
+                text(
+                    "INSERT INTO postcodes (postcode, sector, lat, lng) "
+                    "VALUES (:p, :s, :lat, :lng) ON CONFLICT (postcode) DO NOTHING"
+                ),
+                {"p": postcode, "s": sector, "lat": lat, "lng": lng},
+            )
+
+
+async def sync_listing(engine: AsyncEngine, agency_id: UUID, listing_id: UUID) -> None:
+    """Run the marketplace sync for a listing made by the factories (which bypass the API)."""
+    async with AsyncSession(engine) as db:
+        async with db.begin():
+            await db.execute(
+                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency_id)}
+            )
+            await sync_marketplace_listing(db, listing_id)
+
+
+async def marketplace_row(engine: AsyncEngine, listing_id: UUID) -> dict[str, Any] | None:
+    async with engine.connect() as conn:
+        row = (
+            await conn.execute(
+                text("SELECT * FROM marketplace_listings WHERE listing_id = :l"), {"l": listing_id}
+            )
+        ).one_or_none()
+    return dict(row._mapping) if row else None
```

`backend/tests/integration/test_marketplace_sync.py` (new file):
```python
"""The public copy matches the source after every trigger in spec 5.2, and the rebuild."""

import uuid
from datetime import date
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.listings import service as listings_service
from app.marketplace.sync import rebuild_agency, rebuild_marketplace
from tests.auth_helpers import login_with_role
from tests.factories import (
    create_agency,
    create_listing,
    create_listing_photo,
    create_postcode_sector,
    create_property,
    create_user,
    marketplace_row,
    new_sector,
    postcode_in,
    sync_listing,
)
from tests.fakes import FakeIdentityProvider, FakeMediaStore
from tests.image_factory import image_bytes
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
AVAILABLE = date(2027, 1, 15)


@pytest.fixture
async def staff(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


async def _photo(
    engine: AsyncEngine, media: FakeMediaStore, agency: UUID, listing: UUID, position: int = 0
) -> UUID:
    photo = await create_listing_photo(engine, agency, listing, position=position)
    for size in ("large", "thumb"):
        await media.put(f"private/{agency}/{listing}/{photo}/{size}.webp", b"img", "image/webp")
    return photo


async def _published(
    client: AsyncClient,
    staff: dict[str, Any],
    engine: AsyncEngine,
    media: FakeMediaStore,
    *,
    postcode: str = "E14 5AB",
    town: str = "London",
    **listing: Any,
) -> tuple[UUID, UUID, UUID]:
    """(property, listing, photo): a listing published through the API."""
    agency = staff["agency"]
    prop = await create_property(engine, agency, postcode=postcode, town=town, bedrooms=2)
    body = {
        "headline": "Bright two-bed flat",
        "description": "A bright flat.",
        "area_label": "Headingley",
        "rent_pence": 145000,
        "rent_frequency": "monthly",
        "available_from": AVAILABLE.isoformat(),
        **listing,
    }
    r = await client.post(f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=body)
    assert r.status_code == 201, r.text
    listing_id = UUID(r.json()["id"])
    assert await marketplace_row(engine, listing_id) is None  # drafts are never copied
    photo = await _photo(engine, media, agency, listing_id)
    r = await client.post(f"/api/v1/listings/{listing_id}/publish", headers=staff["h"])
    assert r.status_code == 200, r.text
    return prop, listing_id, photo


async def test_publish_copies_public_fields_only(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    sector = new_sector()
    town = f"Testtown {uuid.uuid4().hex[:6]}"
    await create_postcode_sector(migrator_engine, sector, town=town, lat=53.82, lng=-1.58)
    _, listing, photo = await _published(
        client,
        staff,
        migrator_engine,
        media,
        postcode=postcode_in(sector),
        town="Property Town",
        rent_pence=30000,
        rent_frequency="weekly",
        deposit_pence=150000,
    )
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None
    assert row["agency_id"] == staff["agency"]
    assert row["postcode_district"] == sector.split(" ")[0]
    assert row["postcode_sector"] == sector
    assert (row["sector_lat"], row["sector_lng"]) == (53.82, -1.58)
    assert row["town"] == town  # the sector's town wins over the property's
    assert (row["rent_pence"], row["rent_frequency"], row["rent_pcm_pence"]) == (
        30000,
        "weekly",
        130000,
    )
    assert row["deposit_pence"] == 150000
    assert row["advertiser_label"].startswith("Agency ")  # the factory's public label
    assert row["photos"] == [{"id": str(photo), "width": 1600, "height": 1067}]
    assert (row["hidden_at"], row["hidden_reason"]) == (None, None)
    assert row["published_at"] is not None


async def test_unknown_sector_keeps_the_property_town_and_no_position(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    sector = new_sector()  # never loaded into postcode_sectors
    _, listing, _ = await _published(
        client, staff, migrator_engine, media, postcode=postcode_in(sector), town="Leeds"
    )
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None
    assert (row["town"], row["sector_lat"], row["sector_lng"]) == ("Leeds", None, None)


async def test_listing_edits_photos_and_close_keep_the_copy_in_step(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    _, listing, first = await _published(client, staff, migrator_engine, media)
    h = staff["h"]
    r = await client.patch(
        f"/api/v1/listings/{listing}",
        headers=h,
        json={"headline": "New headline", "accepting_applications": False},
    )
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["headline"] == "New headline"
    assert row["accepting_applications"] is False

    # A second photo: start the upload, put the file where the browser would, complete it.
    started = await client.post(f"/api/v1/listings/{listing}/photos", headers=h)
    assert started.status_code == 201, started.text
    second = UUID(started.json()["photo_id"])
    await media.put(started.json()["upload"]["fields"]["key"], image_bytes(), "image/jpeg")
    done = await client.post(f"/api/v1/listings/{listing}/photos/{second}/complete", headers=h)
    assert done.status_code == 200, done.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and [p["id"] for p in row["photos"]] == [str(first), str(second)]

    r = await client.put(
        f"/api/v1/listings/{listing}/photos/order",
        headers=h,
        json={"photo_ids": [str(second), str(first)]},
    )
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and [p["id"] for p in row["photos"]] == [str(second), str(first)]

    r = await client.delete(f"/api/v1/listings/{listing}/photos/{second}", headers=h)
    assert r.status_code == 204, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and [p["id"] for p in row["photos"]] == [str(first)]

    r = await client.post(f"/api/v1/listings/{listing}/close", headers=h)
    assert r.status_code == 200, r.text
    assert await marketplace_row(migrator_engine, listing) is None


async def test_property_edits_and_archive_update_every_listing_of_the_property(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    sector = new_sector()
    town = f"Testtown {uuid.uuid4().hex[:6]}"
    await create_postcode_sector(migrator_engine, sector, town=town)
    prop, listing, _ = await _published(client, staff, migrator_engine, media)
    h = staff["h"]
    r = await client.patch(
        f"/api/v1/properties/{prop}",
        headers=h,
        json={
            "postcode": postcode_in(sector),
            "bedrooms": 4,
            "bathrooms": 2,
            "property_type": "house",
            "furnishing": "unfurnished",
        },
    )
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None
    assert (row["postcode_sector"], row["town"], row["bedrooms"], row["bathrooms"]) == (
        sector,
        town,
        4,
        2,
    )
    assert (row["property_type"], row["furnishing"]) == ("house", "unfurnished")

    # A reference change touches nothing public; the copy row is left as it was.
    before = row["updated_at"]
    r = await client.patch(f"/api/v1/properties/{prop}", headers=h, json={"reference": "R-1"})
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["updated_at"] == before

    # Archive needs the listing closed first; the copy is already gone and stays gone.
    await client.post(f"/api/v1/listings/{listing}/close", headers=h)
    r = await client.post(f"/api/v1/properties/{prop}/archive", headers=h)
    assert r.status_code == 200, r.text
    assert await marketplace_row(migrator_engine, listing) is None


async def test_workspace_public_label_change_relabels_its_listings(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    owner = await login_with_role(client, cognito, idp, migrator_engine, "owner_landlord")
    owner["h"] = {"X-CSRF-Token": owner["csrf"]}
    _, listing, _ = await _published(client, owner, migrator_engine, media)
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["advertiser_label"] == "Private landlord"
    r = await client.patch(
        "/api/v1/workspaces/current", headers=owner["h"], json={"name": "Renamed only"}
    )
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["advertiser_label"] == "Private landlord"
    r = await client.patch(
        "/api/v1/workspaces/current", headers=owner["h"], json={"public_label": "J. Smith"}
    )
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["advertiser_label"] == "J. Smith"


async def test_a_failing_sync_rolls_the_change_back(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, listing, _ = await _published(client, staff, migrator_engine, media)

    async def broken(db: AsyncSession, listing_id: UUID) -> None:
        raise RuntimeError("sync failed")

    monkeypatch.setattr(listings_service, "sync_marketplace_listing", broken)
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"headline": "Lost"}
    )
    assert r.status_code == 500  # the last-resort handler; the transaction never commits
    async with migrator_engine.connect() as conn:
        headline = (
            await conn.execute(text("SELECT headline FROM listings WHERE id = :l"), {"l": listing})
        ).scalar_one()
    assert headline == "Bright two-bed flat"
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["headline"] == "Bright two-bed flat"


async def test_sync_never_deletes_another_agencys_row(migrator_engine: AsyncEngine) -> None:
    a, b = await create_agency(migrator_engine), await create_agency(migrator_engine)
    listing_b = await create_listing(
        migrator_engine, b, await create_property(migrator_engine, b), status="published"
    )
    await create_listing_photo(migrator_engine, b, listing_b)
    await sync_listing(migrator_engine, b, listing_b)
    assert await marketplace_row(migrator_engine, listing_b) is not None
    # Scoped to agency A the listing is invisible, which looks like "not published": the delete
    # is limited to A's rows, so B's row survives.
    await sync_listing(migrator_engine, a, listing_b)
    assert await marketplace_row(migrator_engine, listing_b) is not None


async def test_rebuild_adds_updates_removes_and_is_idempotent(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    live = await create_listing(migrator_engine, agency, prop, status="published")
    await create_listing_photo(migrator_engine, agency, live)
    stale = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    await sync_listing(migrator_engine, agency, stale)
    drifted = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    await sync_listing(migrator_engine, agency, drifted)
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        # Closed behind the copy's back, and a copy row edited by hand.
        await conn.execute(
            text("UPDATE listings SET status = 'closed', closed_at = now() WHERE id = :l"),
            {"l": stale},
        )
        await conn.execute(
            text("UPDATE marketplace_listings SET headline = 'Tampered' WHERE listing_id = :l"),
            {"l": drifted},
        )

    async def rebuild() -> dict[str, int]:
        async with AsyncSession(app_engine) as db:
            async with db.begin():
                await db.execute(
                    text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
                )
                return (await rebuild_agency(db, agency)).as_dict()

    assert await rebuild() == {"added": 1, "updated": 1, "removed": 1}
    assert await rebuild() == {"added": 0, "updated": 0, "removed": 0}
    assert await marketplace_row(migrator_engine, live) is not None
    assert await marketplace_row(migrator_engine, stale) is None
    row = await marketplace_row(migrator_engine, drifted)
    assert row is not None and row["headline"] == "Bright two-bed flat near the river"
    # The whole-database rebuild (the command) is idempotent too.
    await rebuild_marketplace(app_engine)
    assert (await rebuild_marketplace(app_engine)).as_dict() == {
        "added": 0,
        "updated": 0,
        "removed": 0,
    }


async def test_rebuild_keeps_a_take_down(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    operator = await create_user(migrator_engine)
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO listing_moderation (listing_id, slug, agency_id, reason, note, "
                "operator_user_id) SELECT id, slug, agency_id, 'scam', 'Fake', :o "
                "FROM listings WHERE id = :l"
            ),
            {"l": listing, "o": operator},
        )
    await sync_listing(migrator_engine, agency, listing)
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["hidden_reason"] == "scam" and row["hidden_at"] is not None
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/integration/test_marketplace_sync.py`
Expected: FAIL: `ImportError` for `app.marketplace.sync` (and the factories it needs).

- [ ] **Step 3: Add the sync and call it from every trigger**

`backend/app/listings/service.py` (change):
```diff
diff --git a/backend/app/listings/service.py b/backend/app/listings/service.py
index a94efd6..a33279b 100644
--- a/backend/app/listings/service.py
+++ b/backend/app/listings/service.py
@@ -32,6 +32,7 @@ from app.listings.schemas import (
     PublicPhoto,
 )
 from app.marketplace.rules import deposit_cap_message, england_deposit_cap
+from app.marketplace.sync import sync_marketplace_listing
 from app.properties import repository as property_repo
 from app.properties.service import get_property_for_update
 
@@ -158,6 +159,7 @@ async def update_listing(ctx: Ctx, listing_id: UUID, body: ListingUpdate) -> Non
     ):
         raise Conflict("The property is let on that date. Choose a date when it is vacant.")
     await repo.update_listing(ctx.db, listing_id, values)
+    await sync_marketplace_listing(ctx.db, listing_id)
     await _audit(ctx, "listing.update", listing_id, fields=sorted(values))
 
 
@@ -205,6 +207,7 @@ async def publish(ctx: Ctx, media: MediaStore, listing_id: UUID) -> None:
     await repo.update_listing(
         ctx.db, listing_id, {"status": "published", "published_at": func.now()}
     )
+    await sync_marketplace_listing(ctx.db, listing_id)
     await _audit(ctx, "listing.publish", listing_id, photos=len(ready))
 
 
@@ -218,6 +221,7 @@ async def close(ctx: Ctx, listing_id: UUID) -> list[str]:
         listing_id,
         {"status": "closed", "closed_at": func.now(), "accepting_applications": False},
     )
+    await sync_marketplace_listing(ctx.db, listing_id)
     await _audit(ctx, "listing.close", listing_id, previous_status=row.status)
     if row.status != "published":
         return []
@@ -298,7 +302,8 @@ async def complete_photo(
     await repo.set_photo_ready(ctx.db, photo_id, processed.width, processed.height)
     if row.status == "published":
         await _copy_public(media, row, photo_id)
-        await _audit(ctx, "listing.photo_add", listing_id, photo_id=str(photo_id))
+        await sync_marketplace_listing(ctx.db, listing_id)
+    await _audit(ctx, "listing.photo_add", listing_id, photo_id=str(photo_id))
     await delete_objects(media, [source])
     ready = repo.PhotoRow(
         photo_id, listing_id, current.position, "ready", processed.width, processed.height
@@ -318,6 +323,7 @@ async def reorder_photos(ctx: Ctx, listing_id: UUID, photo_ids: list[UUID]) -> N
     order = photo_ids + [p.id for p in photos if p.status == "rejected"]
     for position, pid in enumerate(order):
         await repo.set_photo_position(ctx.db, pid, position)
+    await sync_marketplace_listing(ctx.db, listing_id)
     await _audit(ctx, "listing.update", listing_id, fields=["photo_order"])
 
 
@@ -334,6 +340,7 @@ async def delete_photo(ctx: Ctx, listing_id: UUID, photo_id: UUID) -> list[str]:
         if len(ready) <= 1:
             raise Conflict("A published listing needs at least one photo")
     await repo.delete_photo(ctx.db, photo_id)
+    await sync_marketplace_listing(ctx.db, listing_id)
     await _audit(ctx, "listing.photo_remove", listing_id, photo_id=str(photo_id))
     keys = [upload_key(ctx.agency_id, photo_id)]
     keys += [private_key(ctx.agency_id, listing_id, photo_id, size) for size in SIZES]
```

`backend/app/marketplace/sync.py` (new file):
```python
"""Keeping `marketplace_listings` in step with the source tables (spec 5.2).

`sync_marketplace_listing` runs inside the caller's transaction, under the caller's agency
scope (row-level security), so a failure rolls the triggering change back. It recomputes the
row from the source: an upsert when the listing is published, a delete otherwise. The
take-down state comes from `listing_moderation`, so a rebuild never loses it.
"""

import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, delete, literal_column, or_, select, text
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.models import Agency
from app.core.db import set_db_scope
from app.listings.models import Listing, ListingPhoto
from app.marketplace.models import ListingModeration, MarketplaceListing, PostcodeSector
from app.marketplace.rules import postcode_district, postcode_sector, rent_pcm_pence
from app.properties.models import Property

log = logging.getLogger(__name__)

# The agency the transaction is scoped to; null (so nothing matches) when no scope is set.
SCOPED_AGENCY: ColumnElement[UUID] = literal_column(
    "nullif(current_setting('app.agency_id', true), '')::uuid", type_=PgUUID(as_uuid=True)
)

# Every column the sync writes, except the key and the bookkeeping timestamp.
CONTENT_COLUMNS = (
    "slug",
    "agency_id",
    "headline",
    "description",
    "area_label",
    "postcode_district",
    "postcode_sector",
    "sector_lat",
    "sector_lng",
    "town",
    "property_type",
    "bedrooms",
    "bathrooms",
    "furnishing",
    "rent_pence",
    "rent_frequency",
    "rent_pcm_pence",
    "deposit_pence",
    "available_from",
    "accepting_applications",
    "published_at",
    "advertiser_label",
    "photos",
    "hidden_at",
    "hidden_reason",
)


async def _source(db: AsyncSession, listing_id: UUID) -> dict[str, Any] | None:
    """The public fields of a published listing, or None when it is not published (or not
    visible under the current scope)."""
    row = (
        await db.execute(
            select(
                Listing.slug,
                Listing.agency_id,
                Listing.headline,
                Listing.description,
                Listing.area_label,
                Listing.rent_pence,
                Listing.rent_frequency,
                Listing.deposit_pence,
                Listing.available_from,
                Listing.accepting_applications,
                Listing.published_at,
                Property.postcode,
                Property.town,
                Property.property_type,
                Property.bedrooms,
                Property.bathrooms,
                Property.furnishing,
                # Never the agency's (or a self-managed workspace's) internal name.
                Agency.public_label,
            )
            .join(Property, Property.id == Listing.property_id)
            .join(Agency, Agency.id == Listing.agency_id)
            .where(Listing.id == listing_id, Listing.status == "published")
        )
    ).one_or_none()
    if row is None:
        return None
    sector_code = postcode_sector(row.postcode)
    sector = (
        await db.execute(
            select(PostcodeSector.lat, PostcodeSector.lng, PostcodeSector.town).where(
                PostcodeSector.sector == sector_code
            )
        )
    ).one_or_none()
    moderation = (
        await db.execute(
            select(ListingModeration.hidden_at, ListingModeration.reason).where(
                ListingModeration.listing_id == listing_id,
                ListingModeration.restored_at.is_(None),
            )
        )
    ).one_or_none()
    photos = (
        await db.execute(
            select(ListingPhoto.id, ListingPhoto.width, ListingPhoto.height)
            .where(ListingPhoto.listing_id == listing_id, ListingPhoto.status == "ready")
            .order_by(ListingPhoto.position, ListingPhoto.created_at)
        )
    ).all()
    return {
        "slug": row.slug,
        "agency_id": row.agency_id,
        "headline": row.headline,
        "description": row.description,
        "area_label": row.area_label,
        "postcode_district": postcode_district(row.postcode),
        "postcode_sector": sector_code,
        "sector_lat": sector.lat if sector else None,
        "sector_lng": sector.lng if sector else None,
        "town": sector.town if sector else row.town,
        "property_type": row.property_type,
        "bedrooms": row.bedrooms,
        "bathrooms": row.bathrooms,
        "furnishing": row.furnishing,
        "rent_pence": row.rent_pence,
        "rent_frequency": row.rent_frequency,
        "rent_pcm_pence": rent_pcm_pence(row.rent_pence, row.rent_frequency),
        "deposit_pence": row.deposit_pence,
        "available_from": row.available_from,
        "accepting_applications": row.accepting_applications,
        "published_at": row.published_at,
        "advertiser_label": row.public_label,
        "photos": [{"id": str(p.id), "width": p.width, "height": p.height} for p in photos],
        "hidden_at": moderation.hidden_at if moderation else None,
        "hidden_reason": moderation.reason if moderation else None,
    }


async def sync_marketplace_listing(db: AsyncSession, listing_id: UUID) -> None:
    """Recompute one row of the copy in the caller's transaction (spec 5.2)."""
    values = await _source(db, listing_id)
    if values is None:
        # Only a row of the scoped agency: an id from elsewhere is never touched.
        await db.execute(
            delete(MarketplaceListing).where(
                MarketplaceListing.listing_id == listing_id,
                MarketplaceListing.agency_id == SCOPED_AGENCY,
            )
        )
        return
    stmt = pg_insert(MarketplaceListing).values(listing_id=listing_id, **values)
    excluded = stmt.excluded
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[MarketplaceListing.listing_id],
            set_={**{c: excluded[c] for c in CONTENT_COLUMNS}, "updated_at": text("now()")},
            # Unchanged rows are left alone, so updated_at means "last real change".
            where=or_(
                *(
                    getattr(MarketplaceListing, c).is_distinct_from(excluded[c])
                    for c in CONTENT_COLUMNS
                )
            ),
        )
    )


async def sync_property_listings(db: AsyncSession, property_id: UUID) -> None:
    """Every listing of a property (property edit or archive)."""
    ids = (await db.execute(select(Listing.id).where(Listing.property_id == property_id))).scalars()
    for listing_id in list(ids):
        await sync_marketplace_listing(db, listing_id)


async def sync_agency_listings(db: AsyncSession, agency_id: UUID) -> None:
    """Every listing of an agency (its public label changed)."""
    ids = (await db.execute(select(Listing.id).where(Listing.agency_id == agency_id))).scalars()
    for listing_id in list(ids):
        await sync_marketplace_listing(db, listing_id)


@dataclass
class RebuildResult:
    added: int = 0
    updated: int = 0
    removed: int = 0

    def __iadd__(self, other: "RebuildResult") -> "RebuildResult":
        self.added += other.added
        self.updated += other.updated
        self.removed += other.removed
        return self

    def as_dict(self) -> dict[str, int]:
        return {"added": self.added, "updated": self.updated, "removed": self.removed}


async def _snapshot(db: AsyncSession, agency_id: UUID) -> dict[UUID, tuple[Any, ...]]:
    columns = [getattr(MarketplaceListing, c) for c in CONTENT_COLUMNS]
    rows = await db.execute(
        select(MarketplaceListing.listing_id, *columns).where(
            MarketplaceListing.agency_id == agency_id
        )
    )
    return {r[0]: tuple(r[1:]) for r in rows}


async def rebuild_agency(db: AsyncSession, agency_id: UUID) -> RebuildResult:
    """Recompute every row of one agency. Needs the transaction scoped to `agency_id`."""
    before = await _snapshot(db, agency_id)
    await sync_agency_listings(db, agency_id)
    after = await _snapshot(db, agency_id)
    return RebuildResult(
        added=len(after.keys() - before.keys()),
        updated=sum(1 for k in after.keys() & before.keys() if after[k] != before[k]),
        removed=len(before.keys() - after.keys()),
    )


async def rebuild_marketplace(engine: AsyncEngine) -> RebuildResult:
    """`python -m app.cli rebuild-marketplace`: first load and repair. One transaction per
    agency, each scoped to that agency, so row-level security applies to every source read."""
    async with AsyncSession(engine) as db:
        async with db.begin():
            agencies = list((await db.execute(text("SELECT agencies_for_maintenance()"))).scalars())
    total = RebuildResult()
    for agency_id in agencies:
        async with AsyncSession(engine) as db:
            async with db.begin():
                await set_db_scope(db, agency_id=agency_id)
                total += await rebuild_agency(db, agency_id)
    log.info("marketplace rebuilt", extra={"fields": total.as_dict()})
    return total
```

`backend/app/properties/service.py` (change):
```diff
diff --git a/backend/app/properties/service.py b/backend/app/properties/service.py
index d6b0d8e..b1e400c 100644
--- a/backend/app/properties/service.py
+++ b/backend/app/properties/service.py
@@ -13,6 +13,7 @@ from app.core.display import display_email, display_name
 from app.core.errors import BadRequest, Conflict, NotFound
 from app.core.pagination import Page, decode_cursor, encode_cursor
 from app.listings import repository as listings_repo
+from app.marketplace.sync import sync_property_listings
 from app.properties import repository as repo
 from app.properties.repository import PropertyRow, occupancy_expr
 from app.properties.schemas import (
@@ -30,6 +31,10 @@ from app.properties.schemas import (
 __all__ = ["occupancy_expr", "get_property_for_update"]
 
 KIND = "property"
+# Property fields copied (or derived) into the public marketplace copy (spec 5.2).
+MARKETPLACE_FIELDS = frozenset(
+    {"postcode", "town", "property_type", "bedrooms", "bathrooms", "furnishing"}
+)
 
 
 async def _audit(ctx: Ctx, action: str, property_id: UUID, **metadata: object) -> None:
@@ -163,6 +168,8 @@ async def update_property(ctx: Ctx, property_id: UUID, body: PropertyUpdate) ->
     if not values:
         return
     await repo.update_property(ctx.db, property_id, values)
+    if values.keys() & MARKETPLACE_FIELDS:
+        await sync_property_listings(ctx.db, property_id)
     await _audit(ctx, "property.update", property_id, fields=sorted(values))
 
 
@@ -174,6 +181,7 @@ async def archive_property(ctx: Ctx, property_id: UUID) -> None:
     if await listings_repo.has_published_listing(ctx.db, property_id):
         raise Conflict("Close the published listing before archiving")
     await repo.archive_property(ctx.db, property_id)
+    await sync_property_listings(ctx.db, property_id)
     await _audit(ctx, "property.archive", property_id)
 
 
```

`backend/app/workspaces/service.py` (change):
```diff
diff --git a/backend/app/workspaces/service.py b/backend/app/workspaces/service.py
index 916535d..4a223f8 100644
--- a/backend/app/workspaces/service.py
+++ b/backend/app/workspaces/service.py
@@ -11,6 +11,7 @@ from app.access.service import audit
 from app.auth.deps import Ctx, UserCtx
 from app.core.db import set_db_scope
 from app.core.errors import Conflict, NotFound
+from app.marketplace.sync import sync_agency_listings
 from app.workspaces import repository as repo
 from app.workspaces.schemas import WorkspaceOut
 
@@ -104,6 +105,8 @@ async def update_current_workspace(
     """`WorkspaceUpdate` guarantees at least one non-null field."""
     values = {k: v for k, v in (("name", name), ("public_label", public_label)) if v is not None}
     await repo.update_workspace(ctx.db, ctx.agency_id, values)
+    if "public_label" in values:  # the advertiser label of every marketplace listing
+        await sync_agency_listings(ctx.db, ctx.agency_id)
     await audit(
         ctx.db,
         agency_id=ctx.agency_id,
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/integration/test_marketplace_sync.py tests/integration/test_listings_api.py tests/integration/test_listing_photos_api.py tests/integration/test_properties_api.py tests/integration/test_workspaces_api.py`
Expected: PASS (99 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/listings/service.py backend/app/marketplace/sync.py backend/app/properties/service.py backend/app/workspaces/service.py backend/tests/factories.py backend/tests/integration/test_marketplace_sync.py
git commit -m "feat(backend): keep the marketplace copy in step with listings, properties and workspaces" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task D-4: `rebuild-marketplace` and `import-postcodes`

**Depends on:** D-3.

**Files:**
- Create: `backend/app/marketplace/postcodes.py`, `backend/tests/fixtures/onspd_names.csv`, `backend/tests/fixtures/onspd_sample.csv`, `backend/tests/integration/test_postcode_import.py`
- Modify: `backend/app/cli.py`

**Interfaces:**
- Consumes: `rebuild_marketplace` (D-3); `normalise_postcode`; `PostcodeSector`, `Postcode`.
- Produces: `app.marketplace.postcodes`: `import_postcodes(engine, path, names_paths) -> ImportResult(postcodes, sectors, skipped, marketplace)`, `read_names(paths)`, `live_postcodes(path, names, skipped)`, `PostcodeFileError`; CLI commands `rebuild-marketplace` (in `APP_USER_COMMANDS`) and `import-postcodes <file> --names <csv>...` (owner role).

What this task proves: the import loads live GB postcodes only, computes each sector's centre and town, replaces rather than appends, and repositions existing copy rows; a file without the ONSPD columns is refused with the missing names; the import runs as the owner and the rebuild as the runtime role, both printing JSON.

- [ ] **Step 1: Write the failing tests**

`backend/tests/fixtures/onspd_names.csv` (new file):
```csv
code,name
E63000001,Leeds
E63000002,London
E08000035,Leeds
E09000030,Tower Hamlets
W06000015,Cardiff
S12000036,City of Edinburgh
```

`backend/tests/fixtures/onspd_sample.csv` (new file):
```csv
pcd,pcds,dointr,doterm,oslaua,ctry,bua24,lat,long
LS6 2AB,LS6 2AB,198001,,E08000035,E92000001,E63000001,53.820000,-1.580000
LS6 2AD,LS6 2AD,198001,,E08000035,E92000001,E63000001,53.822000,-1.582000
LS6 3AA,LS6 3AA,198001,,E08000035,E92000001,E63000001,53.830000,-1.570000
LS6 2ZZ,LS6 2ZZ,198001,201901,E08000035,E92000001,E63000001,53.900000,-1.600000
LS1 4AP,LS1 4AP,198001,,E08000035,E92000001,E63000001,53.796000,-1.547000
E14 5AB,E14 5AB,198001,,E09000030,E92000001,E63000002,51.505000,-0.020000
CF101AA,CF10 1AA,198001,,W06000015,W92000004,,51.480000,-3.180000
EH1 1AA,EH1 1AA,198001,,S12000036,S92000003,S63999999,55.950000,-3.190000
BT1 1AA,BT1 1AA,198001,,N09000003,N92000002,,54.600000,-5.930000
GY1 1AA,GY1 1AA,198001,,L99999999,L93000001,,49.450000,-2.540000
AB1 0AA,AB1 0AA,198001,,S12000033,S92000003,,99.999999,0.000000
```

`backend/tests/integration/test_postcode_import.py` (new file):
```python
"""import-postcodes on a small ONSPD-shaped fixture, and rebuild-marketplace from the CLI."""

import argparse
import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import cli
from app.core.config import Settings
from app.marketplace.postcodes import PostcodeFileError, import_postcodes
from tests.factories import (
    create_agency,
    create_listing,
    create_listing_photo,
    create_property,
    marketplace_row,
    sync_listing,
)

pytestmark = pytest.mark.integration
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SAMPLE = FIXTURES / "onspd_sample.csv"
NAMES = FIXTURES / "onspd_names.csv"


async def _rows(engine: AsyncEngine, sql: str) -> list[tuple[Any, ...]]:
    async with engine.connect() as conn:
        return [tuple(r) for r in await conn.execute(text(sql))]


async def test_import_loads_live_gb_postcodes_and_sector_centres(
    migrator_engine: AsyncEngine,
) -> None:
    result = await import_postcodes(migrator_engine, SAMPLE, [NAMES])
    assert (result.postcodes, result.sectors, result.skipped) == (7, 6, 4)
    postcodes = await _rows(migrator_engine, "SELECT postcode, sector FROM postcodes ORDER BY 1")
    assert postcodes == [
        ("CF10 1AA", "CF10 1"),
        ("E14 5AB", "E14 5"),
        ("EH1 1AA", "EH1 1"),
        ("LS1 4AP", "LS1 4"),
        ("LS6 2AB", "LS6 2"),
        ("LS6 2AD", "LS6 2"),
        ("LS6 3AA", "LS6 3"),
    ]
    sectors = await _rows(
        migrator_engine, "SELECT sector, district, town, lat, lng FROM postcode_sectors ORDER BY 1"
    )
    assert sectors == [
        ("CF10 1", "CF10", "Cardiff", 51.48, -3.18),  # no built-up area: the district's name
        ("E14 5", "E14", "London", 51.505, -0.02),
        ("EH1 1", "EH1", "City of Edinburgh", 55.95, -3.19),  # unknown area code: district
        ("LS1 4", "LS1", "Leeds", 53.796, -1.547),
        ("LS6 2", "LS6", "Leeds", 53.821, -1.581),  # mean of the two live postcodes
        ("LS6 3", "LS6", "Leeds", 53.83, -1.57),
    ]
    # Terminated, Northern Ireland, Channel Islands and no-grid-reference rows are skipped.
    assert not {"LS6 2ZZ", "BT1 1AA", "GY1 1AA", "AB1 0AA"} & {p for p, _ in postcodes}


async def test_import_replaces_the_tables_and_repositions_marketplace_rows(
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency, postcode="LS6 2XY", town="Headingley")
    listing = await create_listing(migrator_engine, agency, prop, status="published")
    await create_listing_photo(migrator_engine, agency, listing)
    async with migrator_engine.begin() as conn:
        await conn.execute(text("DELETE FROM postcodes"))
        await conn.execute(text("DELETE FROM postcode_sectors WHERE sector = 'LS6 2'"))
    await sync_listing(migrator_engine, agency, listing)
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and (row["town"], row["sector_lat"]) == ("Headingley", None)

    await import_postcodes(migrator_engine, SAMPLE, [NAMES])
    again = await import_postcodes(migrator_engine, SAMPLE, [NAMES])
    assert (again.postcodes, again.sectors) == (7, 6)  # replaced, not appended
    assert again.marketplace.as_dict() == {"added": 0, "updated": 0, "removed": 0}
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None
    assert (row["town"], row["sector_lat"], row["sector_lng"]) == ("Leeds", 53.821, -1.581)


async def test_a_file_without_the_onspd_columns_is_refused(
    migrator_engine: AsyncEngine, tmp_path: Path
) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text("postcode,latitude\nLS6 2AB,53.8\n")
    with pytest.raises(PostcodeFileError, match="missing columns: pcds, doterm"):
        await import_postcodes(migrator_engine, bad, [NAMES])
    assert await _rows(migrator_engine, "SELECT count(*) FROM postcodes") != [(0,)]


async def test_cli_commands_use_the_right_roles(
    settings: Settings,
    migrator_engine: AsyncEngine,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert "rebuild-marketplace" in cli.APP_USER_COMMANDS
    assert "import-postcodes" not in cli.APP_USER_COMMANDS  # writes reference data: the owner
    seen: list[str] = []
    real = cli.create_async_engine

    def spy(url: Any, **kw: Any) -> Any:
        seen.append(str(url))
        return real(url, **kw)

    monkeypatch.setattr(cli, "create_async_engine", spy)
    await cli._run(
        argparse.Namespace(command="import-postcodes", file=SAMPLE, names=[NAMES]), settings
    )
    out = json.loads(capsys.readouterr().out)
    assert (out["postcodes"], out["sectors"], out["skipped"]) == (7, 6, 4)
    await cli._run(argparse.Namespace(command="rebuild-marketplace"), settings)
    assert json.loads(capsys.readouterr().out) == {"added": 0, "updated": 0, "removed": 0}
    assert seen == [settings.migrator_database_url, settings.database_url]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (from `backend/`): `uv run pytest -q tests/integration/test_postcode_import.py`
Expected: FAIL: `ModuleNotFoundError: app.marketplace.postcodes`.

- [ ] **Step 3: Add the import and the two commands**

`backend/app/cli.py` (change):
```diff
diff --git a/backend/app/cli.py b/backend/app/cli.py
index a6dbf32..cba25c6 100644
--- a/backend/app/cli.py
+++ b/backend/app/cli.py
@@ -17,6 +17,8 @@ from app.access.slugs import unique_agency_slug
 from app.auth.idp import CognitoIdentityProvider, IdentityProvider
 from app.core.config import Settings, get_settings
 from app.core.db import set_db_scope
+from app.marketplace.postcodes import PostcodeFileError, import_postcodes
+from app.marketplace.sync import rebuild_marketplace
 from app.people.erasure import RetryRefused, retry_erasure_disable
 from app.people.retention import purge_applications
 
@@ -104,7 +106,9 @@ def export_openapi(path: Path) -> None:
 
 
 # Maintenance commands run as the runtime role (subject to row-level security), not the owner.
-APP_USER_COMMANDS = frozenset({"retry-erasure-disable", "purge-applications"})
+APP_USER_COMMANDS = frozenset(
+    {"retry-erasure-disable", "purge-applications", "rebuild-marketplace"}
+)
 
 
 async def _run(
@@ -145,6 +149,12 @@ async def _run(
                     engine, retention_days=settings.application_retention_days
                 )
             print(json.dumps({"purged": purged}))
+        elif args.command == "rebuild-marketplace":
+            print(json.dumps((await rebuild_marketplace(engine)).as_dict()))
+        elif args.command == "import-postcodes":
+            # The owner role: the reference tables are read-only for the runtime role.
+            result = await import_postcodes(engine, args.file, args.names)
+            print(json.dumps(result.as_dict()))
     finally:
         await engine.dispose()
 
@@ -160,6 +170,10 @@ def main() -> None:
     retry = sub.add_parser("retry-erasure-disable")
     retry.add_argument("user_id", type=UUID)
     sub.add_parser("purge-applications")
+    sub.add_parser("rebuild-marketplace")
+    imp = sub.add_parser("import-postcodes")
+    imp.add_argument("file", type=Path)
+    imp.add_argument("--names", required=True, action="append", type=Path)
     exp = sub.add_parser("export-openapi")
     exp.add_argument("--out", required=True, type=Path)
     args = parser.parse_args()
@@ -168,7 +182,7 @@ def main() -> None:
         return
     try:
         asyncio.run(_run(args, get_settings()))
-    except (SeedRefused, RetryRefused) as exc:
+    except (SeedRefused, RetryRefused, PostcodeFileError) as exc:
         print(f"error: {exc}", file=sys.stderr)
         raise SystemExit(1) from None
     except TimeoutError:
```

`backend/app/marketplace/postcodes.py` (new file):
```python
"""`python -m app.cli import-postcodes <onspd.csv> --names <names.csv> ...` (spec 5.3).

Loads live (not terminated) GB postcodes from the ONS Postcode Directory into `postcodes` and
computes `postcode_sectors` (centre = mean of its postcodes). Northern Ireland (BT) postcodes,
the Channel Islands, the Isle of Man and postcodes without a grid reference are skipped.

The file is read twice (sectors first, then postcodes) so memory stays small. Columns are found
by header name: `pcds`, `doterm`, `ctry`, `oslaua`, `lat`, `long`, and the built-up area column
(`bua` plus two digits, for example `bua24`) when present. Town names come from `--names`
files (the ONSPD "Documents" lookups for built-up areas and local authority districts): each a
CSV with a header row whose first two columns are a code and its name. A postcode's town is its
built-up area name, else its local authority district name; a sector's town is the most common
town of its postcodes (alphabetical on a tie).

Both tables are replaced in one transaction; then every `marketplace_listings` row is
recomputed (sector position and town) by the rebuild.
"""

import csv
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.marketplace.models import Postcode, PostcodeSector
from app.marketplace.rules import postcode_district, postcode_sector
from app.marketplace.sync import RebuildResult, rebuild_marketplace
from app.properties.schemas import normalise_postcode

GB_COUNTRIES = frozenset({"E92000001", "S92000003", "W92000004"})
NO_GRID_REFERENCE = 99.0  # ONSPD gives latitude 99.999999 when there is no grid reference
REQUIRED_COLUMNS = ("pcds", "doterm", "ctry", "oslaua", "lat", "long")
BUA_COLUMN = re.compile(r"bua\d{2}")
BATCH = 5000


class PostcodeFileError(Exception):
    """The file is not an ONSPD extract this command understands."""


@dataclass(frozen=True)
class LivePostcode:
    postcode: str
    lat: float
    lng: float
    town: str


@dataclass
class _SectorAccumulator:
    lat_sum: float = 0.0
    lng_sum: float = 0.0
    count: int = 0
    towns: Counter[str] = field(default_factory=Counter)


@dataclass(frozen=True)
class ImportResult:
    postcodes: int
    sectors: int
    skipped: int
    marketplace: RebuildResult

    def as_dict(self) -> dict[str, object]:
        return {
            "postcodes": self.postcodes,
            "sectors": self.sectors,
            "skipped": self.skipped,
            "marketplace": self.marketplace.as_dict(),
        }


def read_names(paths: list[Path]) -> dict[str, str]:
    names: dict[str, str] = {}
    for path in paths:
        with path.open(newline="", encoding="utf-8-sig") as f:
            rows = csv.reader(f)
            next(rows, None)  # header
            for row in rows:
                if len(row) >= 2 and row[0].strip() and row[1].strip():
                    names[row[0].strip()] = row[1].strip()
    return names


def live_postcodes(path: Path, names: dict[str, str], skipped: list[int]) -> Iterator[LivePostcode]:
    """Live GB postcodes with a position. Increments skipped[0] for every other row."""
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        missing = [c for c in REQUIRED_COLUMNS if c not in headers]
        if missing:
            raise PostcodeFileError(f"missing columns: {', '.join(missing)}")
        bua = next((h for h in headers if BUA_COLUMN.fullmatch(h)), None)
        for row in reader:
            try:
                lat, lng = float(row["lat"]), float(row["long"])
                postcode = normalise_postcode(row["pcds"])
            except ValueError:
                skipped[0] += 1
                continue
            if row["doterm"].strip() or row["ctry"] not in GB_COUNTRIES or lat >= NO_GRID_REFERENCE:
                skipped[0] += 1
                continue
            area = names.get(row[bua].strip()) if bua else None
            town = area or names.get(row["oslaua"].strip())
            yield LivePostcode(postcode, lat, lng, town or postcode_district(postcode))


def _sectors(path: Path, names: dict[str, str]) -> dict[str, _SectorAccumulator]:
    sectors: dict[str, _SectorAccumulator] = {}
    for p in live_postcodes(path, names, [0]):
        acc = sectors.setdefault(postcode_sector(p.postcode), _SectorAccumulator())
        acc.lat_sum += p.lat
        acc.lng_sum += p.lng
        acc.count += 1
        acc.towns[p.town] += 1
    return sectors


def _sector_town(towns: Counter[str]) -> str:
    return sorted(towns.items(), key=lambda kv: (-kv[1], kv[0]))[0][0][:100]


async def import_postcodes(
    engine: AsyncEngine, path: Path, names_paths: list[Path]
) -> ImportResult:
    """Run with the owner role (the reference tables are read-only for the runtime role)."""
    names = read_names(names_paths)
    sectors = _sectors(path, names)
    skipped = [0]
    count = 0
    async with AsyncSession(engine) as db:
        async with db.begin():
            await db.execute(delete(Postcode))
            await db.execute(delete(PostcodeSector))
            rows = [
                {
                    "sector": code,
                    "district": code.split(" ", 1)[0],
                    "town": _sector_town(acc.towns),
                    "lat": round(acc.lat_sum / acc.count, 6),
                    "lng": round(acc.lng_sum / acc.count, 6),
                }
                for code, acc in sorted(sectors.items())
            ]
            for start in range(0, len(rows), BATCH):
                await db.execute(insert(PostcodeSector), rows[start : start + BATCH])
            batch: list[dict[str, object]] = []
            for p in live_postcodes(path, names, skipped):
                batch.append(
                    {
                        "postcode": p.postcode,
                        "sector": postcode_sector(p.postcode),
                        "lat": p.lat,
                        "lng": p.lng,
                    }
                )
                if len(batch) >= BATCH:
                    await db.execute(insert(Postcode), batch)
                    count += len(batch)
                    batch = []
            if batch:
                await db.execute(insert(Postcode), batch)
                count += len(batch)
    marketplace = await rebuild_marketplace(engine)
    return ImportResult(count, len(sectors), skipped[0], marketplace)
```

- [ ] **Step 4: Run the tests and the gate**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q tests/integration/test_postcode_import.py tests/integration/test_cli.py tests/integration/test_retention.py`
Expected: PASS (22 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/cli.py backend/app/marketplace/postcodes.py backend/tests/fixtures/onspd_names.csv backend/tests/fixtures/onspd_sample.csv backend/tests/integration/test_postcode_import.py
git commit -m "feat(backend): rebuild-marketplace and import-postcodes commands" \
  --trailer "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" --trailer "Claude-Session: https://claude.ai/code/session_01D7GexYvpmShBi1HqMicQ24"
```

---

### Task D-5: Part 01 verification

**Depends on:** D-4.

**Files:** none changed (fix any failure in the task that introduced it, with its own commit).

**Interfaces:**
- Consumes: everything above.
- Produces: a branch ready for part 02.

- [ ] **Step 1: Full backend suite, lint, format and types**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest --cov=app --cov-report=term-missing --cov-fail-under=85 -q`
Expected: PASS (about 820 tests), coverage at least 85%. If `test_rotated_token_is_saved_even_if_the_request_is_cancelled` fails, re-run it alone (overview note 32).

- [ ] **Step 2: OpenAPI drift check (the CI step)**

Run (from the repository root): `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && git diff --exit-code -- frontend/openapi.json frontend/src/api/schema.d.ts`
Expected: exit code 0.

- [ ] **Step 3: Frontend still green**

Run (from `frontend/`): `npm run lint && npm run typecheck && npm test`
Expected: PASS (294 tests).

- [ ] **Step 4: No em dash added**

Run (from the repository root): `git diff $(git merge-base main HEAD) HEAD | perl -CSD -ne 'print if /^\+/ && /\x{2014}/'`
Expected: no output.

---

## Self-review against the spec

| Spec item | Where |
|---|---|
| 5.1 copy columns, public fields only, never address, full postcode, names, internal references | D-1 `test_the_copy_holds_public_columns_only`; `_source` in `sync.py` |
| `postcode_district`, `postcode_sector` derivation | `rules.py`; `test_district_and_sector` |
| `sector_lat`, `sector_lng` null when unknown (and NI, never loaded) | `test_unknown_sector_keeps_the_property_town_and_no_position`; import skips BT |
| `town` from the sector when known, else the property town | `test_publish_copies_public_fields_only`, `test_unknown_sector_...` |
| `rent_pcm_pence` (weekly x 52 / 12, nearest penny) | `test_rent_per_month` |
| `advertiser_label` as today | `test_publish_copies_public_fields_only`, `test_workspace_public_label_change_relabels_its_listings` |
| `photos`: ready photos in order with sizes | `test_listing_edits_photos_and_close_keep_the_copy_in_step` |
| `hidden_at`, `hidden_reason` kept by rebuild (moderation record) | `test_rebuild_keeps_a_take_down` |
| 5.2 sync in the same transaction; rollback on failure | `test_a_failing_sync_rolls_the_change_back` |
| Triggers: publish, update, close, photo add, remove, reorder | `test_publish_...`, `test_listing_edits_photos_and_close_...` |
| Property update (postcode, town, type, bedrooms, bathrooms, furnishing) and archive | `test_property_edits_and_archive_update_every_listing_of_the_property` |
| Agency name change (advertiser label) | `test_workspace_public_label_change_relabels_its_listings`; overview note 11 |
| Erasure and retention purges | Overview note 10 (no path removes listings or properties) |
| `rebuild-marketplace` reports added, updated, removed | `test_rebuild_adds_updates_removes_and_is_idempotent`, `test_cli_commands_use_the_right_roles` |
| 5.3 `import-postcodes`, live GB only, sector centre as mean, district, town | `test_import_loads_live_gb_postcodes_and_sector_centres` |
| Import replaces both tables in one transaction, then recomputes the copy | `test_import_replaces_the_tables_and_repositions_marketplace_rows` |
| 5.4 deposit optional, not negative, England cap and message, other nations not-negative only | `test_listing_deposit.py`, `test_marketplace_rules.py` |
| Deposit shown on the public payload | `test_public_listing_payload_shows_the_deposit` |
| Copy has no RLS; the API role may select the reference data | `test_new_tables_have_no_row_level_security`, `test_runtime_role_grants` |

Placeholder scan: no "TBD", "TODO", "similar to Task", or step without its code. Names used across tasks match the overview's contracts. Every diff and file above was generated from commits that were applied and tested in order in a scratch clone (results in the overview).
