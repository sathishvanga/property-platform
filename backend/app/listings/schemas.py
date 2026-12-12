from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.properties.schemas import Furnishing, PropertyType, RentFrequency

ListingStatus = Literal["draft", "published", "closed"]
PhotoStatus = Literal["pending", "ready", "rejected"]
MAX_RENT_PENCE = 100_000_000


class ListingIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    headline: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=5000)
    area_label: str = Field(min_length=1, max_length=80)
    rent_pence: int = Field(gt=0, le=MAX_RENT_PENCE)
    rent_frequency: RentFrequency
    available_from: date
    accepting_applications: bool = True


class ListingUpdate(BaseModel):
    """Only the fields sent are changed; none of them may be null."""

    model_config = ConfigDict(str_strip_whitespace=True)
    headline: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, min_length=1, max_length=5000)
    area_label: str | None = Field(None, min_length=1, max_length=80)
    rent_pence: int | None = Field(None, gt=0, le=MAX_RENT_PENCE)
    rent_frequency: RentFrequency | None = None
    available_from: date | None = None
    accepting_applications: bool | None = None

    @model_validator(mode="after")
    def _not_null(self) -> Self:
        nulled = [f for f in self.model_fields_set if getattr(self, f) is None]
        if nulled:
            raise ValueError(f"These fields cannot be empty: {', '.join(sorted(nulled))}")
        return self


class PhotoOut(BaseModel):
    id: UUID
    position: int
    status: PhotoStatus
    width: int | None
    height: int | None
    thumb_url: str | None  # presigned private URLs (5 minutes), null unless ready
    large_url: str | None


class ListingOut(BaseModel):
    id: UUID
    property_id: UUID
    property_address: str
    slug: str
    status: ListingStatus
    headline: str
    description: str
    area_label: str
    rent_pence: int
    rent_frequency: RentFrequency
    available_from: date
    accepting_applications: bool
    published_at: datetime | None
    closed_at: datetime | None
    photos: list[PhotoOut]
    apply_path: str


class PresignedPostOut(BaseModel):
    url: str
    fields: dict[str, str]


class PhotoUploadOut(BaseModel):
    photo_id: UUID
    upload: PresignedPostOut


class PhotoOrderIn(BaseModel):
    photo_ids: list[UUID] = Field(max_length=20)


class PublicAgency(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    slug: str


class PublicPhoto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    large_url: str
    thumb_url: str
    width: int
    height: int


class PublicListingOut(BaseModel):
    """Spec section 8, exactly. Never add address, landlord, tenant or internal fields."""

    model_config = ConfigDict(extra="forbid")
    slug: str
    agency: PublicAgency
    headline: str
    description: str
    area_label: str
    postcode_district: str
    property_type: PropertyType
    bedrooms: int
    bathrooms: int
    furnishing: Furnishing
    rent_pence: int
    rent_frequency: RentFrequency
    available_from: date
    accepting_applications: bool
    photos: list[PublicPhoto]
