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


async def test_session_from_before_two_factor_removal_still_loads(redis: Redis) -> None:
    """A session stored by a build that still had `mfa_setup_only` loads and saves cleanly."""
    import json

    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    key = f"sess:{hashlib.sha256(sid.encode()).hexdigest()}"
    stored = json.loads(await redis.get(key))
    stored["mfa_setup_only"] = True
    await redis.set(key, json.dumps(stored))
    got = await store.get(sid)
    assert got is not None and got.user_id == "u1" and got.csrf_token == "csrf"
    assert not hasattr(got, "mfa_setup_only")
    assert await store.save(sid, got)
    assert "mfa_setup_only" not in json.loads(await redis.get(key))


async def test_stale_save_does_not_roll_back_rotated_tokens(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    stale = await store.get(sid)
    rotated = await store.get(sid)
    assert stale is not None and rotated is not None
    rotated.refresh_token = "rt-2"
    rotated.access_token = "at-2"
    rotated.token_version += 1
    await store.save(sid, rotated)
    stale.active_membership_id = "m1"  # an unrelated change made from an older read
    await store.save(sid, stale)
    got = await store.get(sid)
    assert got is not None
    assert (got.refresh_token, got.access_token, got.token_version) == ("rt-2", "at-2", 1)
    assert got.active_membership_id == "m1"
    assert stale.refresh_token == "rt-2"  # the caller's copy is brought up to date


async def test_refresh_lock_is_exclusive_and_released(redis: Redis) -> None:
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200)
    async with store.refresh_lock("sid", wait_seconds=0.1) as held:
        assert held
        async with store.refresh_lock("sid", wait_seconds=0.1) as second:
            assert not second  # timed out waiting; proceeds without the lock
    async with store.refresh_lock("sid", wait_seconds=0.1) as again:
        assert again


async def test_save_and_touch_never_recreate_a_deleted_session(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    data = await store.get(sid)
    assert data is not None
    await store.delete(sid)
    assert await store.save(sid, data) is False
    assert await store.touch(sid) is False
    assert await store.get(sid) is None
    assert await redis.exists(f"sess:{hashlib.sha256(sid.encode()).hexdigest()}") == 0


async def test_touch_keeps_other_fields_from_the_stored_copy(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    sid = await store.create(_data(clock))
    other = await store.get(sid)
    assert other is not None
    other.active_membership_id = "m9"
    await store.save(sid, other)
    clock.now += 5
    assert await store.touch(sid) is True
    got = await store.get(sid)
    assert got is not None and got.active_membership_id == "m9" and got.last_seen == clock.now


async def test_a_session_can_have_a_shorter_idle_timeout(redis: Redis) -> None:
    clock = Clock()
    store = SessionStore(redis, idle_seconds=600, absolute_seconds=1200, clock=clock)
    data = _data(clock)
    data.idle_seconds = 300  # platform operators (spec 2026-12-16, 7.2)
    sid = await store.create(data)
    assert 0 < await redis.ttl("sess:" + hashlib.sha256(sid.encode()).hexdigest()) <= 300
    clock.now += 299
    assert await store.get(sid) is not None and await store.touch(sid)
    clock.now += 301
    assert await store.get(sid) is None
    # A longer value never extends the default.
    longer = _data(clock)
    longer.idle_seconds = 5000
    sid = await store.create(longer)
    clock.now += 601
    assert await store.get(sid) is None
