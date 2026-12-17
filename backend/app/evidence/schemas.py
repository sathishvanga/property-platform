from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.listings.schemas import PresignedPostOut

ScanStatus = Literal["pending", "clean", "infected", "failed"]


class EvidencePresignIn(BaseModel):
    """For a file on an existing issue or complaint (the record is in the path)."""

    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)


class EvidencePresignOut(BaseModel):
    file_id: UUID
    upload: PresignedPostOut
    max_bytes: int


class FileOut(BaseModel):
    """An evidence file as every audience sees it (spec 7.1). `content_type` is the stored,
    cleaned type: WebP photos are stored as JPEG."""

    id: UUID
    display_filename: str
    content_type: str
    size_bytes: int
    width: int | None
    height: int | None
    scan_status: ScanStatus
    has_thumbnail: bool


class FileLinkOut(BaseModel):
    """A 5-minute link (spec 7.3)."""

    url: str
    expires_in: int
