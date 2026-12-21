"""Dense embedding wrapper around sentence-transformers with batching."""

from typing import Protocol


class Embedder(Protocol):
    """Minimal embedding interface so tests can inject a lightweight fake."""

    @property
    def dim(self) -> int:
        """Dimensionality of output vectors."""
        ...

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of documents/chunks."""
        ...

    def embed_query(self, query: str) -> list[float]:
        """Embed a single user question."""
        ...


class SentenceTransformerEmbedder:
    """Lazy-loading sentence-transformers embedder with normalized outputs."""

    def __init__(
        self,
        model_name: str = "all-MiniLM-L6-v2",
        batch_size: int = 32,
        dim: int = 384,
    ) -> None:
        self.model_name = model_name
        self.batch_size = batch_size
        self._dim = dim
        self._model: object | None = None

    @property
    def dim(self) -> int:
        """Return embedding vector dimension."""
        return self._dim

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            model = SentenceTransformer(self.model_name)
            self._dim = int(model.get_sentence_embedding_dimension())
            self._model = model
        return self._model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Encode texts in batches and return L2-normalized float lists."""
        if not texts:
            return []
        model = self._load()
        vectors = model.encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [vec.tolist() for vec in vectors]

    def embed_query(self, query: str) -> list[float]:
        """Encode a single search query."""
        return self.embed_texts([query])[0]
