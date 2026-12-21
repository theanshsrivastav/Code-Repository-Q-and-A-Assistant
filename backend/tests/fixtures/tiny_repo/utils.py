"""Shared utility functions for the tiny sample app."""

import re
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


def slugify(text: str) -> str:
    """Convert arbitrary text into a lowercase hyphen-separated slug."""
    cleaned = re.sub(r"[^a-zA-Z0-9\s-]", "", text).strip().lower()
    return re.sub(r"[-\s]+", "-", cleaned)


def chunk_list(items: list[T], size: int) -> list[list[T]]:
    """Split a list into consecutive sublists of at most size elements."""
    if size <= 0:
        raise ValueError("size must be positive")
    return [items[i : i + size] for i in range(0, len(items), size)]


def retry_with_backoff(
    fn: Callable[[], T],
    max_attempts: int = 3,
    base_delay: float = 0.05,
) -> T:
    """Execute fn up to max_attempts times with exponential backoff."""
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except Exception as exc:
            last_error = exc
            if attempt < max_attempts:
                time.sleep(base_delay * (2 ** (attempt - 1)))
    if last_error is not None:
        raise last_error
    raise RuntimeError("retry_with_backoff exhausted without executing fn")
