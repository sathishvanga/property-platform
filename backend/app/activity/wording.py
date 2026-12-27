"""One plain sentence per activity event (spec D4, D7, section 5).

Only facts every viewer of the record already sees: references, amounts and UK dates. Never
names, notes, addresses, titles, reasons or message text. No em dashes and no compliance words.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.cases.counters import format_reference
from app.viewings.rules import LONDON


@dataclass(frozen=True)
class ActivityRow:
    """The columns every source in `sources.py` produces, in that order."""

    id: str
    occurred_at: datetime
    category: str
    kind: str
    property_id: UUID
    tenancy_id: UUID | None
    ref_no: int | None
    amount_pence: int | None
    on_date: date | None
    status: str | None
    link_kind: str
    link_id: UUID


def uk_date(d: date | None) -> str:
    return f"{d:%d %b %Y}" if d else "a date not recorded"


def money(pence: int | None) -> str:
    value = pence or 0
    return f"£{value // 100:,}.{value % 100:02d}"


# One full sentence per issue status; `{ref}` is the issue's reference.
ISSUE_STATUSES = {
    "submitted": "Issue {ref} submitted",
    "under_review": "Issue {ref} is under review",
    "action_being_arranged": "Action is being arranged for issue {ref}",
    "in_progress": "Work on issue {ref} is in progress",
    "awaiting_completion": "Issue {ref} is awaiting completion",
    "resolved": "Issue {ref} resolved",
    "reopened": "Issue {ref} reopened",
}
GIVEN_BY = {"tenant": "the tenant", "landlord": "the landlord", "agency": "the agency"}


def _issue_ref(r: ActivityRow) -> str:
    return format_reference("issue", r.ref_no or 0)


def _issue(r: ActivityRow) -> str:
    return f"Issue {_issue_ref(r)}"


def _inspection(r: ActivityRow) -> str:
    return f"Inspection {format_reference('inspection', r.ref_no or 0)}"


def _issue_status(r: ActivityRow) -> str:
    return ISSUE_STATUSES.get(r.status or "", "Issue {ref} updated").format(ref=_issue_ref(r))


def _activated(r: ActivityRow) -> str:
    """A tenancy activated ahead of its start date has not started yet."""
    if r.on_date is not None and r.on_date > r.occurred_at.astimezone(LONDON).date():
        return f"Tenancy activated, starting {uk_date(r.on_date)}"
    return f"Tenancy started on {uk_date(r.on_date)}"


def _notice(r: ActivityRow) -> str:
    who = GIVEN_BY.get(r.status or "", "the agency")
    return f"Notice given by {who}, last day {uk_date(r.on_date)}"


TEMPLATES: dict[tuple[str, str], Callable[[ActivityRow], str]] = {
    ("tenancy", "created"): lambda r: f"Tenancy drafted, starting {uk_date(r.on_date)}",
    ("tenancy", "activated"): _activated,
    ("tenancy", "cancelled"): lambda r: "Draft tenancy cancelled",
    ("tenancy", "ended"): lambda r: f"Tenancy ended on {uk_date(r.on_date)}",
    ("tenancy", "archived"): lambda r: "Tenancy archived",
    ("rent", "payment"): lambda r: f"Payment of {money(r.amount_pence)} recorded",
    ("rent", "payment_reversed"): lambda r: f"Payment of {money(r.amount_pence)} reversed",
    ("rent", "deposit"): lambda r: "Deposit recorded",
    ("rent", "deposit_carried"): lambda r: "Deposit carried over from the previous tenancy",
    ("move_out", "notice"): _notice,
    ("move_out", "notice_withdrawn"): lambda r: "Notice withdrawn",
    ("move_out", "notice_replaced"): lambda r: "Last day changed after the notice was given",
    ("move_out", "notice_renewed"): lambda r: (
        "The notice no longer applies because the tenancy was renewed"
    ),
    ("move_out", "move_out"): lambda r: "Move-out details recorded",
    ("issues", "reported"): lambda r: f"{_issue(r)} reported",
    ("issues", "status"): _issue_status,
    ("inspections", "requested"): lambda r: f"{_inspection(r)} requested",
    ("inspections", "scheduled"): lambda r: f"{_inspection(r)} booked for {uk_date(r.on_date)}",
    ("inspections", "rescheduled"): lambda r: f"{_inspection(r)} moved to {uk_date(r.on_date)}",
    ("inspections", "cancelled"): lambda r: f"{_inspection(r)} cancelled",
    ("inspections", "missed"): lambda r: f"{_inspection(r)} marked as missed",
    ("inspections", "published"): lambda r: f"{_inspection(r)} report published",
    ("inspections", "shared"): lambda r: f"{_inspection(r)} report shared with tenants",
    ("agreements", "upload_unsigned"): lambda r: "Agreement draft uploaded",
    ("agreements", "release"): lambda r: "Agreement sent for signing",
    ("agreements", "upload_signed"): lambda r: "Signed agreement uploaded",
    ("agreements", "upload_other_signature"): lambda r: "Signed agreement uploaded",
    ("agreements", "complete"): lambda r: "Agreement completed",
    ("agreements", "cancel"): lambda r: "Agreement cancelled",
}
KINDS = frozenset(TEMPLATES)
CATEGORIES = ("tenancy", "rent", "move_out", "issues", "inspections", "agreements")


def text_for(row: ActivityRow) -> str:
    return TEMPLATES[(row.category, row.kind)](row)
