"""CLI helper to index a public GitHub repository directly (or via the API)."""

import argparse
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.config import get_settings
from app.db.models import Repo
from app.db.session import get_session_factory, init_db
from app.services.cloner import parse_github_url
from app.services.embedder import SentenceTransformerEmbedder
from app.services.indexer import index_github_repo
from app.services.vector_store import QdrantVectorStore


def main() -> None:
    parser = argparse.ArgumentParser(description="Index a public Python GitHub repo.")
    parser.add_argument("url", help="Public HTTPS GitHub repository URL")
    parser.add_argument("--chunker", choices=["fixed", "code"], default=None)
    args = parser.parse_args()

    settings = get_settings()
    if args.chunker:
        settings = settings.model_copy(update={"chunker": args.chunker})

    ref = parse_github_url(
        args.url,
        allowed_hosts=settings.allowed_hosts_list(),
        allowed_prefixes=settings.allowed_prefixes_list(),
    )

    init_db()
    session_factory = get_session_factory()
    with session_factory() as db:
        repo = db.execute(select(Repo).where(Repo.url == ref.url)).scalar_one_or_none()
        if repo is None:
            repo = Repo(
                id=str(uuid.uuid4()),
                url=ref.url,
                owner=ref.owner,
                name=ref.name,
                status="running",
            )
            db.add(repo)
            db.commit()
        repo_id = repo.id
        prev_hashes_json = repo.file_hashes_json or "{}"

    embedder = SentenceTransformerEmbedder(
        model_name=settings.embedding_model,
        batch_size=settings.embed_batch_size,
        dim=settings.embedding_dim,
    )
    store = QdrantVectorStore.from_url(
        url=settings.qdrant_url,
        collection_name=settings.qdrant_collection,
        dense_dim=settings.embedding_dim,
        api_key=settings.qdrant_api_key,
    )

    def show_progress(pct: int, stage: str) -> None:
        print(f"[{pct:3d}%] {stage}", flush=True)

    stats = index_github_repo(
        repo_id=repo_id,
        repo_url=ref.url,
        settings=settings,
        embedder=embedder,
        store=store,
        previous_hashes_json=prev_hashes_json,
        on_progress=show_progress,
    )

    with session_factory() as db:
        repo = db.get(Repo, repo_id)
        if repo is not None:
            repo.commit_hash = str(stats["commit_hash"])
            repo.local_path = str(stats["local_path"])
            repo.file_count = int(stats["file_count"])
            repo.chunk_count = int(stats["upserted_chunks"]) or repo.chunk_count
            repo.file_hashes_json = json.dumps(stats["file_hashes"])
            repo.status = "done"
            db.commit()

    print(json.dumps({"repo_id": repo_id, **{k: v for k, v in stats.items() if k != "file_hashes"}}, indent=2))


if __name__ == "__main__":
    main()
