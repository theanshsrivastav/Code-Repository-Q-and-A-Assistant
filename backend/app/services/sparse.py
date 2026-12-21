"""Identifier-aware sparse tokenizer producing Qdrant sparse vectors."""

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass

# Large positive 31-bit hash space keeps collisions very rare while staying compact.
_HASH_SPACE = 2_000_000_000
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+")
_CAMEL_BOUNDARY_RE = re.compile(r"([a-z0-9])([A-Z])|([A-Z]+)([A-Z][a-z])")

_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "that",
        "this",
        "with",
        "from",
        "into",
        "are",
        "was",
        "were",
        "have",
        "has",
        "had",
        "not",
        "but",
        "you",
        "your",
        "what",
        "where",
        "when",
        "how",
        "why",
        "which",
        "who",
        "does",
        "did",
        "can",
        "could",
        "would",
        "should",
    }
)


@dataclass(frozen=True)
class SparseVectorData:
    """Plain sparse vector representation convertible to Qdrant models.SparseVector."""

    indices: list[int]
    values: list[float]


def _split_camel(token: str) -> list[str]:
    spaced = _CAMEL_BOUNDARY_RE.sub(r"\1\3 \2\4", token)
    return [part.lower() for part in spaced.split() if part]


def tokenize_code(text: str) -> list[str]:
    """Tokenize code and questions while preserving identifiers and sub-tokens.

    For example, ``AuthService.hash_password`` yields:
    ``authservice``, ``auth``, ``service``, ``hash_password``, ``hash``, ``password``.
    """
    tokens: list[str] = []
    for raw in _IDENT_RE.findall(text):
        lower = raw.lower()
        if len(lower) < 2 or lower in _STOPWORDS:
            continue
        tokens.append(lower)

        # Split snake_case and camelCase/PascalCase parts for broader recall.
        parts: list[str] = []
        for underscore_part in raw.split("_"):
            if underscore_part:
                parts.extend(_split_camel(underscore_part))
        for part in parts:
            if len(part) >= 2 and part != lower and part not in _STOPWORDS:
                tokens.append(part)
    return tokens


def _token_to_index(token: str) -> int:
    """Deterministically hash a token string into [0, _HASH_SPACE)."""
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest()
    return int.from_bytes(digest, byteorder="big") % _HASH_SPACE


def text_to_sparse_vector(text: str) -> SparseVectorData:
    """Convert text into a sorted, sublinear-TF weighted sparse vector."""
    counts = Counter(tokenize_code(text))
    if not counts:
        return SparseVectorData(indices=[], values=[])

    # Accumulate weights by hashed index in case two tokens collide.
    buckets: dict[int, float] = {}
    for token, tf in counts.items():
        idx = _token_to_index(token)
        weight = 1.0 + math.log(tf)
        buckets[idx] = buckets.get(idx, 0.0) + weight

    sorted_items = sorted(buckets.items(), key=lambda pair: pair[0])
    return SparseVectorData(
        indices=[idx for idx, _ in sorted_items],
        values=[float(val) for _, val in sorted_items],
    )
