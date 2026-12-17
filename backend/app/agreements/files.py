"""File rules for agreement documents (spec 4, section 7): object keys from server ids only,
formats sniffed from the bytes, display names sanitised, the 20 MiB limit."""

import io
import re
import unicodedata
import zipfile
from uuid import UUID

MAX_FILE_BYTES = 20 * 1024 * 1024
PDF = "application/pdf"
JPEG = "image/jpeg"
PNG = "image/png"
WEBP = "image/webp"  # evidence photos only (spec 8a, D19): agreements never accept it
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# Unsigned and executed copies: PDF or DOCX. Signed copies: PDF, JPEG or PNG (spec 12).
ALLOWED_TYPES: dict[str, tuple[str, ...]] = {
    "unsigned": (PDF, DOCX),
    "executed": (PDF, DOCX),
    "signed": (PDF, JPEG, PNG),
}
EXTENSIONS = {PDF: ".pdf", JPEG: ".jpg", PNG: ".png", DOCX: ".docx"}
MAX_DISPLAY_NAME = 120
_UNSAFE = re.compile(r"[^A-Za-z0-9 ._()-]+")


def incoming_key(agency_id: UUID, agreement_id: UUID, upload_id: UUID) -> str:
    """Where the browser uploads (presigned POST). Expired by a bucket lifecycle rule."""
    return f"incoming/{agency_id}/{agreement_id}/{upload_id}"


def stored_key(agency_id: UUID, agreement_id: UUID, file_id: UUID) -> str:
    """Where a confirmed file lives; the prefix GuardDuty protects."""
    return f"agreements/{agency_id}/{agreement_id}/{file_id}"


def _is_docx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
    except (zipfile.BadZipFile, ValueError):
        return False
    return "[Content_Types].xml" in names and "word/document.xml" in names


def sniff(data: bytes) -> str | None:
    """The real format from the file's first bytes (never the browser's claim), or None."""
    if data.startswith(b"%PDF-"):
        return PDF
    if data.startswith(b"\xff\xd8\xff"):
        return JPEG
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return WEBP
    if data.startswith(b"PK\x03\x04") and _is_docx(data):
        return DOCX
    return None


def display_filename(raw: str, content_type: str) -> str:
    """A safe display name: no path, no control or unusual characters, at most 120 characters,
    ending in the extension of the sniffed format. Display only: never part of a key."""
    base = raw.replace("\\", "/").rsplit("/", 1)[-1]
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    stem = base.rsplit(".", 1)[0] if "." in base else base
    stem = _UNSAFE.sub("_", stem).strip(" ._") or "document"
    ext = EXTENSIONS[content_type]
    return stem[: MAX_DISPLAY_NAME - len(ext)] + ext
