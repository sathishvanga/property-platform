import re
from datetime import datetime
from typing import Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.access.schemas import AgencyKind
from app.properties.schemas import normalise_postcode
from app.workspaces.names import check_name


class WorkspaceIn(BaseModel):
    """Both fields are required: the defaults ("My properties", "Private landlord") are
    filled in by the app's form, never by the server. The name rules of spec 12, D3 apply to
    both names in both kinds of workspace."""

    name: str
    public_label: str

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        return check_name(v, minimum=2, maximum=120)

    @field_validator("public_label")
    @classmethod
    def _check_label(cls, v: str) -> str:
        return check_name(v, minimum=2, maximum=80)


RedressScheme = Literal["tpo", "property_redress", "other"]
CmpState = Literal["not_recorded", "member", "no_client_money"]
CmpScheme = Literal[
    "client_money_protect", "money_shield", "propertymark", "rics", "safeagent", "ukala", "other"
]
PHONE = re.compile(r"[0-9+() -]{7,30}")
FEES_LINK = "Enter a link that starts with https://"
MEMBERSHIP_NUMBER = "Use letters, numbers, spaces, / and - only"
_MEMBERSHIP_NUMBER = re.compile(r"[A-Za-z0-9 /-]*")
# The link is shown on public listing pages, so nothing that could break out of an attribute.
FEES_LINK_REFUSED = frozenset("<>\"'`\\")


def _phone(value: str) -> str:
    phone = value.strip()
    if not PHONE.fullmatch(phone) or not 7 <= sum(ch.isdigit() for ch in phone) <= 20:
        raise ValueError("Enter a phone number of 7 to 20 digits")
    return phone


def _postcode(value: str) -> str:
    try:
        return normalise_postcode(value)
    except ValueError as exc:
        raise ValueError("Enter a full UK postcode") from exc


def _fees_url(value: str) -> str:
    url = value.strip()
    if not url:
        return ""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:  # a malformed address, for example an unclosed IPv6 bracket
        raise ValueError(FEES_LINK) from None
    if (
        len(url) > 300
        or parts.scheme != "https"
        or "." not in host.strip(".")
        or "@" in parts.netloc
        or any(ch.isspace() or ord(ch) < 32 or ch in FEES_LINK_REFUSED for ch in url)
    ):
        raise ValueError(FEES_LINK)
    return url


class AgencyDetails(BaseModel):
    """The contact and "as stated" fields, shared by sign-up and settings. Every field is
    optional here; `AgencyIn` makes the contact fields required."""

    model_config = ConfigDict(extra="forbid")
    contact_email: EmailStr | None = None
    contact_phone: str | None = None
    office_address: str | None = Field(None, max_length=200)
    office_postcode: str | None = None
    redress_scheme: RedressScheme | None = None
    redress_number: str | None = Field(None, max_length=40)
    cmp_state: CmpState | None = None
    cmp_scheme: CmpScheme | None = Field(None, validate_default=True)
    cmp_number: str | None = Field(None, max_length=40)
    fees_url: str | None = None

    @field_validator("cmp_scheme")
    @classmethod
    def _scheme_goes_with_state(cls, v: str | None, info: ValidationInfo) -> str | None:
        """A scheme is named exactly when the agency says it is a member of one. `cmp_state`
        is declared first, so it is already in `info.data` (absent when it failed)."""
        state = info.data.get("cmp_state")
        if state == "member" and v is None:
            raise ValueError("Choose a scheme")
        if state != "member" and v is not None:
            raise ValueError("A scheme can only be given with 'We are a member'")
        return v

    @field_validator("contact_phone")
    @classmethod
    def _check_phone(cls, v: str | None) -> str | None:
        return None if v is None else _phone(v)

    @field_validator("office_postcode")
    @classmethod
    def _check_postcode(cls, v: str | None) -> str | None:
        return None if v is None else _postcode(v)

    @field_validator("fees_url")
    @classmethod
    def _check_fees(cls, v: str | None) -> str | None:
        return None if v is None else _fees_url(v)

    @field_validator("office_address")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        return None if v is None else v.strip()

    @field_validator("redress_number", "cmp_number")
    @classmethod
    def _check_number(cls, v: str | None) -> str | None:
        """A membership number is shown on every listing of the agency once it advertises:
        it is a number, never a place for a message or a link."""
        if v is None:
            return None
        number = v.strip()
        if not _MEMBERSHIP_NUMBER.fullmatch(number):
            raise ValueError(MEMBERSHIP_NUMBER)
        return number


class AgencyIn(AgencyDetails):
    name: str
    public_label: str
    contact_email: EmailStr
    contact_phone: str
    office_postcode: str
    cmp_state: CmpState = "not_recorded"
    accept_terms: bool

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        return check_name(v, minimum=2, maximum=120)

    @field_validator("public_label")
    @classmethod
    def _check_label(cls, v: str) -> str:
        return check_name(v, minimum=2, maximum=80)

    @field_validator("accept_terms")
    @classmethod
    def _must_accept(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("You must agree to the terms to continue")
        return v


# Fields that may be sent as null: null clears the scheme.
CLEARABLE = frozenset({"redress_scheme", "cmp_scheme"})


class WorkspaceUpdate(AgencyDetails):
    """Only the fields sent are changed; at least one. The contact and scheme fields are for
    agencies only (the service refuses them for a self-managed workspace)."""

    name: str | None = None
    public_label: str | None = None

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str | None) -> str | None:
        return None if v is None else check_name(v, minimum=2, maximum=120)

    @field_validator("public_label")
    @classmethod
    def _check_label(cls, v: str | None) -> str | None:
        return None if v is None else check_name(v, minimum=2, maximum=80)

    @model_validator(mode="after")
    def _at_least_one(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Send at least one field to change")
        nulled = [f for f in self.model_fields_set - CLEARABLE if getattr(self, f) is None]
        if nulled:
            raise ValueError(f"These fields cannot be empty: {', '.join(sorted(nulled))}")
        if "cmp_scheme" in self.model_fields_set and "cmp_state" not in self.model_fields_set:
            raise ValueError("Send cmp_state together with cmp_scheme")
        return self


class WorkspaceDetailsOut(BaseModel):
    """Seen only by people who manage the workspace (`workspace.manage`)."""

    advertising_note: str
    suspension_note: str
    contact_email: str
    contact_phone: str
    office_address: str
    office_postcode: str
    redress_scheme: str | None
    redress_number: str
    cmp_state: str
    cmp_scheme: str | None
    cmp_number: str
    fees_url: str
    terms_accepted_at: datetime | None


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    kind: AgencyKind
    public_label: str
    status: str = "active"  # "active" | "suspended"
    advertising_status: str = "approved"  # "waiting" | "approved" | "refused"
    details: WorkspaceDetailsOut | None = None


class GettingStartedStep(BaseModel):
    key: str
    done: bool


class GettingStartedOut(BaseModel):
    dismissed: bool
    steps: list[GettingStartedStep]


class WorkspaceCreatedOut(BaseModel):
    workspace: WorkspaceOut
    membership_id: UUID
