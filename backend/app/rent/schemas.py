from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.evidence.schemas import FileOut
from app.properties.schemas import RentFrequency, TenancyStatus

EntryKind = Literal["charge", "opening_owed", "opening_credit", "payment", "debit", "credit"]
PaymentMethod = Literal["bank_transfer", "standing_order", "cash", "cheque", "card", "other"]
ChargeStatus = Literal["paid", "part_paid", "due", "overdue"]
RentFilter = Literal["all", "arrears", "untracked"]
HeldBy = Literal["scheme", "landlord", "agency"]
DeductionCategory = Literal["management_fee", "repair", "other"]


# Inputs are loose on purpose: the service checks them so the messages match the spec.
class RentSetupIn(BaseModel):
    first_due_on: date | None = None
    opening: str = Field(default="none", max_length=40)  # none, owed or credit
    opening_pence: int | None = None


class PaymentIn(BaseModel):
    request_key: UUID | None = None  # made by the form; a retry sends the same key
    amount_pence: int | None = None
    received_on: date | None = None
    method: str = Field(default="", max_length=40)
    reference: str = Field(default="", max_length=10_000)


class AdjustmentIn(BaseModel):
    request_key: UUID | None = None
    kind: str = Field(default="", max_length=40)  # credit, or debit (an extra charge)
    amount_pence: int | None = None
    effective_on: date | None = None
    note: str = Field(default="", max_length=10_000)


class ReverseIn(BaseModel):
    reason: str = Field(default="", max_length=10_000)


class ReminderSettingsIn(BaseModel):
    enabled: bool  # required: a save that leaves it out must not turn reminders off
    before_days: int | None = None
    after_days: int | None = None
    final_days: int | None = None


class ReminderSettingsOut(BaseModel):
    """The workspace's reminder settings (spec 6b): off with the default timings until saved."""

    enabled: bool
    before_days: int
    after_days: int
    final_days: int
    # The date reminders were last turned on: charges due before it get no reminder.
    enabled_on: date | None


class DepositIn(BaseModel):
    """Spec 6c, 6.1. Loose on purpose: the service checks it so the messages match the plan."""

    amount_pence: int | None = None
    received_on: date | None = None
    held_by: str = Field(default="", max_length=40)
    scheme_name: str = Field(default="", max_length=10_000)
    reference: str = Field(default="", max_length=10_000)
    protected_on: date | None = None
    information_given_on: date | None = None
    note: str = Field(default="", max_length=10_000)


class DeductionIn(BaseModel):
    request_key: UUID | None = None  # made by the form; a retry sends the same key
    dated_on: date | None = None
    category: str = Field(default="", max_length=40)
    description: str = Field(default="", max_length=10_000)
    amount_pence: int | None = None


class DepositFilesIn(BaseModel):
    file_ids: list[UUID] = Field(min_length=1, max_length=50)


class ReminderPauseIn(BaseModel):
    paused: bool  # required: a body without it must not resume reminders
    note: str = Field(default="", max_length=10_000)


class OpeningOut(BaseModel):
    kind: Literal["owed", "credit"]
    amount_pence: int


class RentAccountOut(BaseModel):
    """A tenancy's rent. Every figure is None until tracking is set up ("Rent not tracked",
    never zero or arrears)."""

    tenancy_id: UUID
    tenancy_status: TenancyStatus
    tracked: bool
    purged: bool
    rent_pence: int
    rent_frequency: RentFrequency
    first_due_on: date | None
    opening: OpeningOut | None
    balance_pence: int | None  # positive: owed; negative: paid ahead
    arrears_pence: int | None
    next_due_on: date | None
    next_due_pence: int | None
    today: date  # today in Europe/London, the latest date a payment may have
    earliest_entry_on: date  # for a payment or an adjustment
    latest_adjustment_on: date
    can_set_up: bool
    can_change_setup: bool
    can_record: bool
    # Spec 6b, for the managing side only (None for everyone else and until tracked).
    reminders_paused: bool | None
    reminders_pause_note: str | None
    can_pause: bool


class RentEntryOut(BaseModel):
    id: UUID
    tenancy_id: UUID
    kind: EntryKind
    amount_pence: int
    effective_on: date  # due date, or the date received
    method: PaymentMethod | None
    reference: str
    note: str
    receipt_number: str | None  # e.g. RCT-00012
    recorded_by: str  # a name; "Agent" or "Owner" for tenants; "System" for charges
    recorded_at: datetime
    reversed: bool
    reversed_at: datetime | None
    reversed_by: str | None
    reversal_reason: str
    # Charges, opening amounts owed and extra charges only, worked out oldest first.
    status: ChargeStatus | None
    outstanding_pence: int | None
    can_reverse: bool


class ReceiptOut(BaseModel):
    id: UUID
    tenancy_id: UUID
    number: str
    received_on: date
    amount_pence: int
    method: PaymentMethod
    reference: str
    property_address: str
    tenant_names: list[str]
    workspace_name: str
    recorded_by: str
    recorded_at: datetime
    cancelled: bool  # the payment was reversed; the receipt stays
    cancelled_at: datetime | None


class RentRowOut(BaseModel):
    id: UUID  # the tenancy
    property_id: UUID
    address: str
    lead_tenant_name: str | None
    tenancy_status: TenancyStatus
    tracked: bool
    rent_pence: int
    rent_frequency: RentFrequency
    next_due_on: date | None
    next_due_pence: int | None
    balance_pence: int | None
    arrears_pence: int | None


class RentSummaryOut(BaseModel):
    """Home figures (spec 4.3): this month in Europe/London, with the tracked and untracked
    counts so the totals are not read as complete."""

    month_start: date
    expected_pence: int
    received_pence: int
    outstanding_pence: int
    tracked: int
    untracked: int


class DepositOut(BaseModel):
    """A tenancy's deposit record (spec 6.1). Every field is None (text empty) until recorded.
    `unprotected_notice` ("Not recorded as protected") is for the managing side only; no
    deadline or compliance statement exists anywhere."""

    tenancy_id: UUID
    tenancy_status: TenancyStatus
    recorded: bool
    purged: bool
    amount_pence: int | None
    received_on: date | None
    held_by: HeldBy | None
    scheme_name: str
    reference: str
    protected_on: date | None
    information_given_on: date | None
    note: str
    unprotected_notice: bool
    updated_by: str | None  # a name; "Agent" or "Owner" for tenants
    updated_at: datetime | None
    today: date  # Europe/London: the latest date received or protected
    earliest_received_on: date
    files: list[FileOut]
    # Spec 9, D4: copied to the renewal (this card then says "Carried over to the renewal"),
    # or copied from the tenancy this one renews (whose record keeps the certificate files).
    # Everyone is told that it was carried over; the earlier tenancy's id is not for tenants.
    carried_to_renewal: bool
    carried_from_earlier_tenancy: bool
    carried_from_tenancy_id: UUID | None
    can_record: bool
    can_edit: bool
    can_add_files: bool


class DeductionOut(BaseModel):
    """A deduction on landlord statements (spec 6.2). Reversed ones stay, marked."""

    id: UUID
    property_id: UUID
    dated_on: date
    category: DeductionCategory
    description: str
    amount_pence: int
    recorded_by: str
    recorded_at: datetime
    reversed: bool
    reversed_at: datetime | None
    reversed_by: str | None
    reversal_reason: str
    can_reverse: bool


class StatementLandlordOut(BaseModel):
    user_id: UUID
    name: str  # "Erased person" once erased
    properties: int  # properties of this workspace the person is linked to now


class StatementPaymentOut(BaseModel):
    """Rent received on a statement: never the payment's reference or a note (D14)."""

    id: UUID
    tenancy_id: UUID
    received_on: date
    receipt_number: str
    method: PaymentMethod
    lead_tenant_name: str | None
    amount_pence: int
    reversed: bool  # listed, marked, and left out of the totals


class StatementPropertyOut(BaseModel):
    property_id: UUID
    address: str
    shared: bool  # "Shared with other landlords": shown in full on each one's statement
    payments: list[StatementPaymentOut]
    deductions: list[DeductionOut]
    received_pence: int
    deductions_pence: int
    net_pence: int  # may be negative


class StatementOut(BaseModel):
    """A landlord statement (spec 6.2), worked out when opened and never saved. It is a record:
    it does not mean money has been sent."""

    landlord_id: UUID
    landlord_name: str
    workspace_name: str
    period_from: date
    period_to: date
    produced_at: datetime
    properties: list[StatementPropertyOut]
    received_pence: int
    deductions_pence: int
    net_pence: int
    can_add_deduction: bool
