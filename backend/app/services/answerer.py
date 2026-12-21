"""Q&A orchestration: cache check -> retrieve -> generate -> verify citations."""

import time
from dataclasses import dataclass
from pathlib import Path

from app.config import Settings
from app.schemas import Citation
from app.services.cache import AnswerCache, make_cache_key
from app.services.citations import verify_citations
from app.services.llm import LLMClient
from app.services.prompts import NOT_FOUND_TEXT, build_messages
from app.services.retriever import Retriever


@dataclass(frozen=True)
class AnswerOutcome:
    """Complete result of answering one user question."""

    answer: str
    citations: list[Citation]
    unverified: list[str]
    retrieved_chunk_ids: list[str]
    latency_ms: float
    tokens: int
    cached: bool


class Answerer:
    """Coordinates retrieval, LLM generation, citation checks, and Redis caching."""

    def __init__(
        self,
        settings: Settings,
        retriever: Retriever,
        llm: LLMClient,
        cache: AnswerCache | None = None,
    ) -> None:
        self.settings = settings
        self.retriever = retriever
        self.llm = llm
        self.cache = cache

    def answer(
        self,
        repo_id: str,
        commit_hash: str,
        question: str,
        repo_root: Path | None = None,
    ) -> AnswerOutcome:
        """Answer a question against an indexed repo, caching only verified answers."""
        started = time.perf_counter()
        cache_key = make_cache_key(
            repo_id=repo_id,
            commit_hash=commit_hash,
            question=question,
            config_signature=self.settings.config_signature(),
        )

        if self.cache is not None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                latency_ms = (time.perf_counter() - started) * 1000.0
                return AnswerOutcome(
                    answer=str(cached.get("answer", "")),
                    citations=[Citation(**c) for c in cached.get("citations", [])],
                    unverified=list(cached.get("unverified", [])),
                    retrieved_chunk_ids=list(cached.get("retrieved_chunk_ids", [])),
                    latency_ms=round(latency_ms, 2),
                    tokens=int(cached.get("tokens", 0)),
                    cached=True,
                )

        hits = self.retriever.retrieve(
            repo=repo_id,
            query=question,
            top_k=self.settings.retrieval_top_k,
        )
        retrieved_ids = [h.chunk_id for h in hits]

        if not hits:
            latency_ms = (time.perf_counter() - started) * 1000.0
            return AnswerOutcome(
                answer=NOT_FOUND_TEXT,
                citations=[],
                unverified=[],
                retrieved_chunk_ids=[],
                latency_ms=round(latency_ms, 2),
                tokens=0,
                cached=False,
            )

        messages = build_messages(question=question, hits=hits)
        llm_result = self.llm.generate(messages)
        verification = verify_citations(
            answer=llm_result.text,
            retrieved_hits=hits,
            repo_root=repo_root,
        )
        latency_ms = (time.perf_counter() - started) * 1000.0

        # Never cache answers with unverified claims/citations.
        if self.cache is not None and not verification.unverified:
            self.cache.set(
                cache_key,
                {
                    "answer": llm_result.text,
                    "citations": [c.model_dump() for c in verification.citations],
                    "unverified": verification.unverified,
                    "retrieved_chunk_ids": retrieved_ids,
                    "tokens": llm_result.tokens,
                },
            )

        return AnswerOutcome(
            answer=llm_result.text,
            citations=verification.citations,
            unverified=verification.unverified,
            retrieved_chunk_ids=retrieved_ids,
            latency_ms=round(latency_ms, 2),
            tokens=llm_result.tokens,
            cached=False,
        )
