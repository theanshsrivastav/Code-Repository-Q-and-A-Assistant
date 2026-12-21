"""Programmatic citation verification for model answers."""

import re
from dataclasses import dataclass
from pathlib import Path

from app.schemas import Citation
from app.services.prompts import NOT_FOUND_TEXT
from app.services.vector_store import SearchHit

_CITATION_RE = re.compile(r"\[(\d+)\]")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass(frozen=True)
class VerificationResult:
    """Verified citation objects and list of unverified claims/markers."""

    citations: list[Citation]
    unverified: list[str]


def _extract_numbers(text: str) -> list[int]:
    """Extract unique bracketed citation integers in order of first appearance."""
    seen: set[int] = set()
    ordered: list[int] = []
    for match in _CITATION_RE.finditer(text):
        num = int(match.group(1))
        if num not in seen:
            seen.add(num)
            ordered.append(num)
    return ordered


def _file_span_exists(repo_root: Path, rel_path: str, start_line: int, end_line: int) -> bool:
    """Check that rel_path stays inside repo_root and line bounds exist on disk."""
    if start_line < 1 or end_line < start_line:
        return False
    root_resolved = repo_root.resolve()
    candidate = (root_resolved / rel_path).resolve()
    if not candidate.is_relative_to(root_resolved) or not candidate.is_file():
        return False
    try:
        line_count = len(candidate.read_text(encoding="utf-8", errors="ignore").splitlines())
    except OSError:
        return False
    return end_line <= max(line_count, 1)


def _find_uncited_sentences(answer: str) -> list[str]:
    """Flag substantive factual sentences that omit any [n] citation marker."""
    stripped = answer.strip()
    if not stripped or NOT_FOUND_TEXT.lower() in stripped.lower():
        return []

    uncited: list[str] = []
    for raw_sentence in _SENTENCE_SPLIT_RE.split(stripped):
        sentence = raw_sentence.strip()
        if len(sentence) < 25:
            continue
        if sentence.startswith(("```", "-", "*", "#")) and len(sentence) < 40:
            continue
        if _CITATION_RE.search(sentence):
            continue
        # Ignore short lead-in lines like "Based on the retrieved code:"
        if sentence.endswith(":"):
            continue
        uncited.append(f"Uncited claim: {sentence[:140]}")
    return uncited


def verify_citations(
    answer: str,
    retrieved_hits: list[SearchHit],
    repo_root: Path | None = None,
) -> VerificationResult:
    """Verify every [n] marker maps to a provided chunk and valid file/line range."""
    citations: list[Citation] = []
    unverified: list[str] = []

    numbers = _extract_numbers(answer)
    if not numbers:
        if NOT_FOUND_TEXT.lower() not in answer.lower() and answer.strip():
            unverified.append("Answer contains no [n] citations.")
        return VerificationResult(citations=[], unverified=unverified)

    for num in numbers:
        if num < 1 or num > len(retrieved_hits):
            unverified.append(f"Out-of-range citation [{num}] (only {len(retrieved_hits)} sources).")
            continue

        hit = retrieved_hits[num - 1]
        p = hit.payload
        path = str(p.get("path") or "")
        start_line = int(p.get("start_line") or 0)
        end_line = int(p.get("end_line") or 0)

        if not path or start_line < 1 or end_line < start_line:
            unverified.append(f"Citation [{num}] is missing valid path or line bounds.")
            continue

        if repo_root is not None and not _file_span_exists(repo_root, path, start_line, end_line):
            unverified.append(
                f"Citation [{num}] points to missing file or line range: {path}:{start_line}-{end_line}."
            )
            continue

        symbol = str(p["symbol"]) if p.get("symbol") is not None else None
        kind = str(p["kind"]) if p.get("kind") is not None else None
        citations.append(
            Citation(
                number=num,
                chunk_id=hit.chunk_id,
                path=path,
                start_line=start_line,
                end_line=end_line,
                symbol=symbol,
                kind=kind,
            )
        )

    unverified.extend(_find_uncited_sentences(answer))
    return VerificationResult(citations=citations, unverified=unverified)
