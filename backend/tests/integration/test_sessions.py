import hashlib
from collections.abc import AsyncIterator

import pytest
from redis.asyncio import Redis

from app.auth.sessions import SessionData, SessionStore, hash_binding
from app.core.redis import build_redis

pytestmark = pytest.mark.integration


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
async def redis(redis_url: str) -> AsyncIterator[Redis]:
    r = build_redis(redis_url)
    yield r
    await r.aclose()


def _data(clock: Clock) -> SessionData:
    return SessionData(
        user_id="u1",
        cognito_sub="s1",
        access_token="at",
        refresh_token="rt",
        access_expires_at=clock.now + 3600,
        csrf_token="csrf",
        created_at=clock.now,
        last_seen=clock.now,
    )


async def test_create_and_get_roundtrip(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    got = await store.get(sid)
    assert got is not None and got.user_id == "u1" and got.csrf_token == "csrf"
    assert len(sid) >= 43


async def test_raw_session_id_is_not_stored_as_key(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    assert await redis.exists(f"sess:{sid}") == 0
    assert await redis.exists(f"sess:{hashlib.sha256(sid.encode()).hexdigest()}") == 1


async def test_idle_expiry(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    clock.now += 601
    assert await store.get(sid) is None


async def test_save_extends_idle_but_not_absolute(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    for _ in range(3):
        clock.now += 500
        data = await store.get(sid)
        if data is None:
            break
        await store.save(sid, data)
    # 1500 s after creation: past the absolute limit even though never idle for 600 s.
    assert await store.get(sid) is None


async def test_delete(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    await store.delete(sid)
    assert await store.get(sid) is None


async def test_oauth_state_is_single_use(redis: Redis) -> None:
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200)
    await store.put_oauth_state("st", "verifier", "nonce", "binding")
    assert await store.pop_oauth_state("st") == (
        "verifier",
        "nonce",
        hash_binding("binding"),
        None,
    )
    assert await store.pop_oauth_state("st") is None


async def test_oauth_state_carries_return_to(redis: Redis) -> None:
    store = SessionStore(redis, idle_seconds=3600, absolute_seconds=7200)
    await store.put_oauth_state("st2", "v", "n", "b", return_to="/apply/abcDEF123456")
    popped = await store.pop_oauth_state("st2")
    assert popped is not None and popped.return_to == "/apply/abcDEF123456"


async def test_oauth_state_written_by_older_build_still_reads(redis: Redis) -> None:
    store = SessionStore(redis, idle_seconds=3600, absolute_seconds=7200)
    await redis.set("oauth:old", '["v", "n", "h"]')
    assert await store.pop_oauth_state("old") == ("v", "n", "h", None)


async def test_get_ignores_unknown_keys_and_defaults_missing_ones(redis: Redis) -> None:
    import json

    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    key = f"sess:{hashlib.sha256(sid.encode()).hexdigest()}"
    stored = json.loads(await redis.get(key))
    stored["from_a_newer_build"] = 1
    del stored["new_membership_ids"]  # session written by an older build
    await redis.set(key, json.dumps(stored))
    got = await store.get(sid)
    assert got is not None and got.user_id == "u1" and got.new_membership_ids == []
