"""Authentication helpers for the tiny sample app."""

import hashlib
import hmac
import time

DEFAULT_EXPIRY_SECONDS = 3600


def is_expired(expires_at: float, now: float | None = None) -> bool:
    """Return True when a unix timestamp is in the past."""
    current = time.time() if now is None else now
    return current >= expires_at


class AuthService:
    """Hashes passwords and signs simple session tokens."""

    def __init__(self, secret_key: str, expiry_seconds: int = DEFAULT_EXPIRY_SECONDS) -> None:
        self.secret_key = secret_key
        self.expiry_seconds = expiry_seconds

    def hash_password(self, raw_password: str, salt: str) -> str:
        """Compute a SHA-256 hex digest for a salted password."""
        payload = f"{salt}:{raw_password}".encode()
        return hashlib.sha256(payload).hexdigest()

    def verify_password(self, raw_password: str, salt: str, expected_hash: str) -> bool:
        """Check a raw password against an expected hash in constant time."""
        actual = self.hash_password(raw_password, salt)
        return hmac.compare_digest(actual, expected_hash)

    def create_token(self, user_id: str, now: float | None = None) -> str:
        """Create a signed token string containing user id and expiry."""
        current = int(time.time() if now is None else now)
        expires_at = current + self.expiry_seconds
        body = f"{user_id}.{expires_at}"
        sig = hmac.new(
            self.secret_key.encode("utf-8"),
            body.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:16]
        return f"{body}.{sig}"
