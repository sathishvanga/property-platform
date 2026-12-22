import asyncio
import time
import uuid
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm


class FakeIssuer:
    """Signs Cognito-shaped tokens with a local RSA key and serves the matching JWKS."""

    def __init__(self, issuer: str, client_id: str) -> None:
        self.issuer = issuer
        self.client_id = client_id
        self.rotate()

    def rotate(self, key_size: int = 2048) -> None:
        self.kid = uuid.uuid4().hex
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=key_size)

    def jwks(self) -> dict[str, Any]:
        jwk: dict[str, Any] = RSAAlgorithm.to_jwk(self._key.public_key(), as_dict=True)
        jwk.update({"kid": self.kid, "alg": "RS256", "use": "sig"})
        return {"keys": [jwk]}

    def _sign(self, claims: dict[str, Any]) -> str:
        return jwt.encode(claims, self._key, algorithm="RS256", headers={"kid": self.kid})

    def id_token(self, sub: str, email: str, nonce: str, **overrides: Any) -> str:
        now = int(time.time())
        claims = {
            "sub": sub,
            "email": email,
            "email_verified": True,
            "aud": self.client_id,
            "iss": self.issuer,
            "token_use": "id",
            "nonce": nonce,
            "iat": now,
            "exp": now + 3600,
        }
        claims.update(overrides)
        return self._sign(claims)

    def access_token(self, sub: str, **overrides: Any) -> str:
        now = int(time.time())
        claims = {
            "sub": sub,
            "client_id": self.client_id,
            "iss": self.issuer,
            "token_use": "access",
            "scope": "openid email profile",
            "iat": now,
            "exp": now + 3600,
        }
        claims.update(overrides)
        return self._sign(claims)


class FakeCognito:
    """httpx transport that serves the Cognito JWKS and /oauth2/token endpoints."""

    def __init__(self, issuer: FakeIssuer, domain: str) -> None:
        self.issuer = issuer
        self.domain = domain
        self._codes: dict[str, dict[str, str]] = {}
        self._refresh: dict[str, str] = {}
        self.fail_refresh = False
        # Refresh token rotation: each refresh issues a new refresh token and retires the old one
        # at once (the strictest case; the real service allows a short grace period).
        self.rotate_refresh = False
        self.refresh_delay = 0.0
        self.last_refresh_token: str | None = None
        # Replaces the refresh response: return a Response or raise an httpx error.
        self.refresh_fault: Callable[[], httpx.Response] | None = None
        self.token_calls = 0
        # Set when a refresh reaches the token endpoint (before any `refresh_delay`).
        self.refresh_started = asyncio.Event()

    def authorize(
        self,
        *,
        nonce: str,
        sub: str,
        email: str,
        name: str = "Test User",
        email_verified: bool = True,
    ) -> str:
        code = uuid.uuid4().hex
        self._codes[code] = {
            "nonce": nonce,
            "sub": sub,
            "email": email,
            "name": name,
            "email_verified": email_verified,
        }
        return code

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/.well-known/jwks.json"):
            return httpx.Response(200, json=self.issuer.jwks())
        if str(request.url) == f"{self.domain}/oauth2/token":
            self.token_calls += 1
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if form["grant_type"] == "authorization_code":
                c = self._codes.pop(form["code"], None)
                if c is None:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                refresh = uuid.uuid4().hex
                self._refresh[refresh] = c["sub"]
                return httpx.Response(
                    200,
                    json={
                        "access_token": self.issuer.access_token(c["sub"]),
                        "id_token": self.issuer.id_token(
                            c["sub"],
                            c["email"],
                            c["nonce"],
                            name=c["name"],
                            email_verified=c["email_verified"],
                        ),
                        "refresh_token": refresh,
                        "expires_in": 3600,
                    },
                )
            if form["grant_type"] == "refresh_token":
                self.refresh_started.set()
                if self.refresh_delay:
                    await asyncio.sleep(self.refresh_delay)
                if self.refresh_fault is not None:
                    return self.refresh_fault()
                sub = self._refresh.get(form["refresh_token"])
                if self.fail_refresh or sub is None:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                body: dict[str, object] = {
                    "access_token": self.issuer.access_token(sub),
                    "expires_in": 3600,
                }
                if self.rotate_refresh:
                    del self._refresh[form["refresh_token"]]
                    rotated = uuid.uuid4().hex
                    self._refresh[rotated] = sub
                    self.last_refresh_token = rotated
                    body["refresh_token"] = rotated
                return httpx.Response(200, json=body)
        return httpx.Response(404)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def register_refresh(self, refresh_token: str, sub: str) -> None:
        self._refresh[refresh_token] = sub
