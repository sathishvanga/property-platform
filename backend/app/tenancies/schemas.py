from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.agreements.schemas import AgreementStatus
from app.properties.schemas import Jurisdiction, PropertyType, RentFrequency, TenancyStatus

EndReason = Literal[
    "notice_given", "fixed_term_ended", "surrender", "eviction", "created_in_error", "other"
]
# Answers also show `renewed`, set only by activating a renewal (spec 9, D3).
EndReasonOut = Literal[
    "notice_given",
    "fixed_term_ended",
    "surrender",
    "eviction",
    "created_in_error",
    "other",
    "renewed",
]
# Spec 9, D8: what is happening at the end of the term, read from the records.
RenewalState = Literal[
    "not_fixed_term", "none", "continuing", "in_progress", "ending", "renewed", "ended"
]
MAX_TENANTS = 10
MAX_RENT_PENCE = 100_000_000  # £1,000,000 per period: a typing-error guard, not a business rule


class TenantIn(BaseModel):
    """An existing member (`user_id`), or a new person to invite at activation (name + email)."""

    model_config = ConfigDict(str_strip_whitespace=True)
    user_id: UUID | None = None
    full_name: str | None = Field(None, min_length=1, max_length=200)
    email: EmailStr | None = None
    is_lead: bool = False

    @field_validator("email")
    @classmethod
    def _lower(cls, value: str | None) -> str | None:
        return value.lower() if value else value

    @model_validator(mode="after")
    def _user_or_invite(self) -> Self:
        if self.user_id is not None and (self.full_name or self.email):
            raise ValueError("Give either user_id, or full_name and email, not both")
        if self.user_id is None and not (self.full_name and self.email):
            raise ValueError("A new tenant needs a full name and an email address")
        return self


def check_tenant_list(tenants: list[TenantIn]) -> None:
    """Exactly one lead when there are tenants; no person listed twice."""
    if tenants and sum(t.is_lead for t in tenants) != 1:
        raise ValueError("Choose exactly one lead tenant")
    users = [t.user_id for t in tenants if t.user_id is not None]
    emails = [t.email for t in tenants if t.email is not None]
    if len(users) != len(set(users)) or len(emails) != len(set(emails)):
        raise ValueError("The same person is listed twice")


class TenantsIn(BaseModel):
    tenants: list[TenantIn] = Field(max_length=MAX_TENANTS)

    @model_validator(mode="after")
    def _valid_list(self) -> Self:
        check_tenant_list(self.tenants)
        return self


class TenancyIn(BaseModel):
    property_id: UUID
    start_date: date
    end_date: date | None = None
    rent_pence: int = Field(gt=0, le=MAX_RENT_PENCE)
    rent_frequency: RentFrequency
    notice_period_days: int = Field(30, ge=0, le=365)
    tenants: list[TenantIn] = Field(default_factory=list, max_length=MAX_TENANTS)

    @model_validator(mode="after")
    def _valid(self) -> Self:
        if self.end_date is not None and self.end_date <= self.start_date:
            raise ValueError("The end date must be after the start date")
        check_tenant_list(self.tenants)
        return self


class TenancyUpdate(BaseModel):
    """Only the fields sent are changed. Send `end_date: null` to make a tenancy periodic."""

    start_date: date | None = None
    end_date: date | None = None
    rent_pence: int | None = Field(None, gt=0, le=MAX_RENT_PENCE)
    rent_frequency: RentFrequency | None = None
    notice_period_days: int | None = Field(None, ge=0, le=365)

    @model_validator(mode="after")
    def _required_not_null(self) -> Self:
        required = ("start_date", "rent_pence", "rent_frequency", "notice_period_days")
        nulled = [f for f in required if f in self.model_fields_set and getattr(self, f) is None]
        if nulled:
            raise ValueError(f"These fields cannot be empty: {', '.join(nulled)}")
        return self


class TenancyEndIn(BaseModel):
    ended_on: date
    end_reason: EndReason


class TenancyTenantOut(BaseModel):
    id: UUID
    user_id: UUID | None
    full_name: str
    email: str | None
    is_lead: bool
    pending_invite: bool


class TenancyOut(BaseModel):
    id: UUID
    property_id: UUID
    property_address: str
    property_type: PropertyType
    jurisdiction: Jurisdiction
    application_id: UUID | None
    status: TenancyStatus
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: RentFrequency
    notice_period_days: int
    ended_on: date | None
    end_reason: EndReasonOut | None
    tenants: list[TenancyTenantOut]
    landlord_names: list[str]
    agency_name: str
    can_manage: bool
    # The open agreement's status, else the latest cancelled one's; None only for tenancies
    # that were active before agreements existed.
    agreement_status: AgreementStatus | None
    cancelled_at: datetime | None
    # A draft only: deleting it cancels it instead (it keeps its agreement history or a
    # completed agreement), so the screen says "Cancel draft". False for every other status.
    delete_cancels: bool
    # Sub-project 9: the tenancy this one renews, the one renewing it (not cancelled), the
    # renewal state (D8), the archive flag (D16) and what the caller may do.
    renews_tenancy_id: UUID | None
    renewal_tenancy_id: UUID | None
    renewal_state: RenewalState
    archived_at: datetime | None
    can_archive: bool
    can_renew: bool


class TenancyListItem(BaseModel):
    id: UUID
    property_id: UUID
    property_address: str
    status: TenancyStatus
    start_date: date
    end_date: date | None
    rent_pence: int
    rent_frequency: RentFrequency
    lead_tenant_name: str | None
    agreement_status: AgreementStatus | None
    ended_on: date | None
    archived: bool
