"""A NUL character (which PostgreSQL text cannot hold) is refused with 422 wherever a request
carries text, instead of failing in the database with 500."""

from typing import Any

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.integration
MESSAGE = "Remove the special character that cannot be saved"
BAD = "a\u0000b"


@pytest.mark.parametrize(
    ("method", "url", "body", "loc"),
    [
        ("POST", "/api/v1/issues", {"title": BAD}, ["body", "title"]),
        ("POST", "/api/v1/conversations", {"body": BAD}, ["body", "body"]),
        ("POST", "/api/v1/apply/abc", {"lead": {"full_name": BAD}}, ["body", "lead", "full_name"]),
        (
            "PUT",
            "/api/v1/listings/x/photos/order",
            {"rooms": [{"name": BAD}]},
            ["body", "rooms", 0, "name"],
        ),
        ("POST", "/api/v1/members/invite", {BAD: "x"}, ["body"]),
        ("GET", "/api/v1/public/marketplace/search?location=a%00b", None, ["query", "location"]),
        ("GET", "/api/v1/public/marketplace/listings/a%00b", None, ["path", "slug"]),
    ],
)
async def test_a_nul_character_is_a_422_naming_the_field(
    client: AsyncClient, method: str, url: str, body: Any, loc: list[Any]
) -> None:
    r = await client.request(method, url, json=body)
    assert r.status_code == 422, r.text
    assert r.json()["type"] == "validation-error"
    assert r.json()["errors"] == [{"loc": loc, "msg": MESSAGE}]


async def test_a_literal_backslash_u0000_is_ordinary_text(client: AsyncClient) -> None:
    r = await client.post("/api/v1/issues", json={"title": "\\u0000 is how JSON writes it"})
    assert r.status_code == 401, r.text  # reaches the route, which wants a session


async def test_malformed_json_is_still_reported_by_the_route(client: AsyncClient) -> None:
    r = await client.post(
        "/api/v1/issues", content=b"{not json", headers={"Content-Type": "application/json"}
    )
    assert r.status_code in (401, 422) and "cannot be saved" not in r.text
