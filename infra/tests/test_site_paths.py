"""The list of paths that go to the public site, checked without building a stack."""

from fnmatch import fnmatchcase
from pathlib import Path

import pytest

from pp_infra.app_service import SITE_PATHS

SITE = Path(__file__).resolve().parents[2] / "public-site"
SITE_ROUTES = SITE / "src" / "app"
# Files the site serves as they are (its stylesheet, script, fonts and fixed photos).
SITE_FILES = SITE / "public"
# The priority of the load balancer rule that sends every other path from CloudFront to the API.
API_RULE_PRIORITY = 10
FIRST_SITE_PRIORITY = 5


def _routed(path: str) -> bool:
    """CloudFront and the load balancer match a path pattern the same way for `*`."""
    return any(fnmatchcase(path, pattern) for group in SITE_PATHS for pattern in group)


def test_site_path_groups_fit_the_load_balancer_limits() -> None:
    # One rule per group, from priority 5 up, all before the API rule.
    assert FIRST_SITE_PRIORITY + len(SITE_PATHS) - 1 < API_RULE_PRIORITY
    for group in SITE_PATHS:
        # A rule allows five condition values in total; the origin header takes one.
        assert 1 <= len(group) <= 4
    patterns = [pattern for group in SITE_PATHS for pattern in group]
    assert len(patterns) == len(set(patterns))
    assert all(pattern.startswith("/") for pattern in patterns)


def test_pages_for_agents_and_terms_go_to_the_site_and_nothing_near_them() -> None:
    assert _routed("/for-letting-agents")
    assert _routed("/terms")
    # Exact paths: the app keeps every other address, such as its own sign-up page.
    kept_by_the_app = (
        "/terms/",
        "/terms/2026",
        "/termsandconditions",
        "/for-letting-agents/x",
        "/start-agency",
        "/",
    )
    for path in kept_by_the_app:
        assert not _routed(path), path
    # Neither pattern may swallow the API or the media files.
    assert not _routed("/api/v1/auth/me")
    assert not _routed("/media/x/large.webp")


def test_every_page_of_the_public_site_is_routed_to_it() -> None:
    """A page added to the site with no entry in SITE_PATHS works locally and in the site's own
    tests, but in AWS its path falls through to the app. Each route handler of the site must be
    matched by a pattern."""
    if not SITE_ROUTES.is_dir():
        pytest.skip("the public site is not in this checkout")
    samples = []
    for handler in sorted(SITE_ROUTES.rglob("route.ts")):
        segments = handler.parent.relative_to(SITE_ROUTES).parts
        if any(segment.startswith("[...") for segment in segments):
            continue  # the catch-all 404 page: any path that reaches the site and matches nothing
        samples.append("/" + "/".join("x" if segment.startswith("[") else segment for segment in segments))
    assert "/for-letting-agents" in samples and "/terms" in samples and "/property/x/report" in samples
    assert [path for path in samples if not _routed(path)] == []


def test_the_sites_own_files_go_to_the_site_and_nothing_near_them() -> None:
    # Pages link to a file with a version in the address; the plain address works too.
    assert _routed("/site-assets/v0123456789/site.css")
    assert _routed("/site-assets/v0123456789/fonts/archivo-variable-latin.woff2")
    assert _routed("/site-assets/site.js")
    # The app keeps its own files, and the pattern swallows nothing beside its folder.
    for path in ("/assets/index-abc123.js", "/site-assets", "/site-assetsx/site.css", "/index.html"):
        assert not _routed(path), path


def test_every_file_the_public_site_serves_is_routed_to_it() -> None:
    """A file put in the site's `public` folder outside a routed path would be served locally and
    by the container, but in AWS the request would fall through to the app."""
    if not SITE_FILES.is_dir():
        pytest.skip("the public site has no files of its own in this checkout")
    files = ["/" + f.relative_to(SITE_FILES).as_posix() for f in sorted(SITE_FILES.rglob("*")) if f.is_file()]
    assert any(path.endswith(".css") for path in files) and any(path.endswith(".woff2") for path in files)
    assert [path for path in files if not _routed(path)] == []
