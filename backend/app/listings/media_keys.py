"""The only place S3 object keys are built. Inputs are server-generated ids, never client text."""

import re
from uuid import UUID

SIZES = ("large", "thumb")
_SLUG = re.compile(r"[A-Za-z0-9]{12}")


def _id(value: UUID) -> str:
    if not isinstance(value, UUID):
        raise TypeError("media keys are built from UUIDs only")
    return str(value)


def _size(size: str) -> str:
    if size not in SIZES:
        raise ValueError(f"unknown size {size!r}")
    return size


def _slug(slug: str) -> str:
    if not _SLUG.fullmatch(slug):
        raise ValueError("invalid listing slug")
    return slug


# uploads/ objects are raw, unprocessed client bytes (any image/* Content-Type, e.g. SVG). They are
# only ever read server-side by process_image; never presign them for GET or publish them.
def upload_key(agency_id: UUID, photo_id: UUID) -> str:
    return f"uploads/{_id(agency_id)}/{_id(photo_id)}"


def private_key(agency_id: UUID, listing_id: UUID, photo_id: UUID, size: str) -> str:
    return f"private/{_id(agency_id)}/{_id(listing_id)}/{_id(photo_id)}/{_size(size)}.webp"


def public_key(listing_slug: str, photo_id: UUID, size: str) -> str:
    return f"public/{_slug(listing_slug)}/{_id(photo_id)}/{_size(size)}.webp"


def public_url(base_url: str, listing_slug: str, photo_id: UUID, size: str) -> str:
    """Browser URL of a published photo: `{PP_MEDIA_PUBLIC_BASE_URL}/{slug}/{photo}/{size}.webp`
    (the CDN maps that path to the `public/` prefix of the bucket)."""
    return f"{base_url.rstrip('/')}/{_slug(listing_slug)}/{_id(photo_id)}/{_size(size)}.webp"
