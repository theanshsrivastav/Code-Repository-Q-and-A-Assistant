"""Tests for Celery task configuration and eager-mode execution."""

import uuid
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db.models import IndexJob, Repo
from app.db.session import build_engine, init_db
from app.services.vector_store import QdrantVectorStore
from app.workers.celery_app import celery_app
from app.workers.tasks import run_index_job

TINY_REPO = Path(__file__).parent / "fixtures" / "tiny_repo"


class _StubEmbedder:
    @property
    def dim(self) -> int:
        return 8

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * 8 for _ in texts]

    def embed_query(self, query: str) -> list[float]:
        return [0.1] * 8


def test_celery_task_runs_eager_and_updates_db(tmp_path: Path) -> None:
    db_file = tmp_path / "test.db"
    engine = build_engine(f"sqlite:///{db_file}")
    init_db(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    repo_id = str(uuid.uuid4())
    job_id = str(uuid.uuid4())
    with session_factory() as db:
        db.add(
            Repo(
                id=repo_id,
                url="https://github.com/example/tiny",
                owner="example",
                name="tiny",
                status="queued",
            )
        )
        db.add(IndexJob(id=job_id, repo_id=repo_id, status="queued", progress=0, stage="queued"))
        db.commit()

    def fake_indexer(repo_id, repo_url, settings, embedder, store, previous_hashes_json, on_progress):
        on_progress(50, "chunking")
        on_progress(90, "storing")
        return {
            "commit_hash": "abcdef123456",
            "local_path": str(TINY_REPO),
            "file_count": 4,
            "changed_files": 4,
            "upserted_chunks": 12,
            "file_hashes": {"auth.py": "hash1"},
        }

    def _run_eager_task() -> dict[str, object]:
        return run_index_job(
            job_id=job_id,
            repo_id=repo_id,
            settings=Settings(embedding_dim=8),
            session_factory=session_factory,
            embedder=_StubEmbedder(),
            store=QdrantVectorStore.in_memory(dense_dim=8),
            indexer_fn=fake_indexer,
        )

    # Verify Celery eager execution wiring runs synchronously without a broker.
    prev_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    try:
        task_fn = celery_app.task(name="test.eager_index_repo")(_run_eager_task)
        payload = task_fn.apply().get()
    finally:
        celery_app.conf.task_always_eager = prev_eager

    assert payload["status"] == "done"
    assert payload["upserted_chunks"] == 12

    with session_factory() as db:
        job = db.get(IndexJob, job_id)
        repo = db.get(Repo, repo_id)
        assert job is not None and job.status == "done" and job.progress == 100
        assert repo is not None and repo.status == "done" and repo.commit_hash == "abcdef123456"
