"""Retrieval regression test using Qdrant in-memory mode and the tiny_repo fixture.

Uses a deterministic lightweight hash embedder so CI runs quickly with zero
network access or HuggingFace model downloads. Fails if recall@5 drops below 0.80.
"""

import math
from pathlib import Path

from app.config import Settings
from app.services.indexer import index_local_directory
from app.services.retriever import Retriever
from app.services.sparse import tokenize_code
from app.services.vector_store import QdrantVectorStore
from eval.metrics import recall_at_k

TINY_REPO = Path(__file__).parent / "fixtures" / "tiny_repo"
RECALL_THRESHOLD = 0.80


class _DeterministicTestEmbedder:
    """Fast bag-of-tokens hashing embedder for offline CI tests."""

    def __init__(self, dim: int = 128) -> None:
        self._dim = dim

    @property
    def dim(self) -> int:
        return self._dim

    def _encode_one(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        for token in tokenize_code(text):
            bucket = hash(token) % self._dim
            vec[bucket] += 1.0
        norm = math.sqrt(sum(x * x for x in vec))
        if norm > 0:
            vec = [x / norm for x in vec]
        return vec

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._encode_one(t) for t in texts]

    def embed_query(self, query: str) -> list[float]:
        return self._encode_one(query)


BENCHMARK_CASES = [
    ("Where is hash_password defined?", [{"path": "auth.py", "start_line": 22, "end_line": 28}]),
    ("How does verify_password compare hashes?", [{"path": "auth.py", "start_line": 28, "end_line": 33}]),
    ("Where is create_token implemented?", [{"path": "auth.py", "start_line": 33, "end_line": 45}]),
    ("Where is load_config defined?", [{"path": "config.py", "start_line": 9, "end_line": 20}]),
    ("How does retry_with_backoff sleep between attempts?", [{"path": "utils.py", "start_line": 22, "end_line": 40}]),
    ("Where is InMemoryStore delete implemented?", [{"path": "store.py", "start_line": 25, "end_line": 30}]),
]


def test_retrieval_regression_hybrid_in_memory() -> None:
    settings = Settings(chunker="code", retrieval="hybrid", rerank="off", embedding_dim=128)
    embedder = _DeterministicTestEmbedder(dim=128)
    store = QdrantVectorStore.in_memory(collection_name="ci_regression", dense_dim=128)

    stats = index_local_directory(
        repo_key="tiny_repo",
        commit_hash="fixture-v1",
        repo_dir=TINY_REPO,
        settings=settings,
        embedder=embedder,
        store=store,
    )
    assert int(stats["file_count"]) == 4
    assert int(stats["upserted_chunks"]) >= 10

    # Incremental re-index with identical file hashes skips all files.
    re_stats = index_local_directory(
        repo_key="tiny_repo",
        commit_hash="fixture-v1",
        repo_dir=TINY_REPO,
        settings=settings,
        embedder=embedder,
        store=store,
        previous_hashes=stats["file_hashes"],
    )
    assert int(re_stats["changed_files"]) == 0
    assert int(re_stats["upserted_chunks"]) == 0

    retriever = Retriever(store=store, embedder=embedder, mode="hybrid", rerank=False, top_k=5)
    hits_scores: list[float] = []
    for question, gold_spans in BENCHMARK_CASES:
        hits = retriever.retrieve(repo="tiny_repo", query=question, top_k=5)
        ret_spans = [
            {
                "path": h.payload["path"],
                "start_line": h.payload["start_line"],
                "end_line": h.payload["end_line"],
            }
            for h in hits
        ]
        hits_scores.append(recall_at_k(ret_spans, gold_spans, k=5))

    avg_recall = sum(hits_scores) / len(hits_scores)
    assert avg_recall >= RECALL_THRESHOLD, (
        f"Hybrid recall@5 dropped to {avg_recall:.2f} (threshold {RECALL_THRESHOLD:.2f})"
    )
