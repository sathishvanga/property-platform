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
    assert q["scope"] == ["openid email profile"]
    signup = urlparse(client.authorize_url("state-1", "chal", "nonce-1", sign_up=True))
    assert (signup.path, parse_qs(signup.query)) == ("/signup", q)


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


@respx.mock
async def test_signature_forged_with_other_key_but_known_kid_rejected(issuer: FakeIssuer) -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    other = FakeIssuer(SETTINGS.cognito_issuer, "client-1")
    other.kid = issuer.kid
    async with httpx.AsyncClient() as http:
        with pytest.raises(InvalidToken):
            await OidcClient(SETTINGS, http).validate_access_token(other.access_token("s"))


@respx.mock
async def test_hs256_token_keyed_with_public_key_rejected(issuer: FakeIssuer) -> None:
    import json as _json
    import time as _time

    import jwt

    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    now = int(_time.time())
    claims = {
        "sub": "s",
        "client_id": "client-1",
        "iss": SETTINGS.cognito_issuer,
        "token_use": "access",
        "iat": now,
        "exp": now + 600,
    }
    secret = _json.dumps(issuer.jwks()["keys"][0]).encode() * 2
    token = jwt.encode(claims, secret, algorithm="HS256", headers={"kid": issuer.kid})
    async with httpx.AsyncClient() as http:
        with pytest.raises(InvalidToken):
            await OidcClient(SETTINGS, http).validate_access_token(token)


@respx.mock
async def test_token_without_kid_and_garbage_rejected(issuer: FakeIssuer) -> None:
    import jwt

    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    now = int(time.time())
    nokid = jwt.encode(
        {"sub": "s", "iss": SETTINGS.cognito_issuer, "iat": now, "exp": now + 60},
        "k" * 40,
        algorithm="HS256",
    )
    async with httpx.AsyncClient() as http:
        oidc = OidcClient(SETTINGS, http)
        for bad in (nokid, "not-a-jwt"):
            with pytest.raises(InvalidToken):
                await oidc.validate_access_token(bad)


@respx.mock
async def test_jwks_server_error_raises_invalid_token(issuer: FakeIssuer) -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(500))
    async with httpx.AsyncClient() as http:
        with pytest.raises(InvalidToken):
            await OidcClient(SETTINGS, http).validate_access_token(issuer.access_token("s"))


@respx.mock
@pytest.mark.parametrize("body", [{"nokeys": 1}, {"keys": [{"kid": "x"}]}])
async def test_jwks_malformed_raises_invalid_token(
    issuer: FakeIssuer, body: dict[str, object]
) -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=body))
    async with httpx.AsyncClient() as http:
        with pytest.raises(InvalidToken):
            await OidcClient(SETTINGS, http).validate_access_token(issuer.access_token("s"))


@respx.mock
@pytest.mark.parametrize(
    "resp",
    [
        httpx.Response(200, content=b"<html>nope"),
        httpx.Response(200, json={"refresh_token": "r"}),
        httpx.Response(200, json={"access_token": "a", "expires_in": "soon"}),
    ],
)
async def test_token_endpoint_bad_body_raises_oidc_error(resp: httpx.Response) -> None:
    respx.post("https://auth.test/oauth2/token").mock(return_value=resp)
    async with httpx.AsyncClient() as http:
        with pytest.raises(OidcError):
            await OidcClient(SETTINGS, http).exchange_code("c", "v")


@respx.mock
async def test_failing_jwks_is_not_refetched_within_interval(issuer: FakeIssuer) -> None:
    now = [1000.0]
    route = respx.get(JWKS_URL).mock(return_value=httpx.Response(500))
    async with httpx.AsyncClient() as http:
        oidc = OidcClient(SETTINGS, http, clock=lambda: now[0])
        for _ in range(3):
            with pytest.raises(InvalidToken):
                await oidc.validate_access_token(issuer.access_token("s"))
        assert route.call_count == 1
        now[0] += 61
        with pytest.raises(InvalidToken):
            await oidc.validate_access_token(issuer.access_token("s"))
    assert route.call_count == 2


@respx.mock
async def test_token_without_exp_rejected(issuer: FakeIssuer) -> None:
    import jwt

    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    claims = {
        "sub": "s",
        "client_id": "client-1",
        "iss": SETTINGS.cognito_issuer,
        "token_use": "access",
        "iat": int(time.time()),
    }
    token = jwt.encode(claims, issuer._key, algorithm="RS256", headers={"kid": issuer.kid})
    async with httpx.AsyncClient() as http:
        with pytest.raises(InvalidToken):
            await OidcClient(SETTINGS, http).validate_access_token(token)


@respx.mock
async def test_empty_expected_nonce_rejected(issuer: FakeIssuer) -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    async with httpx.AsyncClient() as http:
        with pytest.raises(InvalidToken):
            await OidcClient(SETTINGS, http).validate_id_token(
                issuer.id_token("s", "a@b.test", ""), ""
            )


@respx.mock
async def test_token_signed_with_1024_bit_key_rejected(issuer: FakeIssuer) -> None:
    issuer.rotate(key_size=1024)
    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=issuer.jwks()))
    async with httpx.AsyncClient() as http:
        with pytest.raises(InvalidToken):
            await OidcClient(SETTINGS, http).validate_access_token(issuer.access_token("s"))
