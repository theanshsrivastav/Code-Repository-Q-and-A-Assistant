"""Safe Python source file walker with ignore rules and content hashing."""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        "node_modules",
        "vendor",
        "third_party",
        "dist",
        "build",
        ".eggs",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        "site-packages",
    }
)

IGNORED_SUFFIXES = (
    ".min.py",
    ".pb2.py",
    ".pb2_grpc.py",
    ".generated.py",
    ".pyc",
    ".pyo",
    ".pyd",
    ".so",
    ".dll",
)

SUPPORTED_EXTENSIONS = {".py": "python"}


@dataclass(frozen=True)
class SourceFile:
    """Validated Python source file ready for chunking."""

    rel_path: str
    language: str
    content: str
    content_hash: str
    line_count: int


def sha256_text(text: str) -> str:
    """Return hex SHA-256 hash of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _is_binary_bytes(raw: bytes) -> bool:
    return b"\x00" in raw[:4096]


def _looks_minified(text: str) -> bool:
    lines = text.splitlines()
    if not lines:
        return False
    longest = max(len(line) for line in lines)
    avg = len(text) / max(len(lines), 1)
    return longest > 2000 and avg > 300


def _is_ignored_filename(name: str) -> bool:
    lower = name.lower()
    return any(lower.endswith(suffix) for suffix in IGNORED_SUFFIXES)


def walk_repo(
    root: Path,
    max_files: int = 500,
    max_file_size_kb: int = 256,
) -> list[SourceFile]:
    """Walk root and return sorted Python SourceFile objects within safety caps."""
    root_resolved = root.resolve()
    max_bytes = max_file_size_kb * 1024
    collected: list[SourceFile] = []

    for dirpath, dirnames, filenames in os.walk(root_resolved):
        dirnames[:] = sorted(
            d for d in dirnames if d not in IGNORED_DIRS and not d.endswith(".egg-info")
        )
        for filename in sorted(filenames):
            if _is_ignored_filename(filename):
                continue
            path = Path(dirpath) / filename
            ext = path.suffix.lower()
            language = SUPPORTED_EXTENSIONS.get(ext)
            if language is None:
                continue
            if path.is_symlink():
                continue

            resolved = path.resolve()
            if not resolved.is_relative_to(root_resolved):
                continue

            size = resolved.stat().st_size
            if size == 0 or size > max_bytes:
                continue

            raw = resolved.read_bytes()
            if _is_binary_bytes(raw):
                continue

            try:
                content = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue

            if _looks_minified(content):
                continue

            rel_path = resolved.relative_to(root_resolved).as_posix()
            collected.append(
                SourceFile(
                    rel_path=rel_path,
                    language=language,
                    content=content,
                    content_hash=sha256_text(content),
                    line_count=len(content.splitlines()),
                )
            )
            if len(collected) >= max_files:
                return collected

    return collected
