"""Malware scan results for agreement documents (spec 4, section 7).

In AWS, Amazon GuardDuty Malware Protection for S3 scans every new object under the protected
prefix and writes its result to the object tag `GuardDutyMalwareScanStatus`. The app reads that
tag; until it appears the file stays `pending` and cannot be downloaded. Locally and in tests
the fake scanner reads the bytes: the EICAR test string is infected, anything else is clean.
"""

from typing import Literal, Protocol

from app.core.documents import DocumentStore

ScanResult = Literal["pending", "clean", "infected", "failed"]
SCAN_TAG = "GuardDutyMalwareScanStatus"
# GuardDuty's tag values. UNSUPPORTED (for example a password-protected archive) and
# ACCESS_DENIED are treated as failed: such a file is never served.
_TAG_RESULTS: dict[str, ScanResult] = {
    "NO_THREATS_FOUND": "clean",
    "THREATS_FOUND": "infected",
    "UNSUPPORTED": "failed",
    "ACCESS_DENIED": "failed",
    "FAILED": "failed",
}
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
MAX_FAKE_SCAN_BYTES = 20 * 1024 * 1024


class Scanner(Protocol):
    async def result(self, store: DocumentStore, key: str) -> ScanResult: ...


class GuardDutyTagScanner:
    async def result(self, store: DocumentStore, key: str) -> ScanResult:
        value = (await store.tags(key)).get(SCAN_TAG)
        if value is None:
            return "pending"
        return _TAG_RESULTS.get(value, "failed")


class FakeScanner:
    async def result(self, store: DocumentStore, key: str) -> ScanResult:
        data = await store.get(key, max_bytes=MAX_FAKE_SCAN_BYTES)
        return "infected" if EICAR in data else "clean"


def build_scanner(kind: str) -> Scanner:
    return FakeScanner() if kind == "fake" else GuardDutyTagScanner()
