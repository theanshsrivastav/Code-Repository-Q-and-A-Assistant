"""List Python files, classes, methods, and functions with exact line ranges.

Run this on a cloned repo to make writing hand-crafted eval questions and
gold_spans fast and accurate.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.chunkers.code_aware import CodeAwareChunker
from app.services.walker import walk_repo


def main() -> None:
    parser = argparse.ArgumentParser(description="List symbols and line ranges in a Python repo.")
    parser.add_argument("repo_path", help="Path to local Python repository")
    parser.add_argument("--max-files", type=int, default=500)
    args = parser.parse_args()

    root = Path(args.repo_path).resolve()
    if not root.is_dir():
        print(f"Not a directory: {root}", file=sys.stderr)
        sys.exit(1)

    files = walk_repo(root, max_files=args.max_files)
    chunker = CodeAwareChunker(max_chunk_chars=1_000_000)

    for sf in files:
        chunks = chunker.chunk_file("local", "local", sf.rel_path, sf.language, sf.content)
        symbols = [c for c in chunks if c.symbol]
        if not symbols:
            continue
        print(f"\n{sf.rel_path} ({sf.line_count} lines)")
        for chunk in symbols:
            print(f"  {chunk.kind:8s} {chunk.symbol:<36s} L{chunk.start_line}-L{chunk.end_line}")


if __name__ == "__main__":
    main()
