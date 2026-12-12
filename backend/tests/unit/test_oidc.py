import base64
import hashlib
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx

from app.auth.oidc import InvalidToken, OidcClient, OidcError, new_pkce
from app.core.config import Settings
from tests.oidc_fakes import FakeIssuer

SETTINGS = Settings(
    app_base_url="https://app.test",
    cognito_user_pool_id="eu-west-2_pool",
    cognito_client_id="client-1",
    cognito_domain="https://auth.test",
)
JWKS_URL = f"{SETTINGS.cognito_issuer}/.well-known/jwks.json"


@pytest.fixture
def issuer() -> FakeIssuer:
    return FakeIssuer(SETTINGS.cognito_issuer, "client-1")


def test_pkce_challenge_is_s256_of_verifier() -> None:
    p = new_pkce()
    expected = base64.urlsafe_b64encode(hashlib.sha256(p.verifier.encode()).digest()).rstrip(b"=")
    assert p.challenge == expected.decode()
    assert 43 <= len(p.verifier) <= 128


def test_authorize_url_contains_required_params() -> None:
    client = OidcClient(SETTINGS, httpx.AsyncClient())
    url = urlparse(client.authorize_url("state-1", "chal", "nonce-1"))
    q = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://auth.test/oauth2/authorize"
    assert q["response_type"] == ["code"]
    assert q["client_id"] == ["client-1"]
    assert q["redirect_uri"] == ["https://app.test/api/v1/auth/callback"]
    assert q["code_challenge_method"] == ["S256"]
    assert q["state"] == ["state-1"] and q["nonce"] == ["nonce-1"]
    assert "aws.cognito.signin.user.admin" in q["scope"][0].split()


@respx.mock
async def test_exchange_code_posts_form() -> None:
    route = respx.post("https://auth.test/oauth2/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "a", "refresh_token": "r", "id_token": "i", "expires_in": 3600},
        )
    )
    async with httpx.AsyncClient() as http:
        tokens = await OidcClient(SETTINGS, http).exchange_code("code-1", "verifier-1")
    form = parse_qs(route.calls.last.request.content.decode())
    assert form["grant_type"] == ["authorization_code"]
    assert form["code_verifier"] == ["verifier-1"]
    assert tokens.access_token == "a" and tokens.refresh_token == "r"


@respx.mock
async def test_exchange_failure_raises_oidc_error() -> None:
    respx.post("https://auth.test/oauth2/token").mock(
        return_value=httpx.Response(400, json={"error": "invalid_grant"})
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(OidcError):
            await OidcClient(SETTINGS, http).exchange_code("bad", "v")


@respx.mock
async def test_validate_id_token_ok_and_nonce_checked(issuer: FakeIssuer) -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    async with httpx.AsyncClient() as http:
        oidc = OidcClient(SETTINGS, http)
        claims = await oidc.validate_id_token(issuer.id_token("sub-1", "a@b.test", "n1"), "n1")
        assert claims["sub"] == "sub-1"
        with pytest.raises(InvalidToken):
            await oidc.validate_id_token(issuer.id_token("sub-1", "a@b.test", "n1"), "other")


@respx.mock
@pytest.mark.parametrize(
    "overrides",
    [
        {"exp": int(time.time()) - 10},
        {"iss": "https://evil.test"},
        {"aud": "other-client"},
        {"token_use": "access"},
    ],
)
async def test_validate_id_token_rejects_bad_claims(
    issuer: FakeIssuer, overrides: dict[str, object]
) -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    async with httpx.AsyncClient() as http:
        with pytest.raises(InvalidToken):
            await OidcClient(SETTINGS, http).validate_id_token(
                issuer.id_token("s", "a@b.test", "n", **overrides), "n"
            )


@respx.mock
async def test_access_token_validation(issuer: FakeIssuer) -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    async with httpx.AsyncClient() as http:
        oidc = OidcClient(SETTINGS, http)
        assert (await oidc.validate_access_token(issuer.access_token("s")))["sub"] == "s"
        with pytest.raises(InvalidToken):
            await oidc.validate_access_token(issuer.access_token("s", token_use="id"))
        with pytest.raises(InvalidToken):
            await oidc.validate_access_token(issuer.access_token("s", client_id="other"))


@respx.mock
async def test_unknown_kid_refetch_is_rate_limited(issuer: FakeIssuer) -> None:
    now = [1000.0]
    route = respx.get(JWKS_URL).mock(side_effect=lambda _: httpx.Response(200, json=issuer.jwks()))
    async with httpx.AsyncClient() as http:
        oidc = OidcClient(SETTINGS, http, clock=lambda: now[0])
        await oidc.validate_access_token(issuer.access_token("s"))  # fetch 1
        issuer.rotate()
        with pytest.raises(InvalidToken):  # within 60 s: no re-fetch, unknown key
            await oidc.validate_access_token(issuer.access_token("s"))
        now[0] += 61
        await oidc.validate_access_token(issuer.access_token("s"))  # fetch 2 picks up new key
    assert route.call_count == 2


def test_logout_url() -> None:
    url = OidcClient(SETTINGS, httpx.AsyncClient()).logout_url()
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://auth.test/logout?")
    assert q["client_id"] == ["client-1"] and q["logout_uri"] == ["https://app.test/"]
