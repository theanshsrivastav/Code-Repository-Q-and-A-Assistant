"""Tests for fixed-token and tree-sitter code-aware chunkers."""

from pathlib import Path

import pytest

from app.services.chunkers import (
    CodeAwareChunker,
    FixedTokenChunker,
    get_chunker,
    make_chunk_id,
)

TINY_REPO = Path(__file__).parent / "fixtures" / "tiny_repo"


def test_make_chunk_id_is_deterministic() -> None:
    id1 = make_chunk_id("r1", "abc", "auth.py", 1, 10)
    id2 = make_chunk_id("r1", "abc", "auth.py", 1, 10)
    id3 = make_chunk_id("r1", "abc", "auth.py", 1, 11)
    assert id1 == id2
    assert id1 != id3


def test_fixed_chunker_overlaps_and_tracks_lines() -> None:
    content = "\n".join(f"line_{i} = '{'a' * 30}'" for i in range(1, 80))
    chunker = FixedTokenChunker(target_tokens=100, overlap_tokens=20)
    chunks = chunker.chunk_file("repo", "commit", "sample.py", "python", content)

    assert len(chunks) >= 2
    assert chunks[0].start_line == 1
    assert chunks[-1].end_line == 79
    # Second chunk starts before first chunk ended (overlap).
    assert chunks[1].start_line <= chunks[0].end_line


def test_code_aware_chunker_splits_class_header_and_methods() -> None:
    auth_src = (TINY_REPO / "auth.py").read_text(encoding="utf-8")
    chunker = CodeAwareChunker(max_chunk_chars=2400)
    chunks = chunker.chunk_file("tiny", "deadbeef", "auth.py", "python", auth_src)

    symbols = {(c.kind, c.symbol) for c in chunks}
    assert ("module", None) in symbols
    assert ("function", "is_expired") in symbols
    assert ("class", "AuthService") in symbols
    assert ("method", "AuthService.__init__") in symbols
    assert ("method", "AuthService.hash_password") in symbols
    assert ("method", "AuthService.verify_password") in symbols
    assert ("method", "AuthService.create_token") in symbols

    # Class chunk contains class signature & docstring, NOT method bodies.
    cls_chunk = next(c for c in chunks if c.kind == "class")
    assert "class AuthService" in cls_chunk.text
    assert "Hashes passwords" in cls_chunk.text
    assert "def hash_password" not in cls_chunk.text

    # Re-running emits identical chunk IDs (idempotent).
    again = chunker.chunk_file("tiny", "deadbeef", "auth.py", "python", auth_src)
    assert [c.chunk_id for c in chunks] == [c.chunk_id for c in again]


def test_code_aware_chunker_splits_oversized_function_with_signature() -> None:
    body_lines = [f"    step_{i} = {i} * 2" for i in range(60)]
    source = "def huge_pipeline(items: list[int]) -> int:\n" + "\n".join(body_lines) + "\n    return step_59\n"

    chunker = CodeAwareChunker(max_chunk_chars=350)
    chunks = chunker.chunk_file("repo", "c1", "big.py", "python", source)

    assert len(chunks) >= 2
    for chunk in chunks:
        assert "def huge_pipeline(items: list[int]) -> int:" in chunk.text
        assert chunk.symbol == "huge_pipeline"
        assert chunk.kind == "function"


def test_get_chunker_rejects_unknown_mode() -> None:
    assert isinstance(get_chunker("fixed"), FixedTokenChunker)
    assert isinstance(get_chunker("code"), CodeAwareChunker)
    with pytest.raises(ValueError):
        get_chunker("magic")
