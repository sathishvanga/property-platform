from redis.asyncio import Redis


def build_redis(url: str) -> Redis:
    client: Redis = Redis.from_url(
        url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2
    )
    return client
