"""Request and answer bodies of sub-project 9 (spec section 5). Later tasks add to this file."""

from datetime import date

from pydantic import BaseModel, Field

from app.properties.schemas import RentFrequency
from app.tenancies.schemas import MAX_RENT_PENCE


class RenewalIn(BaseModel):
    """The terms of the renewal draft (spec D2); tenants and notice period are copied."""

    start_date: date
    end_date: date | None = None
    rent_pence: int = Field(gt=0, le=MAX_RENT_PENCE)
    rent_frequency: RentFrequency
