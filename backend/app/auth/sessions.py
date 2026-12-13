import asyncio
import hashlib
import json
import secrets
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field, fields
from typing import NamedTuple

from redis.asyncio import Redis
from redis.exceptions import WatchError

OAUTH_STATE_TTL = 600
# Longer than the 10 s token endpoint timeout, so a live refresh never loses its lock; a crashed
# worker's lock expires on its own.
REFRESH_LOCK_TTL = 15
_RELEASE_IF_OWNER = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) "
    "else return 0 end"
)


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
    # Bumped every time access/refresh tokens are replaced, so a stale save cannot roll them back.
    token_version: int = 0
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
        """Write the session. Tokens are never rolled back: if the stored copy has newer tokens
        (another request refreshed since `data` was read) they are kept and copied into `data`,
        because a rotated refresh token cannot be recovered once it is overwritten."""
        key = _key(session_id)
        async with self._redis.pipeline(transaction=True) as pipe:
            while True:
                try:
                    await pipe.watch(key)
                    raw = await pipe.get(key)
                    if raw is not None:
                        stored = SessionData(
                            **{
                                k: v
                                for k, v in json.loads(raw).items()
                                if k in {f.name for f in fields(SessionData)}
                            }
                        )
                        if stored.token_version > data.token_version:
                            data.access_token = stored.access_token
                            data.refresh_token = stored.refresh_token
                            data.access_expires_at = stored.access_expires_at
                            data.token_version = stored.token_version
                    data.last_seen = self._clock()
                    pipe.multi()  # type: ignore[no-untyped-call]
                    pipe.set(key, json.dumps(asdict(data)), ex=self._ttl(data))
                    await pipe.execute()
                    return
                except WatchError:
                    continue

    def refresh_lock_key(self, session_id: str) -> str:
        return "lock:refresh:" + hashlib.sha256(session_id.encode()).hexdigest()

    @asynccontextmanager
    async def refresh_lock(self, session_id: str, wait_seconds: float) -> AsyncIterator[bool]:
        """Serialise token refreshes of one session. Yields True when the lock is held. If it
        cannot be taken within `wait_seconds` (a stuck holder) it yields False and the caller
        carries on without it, relying on the grace period, rather than logging the user out."""
        key = self.refresh_lock_key(session_id)
        owner = secrets.token_hex(8)
        deadline = time.monotonic() + wait_seconds
        held = False
        while True:
            if await self._redis.set(key, owner, nx=True, ex=REFRESH_LOCK_TTL):
                held = True
                break
            if time.monotonic() >= deadline:
                break
            await asyncio.sleep(0.05)
        try:
            yield held
        finally:
            if held:
                await self._redis.eval(_RELEASE_IF_OWNER, 1, key, owner)  # type: ignore[misc]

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
