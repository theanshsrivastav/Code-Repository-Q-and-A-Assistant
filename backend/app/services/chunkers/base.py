"""Shared chunk dataclass, deterministic ID hashing, and chunker protocol."""

import hashlib
import uuid
from dataclasses import dataclass
from typing import Protocol


def make_chunk_id(
    repo: str,
    commit: str,
    path: str,
    start_line: int,
    end_line: int,
) -> str:
    """Create a deterministic UUID string from repo+commit+path+start+end."""
    raw = f"{repo}|{commit}|{path}|{start_line}|{end_line}".encode()
    digest = hashlib.sha256(raw).digest()
    return str(uuid.UUID(bytes=digest[:16]))


def build_embed_text(
    path: str,
    symbol: str | None,
    kind: str,
    text: str,
) -> str:
    """Prepend a short context header so embeddings capture file and symbol names."""
    label = f"{symbol} ({kind})" if symbol else kind
    return f"File: {path} | Symbol: {label}\n{text}"


@dataclass(frozen=True)
class CodeChunk:
    """One indexed unit of source code with exact 1-based inclusive line bounds."""

    chunk_id: str
    repo: str
    commit: str
    path: str
    language: str
    symbol: str | None
    kind: str
    start_line: int
    end_line: int
    text: str
    embed_text: str

    def to_payload(self) -> dict[str, object]:
        """Serialize chunk metadata and text into a Qdrant point payload."""
        return {
            "chunk_id": self.chunk_id,
            "repo": self.repo,
            "commit": self.commit,
            "path": self.path,
            "language": self.language,
            "symbol": self.symbol,
            "kind": self.kind,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "text": self.text,
            "embed_text": self.embed_text,
        }


class BaseChunker(Protocol):
    """Interface implemented by all chunking strategies."""

    def chunk_file(
        self,
        repo: str,
        commit: str,
        path: str,
        language: str,
        content: str,
    ) -> list[CodeChunk]:
        """Split a source file into CodeChunk objects."""
        ...
