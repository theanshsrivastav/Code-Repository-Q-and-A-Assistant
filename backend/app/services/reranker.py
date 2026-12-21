"""Optional cross-encoder reranker (disabled by default)."""

from app.services.vector_store import SearchHit


class CrossEncoderReranker:
    """Lazy-loading sentence-transformers CrossEncoder for second-stage reranking."""

    def __init__(self, model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2") -> None:
        self.model_name = model_name
        self._model: object | None = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self.model_name)
        return self._model

    def rerank(self, query: str, hits: list[SearchHit], top_k: int = 5) -> list[SearchHit]:
        """Score (query, chunk_text) pairs and return the top_k hits sorted descending."""
        if not hits:
            return []
        model = self._load()
        pairs = [
            (
                query,
                str(hit.payload.get("embed_text") or hit.payload.get("text") or ""),
            )
            for hit in hits
        ]
        scores = model.predict(pairs)
        ranked = sorted(
            zip(hits, scores, strict=True),
            key=lambda item: float(item[1]),
            reverse=True,
        )
        return [
            SearchHit(chunk_id=hit.chunk_id, score=float(score), payload=hit.payload)
            for hit, score in ranked[:top_k]
        ]
