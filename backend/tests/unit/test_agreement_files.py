import io
import uuid
import zipfile

import pytest

from app.agreements.files import (
    DOCX,
    JPEG,
    PDF,
    PNG,
    WEBP,
    display_filename,
    incoming_key,
    sniff,
    stored_key,
)


def _zip(names: list[str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in names:
            archive.writestr(name, "<x/>")
    return buffer.getvalue()


DOCX_BYTES = _zip(["[Content_Types].xml", "word/document.xml"])


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"%PDF-1.7\n...", PDF),
        (b"\xff\xd8\xff\xe0JFIF", JPEG),
        (b"\x89PNG\r\n\x1a\n....", PNG),
        (b"RIFF\x10\x00\x00\x00WEBPVP8 ", WEBP),  # evidence photos only (spec 8a, D19)
        (b"RIFF\x10\x00\x00\x00WAVEfmt ", None),
        (DOCX_BYTES, DOCX),
        (_zip(["[Content_Types].xml", "xl/workbook.xml"]), None),  # a spreadsheet
        (b"PK\x03\x04 not really a zip", None),
        (b"<html>%PDF-</html>", None),  # spoofed: the signature must come first
        (b"", None),
    ],
)
def test_sniff_reads_the_real_format(data: bytes, expected: str | None) -> None:
    assert sniff(data) == expected


@pytest.mark.parametrize(
    ("raw", "content_type", "expected"),
    [
        ("Tenancy agreement v2.pdf", PDF, "Tenancy agreement v2.pdf"),
        ("C:\\Users\\me\\signed.PDF", PDF, "signed.pdf"),
        ("../../etc/passwd", PDF, "passwd.pdf"),
        ("photo.exe", JPEG, "photo.jpg"),
        ("Caf\u00e9 <agreement>.docx", DOCX, "Cafe _agreement.docx"),
        ("....", PNG, "document.png"),
        ("a" * 300 + ".pdf", PDF, "a" * 116 + ".pdf"),
    ],
)
def test_display_filename_is_safe_and_matches_the_format(
    raw: str, content_type: str, expected: str
) -> None:
    assert display_filename(raw, content_type) == expected


def test_keys_are_built_from_ids_only() -> None:
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    assert incoming_key(a, b, c) == f"incoming/{a}/{b}/{c}"
    assert stored_key(a, b, c) == f"agreements/{a}/{b}/{c}"
