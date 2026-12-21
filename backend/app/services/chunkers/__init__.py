"""Chunking strategies for Python source files."""

from app.services.chunkers.base import BaseChunker, CodeChunk, make_chunk_id
from app.services.chunkers.code_aware import CodeAwareChunker
from app.services.chunkers.fixed import FixedTokenChunker


def get_chunker(
    mode: str,
    fixed_chunk_tokens: int = 400,
    fixed_overlap_tokens: int = 60,
    max_code_chunk_chars: int = 2400,
) -> BaseChunker:
    """Factory selecting chunker implementation from config flag."""
    if mode == "fixed":
        return FixedTokenChunker(
            target_tokens=fixed_chunk_tokens,
            overlap_tokens=fixed_overlap_tokens,
        )
    if mode == "code":
        return CodeAwareChunker(max_chunk_chars=max_code_chunk_chars)
    raise ValueError(f"Unknown chunker mode: {mode!r}. Expected 'fixed' or 'code'.")


__all__ = [
    "BaseChunker",
    "CodeAwareChunker",
    "CodeChunk",
    "FixedTokenChunker",
    "get_chunker",
    "make_chunk_id",
]
