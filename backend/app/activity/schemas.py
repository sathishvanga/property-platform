from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

Category = Literal["tenancy", "rent", "move_out", "issues", "inspections", "agreements"]
LinkKind = Literal["tenancy", "rent", "issue", "inspection", "agreement"]


class ActivityOut(BaseModel):
    """One line of activity (spec section 4). `text` is the whole sentence; the app turns
    `link_kind` and `link_id` into a path for the viewer's role."""

    id: str
    occurred_at: datetime
    category: Category
    text: str
    property_id: UUID
    property_label: str
    tenancy_id: UUID | None
    link_kind: LinkKind
    link_id: UUID
