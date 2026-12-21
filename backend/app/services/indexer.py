"""End-to-end repository indexing pipeline: clone -> walk -> chunk -> embed -> store."""

import json
import logging
from collections.abc import Callable
from pathlib import Path

from app.config import Settings
from app.services.chunkers import get_chunker
from app.services.cloner import parse_github_url, shallow_clone
from app.services.embedder import Embedder
from app.services.sparse import text_to_sparse_vector
from app.services.vector_store import QdrantVectorStore
from app.services.walker import walk_repo

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, str], None]


def index_local_directory(
    repo_key: str,
    commit_hash: str,
    repo_dir: Path,
    settings: Settings,
    embedder: Embedder,
    store: QdrantVectorStore,
    previous_hashes: dict[str, str] | None = None,
    chunker_override: str | None = None,
    on_progress: ProgressCallback | None = None,
) -> dict[str, object]:
    """Walk, chunk, embed, and upsert a local directory into Qdrant.

    Skips files whose SHA-256 content hash matches ``previous_hashes`` so
    incremental re-indexes only re-embed changed files.
    """
    report = on_progress or (lambda _pct, _stage: None)
    prev = previous_hashes or {}
    chunker_mode = chunker_override or settings.chunker

    report(25, "walking")
    source_files = walk_repo(
        repo_dir,
        max_files=settings.max_file_count,
        max_file_size_kb=settings.max_file_size_kb,
    )

    current_hashes: dict[str, str] = {}
    changed_files = []
    for sf in source_files:
        current_hashes[sf.rel_path] = sf.content_hash
        if prev.get(sf.rel_path) != sf.content_hash:
            changed_files.append(sf)

    # Remove Qdrant points for deleted files or modified files before re-inserting.
    deleted_paths = set(prev.keys()) - set(current_hashes.keys())
    for rel_path in deleted_paths:
        store.delete_by_repo_and_path(repo_key, rel_path)
    for sf in changed_files:
        if sf.rel_path in prev:
            store.delete_by_repo_and_path(repo_key, sf.rel_path)

    report(45, "chunking")
    chunker = get_chunker(
        mode=chunker_mode,
        fixed_chunk_tokens=settings.fixed_chunk_tokens,
        fixed_overlap_tokens=settings.fixed_chunk_overlap_tokens,
        max_code_chunk_chars=settings.max_code_chunk_chars,
    )
    chunks = []
    for sf in changed_files:
        chunks.extend(
            chunker.chunk_file(
                repo=repo_key,
                commit=commit_hash,
                path=sf.rel_path,
                language=sf.language,
                content=sf.content,
            )
        )

    store.ensure_collection()
    if chunks:
        report(65, "embedding")
        dense_vectors = embedder.embed_texts([c.embed_text for c in chunks])
        sparse_vectors = [text_to_sparse_vector(c.embed_text) for c in chunks]

        report(85, "storing")
        store.upsert_chunks(
            chunks=chunks,
            dense_vectors=dense_vectors,
            sparse_vectors=sparse_vectors,
        )

    report(100, "done")
    return {
        "file_count": len(source_files),
        "changed_files": len(changed_files),
        "deleted_files": len(deleted_paths),
        "upserted_chunks": len(chunks),
        "file_hashes": current_hashes,
        "chunker": chunker_mode,
    }


def index_github_repo(
    repo_id: str,
    repo_url: str,
    settings: Settings,
    embedder: Embedder,
    store: QdrantVectorStore,
    previous_hashes_json: str = "{}",
    on_progress: ProgressCallback | None = None,
) -> dict[str, object]:
    """Full pipeline for a public GitHub URL: validate -> shallow clone -> index."""
    report = on_progress or (lambda _pct, _stage: None)
    ref = parse_github_url(
        repo_url,
        allowed_hosts=settings.allowed_hosts_list(),
        allowed_prefixes=settings.allowed_prefixes_list(),
    )

    dest_dir = Path(settings.clone_base_dir) / f"{ref.owner}__{ref.name}"
    report(10, "cloning")
    commit_hash = shallow_clone(
        ref=ref,
        dest_dir=dest_dir,
        max_size_mb=settings.max_repo_size_mb,
    )

    try:
        prev_hashes = json.loads(previous_hashes_json) if previous_hashes_json else {}
        if not isinstance(prev_hashes, dict):
            prev_hashes = {}
    except json.JSONDecodeError:
        prev_hashes = {}

    stats = index_local_directory(
        repo_key=repo_id,
        commit_hash=commit_hash,
        repo_dir=dest_dir,
        settings=settings,
        embedder=embedder,
        store=store,
        previous_hashes=prev_hashes,
        on_progress=report,
    )
    stats["commit_hash"] = commit_hash
    stats["local_path"] = str(dest_dir.resolve())
    logger.info(
        "Indexed repo_id=%s commit=%s files=%s changed=%s chunks=%s",
        repo_id,
        commit_hash[:8],
        stats["file_count"],
        stats["changed_files"],
        stats["upserted_chunks"],
    )
    return stats
