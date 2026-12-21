"""Retrieval orchestrator supporting dense/hybrid search and optional reranking."""

from app.services.embedder import Embedder
from app.services.reranker import CrossEncoderReranker
from app.services.sparse import text_to_sparse_vector
from app.services.vector_store import QdrantVectorStore, SearchHit


class Retriever:
    """Flag-driven retriever: dense or hybrid (RRF), plus optional cross-encoder rerank."""

    def __init__(
        self,
        store: QdrantVectorStore,
        embedder: Embedder,
        mode: str = "hybrid",
        rerank: bool = False,
        prefetch_limit: int = 20,
        top_k: int = 5,
        reranker: CrossEncoderReranker | None = None,
    ) -> None:
        if mode not in {"dense", "hybrid"}:
            raise ValueError(f"Unknown retrieval mode: {mode!r}. Expected 'dense' or 'hybrid'.")
        self.store = store
        self.embedder = embedder
        self.mode = mode
        self.rerank = rerank
        self.prefetch_limit = prefetch_limit
        self.top_k = top_k
        self.reranker = reranker if reranker is not None else CrossEncoderReranker()

    def retrieve(self, repo: str, query: str, top_k: int | None = None) -> list[SearchHit]:
        """Return the top_k most relevant chunks for query within repo."""
        final_k = top_k if top_k is not None else self.top_k
        candidate_limit = max(self.prefetch_limit, final_k) if self.rerank else final_k

        dense_vec = self.embedder.embed_query(query)
        if self.mode == "dense":
            hits = self.store.search_dense(
                repo=repo,
                dense_query=dense_vec,
                limit=candidate_limit,
            )
        else:
            sparse_vec = text_to_sparse_vector(query)
            hits = self.store.search_hybrid(
                repo=repo,
                dense_query=dense_vec,
                sparse_query=sparse_vec,
                prefetch_limit=self.prefetch_limit,
                limit=candidate_limit,
            )

        if self.rerank and hits:
            return self.reranker.rerank(query=query, hits=hits, top_k=final_k)
        return hits[:final_k]
