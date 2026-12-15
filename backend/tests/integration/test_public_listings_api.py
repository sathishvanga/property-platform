from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import boto3
import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from moto import mock_aws
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.media import S3MediaStore
from app.listings.schemas import PublicListingOut
from app.main import create_app
from tests.auth_helpers import login_with_role
from tests.factories import (
    create_agency,
    create_listing,
    create_listing_photo,
    create_property,
    random_slug,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
SPEC_FIELDS = {
    "slug",
    "agency",
    "headline",
    "description",
    "area_label",
    "postcode_district",
    "property_type",
    "bedrooms",
    "bathrooms",
    "furnishing",
    "rent_pence",
    "rent_frequency",
    "deposit_pence",  # spec 2026-12-16, 5.4
    "available_from",
    "accepting_applications",
    "photos",
}


def test_public_model_has_exactly_the_spec_fields() -> None:
    assert set(PublicListingOut.model_fields) == SPEC_FIELDS
    assert PublicListingOut.model_config.get("extra") == "forbid"


async def test_published_listing_payload(client: AsyncClient, migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine, "Example Lettings", "example-lettings")
    prop = await create_property(
        migrator_engine,
        agency,
        address_line1="Flat 3, 12 Secret Street",
        postcode="E14 5AB",
        reference="INTERNAL-9",
    )
    slug = random_slug()
    listing = await create_listing(migrator_engine, agency, prop, status="published", slug=slug)
    second = await create_listing_photo(
        migrator_engine, agency, listing, position=1, width=800, height=600
    )
    first = await create_listing_photo(migrator_engine, agency, listing, position=0)
    await create_listing_photo(migrator_engine, agency, listing, position=2, status="pending")

    r = await client.get(f"/api/v1/public/listings/{slug}")  # no session at all
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "public, max-age=60"
    body = r.json()
    assert set(body) == SPEC_FIELDS
    assert body["agency"] == {"name": "Example Lettings", "slug": "example-lettings"}
    assert body["postcode_district"] == "E14"
    assert body["photos"] == [
        {
            "large_url": f"https://media.test/media/{slug}/{first}/large.webp",
            "thumb_url": f"https://media.test/media/{slug}/{first}/thumb.webp",
            "width": 1600,
            "height": 1067,
        },
        {
            "large_url": f"https://media.test/media/{slug}/{second}/large.webp",
            "thumb_url": f"https://media.test/media/{slug}/{second}/thumb.webp",
            "width": 800,
            "height": 600,
        },
    ]
    text_body = r.text
    for private in ("Secret Street", "INTERNAL-9", "5AB", str(prop), str(agency)):
        assert private not in text_body


@pytest.mark.parametrize("status", ["draft", "closed"])
async def test_unpublished_or_unknown_slug_is_404(
    client: AsyncClient, migrator_engine: AsyncEngine, status: str
) -> None:
    agency = await create_agency(migrator_engine)
    slug = random_slug()
    await create_listing(
        migrator_engine,
        agency,
        await create_property(migrator_engine, agency),
        status=status,
        slug=slug,
    )
    assert (await client.get(f"/api/v1/public/listings/{slug}")).status_code == 404
    assert (await client.get("/api/v1/public/listings/NoSuchSlug12")).status_code == 404
    assert (await client.get("/api/v1/public/listings/bad-slug!")).status_code == 404


async def test_public_listing_is_rate_limited_per_ip(
    app: Any, client: AsyncClient, migrator_engine: AsyncEngine
) -> None:
    app.state.settings.rate_limit_public_per_minute = 2
    app.state.settings.trusted_proxy_hops = 1
    ip = {"X-Forwarded-For": f"203.0.113.{uuid4().int % 250}"}  # a fresh client address
    url = "/api/v1/public/listings/NoSuchSlug99"
    codes = [(await client.get(url, headers=ip)).status_code for _ in range(3)]
    assert codes == [404, 404, 429]


@pytest.fixture
def moto_media(settings: Settings) -> Iterator[S3MediaStore]:
    with mock_aws():
        s3 = boto3.client("s3", region_name="eu-west-2")
        s3.create_bucket(
            Bucket=settings.media_bucket,
            CreateBucketConfiguration={"LocationConstraint": "eu-west-2"},
        )
        yield S3MediaStore(settings, client=s3)


async def test_publish_and_close_with_moto_s3(
    settings: Settings,
    idp: FakeIdentityProvider,
    cognito: FakeCognito,
    moto_media: S3MediaStore,
    migrator_engine: AsyncEngine,
) -> None:
    """The same flow against an S3 API (moto): public copies appear on publish, go on close."""
    app = create_app(settings, idp=idp, http_transport=cognito.transport(), media=moto_media)
    async with LifespanManager(app) as manager:
        async with AsyncClient(
            transport=ASGITransport(app=manager.app), base_url="http://test"
        ) as c:
            me = await login_with_role(c, cognito, idp, migrator_engine, "agency_staff")
            h = {"X-CSRF-Token": me["csrf"]}
            agency = me["agency"]
            slug = random_slug()
            listing = await create_listing(
                migrator_engine,
                agency,
                await create_property(migrator_engine, agency),
                slug=slug,
            )
            photo = await create_listing_photo(migrator_engine, agency, listing)
            for size in ("large", "thumb"):
                await moto_media.put(
                    f"private/{agency}/{listing}/{photo}/{size}.webp", b"w", "image/webp"
                )
            assert (
                await c.post(f"/api/v1/listings/{listing}/publish", headers=h)
            ).status_code == 200
            assert await moto_media.get(f"public/{slug}/{photo}/large.webp") == b"w"
            head = moto_media._client.head_object(
                Bucket=settings.media_bucket, Key=f"public/{slug}/{photo}/large.webp"
            )
            assert head["CacheControl"] == "public, max-age=3600"
            assert head["ContentType"] == "image/webp"
            assert (await c.get(f"/api/v1/public/listings/{slug}")).status_code == 200
            assert (await c.post(f"/api/v1/listings/{listing}/close", headers=h)).status_code == 200
            assert (await c.get(f"/api/v1/public/listings/{slug}")).status_code == 404
    s3: Any = moto_media._client
    keys = {o["Key"] for o in s3.list_objects_v2(Bucket=settings.media_bucket).get("Contents", [])}
    assert keys == {
        f"private/{agency}/{listing}/{photo}/large.webp",
        f"private/{agency}/{listing}/{photo}/thumb.webp",
    }
