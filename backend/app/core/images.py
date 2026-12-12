"""Listing photo processing: verify, orient, strip metadata, resize to WebP."""

import warnings
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10485760, the presigned POST limit
MAX_PIXELS = 40_000_000
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP")
ALLOWED_CONTENT_TYPES = ("image/jpeg", "image/png", "image/webp")
LARGE_EDGE = 1600
THUMB_EDGE = 400
WEBP_QUALITY = 82

# Pillow refuses to decode anything far beyond this (decompression bombs).
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class InvalidImage(Exception):
    """Not a JPEG, PNG or WebP we accept. The message is safe to show to staff."""


@dataclass(frozen=True)
class ProcessedImage:
    large: bytes
    thumb: bytes
    width: int  # of large
    height: int


def _decode(data: bytes) -> Image.Image:
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise InvalidImage("The photo must be between 1 byte and 10 MB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data), formats=list(ALLOWED_FORMATS)) as im:
                if im.format not in ALLOWED_FORMATS:
                    raise InvalidImage("The photo must be a JPEG, PNG or WebP image")
                if im.width * im.height > MAX_PIXELS:
                    raise InvalidImage("The photo is too large (more than 40 megapixels)")
                if getattr(im, "n_frames", 1) > 1:
                    raise InvalidImage("Animated images are not supported")
                im.load()
                # Applies the EXIF orientation and returns a new image.
                oriented = ImageOps.exif_transpose(im)
    except InvalidImage:
        raise
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        SyntaxError,
        ValueError,
    ) as exc:
        raise InvalidImage("The photo must be a JPEG, PNG or WebP image") from exc
    return oriented


def _clean(im: Image.Image) -> Image.Image:
    """Copy only the pixels into a fresh image: no EXIF, GPS, XMP or ICC data survives."""
    mode = "RGBA" if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info else "RGB"
    converted = im.convert(mode)
    clean = Image.new(mode, converted.size)
    clean.paste(converted)
    return clean


def _webp(im: Image.Image, edge: int) -> tuple[bytes, int, int]:
    resized = im.copy()
    resized.thumbnail((edge, edge), Image.Resampling.LANCZOS)  # never upscales
    resized.info.clear()
    out = BytesIO()
    resized.save(out, format="WEBP", quality=WEBP_QUALITY, method=4, exif=b"")
    return out.getvalue(), resized.width, resized.height


def process_image(data: bytes) -> ProcessedImage:
    clean = _clean(_decode(data))
    large, width, height = _webp(clean, LARGE_EDGE)
    thumb, _, _ = _webp(clean, THUMB_EDGE)
    return ProcessedImage(large=large, thumb=thumb, width=width, height=height)
