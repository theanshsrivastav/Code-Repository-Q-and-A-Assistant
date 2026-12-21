"""Qdrant vector store wrapper with named dense + sparse vectors and RRF fusion."""

from dataclasses import dataclass

from qdrant_client import QdrantClient, models

from app.services.chunkers.base import CodeChunk
from app.services.sparse import SparseVectorData

DENSE_VECTOR_NAME = "dense"
SPARSE_VECTOR_NAME = "sparse"


@dataclass(frozen=True)
class SearchHit:
    """One retrieved chunk returned from Qdrant."""

    chunk_id: str
    score: float
    payload: dict[str, object]


class QdrantVectorStore:
    """Manages collection setup, idempotent upserts, deletes, and dense/hybrid search."""

    def __init__(
        self,
        client: QdrantClient,
        collection_name: str,
        dense_dim: int = 384,
    ) -> None:
        self.client = client
        self.collection_name = collection_name
        self.dense_dim = dense_dim

    @classmethod
    def from_url(
        cls,
        url: str,
        collection_name: str,
        dense_dim: int = 384,
        api_key: str | None = None,
    ) -> "QdrantVectorStore":
        """Create a store connected to a remote or local Qdrant server."""
        client = QdrantClient(url=url, api_key=api_key, timeout=30)
        return cls(client=client, collection_name=collection_name, dense_dim=dense_dim)

    @classmethod
    def in_memory(
        cls,
        collection_name: str = "test_repo_chunks",
        dense_dim: int = 384,
    ) -> "QdrantVectorStore":
        """Create an in-memory Qdrant store for tests and CI regression checks."""
        client = QdrantClient(location=":memory:")
        return cls(client=client, collection_name=collection_name, dense_dim=dense_dim)

    def ensure_collection(self) -> None:
        """Create the collection with dense+sparse vectors and payload indexes if missing."""
        if self.client.collection_exists(self.collection_name):
            return

        self.client.create_collection(
            collection_name=self.collection_name,
            vectors_config={
                DENSE_VECTOR_NAME: models.VectorParams(
                    size=self.dense_dim,
                    distance=models.Distance.COSINE,
                )
            },
            sparse_vectors_config={
                SPARSE_VECTOR_NAME: models.SparseVectorParams(),
            },
        )

        # Payload indexes speed up repo/path/language filtering on Qdrant server.
        for field_name in ("repo", "path", "language"):
            self.client.create_payload_index(
                collection_name=self.collection_name,
                field_name=field_name,
                field_schema=models.PayloadSchemaType.KEYWORD,
            )

    def upsert_chunks(
        self,
        chunks: list[CodeChunk],
        dense_vectors: list[list[float]],
        sparse_vectors: list[SparseVectorData],
        batch_size: int = 64,
    ) -> int:
        """Upsert chunk points idempotently using deterministic chunk_id UUIDs."""
        if not (len(chunks) == len(dense_vectors) == len(sparse_vectors)):
            raise ValueError("chunks, dense_vectors, and sparse_vectors must match in length")
        if not chunks:
            return 0

        self.ensure_collection()
        points = [
            models.PointStruct(
                id=chunk.chunk_id,
                vector={
                    DENSE_VECTOR_NAME: dense,
                    SPARSE_VECTOR_NAME: models.SparseVector(
                        indices=sparse.indices,
                        values=sparse.values,
                    ),
                },
                payload=chunk.to_payload(),
            )
            for chunk, dense, sparse in zip(chunks, dense_vectors, sparse_vectors, strict=True)
        ]

        for start in range(0, len(points), batch_size):
            self.client.upsert(
                collection_name=self.collection_name,
                points=points[start : start + batch_size],
                wait=True,
            )
        return len(points)

    def delete_by_repo_and_path(self, repo: str, path: str) -> None:
        """Remove stale points for a modified or deleted file within a repo."""
        if not self.client.collection_exists(self.collection_name):
            return
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="repo", match=models.MatchValue(value=repo)
                        ),
                        models.FieldCondition(
                            key="path", match=models.MatchValue(value=path)
                        ),
                    ]
                )
            ),
            wait=True,
        )

    def delete_repo(self, repo: str) -> None:
        """Remove all points belonging to a repo."""
        if not self.client.collection_exists(self.collection_name):
            return
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="repo", match=models.MatchValue(value=repo)
                        )
                    ]
                )
            ),
            wait=True,
        )

    def _repo_filter(self, repo: str) -> models.Filter:
        return models.Filter(
            must=[models.FieldCondition(key="repo", match=models.MatchValue(value=repo))]
        )

    def search_dense(
        self,
        repo: str,
        dense_query: list[float],
        limit: int = 20,
    ) -> list[SearchHit]:
        """Run dense cosine similarity search scoped to one repository."""
        self.ensure_collection()
        response = self.client.query_points(
            collection_name=self.collection_name,
            query=dense_query,
            using=DENSE_VECTOR_NAME,
            query_filter=self._repo_filter(repo),
            limit=limit,
            with_payload=True,
        )
        return self._to_hits(response.points)

    def search_hybrid(
        self,
        repo: str,
        dense_query: list[float],
        sparse_query: SparseVectorData,
        prefetch_limit: int = 20,
        limit: int = 20,
    ) -> list[SearchHit]:
        """Run dense + sparse prefetch fused inside Qdrant with Reciprocal Rank Fusion."""
        if not sparse_query.indices:
            return self.search_dense(repo=repo, dense_query=dense_query, limit=limit)

        self.ensure_collection()
        repo_filter = self._repo_filter(repo)
        response = self.client.query_points(
            collection_name=self.collection_name,
            prefetch=[
                models.Prefetch(
                    query=dense_query,
                    using=DENSE_VECTOR_NAME,
                    filter=repo_filter,
                    limit=prefetch_limit,
                ),
                models.Prefetch(
                    query=models.SparseVector(
                        indices=sparse_query.indices,
                        values=sparse_query.values,
                    ),
                    using=SPARSE_VECTOR_NAME,
                    filter=repo_filter,
                    limit=prefetch_limit,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limit,
            with_payload=True,
        )
        return self._to_hits(response.points)

    @staticmethod
    def _to_hits(points: list[object]) -> list[SearchHit]:
        hits: list[SearchHit] = []
        for point in points:
            payload = dict(getattr(point, "payload", None) or {})
            chunk_id = str(payload.get("chunk_id") or getattr(point, "id"))
            hits.append(
                SearchHit(
                    chunk_id=chunk_id,
                    score=float(getattr(point, "score", 0.0) or 0.0),
                    payload=payload,
                )
            )
        return hits
