"""Background Celery task for cloning, chunking, embedding, and storing a repo."""

import json
import logging
from collections.abc import Callable

from celery.exceptions import SoftTimeLimitExceeded

from app.config import Settings, get_settings
from app.db.models import IndexJob, Repo
from app.db.session import get_session_factory
from app.services.cloner import CloneError
from app.services.embedder import Embedder
from app.services.indexer import index_github_repo
from app.services.vector_store import QdrantVectorStore
from app.workers.celery_app import celery_app, get_worker_embedder

logger = logging.getLogger(__name__)


def _update_job(
    session_factory,
    job_id: str,
    repo_id: str,
    *,
    status: str | None = None,
    progress: int | None = None,
    stage: str | None = None,
    error: str | None = None,
) -> None:
    with session_factory() as db:
        job = db.get(IndexJob, job_id)
        if job is not None:
            if status is not None:
                job.status = status
            if progress is not None:
                job.progress = progress
            if stage is not None:
                job.stage = stage
            if error is not None:
                job.error = error
        if status is not None:
            repo = db.get(Repo, repo_id)
            if repo is not None:
                repo.status = status
        db.commit()


def run_index_job(
    job_id: str,
    repo_id: str,
    *,
    settings: Settings,
    session_factory,
    embedder: Embedder,
    store: QdrantVectorStore,
    indexer_fn: Callable = index_github_repo,
) -> dict[str, object]:
    """Testable core logic for the index_repo Celery task (idempotent)."""
    with session_factory() as db:
        repo = db.get(Repo, repo_id)
        if repo is None:
            raise ValueError(f"Repo not found: {repo_id}")
        repo_url = repo.url
        previous_hashes_json = repo.file_hashes_json or "{}"

    _update_job(
        session_factory,
        job_id,
        repo_id,
        status="running",
        progress=5,
        stage="starting",
        error="",
    )

    def on_progress(pct: int, stage: str) -> None:
        _update_job(session_factory, job_id, repo_id, progress=pct, stage=stage)

    stats = indexer_fn(
        repo_id=repo_id,
        repo_url=repo_url,
        settings=settings,
        embedder=embedder,
        store=store,
        previous_hashes_json=previous_hashes_json,
        on_progress=on_progress,
    )

    with session_factory() as db:
        repo = db.get(Repo, repo_id)
        if repo is not None:
            repo.commit_hash = str(stats.get("commit_hash") or repo.commit_hash or "")
            repo.local_path = str(stats.get("local_path") or repo.local_path or "")
            repo.file_count = int(stats.get("file_count", repo.file_count))
            # For unchanged incremental runs, keep existing chunk_count when 0 new chunks were added.
            upserted = int(stats.get("upserted_chunks", 0))
            if upserted > 0 or int(stats.get("changed_files", 0)) > 0:
                repo.chunk_count = upserted if repo.chunk_count == 0 else max(upserted, repo.chunk_count)
            repo.file_hashes_json = json.dumps(stats.get("file_hashes", {}))
            repo.status = "done"

        job = db.get(IndexJob, job_id)
        if job is not None:
            job.status = "done"
            job.progress = 100
            job.stage = "done"
            job.error = None
        db.commit()

    return {
        "job_id": job_id,
        "repo_id": repo_id,
        "status": "done",
        "file_count": stats.get("file_count", 0),
        "upserted_chunks": stats.get("upserted_chunks", 0),
    }


@celery_app.task(
    bind=True,
    name="app.workers.tasks.index_repo",
    acks_late=True,
    soft_time_limit=300,
    time_limit=360,
    max_retries=3,
)
def index_repo(self, job_id: str, repo_id: str) -> dict[str, object]:
    """Celery task that indexes a public GitHub repository with retry on clone errors."""
    settings = get_settings()
    session_factory = get_session_factory()
    store = QdrantVectorStore.from_url(
        url=settings.qdrant_url,
        collection_name=settings.qdrant_collection,
        dense_dim=settings.embedding_dim,
        api_key=settings.qdrant_api_key,
    )

    try:
        embedder = get_worker_embedder()
        return run_index_job(
            job_id=job_id,
            repo_id=repo_id,
            settings=settings,
            session_factory=session_factory,
            embedder=embedder,
            store=store,
        )
    except CloneError as exc:
        attempt = int(self.request.retries)
        is_permanent = any(
            msg in str(exc).lower()
            for msg in ("not allowed", "invalid characters", "url must match", "exceeds limit")
        )
        if not is_permanent and attempt < self.max_retries:
            countdown = 5 * (2**attempt)
            logger.warning("Clone failed (attempt %d), retrying in %ds: %s", attempt + 1, countdown, exc)
            _update_job(
                session_factory,
                job_id,
                repo_id,
                status="queued",
                stage=f"retrying ({attempt + 1}/{self.max_retries})",
                error=str(exc),
            )
            raise self.retry(exc=exc, countdown=countdown)
        _update_job(session_factory, job_id, repo_id, status="failed", stage="failed", error=str(exc))
        raise
    except SoftTimeLimitExceeded as exc:
        _update_job(
            session_factory,
            job_id,
            repo_id,
            status="failed",
            stage="timeout",
            error="Indexing exceeded the soft time limit.",
        )
        raise exc
    except Exception as exc:
        logger.exception("Indexing failed for job_id=%s repo_id=%s", job_id, repo_id)
        _update_job(session_factory, job_id, repo_id, status="failed", stage="failed", error=str(exc))
        raise
