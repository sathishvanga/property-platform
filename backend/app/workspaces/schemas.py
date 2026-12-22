import re
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.access.schemas import AgencyKind
from app.properties.schemas import normalise_postcode
from app.workspaces.names import check_name

WorkspaceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
PublicLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class WorkspaceIn(BaseModel):
    """Both fields are required: the defaults ("My properties", "Private landlord") are
    filled in by the app's form, never by the server."""

    name: WorkspaceName
    public_label: PublicLabel


RedressScheme = Literal["tpo", "property_redress", "other"]
CmpState = Literal["not_recorded", "member", "no_client_money"]
CmpScheme = Literal[
    "client_money_protect", "money_shield", "propertymark", "rics", "safeagent", "ukala", "other"
]
PHONE = re.compile(r"[0-9+() -]{7,30}")
FEES_LINK = "Enter a link that starts with https://"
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

    @field_validator("office_address", "redress_number", "cmp_number")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        return None if v is None else v.strip()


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


class WorkspaceUpdate(BaseModel):
    """Only the fields sent are changed; at least one, and neither may be null."""

    model_config = ConfigDict(extra="forbid")
    name: WorkspaceName | None = None
    public_label: PublicLabel | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Send a name or a public label")
        nulled = [f for f in self.model_fields_set if getattr(self, f) is None]
        if nulled:
            raise ValueError(f"These fields cannot be empty: {', '.join(sorted(nulled))}")
        return self


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    kind: AgencyKind
    public_label: str


class WorkspaceCreatedOut(BaseModel):
    workspace: WorkspaceOut
    membership_id: UUID
