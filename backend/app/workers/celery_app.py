"""Celery configuration with per-process embedding model caching."""

import logging

from celery import Celery
from celery.signals import worker_process_init

from app.config import get_settings
from app.services.embedder import Embedder, SentenceTransformerEmbedder

logger = logging.getLogger(__name__)

settings = get_settings()

celery_app = Celery(
    "repo_qa",
    broker=settings.redis_broker_url,
    backend=settings.redis_broker_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    broker_transport_options={"visibility_timeout": 1800},
    timezone="UTC",
    enable_utc=True,
)

# Populated once per worker child process on worker_process_init (or lazily on first task).
_WORKER_EMBEDDER: Embedder | None = None


def get_worker_embedder() -> Embedder:
    """Return the embedding model cached inside the current worker process."""
    global _WORKER_EMBEDDER
    if _WORKER_EMBEDDER is None:
        cfg = get_settings()
        embedder = SentenceTransformerEmbedder(
            model_name=cfg.embedding_model,
            batch_size=cfg.embed_batch_size,
            dim=cfg.embedding_dim,
        )
        # Warm up weights so the first indexing job doesn't pay load latency.
        embedder.embed_query("warmup")
        _WORKER_EMBEDDER = embedder
    return _WORKER_EMBEDDER


@worker_process_init.connect(weak=False)
def _preload_model_on_worker_init(**_kwargs) -> None:
    """Load the embedding model once after fork (safe for prefork workers)."""
    try:
        get_worker_embedder()
        logger.info("Preloaded embedding model in worker process.")
    except Exception as exc:
        logger.warning("Could not preload embedding model at startup: %s", exc)
