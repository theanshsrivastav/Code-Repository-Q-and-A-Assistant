"""Baseline fixed-size chunker (~400 tokens with overlap, aligned to lines)."""

from app.services.chunkers.base import CodeChunk, build_embed_text, make_chunk_id


def _estimate_tokens(line: str) -> int:
    """Fast heuristic: roughly 1 token per 4 characters (at least 1 per line)."""
    return max(1, (len(line) + 3) // 4)


class FixedTokenChunker:
    """Slices files into line-aligned windows of ~target_tokens with overlap."""

    def __init__(self, target_tokens: int = 400, overlap_tokens: int = 60) -> None:
        if target_tokens <= 0:
            raise ValueError("target_tokens must be positive")
        if overlap_tokens < 0 or overlap_tokens >= target_tokens:
            raise ValueError("overlap_tokens must be >= 0 and < target_tokens")
        self.target_tokens = target_tokens
        self.overlap_tokens = overlap_tokens

    def chunk_file(
        self,
        repo: str,
        commit: str,
        path: str,
        language: str,
        content: str,
    ) -> list[CodeChunk]:
        """Chunk content into overlapping fixed token windows."""
        lines = content.splitlines()
        if not lines:
            return []

        token_counts = [_estimate_tokens(line) for line in lines]
        chunks: list[CodeChunk] = []
        start_idx = 0

        while start_idx < len(lines):
            end_idx = start_idx
            total = 0
            while end_idx < len(lines) and (
                total + token_counts[end_idx] <= self.target_tokens or end_idx == start_idx
            ):
                total += token_counts[end_idx]
                end_idx += 1

            start_line = start_idx + 1
            end_line = end_idx
            text = "\n".join(lines[start_idx:end_idx])
            chunks.append(
                CodeChunk(
                    chunk_id=make_chunk_id(repo, commit, path, start_line, end_line),
                    repo=repo,
                    commit=commit,
                    path=path,
                    language=language,
                    symbol=None,
                    kind="fixed_window",
                    start_line=start_line,
                    end_line=end_line,
                    text=text,
                    embed_text=build_embed_text(path, None, "fixed_window", text),
                )
            )

            if end_idx >= len(lines):
                break

            overlap = 0
            next_start = end_idx
            while next_start > start_idx + 1 and overlap < self.overlap_tokens:
                next_start -= 1
                overlap += token_counts[next_start]
            start_idx = next_start

        return chunks
