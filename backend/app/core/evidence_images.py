"""Evidence photo cleaning (spec 8a, D19): decode with the listing-photo safeguards, orient,
convert to sRGB and re-encode without any metadata (no GPS position, device make or model,
capture time, embedded thumbnail, ICC profile, XMP or comments). Full detail is kept for
evidence: only the long edge is capped. JPEG and WebP inputs are stored as JPEG, PNG stays PNG;
a small WebP thumbnail is made from the cleaned image.

For inspection photos (spec 8b, D15) the device capture time (EXIF `DateTimeOriginal`, with
`OffsetTimeOriginal` when present, otherwise read as UK time) is read first and returned; it is
not verified, and nothing else from EXIF is kept."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

from PIL import ExifTags, Image

from app.core.images import THUMB_EDGE, InvalidImage, _clean, _decode, _encode

JPEG = "image/jpeg"
PNG = "image/png"
JPEG_QUALITY = 90
DEFAULT_MAX_EDGE = 4096
UK = ZoneInfo("Europe/London")
EARLIEST_CAPTURE = datetime(2000, 1, 1, tzinfo=UTC)

__all__ = ["CleanedImage", "InvalidImage", "clean_evidence_image"]


@dataclass(frozen=True)
class CleanedImage:
    data: bytes
    content_type: str  # the stored type: image/jpeg or image/png
    width: int
    height: int
    thumb: bytes  # WebP, at most THUMB_EDGE on the long edge
    captured_at: datetime | None = None  # only when asked for (inspection photos)


def _flatten(im: Image.Image) -> Image.Image:
    """JPEG has no transparency: lay a transparent image on white."""
    if im.mode != "RGBA":
        return im
    background = Image.new("RGB", im.size, (255, 255, 255))
    background.paste(im, mask=im.getchannel("A"))
    return background


def capture_time(data: bytes, *, uploaded_at: datetime) -> datetime | None:
    """The device capture time from EXIF, or None when it is missing, unreadable, before 2000
    or more than a day after the upload (a wrong device clock)."""
    try:
        with Image.open(BytesIO(data)) as im:
            exif = im.getexif().get_ifd(ExifTags.IFD.Exif)
        raw = exif.get(ExifTags.Base.DateTimeOriginal)
        local = datetime.strptime(str(raw).strip("\x00 "), "%Y:%m:%d %H:%M:%S")
        offset = str(exif.get(ExifTags.Base.OffsetTimeOriginal) or "").strip("\x00 \t")
        moment = local.replace(tzinfo=UK)  # no usable offset (absent, blank or "unknown")
        if offset:
            try:
                with_offset = datetime.fromisoformat(f"{local.isoformat()}{offset}")
            except ValueError:
                with_offset = None
            if with_offset is not None and with_offset.tzinfo is not None:
                moment = with_offset
    except (OSError, ValueError, TypeError, SyntaxError):
        return None
    if moment < EARLIEST_CAPTURE or moment > uploaded_at + timedelta(days=1):
        return None
    return moment.astimezone(UTC)


def clean_evidence_image(
    data: bytes,
    source_type: str,
    *,
    max_edge: int = DEFAULT_MAX_EDGE,
    uploaded_at: datetime | None = None,
) -> CleanedImage:
    """`source_type` is the sniffed type (image/jpeg, image/png or image/webp). Raises
    InvalidImage when the photo cannot be read, is animated or exceeds 40 megapixels. With
    `uploaded_at`, the device capture time is read before the metadata is dropped."""
    decoded = _decode(data)
    captured_at = capture_time(data, uploaded_at=uploaded_at) if uploaded_at else None
    im = _clean(decoded)
    im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)  # never upscales
    out = BytesIO()
    if source_type == PNG:
        im.save(out, format="PNG", optimize=True)
        content_type = PNG
    else:
        _flatten(im).save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        content_type = JPEG
    thumb_im = im.copy()
    thumb_im.thumbnail((THUMB_EDGE, THUMB_EDGE), Image.Resampling.LANCZOS)
    return CleanedImage(
        data=out.getvalue(),
        content_type=content_type,
        width=im.width,
        height=im.height,
        thumb=_encode(thumb_im),
        captured_at=captured_at,
    )
