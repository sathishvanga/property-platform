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
    # The operator who added this one in the console; null when added by command.
    granted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )


class MarketplaceAdvertiser(Base):
    """Who advertises and whether the public may see their listings (spec 12, D13). Written
    only by the trigger `agencies_advertiser_sync`; the app reads it."""

    __tablename__ = "marketplace_advertisers"
    agency_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
    )
    live: Mapped[bool] = mapped_column(Boolean)
    is_agent: Mapped[bool] = mapped_column(Boolean)
    redress_scheme: Mapped[str | None] = mapped_column(Text)
    redress_number: Mapped[str] = mapped_column(Text, server_default="")
    cmp_state: Mapped[str] = mapped_column(Text, server_default="not_recorded")
    cmp_scheme: Mapped[str | None] = mapped_column(Text)
    cmp_number: Mapped[str] = mapped_column(Text, server_default="")
    fees_url: Mapped[str] = mapped_column(Text, server_default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
