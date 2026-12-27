import base64
import hashlib
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from jwt.types import Options as JwtOptions

from app.core.config import Settings

SCOPES = "openid email profile"
JWKS_MIN_REFETCH_SECONDS = 60
# Deliberately longer than the 8 s overall budget the refresh path puts around the call
# (asyncio.timeout in auth/deps.py), so that budget is what normally fires. Any httpx timeout is
# transient as well.
TOKEN_TIMEOUT = httpx.Timeout(10.0, connect=3.0)


class OidcError(Exception):
    """The token endpoint did not give tokens. On its own (a 4xx other than invalid_grant, which
    points at our configuration) it never means the user's session is over."""


class OidcTransientError(OidcError):
    """Timeouts, transport errors, 5xx, 429 or an unreadable reply: try again later."""


class RefreshRejected(OidcError):
    """The token endpoint answered invalid_grant: the code or refresh token is definitively
    unusable (expired, revoked or already rotated out). The only error that ends a session."""


class InvalidToken(Exception):
    pass


@dataclass(frozen=True)
class Pkce:
    verifier: str
    challenge: str


def _oauth_error(r: httpx.Response) -> str | None:
    try:
        error = r.json()["error"]
    except (ValueError, KeyError, TypeError):
        return None
    return error if isinstance(error, str) else None


def new_pkce() -> Pkce:
    verifier = secrets.token_urlsafe(64)  # 86 chars, within RFC 7636's 43-128
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return Pkce(verifier, challenge)


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str | None
    id_token: str | None
    expires_in: int


class OidcClient:
    def __init__(
        self, settings: Settings, http: httpx.AsyncClient, clock: Callable[[], float] = time.time
    ) -> None:
        self._s = settings
        self._http = http
        self._clock = clock
        self._keys: dict[str, jwt.PyJWK] = {}
        self._last_attempt: float | None = None

    def authorize_url(
        self, state: str, code_challenge: str, nonce: str, *, sign_up: bool = False
    ) -> str:
        """`sign_up` opens the provider's "create an account" form, which takes the same
        parameters and links to sign-in for a person who has an account."""
        params = {
            "response_type": "code",
            "client_id": self._s.cognito_client_id,
            "redirect_uri": self._s.callback_url,
            "scope": SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        page = "signup" if sign_up else "oauth2/authorize"
        return f"{self._s.cognito_domain}/{page}?{urlencode(params)}"

    def logout_url(self) -> str:
        params = {"client_id": self._s.cognito_client_id, "logout_uri": f"{self._s.app_base_url}/"}
        return f"{self._s.cognito_domain}/logout?{urlencode(params)}"

    async def _token_request(self, form: dict[str, str]) -> TokenSet:
        try:
            r = await self._http.post(
                f"{self._s.cognito_domain}/oauth2/token", data=form, timeout=TOKEN_TIMEOUT
            )
        except httpx.HTTPError as exc:
            raise OidcTransientError("token endpoint unreachable") from exc
        if r.status_code != 200:
            if r.status_code == 400 and _oauth_error(r) == "invalid_grant":
                raise RefreshRejected("token endpoint returned invalid_grant")
            if r.status_code >= 500 or r.status_code == 429:
                raise OidcTransientError(f"token endpoint returned {r.status_code}")
            raise OidcError(f"token endpoint returned {r.status_code}")
        try:
            body = r.json()
            return TokenSet(
                access_token=str(body["access_token"]),
                refresh_token=body.get("refresh_token"),
                id_token=body.get("id_token"),
                expires_in=int(body.get("expires_in", 3600)),
            )
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise OidcTransientError("malformed token response") from exc

    async def exchange_code(self, code: str, verifier: str) -> TokenSet:
        return await self._token_request(
            {
                "grant_type": "authorization_code",
                "client_id": self._s.cognito_client_id,
                "code": code,
                "redirect_uri": self._s.callback_url,
                "code_verifier": verifier,
            }
        )

    async def refresh(self, refresh_token: str) -> TokenSet:
        return await self._token_request(
            {
                "grant_type": "refresh_token",
                "client_id": self._s.cognito_client_id,
                "refresh_token": refresh_token,
            }
        )

    async def _fetch_jwks(self) -> None:
        # Record the attempt first so a failing endpoint is also rate limited.
        self._last_attempt = self._clock()
        try:
            r = await self._http.get(f"{self._s.cognito_issuer}/.well-known/jwks.json", timeout=5.0)
            r.raise_for_status()
            self._keys = {k["kid"]: jwt.PyJWK(k) for k in r.json()["keys"]}
        except (httpx.HTTPError, ValueError, KeyError, TypeError, jwt.PyJWTError) as exc:
            raise InvalidToken("signing keys unavailable") from exc

    async def _key_for(self, token: str) -> jwt.PyJWK:
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except jwt.PyJWTError as exc:
            raise InvalidToken("malformed token") from exc
        if not kid:
            raise InvalidToken("token has no kid")
        # Fetch on first use; on an unknown kid (rotation) or empty cache re-fetch, at most once
        # per JWKS_MIN_REFETCH_SECONDS so bad kids or a failing endpoint cannot make us hammer it.
        if kid not in self._keys and (
            self._last_attempt is None
            or self._clock() - self._last_attempt >= JWKS_MIN_REFETCH_SECONDS
        ):
            await self._fetch_jwks()
        key = self._keys.get(kid)
        if key is None:
            raise InvalidToken("unknown signing key")
        return key

    async def _decode(self, token: str, **kwargs: Any) -> dict[str, Any]:
        key = await self._key_for(token)
        options = JwtOptions(require=["exp", "iat", "iss", "sub"], enforce_minimum_key_length=True)
        options.update(kwargs.pop("options", {}))
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key=key,
                algorithms=["RS256"],
                issuer=self._s.cognito_issuer,
                options=options,
                **kwargs,
            )
        except jwt.PyJWTError as exc:
            raise InvalidToken(str(exc)) from exc
        return claims

    async def validate_id_token(self, token: str, nonce: str) -> dict[str, Any]:
        if not nonce:
            raise InvalidToken("missing expected nonce")
        claims = await self._decode(token, audience=self._s.cognito_client_id)
        if claims.get("token_use") != "id":
            raise InvalidToken("not an id token")
        if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
            raise InvalidToken("nonce mismatch")
        return claims

    async def validate_access_token(self, token: str) -> dict[str, Any]:
        claims = await self._decode(token, options={"verify_aud": False})
        if claims.get("token_use") != "access":
            raise InvalidToken("not an access token")
        if claims.get("client_id") != self._s.cognito_client_id:
            raise InvalidToken("wrong client")
        return claims
