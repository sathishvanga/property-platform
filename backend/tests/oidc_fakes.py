import time
import uuid
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm


class FakeIssuer:
    """Signs Cognito-shaped tokens with a local RSA key and serves the matching JWKS."""

    def __init__(self, issuer: str, client_id: str) -> None:
        self.issuer = issuer
        self.client_id = client_id
        self.rotate()

    def rotate(self) -> None:
        self.kid = uuid.uuid4().hex
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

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
            "scope": "openid email profile aws.cognito.signin.user.admin",
            "iat": now,
            "exp": now + 3600,
        }
        claims.update(overrides)
        return self._sign(claims)
