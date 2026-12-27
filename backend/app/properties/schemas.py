import re
from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

Jurisdiction = Literal["england", "wales", "scotland", "northern_ireland"]
PropertyType = Literal["flat", "house", "maisonette", "bungalow", "studio", "room", "other"]
Furnishing = Literal["furnished", "part_furnished", "unfurnished"]
ApprovalAuthority = Literal["landlord", "agency"]
Occupancy = Literal["occupied", "vacant"]
TenancyStatus = Literal["draft", "active", "ended", "cancelled"]
RentFrequency = Literal["monthly", "weekly"]
MembershipStatusOut = Literal["pending", "active", "removed"]
AccessRole = Literal["agency_admin", "agency_staff"]

# Outward code, space, inward code; the same rule is a CHECK constraint on properties.postcode.
POSTCODE_PATTERN = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]? [0-9][A-Z]{2}")


def normalise_postcode(raw: str) -> str:
    """Upper case with a single space before the inward code: ' e14  5ab ' -> 'E14 5AB'."""
    compact = re.sub(r"\s+", "", raw).upper()
    formatted = f"{compact[:-3]} {compact[-3:]}" if len(compact) > 3 else compact
    if not POSTCODE_PATTERN.fullmatch(formatted):
        raise ValueError("Enter a valid UK postcode, like E14 5AB")
    return formatted


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class LandlordInviteIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)


class LandlordAddIn(BaseModel):
    """Exactly one of: an existing landlord member (`user_id`), or a new person to invite."""

    user_id: UUID | None = None
    invite: LandlordInviteIn | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        if (self.user_id is None) == (self.invite is None):
            raise ValueError("Give either user_id or invite, not both")
        return self


class _PropertyFields(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("postcode", check_fields=False)
    @classmethod
    def _postcode(cls, value: str | None) -> str | None:
        return None if value is None else normalise_postcode(value)

    @field_validator("reference", "address_line2", mode="before", check_fields=False)
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class PropertyIn(_PropertyFields):
    reference: str | None = Field(None, max_length=50)
    address_line1: str = Field(min_length=1, max_length=200)
    address_line2: str | None = Field(None, max_length=200)
    town: str = Field(min_length=1, max_length=100)
    postcode: str = Field(max_length=16)
    jurisdiction: Jurisdiction
    property_type: PropertyType
    bedrooms: int = Field(ge=0, le=20)
    bathrooms: int = Field(ge=0, le=20)
    furnishing: Furnishing
    approval_authority: ApprovalAuthority = "landlord"
    # Required in an agency. In a self-managed workspace the owner is always the primary
    # landlord, and a landlord given here is added as a co-owner.
    landlord: LandlordAddIn | None = None


_REQUIRED_ON_UPDATE = (
    "address_line1",
    "town",
    "postcode",
    "jurisdiction",
    "property_type",
    "bedrooms",
    "bathrooms",
    "furnishing",
)


class PropertyUpdate(_PropertyFields):
    """Only the fields sent are changed. `reference` and `address_line2` may be cleared."""

    reference: str | None = Field(None, max_length=50)
    address_line1: str | None = Field(None, min_length=1, max_length=200)
    address_line2: str | None = Field(None, max_length=200)
    town: str | None = Field(None, min_length=1, max_length=100)
    postcode: str | None = Field(None, max_length=16)
    jurisdiction: Jurisdiction | None = None
    property_type: PropertyType | None = None
    bedrooms: int | None = Field(None, ge=0, le=20)
    bathrooms: int | None = Field(None, ge=0, le=20)
    furnishing: Furnishing | None = None

    @model_validator(mode="after")
    def _required_not_null(self) -> Self:
        nulled = [
            f
            for f in _REQUIRED_ON_UPDATE
            if f in self.model_fields_set and getattr(self, f) is None
        ]
        if nulled:
            raise ValueError(f"These fields cannot be empty: {', '.join(nulled)}")
        return self


class ApprovalAuthorityIn(BaseModel):
    approval_authority: ApprovalAuthority


class TenancySummary(BaseModel):
    id: UUID
    status: TenancyStatus
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: RentFrequency
    lead_tenant_name: str | None
    ended_on: date | None  # a scheduled last day


class LandlordOut(BaseModel):
    user_id: UUID
    full_name: str
    email: str | None
    is_primary: bool
    membership_status: MembershipStatusOut


class PropertyListItem(BaseModel):
    id: UUID
    address_line1: str
    town: str
    postcode: str
    occupancy: Occupancy
    let_from: date | None  # the start of an active tenancy that begins after today
    rent_pence: int | None
    rent_frequency: RentFrequency | None
    lead_tenant_name: str | None
    archived_at: datetime | None


class PropertyOut(BaseModel):
    id: UUID
    reference: str | None
    address_line1: str
    address_line2: str | None
    town: str
    postcode: str
    jurisdiction: Jurisdiction
    property_type: PropertyType
    bedrooms: int
    bathrooms: int
    furnishing: Furnishing
    approval_authority: ApprovalAuthority
    archived_at: datetime | None
    occupancy: Occupancy
    let_from: date | None  # the start of an active tenancy that begins after today
    current_tenancy: TenancySummary | None
    landlords: list[LandlordOut]
    can_manage: bool
    can_set_approval: bool


class PropertyAccessMemberOut(BaseModel):
    """An agency member who can access every property of the agency. Never an email."""

    full_name: str
    role: AccessRole


class PropertyAccessOut(BaseModel):
    agency_name: str
    # When the caller became a landlord of this property.
    managed_since: date
    members: list[PropertyAccessMemberOut]
