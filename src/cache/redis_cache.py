"""
Redis cache for retrieval results.

The cache is optional: if Redis is unavailable, every function logs
a warning and behaves like a cache miss, so searches still work.
"""

import hashlib
import json
import logging

import redis

from config.settings import (
    REDIS_HOST,
    REDIS_PORT,
    REDIS_DB,
    REDIS_PASSWORD,
    REDIS_SOCKET_TIMEOUT,
    CACHE_TTL,
    DEFAULT_TOP_K,
    CACHE_VERSION_KEY,
    CACHE_KEY_PREFIX
)

logger = logging.getLogger(__name__)

# One shared client. redis-py keeps an internal connection pool,
# so connections are reused instead of opened for every call.
_client = None


def get_redis_client() -> redis.Redis:
    """Return the shared Redis client, creating it on first use."""

    global _client

    if _client is None:
        _client = redis.Redis(
            host=REDIS_HOST,
            port=REDIS_PORT,
            db=REDIS_DB,
            password=REDIS_PASSWORD,
            decode_responses=True,
            socket_timeout=REDIS_SOCKET_TIMEOUT,
            socket_connect_timeout=REDIS_SOCKET_TIMEOUT
        )

    return _client


def is_redis_available() -> bool:
    """Return True if Redis responds to a ping."""

    try:
        return bool(get_redis_client().ping())
    except redis.RedisError:
        return False


def get_cache_version() -> str:
    """Return the current cache version ("0" if Redis is unavailable)."""

    try:
        return get_redis_client().get(CACHE_VERSION_KEY) or "0"
    except redis.RedisError as error:
        logger.warning("Redis unavailable, cache disabled: %s", error)
        return "0"


def generate_cache_key(
    query: str,
    user_permissions: list[str],
    top_k: int = DEFAULT_TOP_K,
    document_ids: list[str] | None = None
) -> str:
    """
    Generate a cache key from the query, the user's permission scope,
    top_k, the optional document filter and the cache version.

    Users with different permissions, or searches limited to different
    documents, never share cache entries.
    """

    normalised_query = " ".join(query.lower().split())

    permission_scope = ",".join(sorted(user_permissions))

    cache_content = (
        f"{normalised_query}:"
        f"{permission_scope}:"
        f"{top_k}:"
        f"{get_cache_version()}"
    )

    # Searches limited to specific documents get their own entries.
    if document_ids:
        cache_content += ":docs=" + ",".join(sorted(set(document_ids)))

    cache_hash = hashlib.sha256(
        cache_content.encode("utf-8")
    ).hexdigest()

    return f"{CACHE_KEY_PREFIX}:{cache_hash}"


def get_cache(cache_key: str):
    """Return a cached result, or None on a miss or if Redis is unavailable."""

    try:
        cached_data = get_redis_client().get(cache_key)
    except redis.RedisError as error:
        logger.warning("Redis unavailable, skipping cache read: %s", error)
        return None

    if cached_data is None:
        return None

    return json.loads(cached_data)


def set_cache(cache_key: str, data):
    """Store a result with an expiry time. Does nothing if Redis is unavailable."""

    try:
        get_redis_client().setex(
            cache_key,
            CACHE_TTL,
            json.dumps(data)
        )
    except redis.RedisError as error:
        logger.warning("Redis unavailable, skipping cache write: %s", error)


def invalidate_cache() -> int | None:
    """
    Invalidate all existing query cache entries by incrementing the
    cache version. Returns the new version, or None if Redis is
    unavailable (cached entries then expire after CACHE_TTL).
    """

    try:
        return get_redis_client().incr(CACHE_VERSION_KEY)
    except redis.RedisError as error:
        logger.warning("Redis unavailable, cache not invalidated: %s", error)
        return None


def delete_cache(cache_key: str):
    """Delete a cached result. Does nothing if Redis is unavailable."""

    try:
        get_redis_client().delete(cache_key)
    except redis.RedisError as error:
        logger.warning("Redis unavailable, cache entry not deleted: %s", error)
