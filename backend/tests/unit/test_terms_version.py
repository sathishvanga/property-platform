"""Spec 12, D5: the version an agency accepts is the version the public page shows.

The value is written in two places, the API's setting and the public site's terms page, and
nothing else holds them together. When the final terms replace the draft, both change in the
same commit or this fails (runbook, release checks)."""

import re
from pathlib import Path

from app.core.config import Settings

SITE_TERMS = Path(__file__).resolve().parents[3] / "public-site" / "src" / "content" / "terms.ts"


def test_the_api_default_is_the_version_the_site_shows() -> None:
    shown = re.search(r'TERMS_VERSION = "([^"]+)"', SITE_TERMS.read_text())
    assert shown is not None
    assert Settings.model_fields["terms_version"].default == shown.group(1)


def test_the_site_writes_the_version_once() -> None:
    # A second copy in the site (a page that types the version out by hand) would pass the
    # check above and still show people a version nobody accepted.
    site = SITE_TERMS.parents[2]
    version = Settings.model_fields["terms_version"].default
    holders = sorted(
        path.relative_to(site).as_posix()
        for path in (site / "src").rglob("*.ts")
        if version in path.read_text()
    )
    assert holders == ["src/content/terms.ts"]
