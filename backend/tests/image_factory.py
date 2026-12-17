"""Test images built in memory with Pillow (no binary fixtures in the repository)."""

from io import BytesIO

from PIL import ExifTags, Image


def image_bytes(width: int = 800, height: int = 600, fmt: str = "JPEG", mode: str = "RGB") -> bytes:
    out = BytesIO()
    Image.new(mode, (width, height), color=(200, 120, 40) if mode == "RGB" else 1).save(
        out, format=fmt
    )
    return out.getvalue()


def jpeg_with_gps_and_orientation(width: int = 200, height: int = 100) -> bytes:
    """A JPEG whose EXIF carries a GPS position and orientation 6 (rotate 90 degrees)."""
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6
    exif[ExifTags.Base.Make] = "TestCam"
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    gps[ExifTags.GPS.GPSLatitudeRef] = "N"
    gps[ExifTags.GPS.GPSLatitude] = (51.0, 30.0, 0.0)
    gps[ExifTags.GPS.GPSLongitudeRef] = "W"
    gps[ExifTags.GPS.GPSLongitude] = (0.0, 7.0, 0.0)
    out = BytesIO()
    Image.new("RGB", (width, height), color=(10, 200, 10)).save(out, format="JPEG", exif=exif)
    return out.getvalue()


def has_gps(data: bytes) -> bool:
    with Image.open(BytesIO(data)) as im:
        return bool(im.getexif().get_ifd(ExifTags.IFD.GPSInfo))


ICC_MARKER = b"TESTICCMARK"
XMP_MARKER = b"TESTXMPMARK"
PNG_TEXT_MARKER = "TESTPNGTEXT"


def jpeg_with_icc_and_xmp(width: int = 64, height: int = 48) -> bytes:
    from PIL import ImageCms

    out = BytesIO()
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    im = Image.new("RGB", (width, height), color=(30, 90, 200))
    im.save(
        out,
        format="JPEG",
        icc_profile=profile,
        xmp=b"<x:xmpmeta>" + XMP_MARKER + b"</x:xmpmeta>",
    )
    return out.getvalue()


def png_with_text(width: int = 32, height: int = 32) -> bytes:
    from PIL import PngImagePlugin

    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", PNG_TEXT_MARKER)
    out = BytesIO()
    Image.new("RGB", (width, height), color=(5, 5, 5)).save(out, format="PNG", pnginfo=info)
    return out.getvalue()


def mpo_bytes(width: int = 80, height: int = 60) -> bytes:
    out = BytesIO()
    first = Image.new("RGB", (width, height), (200, 0, 0))
    second = Image.new("RGB", (width, height), (0, 200, 0))
    first.save(out, format="MPO", save_all=True, append_images=[second])
    return out.getvalue()


def jpeg_with_capture_time(
    taken: str = "2026:12:01 09:30:00", offset: str | None = None, *, gps: bool = True
) -> bytes:
    """A JPEG whose EXIF carries a device capture time (and, optionally, its UTC offset and a
    GPS position)."""
    exif = Image.Exif()
    exif[ExifTags.Base.Make] = "TestCam"
    details = exif.get_ifd(ExifTags.IFD.Exif)
    details[ExifTags.Base.DateTimeOriginal] = taken
    if offset is not None:
        details[ExifTags.Base.OffsetTimeOriginal] = offset
    if gps:
        location = exif.get_ifd(ExifTags.IFD.GPSInfo)
        location[ExifTags.GPS.GPSLatitudeRef] = "N"
        location[ExifTags.GPS.GPSLatitude] = (51.0, 30.0, 0.0)
    out = BytesIO()
    Image.new("RGB", (120, 90), color=(10, 20, 200)).save(out, format="JPEG", exif=exif)
    return out.getvalue()
