from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.applications.models import MAX_PEOPLE_PER_APPLICATION

ApplicationStatus = Literal["submitted", "under_review", "approved", "rejected", "withdrawn"]
PersonKind = Literal["lead", "joint_applicant", "occupier"]
EmploymentStatus = Literal["employed", "self_employed", "student", "retired", "unemployed", "other"]
CheckStatus = Literal["pending", "passed", "failed", "not_required"]
RecordedCheckStatus = Literal["passed", "failed", "not_required"]
# A cancelled viewing is never shown on an application (viewings spec D6).
ApplicationViewingStatus = Literal["requested", "scheduled", "attended", "no_show"]
AppliesTo = Literal["every_adult", "applicants"]
MAX_INCOME_PENCE = 100_000_000_00  # £100m a year: a typing-error guard


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class LeadApplicantIn(BaseModel):
    """The signed-in applicant. Their email comes from their account, never from the form."""

    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=200)
    employment_status: EmploymentStatus
    annual_income_pence: int | None = Field(None, ge=0, le=MAX_INCOME_PENCE)


class JointApplicantIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    employment_status: EmploymentStatus
    annual_income_pence: int | None = Field(None, ge=0, le=MAX_INCOME_PENCE)

    @field_validator("email")
    @classmethod
    def _lower(cls, value: str) -> str:
        return value.lower()


class OccupierIn(BaseModel):
    """Another adult who will live in the property (a Right to Rent subject)."""

    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr | None = None

    @field_validator("email")
    @classmethod
    def _lower(cls, value: str | None) -> str | None:
        return value.lower() if value else None


class ApplyIn(BaseModel):
    move_in_date: date
    children_count: int = Field(0, ge=0, le=20)
    has_pets: bool = False
    pets_detail: str | None = Field(None, max_length=500)
    message: str | None = Field(None, max_length=2000)
    lead: LeadApplicantIn
    joint_applicants: list[JointApplicantIn] = Field(default_factory=list)
    occupiers: list[OccupierIn] = Field(default_factory=list)

    @field_validator("pets_detail", "message", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.move_in_date < date.today():
            raise ValueError("The move-in date cannot be in the past")
        if 1 + len(self.joint_applicants) + len(self.occupiers) > MAX_PEOPLE_PER_APPLICATION:
            raise ValueError(f"An application can list at most {MAX_PEOPLE_PER_APPLICATION} people")
        emails = [j.email for j in self.joint_applicants] + [
            o.email for o in self.occupiers if o.email
        ]
        if len(emails) != len(set(emails)):
            raise ValueError("Each person needs their own email address")
        if not self.has_pets:
            self.pets_detail = None
        return self


class CheckIn(BaseModel):
    status: RecordedCheckStatus
    note: str | None = Field(None, max_length=1000)
    follow_up_on: date | None = None

    @field_validator("note", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class CheckOut(BaseModel):
    check_type_key: str
    name: str
    required: bool
    status: CheckStatus
    checked_by_name: str | None
    checked_at: datetime | None
    note: str | None
    follow_up_on: date | None


class ApplicationPersonOut(BaseModel):
    id: UUID
    kind: PersonKind
    full_name: str
    email: str | None
    employment_status: EmploymentStatus | None
    annual_income_pence: int | None
    checks: list[CheckOut]  # empty for applicants


class DecisionOut(BaseModel):
    decided_at: datetime
    decided_by_name: str | None
    reason: str | None  # internal: null for applicants


class ApplicationViewingOut(BaseModel):
    """The lead applicant's latest viewing of the listing that was not cancelled."""

    starts_at: datetime | None
    status: ApplicationViewingStatus
    note: str | None  # the internal staff note: null for applicants


class ApplicationOut(BaseModel):
    id: UUID
    listing_id: UUID
    property_id: UUID
    property_address: str  # applicants get the listing's area label
    headline: str
    status: ApplicationStatus
    move_in_date: date
    children_count: int
    has_pets: bool
    pets_detail: str | None
    message: str | None
    created_at: datetime
    people: list[ApplicationPersonOut]
    decision: DecisionOut | None
    viewing: ApplicationViewingOut | None
    can_review: bool
    can_decide: bool
    can_withdraw: bool
    tenancy_id: UUID | None
    # Required checks not passed yet, by name, while the application is open: always empty for
    # applicants.
    missing_checks: list[str]
    listing_slug: str | None  # only while the listing is public


class ApplicationListItem(BaseModel):
    id: UUID
    listing_id: UUID
    property_id: UUID
    property_address: str  # applicants get the listing's area label
    headline: str
    lead_name: str
    status: ApplicationStatus
    created_at: datetime


class CheckTypeOut(BaseModel):
    key: str
    name: str
    applies_to: AppliesTo
    required_in: list[str]


class RejectIn(BaseModel):
    """Internal reason (never shown to the applicant, never put in audit metadata)."""

    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value


class ApplyCheckOut(BaseModel):
    """What the apply page needs to know about the signed-in person before the form."""

    own_listing: bool


class ApproveOut(BaseModel):
    tenancy_id: UUID
