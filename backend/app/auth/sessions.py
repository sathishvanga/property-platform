import hashlib
import json
import secrets
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from typing import NamedTuple

from redis.asyncio import Redis

OAUTH_STATE_TTL = 600


@dataclass
class SessionData:
    user_id: str
    cognito_sub: str
    access_token: str
    refresh_token: str
    access_expires_at: float
    csrf_token: str
    created_at: float
    last_seen: float
    active_membership_id: str | None = None
    mfa_setup_only: bool = False
    new_membership_ids: list[str] = field(default_factory=list)


class OAuthState(NamedTuple):
    verifier: str
    nonce: str
    binding_hash: str
    return_to: str | None = None


def hash_binding(binding: str) -> str:
    return hashlib.sha256(binding.encode()).hexdigest()


def _key(session_id: str) -> str:
    return "sess:" + hashlib.sha256(session_id.encode()).hexdigest()


class SessionStore:
    def __init__(
        self,
        redis: "Redis",
        idle_seconds: int,
        absolute_seconds: int,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._redis = redis
        self._idle = idle_seconds
        self._absolute = absolute_seconds
        self._clock = clock

    def _ttl(self, data: SessionData) -> int:
        remaining_absolute = self._absolute - (self._clock() - data.created_at)
        return max(1, int(min(self._idle, remaining_absolute)))

    def _expired(self, data: SessionData) -> bool:
        now = self._clock()
        return now - data.last_seen > self._idle or now - data.created_at > self._absolute

    async def create(self, data: SessionData) -> str:
        session_id = secrets.token_urlsafe(32)
        await self._redis.set(_key(session_id), json.dumps(asdict(data)), ex=self._ttl(data))
        return session_id

    async def get(self, session_id: str) -> SessionData | None:
        raw = await self._redis.get(_key(session_id))
        if raw is None:
            return None
        stored = json.loads(raw)
        # Ignore unknown keys so an older build can still read sessions a newer one wrote.
        known = {f.name for f in fields(SessionData)}
        data = SessionData(**{k: v for k, v in stored.items() if k in known})
        if self._expired(data):
            await self.delete(session_id)
            return None
        return data

    async def save(self, session_id: str, data: SessionData) -> None:
        data.last_seen = self._clock()
        await self._redis.set(_key(session_id), json.dumps(asdict(data)), ex=self._ttl(data))

    async def delete(self, session_id: str) -> None:
        await self._redis.delete(_key(session_id))

    async def put_oauth_state(
        self,
        state: str,
        verifier: str,
        nonce: str,
        binding: str,
        return_to: str | None = None,
    ) -> None:
        """Store the login state server-side; only a SHA-256 of the browser-binding value is
        kept. `return_to` must already be validated by the caller."""
        record = json.dumps([verifier, nonce, hash_binding(binding), return_to])
        await self._redis.set(f"oauth:{state}", record, ex=OAUTH_STATE_TTL)

    async def pop_oauth_state(self, state: str) -> OAuthState | None:
        """Consume a login state (single use)."""
        raw = await self._redis.getdel(f"oauth:{state}")
        if raw is None:
            return None
        values = json.loads(raw)
        # Records written before return_to existed have three elements.
        return OAuthState(*values[:4])
