from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.listings.schemas import PublicPhoto
from app.properties.schemas import Furnishing, PropertyType, RentFrequency

ReportReason = Literal["scam", "discriminatory", "misleading", "already_let", "offensive", "other"]
SortOrder = Literal["newest", "price_asc", "price_desc", "nearest"]
LocationKind = Literal["town", "district", "area"]
RADII_MILES = (0.5, 1.0, 3.0, 5.0, 10.0, 20.0)
PAGE_SIZE = 24
# One sitemap file holds at most 50,000 URLs (sitemaps.org).
SITEMAP_MAX_LISTINGS = 50_000


class MarketplaceCardOut(BaseModel):
    """One search result (spec 6.1). Public fields only."""

    model_config = ConfigDict(extra="forbid")
    slug: str
    headline: str
    town: str
    postcode_district: str
    area_label: str
    rent_pence: int
    rent_frequency: RentFrequency
    rent_pcm_pence: int
    bedrooms: int
    property_type: PropertyType
    available_from: date
    accepting_applications: bool
    advertiser_label: str
    # A letting agent (true) or a private landlord (false): `AdvertiserOut.is_agent` of the listing.
    advertiser_is_agent: bool
    photo: PublicPhoto | None
    # Rounded to the nearest half mile (at least 0.5); only when searching near a place.
    distance_miles: float | None


class SearchOut(BaseModel):
    items: list[MarketplaceCardOut]
    page: int
    page_size: int
    total: int
    total_pages: int


class AdvertiserOut(BaseModel):
    """What the advertiser states about itself (spec 12, D29). Never checked by the platform."""

    is_agent: bool
    redress_scheme: str | None
    redress_number: str
    cmp_state: str
    cmp_scheme: str | None
    cmp_number: str
    fees_url: str


class ListingFields(BaseModel):
    """The public fields of a listing, from the copy: spec 5.1 without the internal columns.
    Shared by the public listing and the operator's view of it."""

    model_config = ConfigDict(extra="forbid")
    slug: str
    headline: str
    description: str
    area_label: str
    town: str
    postcode_district: str
    property_type: PropertyType
    bedrooms: int
    bathrooms: int
    furnishing: Furnishing
    rent_pence: int
    rent_frequency: RentFrequency
    rent_pcm_pence: int
    deposit_pence: int | None
    available_from: date
    accepting_applications: bool
    published_at: datetime
    advertiser_label: str
    photos: list[PublicPhoto]
    apply_path: str


class MarketplaceListingOut(ListingFields):
    """The full public listing, with what its advertiser states (spec 12, D29)."""

    advertiser: AdvertiserOut | None = None


class LocationOut(BaseModel):
    kind: LocationKind
    name: str


class DistrictCountOut(BaseModel):
    district: str
    slug: str
    count: int


class TownCountOut(BaseModel):
    name: str
    slug: str
    count: int
    districts: list[DistrictCountOut]


class AreasOut(BaseModel):
    towns: list[TownCountOut]


class SitemapEntryOut(BaseModel):
    slug: str
    updated_at: datetime  # the last real change of the public copy


class SitemapOut(BaseModel):
    """Live listings for sitemap.xml, newest first, at most SITEMAP_MAX_LISTINGS."""

    listings: list[SitemapEntryOut]


class ReportIn(BaseModel):
    """Public report form (spec 7.1). `website` is a honeypot that people never fill in."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    slug: str = Field(pattern=r"^[A-Za-z0-9]{12}$")
    reason: ReportReason
    note: str | None = Field(None, max_length=1000)
    contact_email: EmailStr | None = None
    website: str | None = Field(None, max_length=200)

    @field_validator("note", "contact_email", "website", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value


class ReportReceivedOut(BaseModel):
    received: bool = True


# ---- Operator API (spec 7.3): public listing fields and report contents only ----


# Why the public cannot see a listing that is on the marketplace. Null: they can.
NotPublic = Literal["taken_down", "suspended", "waiting", "refused"]


class OperatorListingOut(ListingFields):
    not_public: NotPublic | None
    hidden_at: datetime | None
    hidden_reason: ReportReason | None


class ModerationOut(BaseModel):
    reason: ReportReason
    note: str
    hidden_at: datetime


class ReportOut(BaseModel):
    id: UUID
    reason: ReportReason
    note: str | None
    contact_email: str | None
    created_at: datetime


class OperatorListingDetailOut(BaseModel):
    slug: str
    listing: OperatorListingOut | None  # None when it is no longer on the marketplace
    moderation: ModerationOut | None
    open_reports: list[ReportOut]


class ReportGroupOut(BaseModel):
    slug: str
    headline: str | None
    town: str | None
    on_marketplace: bool
    hidden: bool
    not_public: NotPublic | None  # also null when it is not on the marketplace
    open_reports: int
    reasons: dict[str, int]
    latest_report_at: datetime


class ReportGroupsOut(BaseModel):
    items: list[ReportGroupOut]
    page: int
    total: int
    total_pages: int


class TakeDownIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: ReportReason
    note: str = Field(min_length=1, max_length=1000)


class RestoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    note: str = Field(min_length=1, max_length=1000)
