"""Listing photo processing: verify, orient, strip metadata, resize to WebP."""

from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError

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


def _to_srgb(im: Image.Image) -> Image.Image:
    """Convert from the embedded ICC profile to sRGB so colours survive stripping the profile."""
    icc = im.info.get("icc_profile")
    if not icc or im.mode not in ("RGB", "RGBA"):
        return im
    try:
        source = ImageCms.ImageCmsProfile(BytesIO(icc))
        target = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
        rgb = im.convert("RGB")
        converted = ImageCms.profileToProfile(rgb, source, target, outputMode="RGB")
        if converted is None:
            return im
        if im.mode == "RGBA":
            converted.putalpha(im.getchannel("A"))
        return converted
    except (ImageCms.PyCMSError, OSError, ValueError):
        return im  # unreadable profile: keep the pixels, the profile is dropped anyway


def _decode(data: bytes) -> Image.Image:
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise InvalidImage("The photo must be between 1 byte and 10 MB")
    try:
        # No warnings.catch_warnings(): it is process-global and not thread-safe. The explicit
        # size check below runs before decoding, and Pillow raises DecompressionBombError itself
        # beyond twice MAX_IMAGE_PIXELS.
        with Image.open(BytesIO(data), formats=list(ALLOWED_FORMATS)) as im:
            # A JPEG with a Multi-Picture segment (stereo, some HDR phones) opens as "MPO".
            if im.format not in (*ALLOWED_FORMATS, "MPO"):
                raise InvalidImage("The photo must be a JPEG, PNG or WebP image")
            if im.width * im.height > MAX_PIXELS:
                raise InvalidImage("The photo is too large (more than 40 megapixels)")
            if im.format == "MPO":
                im.seek(0)  # primary image only
            elif getattr(im, "n_frames", 1) > 1:
                raise InvalidImage("Animated images are not supported")
            im.load()
            # Applies the EXIF orientation and returns a new image.
            oriented = ImageOps.exif_transpose(im)
            return _to_srgb(oriented)
    except InvalidImage:
        raise
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        SyntaxError,
        ValueError,
    ) as exc:
        raise InvalidImage("The photo must be a JPEG, PNG or WebP image") from exc


def _clean(im: Image.Image) -> Image.Image:
    """convert() returns a new image holding only pixels; the metadata dict is then cleared."""
    mode = "RGBA" if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info else "RGB"
    clean = im.convert(mode)
    clean.info.clear()
    return clean


def _encode(im: Image.Image) -> bytes:
    out = BytesIO()
    im.save(out, format="WEBP", quality=WEBP_QUALITY, method=4, exif=b"")
    return out.getvalue()


def process_image(data: bytes) -> ProcessedImage:
    large_im = _clean(_decode(data))
    large_im.thumbnail((LARGE_EDGE, LARGE_EDGE), Image.Resampling.LANCZOS)  # never upscales
    large = _encode(large_im)
    thumb_im = large_im.copy()  # at most 1600 px: far smaller than the source
    thumb_im.thumbnail((THUMB_EDGE, THUMB_EDGE), Image.Resampling.LANCZOS)
    return ProcessedImage(
        large=large, thumb=_encode(thumb_im), width=large_im.width, height=large_im.height
    )
