from datetime import date

from pydantic import BaseModel


class HomeTask(BaseModel):
    """One thing the caller can act on now. Titles name an address or a reference, never a
    person; `action` is the label of the button that opens `link`."""

    key: str
    kind: str
    title: str
    detail: str | None
    due_on: date | None
    overdue: bool
    link: str
    action: str


class HomeTasksOut(BaseModel):
    items: list[HomeTask]
    more: int  # how many tasks were left out of `items`
