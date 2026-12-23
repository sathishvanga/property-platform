"""The list of paths that go to the public site, checked without building a stack."""

from fnmatch import fnmatchcase
from pathlib import Path

import pytest

from pp_infra.app_service import SITE_PATHS

SITE_ROUTES = Path(__file__).resolve().parents[2] / "public-site" / "src" / "app"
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
