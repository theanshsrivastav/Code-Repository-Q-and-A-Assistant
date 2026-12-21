"""Redis answer cache keyed by repo, commit, question, and active config flags."""

import hashlib
import json
import logging

logger = logging.getLogger(__name__)


def make_cache_key(
    repo_id: str,
    commit_hash: str,
    question: str,
    config_signature: str,
) -> str:
    """Build a stable Redis key so config or commit changes automatically bust cache."""
    normalized_q = " ".join(question.strip().lower().split())
    raw = f"{repo_id}|{commit_hash}|{config_signature}|{normalized_q}".encode()
    digest = hashlib.sha256(raw).hexdigest()
    return f"repoqa:answer:{digest}"


class AnswerCache:
    """Thin Redis JSON cache with TTL and fail-open behavior if Redis is unavailable."""

    def __init__(self, redis_url: str, ttl_seconds: int = 3600, enabled: bool = True) -> None:
        self.redis_url = redis_url
        self.ttl_seconds = ttl_seconds
        self.enabled = enabled
        self._client = None

    def _get_client(self):
        if self._client is None:
            import redis

            self._client = redis.Redis.from_url(
                self.redis_url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
            )
        return self._client

    def get(self, key: str) -> dict[str, object] | None:
        """Return cached payload dict or None on miss/error."""
        if not self.enabled:
            return None
        try:
            raw = self._get_client().get(key)
            if raw is None:
                return None
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except Exception as exc:
            logger.warning("Cache GET failed (continuing without cache): %s", exc)
            return None

    def set(self, key: str, payload: dict[str, object]) -> None:
        """Store a verified answer dict in Redis with configured TTL."""
        if not self.enabled:
            return
        try:
            self._get_client().setex(key, self.ttl_seconds, json.dumps(payload))
        except Exception as exc:
            logger.warning("Cache SET failed (continuing without cache): %s", exc)
