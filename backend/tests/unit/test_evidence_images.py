from datetime import UTC, datetime
from io import BytesIO

import pytest
from PIL import Image

from app.core import images
from app.core.evidence_images import InvalidImage, clean_evidence_image
from tests.image_factory import (
    PNG_TEXT_MARKER,
    XMP_MARKER,
    has_gps,
    image_bytes,
    jpeg_with_capture_time,
    jpeg_with_gps_and_orientation,
    jpeg_with_icc_and_xmp,
    png_with_text,
)

TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


def _open(data: bytes) -> Image.Image:
    im = Image.open(BytesIO(data))
    im.load()
    return im


@pytest.mark.parametrize(
    ("fmt", "stored_format", "stored_type"),
    [
        ("JPEG", "JPEG", "image/jpeg"),
        ("WEBP", "JPEG", "image/jpeg"),
        ("PNG", "PNG", "image/png"),
    ],
)
def test_jpeg_and_webp_are_stored_as_jpeg_and_png_stays_png(
    fmt: str, stored_format: str, stored_type: str
) -> None:
    result = clean_evidence_image(image_bytes(800, 600, fmt), TYPES[fmt])
    assert result.content_type == stored_type
    assert _open(result.data).format == stored_format
    assert (result.width, result.height) == (800, 600)  # full detail: no listing-size cap
    thumb = _open(result.thumb)
    assert thumb.format == "WEBP" and thumb.size == (400, 300)


def test_the_long_edge_is_capped() -> None:
    result = clean_evidence_image(image_bytes(5000, 2500), "image/jpeg", max_edge=4096)
    assert (result.width, result.height) == (4096, 2048)
    assert _open(result.data).size == (4096, 2048)


def test_location_device_and_orientation_metadata_are_removed() -> None:
    src = jpeg_with_gps_and_orientation(200, 100)
    assert has_gps(src) and b"TestCam" in src  # the fixture really carries them
    result = clean_evidence_image(src, "image/jpeg")
    assert (result.width, result.height) == (100, 200)  # rotated by the orientation tag
    for out in (result.data, result.thumb):
        im = _open(out)
        assert dict(im.getexif()) == {} and not has_gps(out)
        assert "exif" not in im.info and "xmp" not in im.info and "icc_profile" not in im.info
        assert b"Exif" not in out and b"TestCam" not in out


def test_xmp_icc_and_png_text_never_reach_the_stored_bytes() -> None:
    for src, source_type, marker in (
        (jpeg_with_icc_and_xmp(), "image/jpeg", XMP_MARKER),
        (jpeg_with_icc_and_xmp(), "image/jpeg", b"acsp"),  # ICC profile signature
        (png_with_text(), "image/png", PNG_TEXT_MARKER.encode()),
    ):
        assert marker in src
        result = clean_evidence_image(src, source_type)
        for out in (result.data, result.thumb):
            assert marker not in out


def test_transparent_webp_is_laid_on_white_and_png_keeps_transparency() -> None:
    clear = image_bytes(20, 20, "WEBP", mode="RGBA")
    assert _open(clean_evidence_image(clear, "image/webp").data).mode == "RGB"
    png = image_bytes(20, 20, "PNG", mode="RGBA")
    assert _open(clean_evidence_image(png, "image/png").data).mode == "RGBA"


def test_unreadable_animated_and_oversized_photos_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(InvalidImage):
        clean_evidence_image(image_bytes(400, 300)[:200], "image/jpeg")
    out = BytesIO()
    frames = [Image.new("RGB", (20, 20), c) for c in ((255, 0, 0), (0, 255, 0))]
    frames[0].save(out, format="WEBP", save_all=True, append_images=frames[1:])
    with pytest.raises(InvalidImage, match="Animated"):
        clean_evidence_image(out.getvalue(), "image/webp")
    monkeypatch.setattr(images, "MAX_PIXELS", 10_000)
    with pytest.raises(InvalidImage, match="megapixels"):
        clean_evidence_image(image_bytes(200, 100), "image/jpeg")


UPLOADED = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def test_the_capture_time_is_read_only_when_asked_and_never_kept_in_the_bytes() -> None:
    src = jpeg_with_capture_time("2026:12:01 09:30:00", "+01:00")
    assert clean_evidence_image(src, "image/jpeg").captured_at is None  # issues and complaints
    result = clean_evidence_image(src, "image/jpeg", uploaded_at=UPLOADED)
    assert result.captured_at == datetime(2026, 12, 1, 8, 30, tzinfo=UTC)
    for out in (result.data, result.thumb):
        im = _open(out)
        assert dict(im.getexif()) == {} and not has_gps(out) and b"2026:12:01" not in out


def test_a_capture_time_without_an_offset_is_read_as_uk_time() -> None:
    winter = clean_evidence_image(
        jpeg_with_capture_time("2026:12:01 09:30:00"), "image/jpeg", uploaded_at=UPLOADED
    )
    assert winter.captured_at == datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
    summer = clean_evidence_image(
        jpeg_with_capture_time("2026:07:01 09:30:00"), "image/jpeg", uploaded_at=UPLOADED
    )
    assert summer.captured_at == datetime(2026, 7, 1, 8, 30, tzinfo=UTC)  # BST


@pytest.mark.parametrize(
    "taken",
    [
        "1999:12:31 23:59:59",  # before 2000
        "2026:12:18 12:00:01",  # more than a day after the upload
        "0000:00:00 00:00:00",  # an unset camera clock
        "not a date",
    ],
)
def test_implausible_or_unreadable_capture_times_are_ignored(taken: str) -> None:
    result = clean_evidence_image(jpeg_with_capture_time(taken), "image/jpeg", uploaded_at=UPLOADED)
    assert result.captured_at is None


def test_a_photo_without_exif_has_no_capture_time() -> None:
    result = clean_evidence_image(image_bytes(80, 60), "image/jpeg", uploaded_at=UPLOADED)
    assert result.captured_at is None


@pytest.mark.parametrize("offset", ["      ", "\t", "   :  ", "garbage", "+01:00"])
def test_a_blank_unknown_or_valid_offset_always_gives_an_aware_capture_time(offset: str) -> None:
    result = clean_evidence_image(
        jpeg_with_capture_time("2026:12:01 09:30:00", offset), "image/jpeg", uploaded_at=UPLOADED
    )
    expected = datetime(2026, 12, 1, 8 if offset == "+01:00" else 9, 30, tzinfo=UTC)
    assert result.captured_at == expected
    assert result.captured_at.utcoffset() is not None  # type: ignore[union-attr]
