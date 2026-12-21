import uuid

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.access.models import Base

# Reference kinds and their prefixes (spec 8a D9, 8b D21, 6a 4.2), with the check constraint.
REFERENCE_PREFIXES = {"issue": "ISS", "complaint": "CMP", "inspection": "INS", "receipt": "RCT"}


class RecordCounter(Base):
    """The last reference number given per workspace and kind (spec 5.1)."""

    __tablename__ = "record_counters"
    agency_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agencies.id"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    last_value: Mapped[int] = mapped_column(Integer)
