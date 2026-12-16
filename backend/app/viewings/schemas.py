import datetime as dt
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

ViewingStatus = Literal["requested", "scheduled", "attended", "no_show", "cancelled"]
DayPart = Literal["morning", "afternoon", "evening"]
CancelReason = Literal[
    "applicant_cancelled", "no_longer_available", "no_suitable_time", "listing_closed", "other"
]
Outcome = Literal["attended", "no_show"]
Duration = Literal[15, 30, 45, 60]


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class PreferredTime(BaseModel):
    """A date and a part of the day. Count, range and duplicates are checked by the service
    (app/viewings/rules.py) so the messages match the spec word for word."""

    date: dt.date
    part: DayPart


class ViewingRequestIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=200)
    preferred_times: list[PreferredTime]
    phone: str | None = None  # saved to the account (users.phone); format checked by the rules
    message: str | None = Field(None, max_length=1000)

    @field_validator("phone", "message", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class ScheduleIn(BaseModel):
    """Book (or move) a time. The start carries its offset; the UI sends Europe/London."""

    model_config = ConfigDict(str_strip_whitespace=True)
    starts_at: AwareDatetime
    duration_minutes: Duration = 30
    arrival_instructions: str | None = Field(None, max_length=500)

    @field_validator("arrival_instructions", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class CancelIn(BaseModel):
    """`note` is internal and kept only when staff cancel; the requester's is ignored."""

    model_config = ConfigDict(str_strip_whitespace=True)
    reason: CancelReason
    note: str | None = Field(None, max_length=1000)

    @field_validator("note", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class OutcomeIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    outcome: Outcome
    note: str | None = Field(None, max_length=1000)

    @field_validator("note", mode="before")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class ViewingRequesterOut(BaseModel):
    """Email and phone: agency and owner, and the requester themselves; null for others."""

    name: str
    email: str | None
    phone: str | None


class ViewingOut(BaseModel):
    id: UUID
    listing_id: UUID
    property_id: UUID
    headline: str
    address: str  # the requester gets the full address only while the viewing is booked
    status: ViewingStatus
    requester: ViewingRequesterOut
    preferred_times: list[PreferredTime]
    message: str | None
    starts_at: dt.datetime | None
    duration_minutes: int | None
    arrival_instructions: str | None
    applicant_confirmed_at: dt.datetime | None
    outcome_at: dt.datetime | None
    staff_note: str | None  # internal: null for the requester
    cancel_reason: CancelReason | None
    cancelled_at: dt.datetime | None
    created_at: dt.datetime
    can_schedule: bool
    can_confirm: bool
    can_cancel: bool
    can_record_outcome: bool


class ViewingListItem(BaseModel):
    id: UUID
    listing_id: UUID
    property_id: UUID
    headline: str
    address: str
    requester_name: str
    status: ViewingStatus
    starts_at: dt.datetime | None
    duration_minutes: int | None
    arrival_instructions: str | None
    applicant_confirmed: bool
    outcome_needed: bool
    cancel_reason: CancelReason | None
    created_at: dt.datetime
    can_confirm: bool
    can_cancel: bool


class ViewingSummaryOut(BaseModel):
    awaiting_time: int
    outcome_needed: int
