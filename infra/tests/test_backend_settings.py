"""Values the infrastructure, the backend and the public site must agree on, checked without
building a stack (spec 12, D5 and D18). Each test skips when the other folder is not in the
checkout."""

import re
from pathlib import Path

import pytest

from pp_infra.auth import INVITE_VALID_DAYS
from pp_infra.config import DEFAULT_TERMS_VERSION

ROOT = Path(__file__).resolve().parents[2]
BACKEND_SETTINGS = ROOT / "backend" / "app" / "core" / "config.py"
SITE_TERMS = ROOT / "public-site" / "src" / "content" / "terms.ts"


def _backend_settings() -> str:
    if not BACKEND_SETTINGS.is_file():
        pytest.skip("the backend is not in this checkout")
    return BACKEND_SETTINGS.read_text()


def test_invite_days_fit_the_backend_setting() -> None:
    """The backend refuses to start with a number outside its range. Its own default is what a
    laptop uses against the dev sign-in pool, so that must be the pool's number too."""
    found = re.search(r"invite_valid_days: int = Field\((\d+), ge=(\d+), le=(\d+)\)", _backend_settings())
    assert found is not None, "invite_valid_days is no longer written as Field(default, ge=, le=)"
    default, lowest, highest = (int(number) for number in found.groups())
    assert lowest <= INVITE_VALID_DAYS <= highest
    assert default == INVITE_VALID_DAYS


def test_terms_version_default_is_the_backends() -> None:
    found = re.search(r'terms_version: str = "([^"]+)"', _backend_settings())
    assert found is not None, "terms_version is no longer written as a plain default"
    assert found.group(1) == DEFAULT_TERMS_VERSION


def test_terms_version_default_is_the_one_the_site_shows() -> None:
    """An agency must be recorded as accepting the version the page /terms shows. When the final
    terms replace the draft, the site, the backend default and this default change together."""
    if not SITE_TERMS.is_file():
        pytest.skip("the public site is not in this checkout")
    found = re.search(r'TERMS_VERSION = "([^"]+)"', SITE_TERMS.read_text())
    assert found is not None, "TERMS_VERSION is no longer written as a plain value"
    assert found.group(1) == DEFAULT_TERMS_VERSION
