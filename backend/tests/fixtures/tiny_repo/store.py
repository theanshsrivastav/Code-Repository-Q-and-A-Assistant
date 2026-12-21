"""In-memory key-value store for the tiny sample app."""

from typing import Any


class ItemNotFoundError(KeyError):
    """Raised when a requested key does not exist in the store."""


class InMemoryStore:
    """Simple dictionary-backed store supporting basic CRUD operations."""

    def __init__(self) -> None:
        self._items: dict[str, Any] = {}

    def put(self, key: str, value: Any) -> None:
        """Insert or overwrite a value under key."""
        self._items[key] = value

    def get(self, key: str) -> Any:
        """Return the value stored at key or raise ItemNotFoundError."""
        if key not in self._items:
            raise ItemNotFoundError(f"Key not found: {key}")
        return self._items[key]

    def delete(self, key: str) -> bool:
        """Remove key if present and return whether anything was deleted."""
        return self._items.pop(key, None) is not None

    def list_keys(self, prefix: str = "") -> list[str]:
        """Return sorted keys matching the optional prefix."""
        return sorted(k for k in self._items if k.startswith(prefix))
