from io import BytesIO

import pytest
from PIL import Image

from app.core import images
from app.core.images import InvalidImage, process_image
from tests.image_factory import (
    PNG_TEXT_MARKER,
    XMP_MARKER,
    has_gps,
    image_bytes,
    jpeg_with_gps_and_orientation,
    jpeg_with_icc_and_xmp,
    mpo_bytes,
    png_with_text,
)


def _open(data: bytes) -> Image.Image:
    im = Image.open(BytesIO(data))
    im.load()
    return im


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_accepted_formats_become_webp_large_and_thumb(fmt: str) -> None:
    result = process_image(image_bytes(3200, 1600, fmt))
    large, thumb = _open(result.large), _open(result.thumb)
    assert (large.format, thumb.format) == ("WEBP", "WEBP")
    assert large.size == (1600, 800) and (result.width, result.height) == (1600, 800)
    assert thumb.size == (400, 200)


def test_small_images_are_not_upscaled() -> None:
    result = process_image(image_bytes(300, 200))
    assert (result.width, result.height) == (300, 200)
    assert _open(result.thumb).size == (300, 200)


def test_exif_orientation_applied_and_all_metadata_removed() -> None:
    src = jpeg_with_gps_and_orientation(200, 100)
    assert has_gps(src)  # the fixture really carries a GPS position
    result = process_image(src)
    assert (result.width, result.height) == (100, 200)  # rotated by the orientation tag
    for out in (result.large, result.thumb):
        im = _open(out)
        assert dict(im.getexif()) == {}
        assert "exif" not in im.info and "xmp" not in im.info and "icc_profile" not in im.info
        assert b"Exif" not in out and b"TestCam" not in out


def test_transparency_is_kept() -> None:
    result = process_image(image_bytes(50, 50, "PNG", mode="RGBA"))
    assert _open(result.large).mode == "RGBA"


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not an image at all",
        b"%PDF-1.7 pretend",
        image_bytes(10, 10, "GIF", mode="P"),
        image_bytes(10, 10, "BMP"),
        image_bytes(400, 300)[:200],  # truncated JPEG
    ],
)
def test_non_images_and_other_formats_rejected(data: bytes) -> None:
    with pytest.raises(InvalidImage):
        process_image(data)


def test_too_many_bytes_rejected_before_decoding() -> None:
    with pytest.raises(InvalidImage):
        process_image(b"\xff" * (images.MAX_UPLOAD_BYTES + 1))


def test_decompression_bomb_rejected() -> None:
    # 100 million 1-bit pixels compress to a tiny PNG but would need gigabytes to decode.
    bomb = image_bytes(10_000, 10_000, "PNG", mode="1")
    assert len(bomb) < images.MAX_UPLOAD_BYTES
    with pytest.raises(InvalidImage):
        process_image(bomb)


def test_pixel_limit_checked_explicitly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(images, "MAX_PIXELS", 10_000)
    with pytest.raises(InvalidImage, match="megapixels"):
        process_image(image_bytes(200, 100))


def test_animated_images_rejected() -> None:
    out = BytesIO()
    frames = [Image.new("RGB", (20, 20), c) for c in ((255, 0, 0), (0, 255, 0))]
    frames[0].save(out, format="WEBP", save_all=True, append_images=frames[1:])
    with pytest.raises(InvalidImage, match="Animated"):
        process_image(out.getvalue())


def test_mpo_jpeg_is_accepted_as_single_primary_image() -> None:
    src = mpo_bytes(80, 60)
    with Image.open(BytesIO(src)) as probe:
        assert probe.format == "MPO" and getattr(probe, "n_frames", 1) == 2
    result = process_image(src)
    assert (result.width, result.height) == (80, 60)
    assert _open(result.large).format == "WEBP"


def test_xmp_icc_and_png_text_markers_never_reach_outputs() -> None:
    for src, marker in (
        (jpeg_with_icc_and_xmp(), XMP_MARKER),
        (jpeg_with_icc_and_xmp(), b"acsp"),  # ICC profile signature
        (png_with_text(), PNG_TEXT_MARKER.encode()),
    ):
        assert marker in src  # the fixture really carries it
        result = process_image(src)
        for out in (result.large, result.thumb):
            assert marker not in out
            im = _open(out)
            assert "icc_profile" not in im.info and "xmp" not in im.info


def test_icc_profile_is_converted_to_srgb_before_stripping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from PIL import ImageCms

    calls: list[object] = []
    real = ImageCms.profileToProfile

    def spy(*args: object, **kwargs: object) -> object:
        calls.append(args)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(ImageCms, "profileToProfile", spy)
    result = process_image(jpeg_with_icc_and_xmp())
    assert len(calls) == 1
    assert "icc_profile" not in _open(result.large).info
