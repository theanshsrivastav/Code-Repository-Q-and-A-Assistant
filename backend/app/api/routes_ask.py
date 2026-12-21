"""Question-answering and user feedback endpoints."""

import json
import logging
import uuid
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.rate_limit import enforce_rate_limit
from app.config import get_settings
from app.db.models import AskLog, Feedback, Repo
from app.db.session import get_db
from app.schemas import AskRequest, AskResponse, FeedbackRequest, FeedbackResponse
from app.services.answerer import Answerer
from app.services.cache import AnswerCache
from app.services.embedder import SentenceTransformerEmbedder
from app.services.llm import GroqLLMClient, LLMError
from app.services.reranker import CrossEncoderReranker
from app.services.retriever import Retriever
from app.services.vector_store import QdrantVectorStore

logger = logging.getLogger(__name__)
router = APIRouter(tags=["ask"])


@lru_cache(maxsize=1)
def _get_embedder() -> SentenceTransformerEmbedder:
    cfg = get_settings()
    return SentenceTransformerEmbedder(
        model_name=cfg.embedding_model,
        batch_size=cfg.embed_batch_size,
        dim=cfg.embedding_dim,
    )


def _build_answerer() -> Answerer:
    cfg = get_settings()
    store = QdrantVectorStore.from_url(
        url=cfg.qdrant_url,
        collection_name=cfg.qdrant_collection,
        dense_dim=cfg.embedding_dim,
        api_key=cfg.qdrant_api_key,
    )
    retriever = Retriever(
        store=store,
        embedder=_get_embedder(),
        mode=cfg.retrieval,
        rerank=(cfg.rerank == "on"),
        prefetch_limit=cfg.retrieval_prefetch_limit,
        top_k=cfg.retrieval_top_k,
        reranker=CrossEncoderReranker(model_name=cfg.reranker_model),
    )
    llm = GroqLLMClient(
        api_key=cfg.groq_api_key,
        model=cfg.groq_model,
        temperature=cfg.llm_temperature,
        timeout_seconds=cfg.llm_timeout_seconds,
    )
    cache = AnswerCache(
        redis_url=cfg.redis_cache_url,
        ttl_seconds=cfg.cache_ttl_seconds,
        enabled=(cfg.cache == "on"),
    )
    return Answerer(settings=cfg, retriever=retriever, llm=llm, cache=cache)


@router.post(
    "/ask",
    response_model=AskResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def ask_question(
    body: AskRequest,
    db: Session = Depends(get_db),
) -> AskResponse:
    """Retrieve code chunks, generate a grounded answer, verify citations, and log."""
    repo = db.get(Repo, body.repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    if repo.status != "done":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Repository is not ready for Q&A (status={repo.status}).",
        )

    cfg = get_settings()
    try:
        answerer = _build_answerer()
        repo_root = Path(repo.local_path) if repo.local_path else None
        outcome = answerer.answer(
            repo_id=repo.id,
            commit_hash=repo.commit_hash or "unknown",
            question=body.question,
            repo_root=repo_root,
        )
    except LLMError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    ask_id = str(uuid.uuid4())
    log_row = AskLog(
        id=ask_id,
        repo_id=repo.id,
        question=body.question,
        answer=outcome.answer,
        citations_json=json.dumps([c.model_dump() for c in outcome.citations]),
        unverified_json=json.dumps(outcome.unverified),
        retrieved_chunk_ids_json=json.dumps(outcome.retrieved_chunk_ids),
        latency_ms=outcome.latency_ms,
        tokens=outcome.tokens,
        cached=outcome.cached,
        chunker=cfg.chunker,
        retrieval=cfg.retrieval,
        rerank=cfg.rerank,
    )
    db.add(log_row)
    db.commit()

    # Structured JSON log line with NO source code content.
    logger.info(
        json.dumps(
            {
                "event": "ask",
                "ask_id": ask_id,
                "repo_id": repo.id,
                "latency_ms": outcome.latency_ms,
                "retrieved_chunk_ids": outcome.retrieved_chunk_ids,
                "citation_count": len(outcome.citations),
                "unverified_count": len(outcome.unverified),
                "tokens": outcome.tokens,
                "cached": outcome.cached,
                "chunker": cfg.chunker,
                "retrieval": cfg.retrieval,
                "rerank": cfg.rerank,
            }
        )
    )

    return AskResponse(
        ask_id=ask_id,
        answer=outcome.answer,
        citations=outcome.citations,
        unverified=outcome.unverified,
        latency_ms=outcome.latency_ms,
        tokens=outcome.tokens,
        cached=outcome.cached,
    )


@router.post("/feedback", response_model=FeedbackResponse, status_code=status.HTTP_201_CREATED)
def submit_feedback(
    body: FeedbackRequest,
    db: Session = Depends(get_db),
) -> FeedbackResponse:
    """Record thumbs-up or thumbs-down feedback for an AskLog entry."""
    ask_row = db.get(AskLog, body.ask_id)
    if ask_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ask record not found.")

    fb = Feedback(
        id=str(uuid.uuid4()),
        ask_id=body.ask_id,
        thumbs_up=body.thumbs_up,
    )
    db.add(fb)
    db.commit()
    return FeedbackResponse(id=fb.id, ask_id=fb.ask_id, thumbs_up=fb.thumbs_up)
