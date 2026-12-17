"""Evidence photo cleaning (spec 8a, D19): decode with the listing-photo safeguards, orient,
convert to sRGB and re-encode without any metadata (no GPS position, device make or model,
capture time, embedded thumbnail, ICC profile, XMP or comments). Full detail is kept for
evidence: only the long edge is capped. JPEG and WebP inputs are stored as JPEG, PNG stays PNG;
a small WebP thumbnail is made from the cleaned image."""

from dataclasses import dataclass
from io import BytesIO

from PIL import Image

from app.core.images import THUMB_EDGE, InvalidImage, _clean, _decode, _encode

JPEG = "image/jpeg"
PNG = "image/png"
JPEG_QUALITY = 90
DEFAULT_MAX_EDGE = 4096

__all__ = ["CleanedImage", "InvalidImage", "clean_evidence_image"]


@dataclass(frozen=True)
class CleanedImage:
    data: bytes
    content_type: str  # the stored type: image/jpeg or image/png
    width: int
    height: int
    thumb: bytes  # WebP, at most THUMB_EDGE on the long edge


def _flatten(im: Image.Image) -> Image.Image:
    """JPEG has no transparency: lay a transparent image on white."""
    if im.mode != "RGBA":
        return im
    background = Image.new("RGB", im.size, (255, 255, 255))
    background.paste(im, mask=im.getchannel("A"))
    return background


def clean_evidence_image(
    data: bytes, source_type: str, *, max_edge: int = DEFAULT_MAX_EDGE
) -> CleanedImage:
    """`source_type` is the sniffed type (image/jpeg, image/png or image/webp). Raises
    InvalidImage when the photo cannot be read, is animated or exceeds 40 megapixels."""
    im = _clean(_decode(data))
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
    )
