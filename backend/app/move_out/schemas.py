"""Request and answer bodies of sub-project 9 (spec section 5). Later tasks add to this file."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.properties.schemas import RentFrequency
from app.tenancies.schemas import MAX_RENT_PENCE, EndReasonOut


class RenewalIn(BaseModel):
    """The terms of the renewal draft (spec D2); tenants and notice period are copied."""

    start_date: date
    end_date: date | None = None
    rent_pence: int = Field(gt=0, le=MAX_RENT_PENCE)
    rent_frequency: RentFrequency


GivenBy = Literal["tenant", "landlord", "agency"]
DepositResponse = Literal["not_recorded", "agreed", "disputed"]
DeductionCategory = Literal["cleaning", "damage", "rent", "missing_items", "other"]


class NoticeIn(BaseModel):
    """Plain strings and optional dates, so the service gives the plan's messages in order."""

    given_by: str = ""
    given_on: date | None = None
    last_day: date | None = None
    note: str = ""


class ReasonIn(BaseModel):
    reason: str = ""


class MoveOutIn(BaseModel):
    move_out_on: date | None = None
    keys_returned_on: date | None = None
    keys_note: str = ""
    meters_read_on: date | None = None
    meter_readings: str = ""
    deposit_response: DepositResponse = "not_recorded"
    deposit_returned_on: date | None = None
    note: str = ""


class ForwardingIn(BaseModel):
    address: str = ""


class NoticeOut(BaseModel):
    id: UUID
    given_by: GivenBy
    given_on: date
    last_day: date
    note: str
    recorded_by: str
    recorded_at: datetime


class WithdrawnNoticeOut(BaseModel):
    """A notice that no longer applies, dates only (spec 9, D9): never its note or the reason.
    `replaced`: nobody withdrew it; the last day it gave was changed afterwards."""

    given_on: date
    last_day: date
    withdrawn_on: date  # Europe/London; the day of the change for a replaced notice
    replaced: bool


class ForwardingOut(BaseModel):
    address: str
    given_on: date | None
    kept_until: date | None  # None while the tenancy has no last day
    blanked: bool


class CheckOutOut(BaseModel):
    inspection_id: UUID
    reference: str
    status: str
    planned_on: date | None
    completed_at: datetime | None
    shared_with_tenants: bool


class DepositDeductionOut(BaseModel):
    id: UUID
    category: DeductionCategory
    description: str
    amount_pence: int
    recorded_by: str
    recorded_at: datetime
    reversed: bool
    reversed_at: datetime | None
    reversal_reason: str
    can_reverse: bool


class DepositReturnOut(BaseModel):
    recorded: bool
    carried_over_to_renewal: bool
    carried_from_earlier_tenancy: bool
    carried_from_tenancy_id: UUID | None  # never for tenants (spec 9, D25)
    amount_pence: int | None
    held_by: str | None
    scheme_name: str
    deductions: list[DepositDeductionOut]
    deductions_pence: int
    balance_pence: int | None
    response: DepositResponse
    returned_on: date | None
    rent_unpaid_pence: int | None  # None when rent is not tracked
    can_add_deduction: bool


class MoveOutOut(BaseModel):
    tenancy_id: UUID
    tenancy_status: str
    archived: bool
    last_day: date | None
    end_reason: EndReasonOut | None
    open: bool
    renewed: bool
    notice: NoticeOut | None
    withdrawn_notices: list[WithdrawnNoticeOut]  # oldest first
    notice_period_days: int
    move_out_on: date | None
    keys_returned_on: date | None
    keys_note: str
    meters_read_on: date | None
    meter_readings: str
    note: str
    forwarding: ForwardingOut | None
    check_out: CheckOutOut | None
    deposit: DepositReturnOut | None
    # Spec 9, D28: who and when for the managing side and the tenants; landlords get only the
    # date (`updated_on`), so a tenant giving a forwarding address is never shown to them.
    # `updated_by` is a name for the managing side and a label for tenants (D31): "you",
    # "Tenant" (another tenant of the tenancy), or "Agent" / "Owner".
    updated_by: str | None
    updated_at: datetime | None
    updated_on: date | None  # Europe/London
    today: date
    can_edit: bool
    can_give_address: bool
    can_record_notice: bool
    can_withdraw_notice: bool
    can_archive: bool


class DeductionIn(BaseModel):
    request_key: UUID | None = None
    category: str = ""
    description: str = ""
    amount_pence: int | None = None


class RenewalSettingsIn(BaseModel):
    enabled: bool
    lead_days: int | None = None


class RenewalSettingsOut(BaseModel):
    enabled: bool
    lead_days: int
    updated_at: datetime | None
