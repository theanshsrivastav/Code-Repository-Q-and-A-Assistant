"""Redis-backed fixed-window IP rate limiter (uses its own Redis DB)."""

import logging
import time

from fastapi import HTTPException, Request, status

from app.config import get_settings

logger = logging.getLogger(__name__)

_redis_client = None


def _get_redis():
    global _redis_client
    if _redis_client is None:
        import redis

        cfg = get_settings()
        _redis_client = redis.Redis.from_url(
            cfg.redis_ratelimit_url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
    return _redis_client


def enforce_rate_limit(request: Request) -> None:
    """FastAPI dependency enforcing per-IP request limits using Redis INCR + EXPIRE."""
    cfg = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    window_bucket = int(time.time()) // max(cfg.rate_limit_window_seconds, 1)
    key = f"repoqa:rl:{client_ip}:{window_bucket}"

    try:
        client = _get_redis()
        count = client.incr(key)
        if count == 1:
            client.expire(key, cfg.rate_limit_window_seconds)
        if count > cfg.rate_limit_requests:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please try again in a minute.",
            )
    except HTTPException:
        raise
    except Exception as exc:
        # Fail open so a Redis hiccup doesn't take down local dev or demos.
        logger.warning("Rate limiter unavailable (allowing request): %s", exc)
