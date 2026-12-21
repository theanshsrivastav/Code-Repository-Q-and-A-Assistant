"""Central application settings loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Single source of truth for env config and experiment flags."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Experiment flags
    chunker: Literal["fixed", "code"] = "code"
    retrieval: Literal["dense", "hybrid"] = "hybrid"
    rerank: Literal["off", "on"] = "off"
    cache: Literal["on", "off"] = "on"

    # Infrastructure (separate Redis DB numbers for broker, cache, rate limit)
    database_url: str = "postgresql+psycopg://repoqa:repoqa@localhost:5432/repoqa"
    redis_broker_url: str = "redis://localhost:6379/0"
    redis_cache_url: str = "redis://localhost:6379/1"
    redis_ratelimit_url: str = "redis://localhost:6379/2"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None
    qdrant_collection: str = "repo_chunks"

    # Models and LLM
    embedding_model: str = "all-MiniLM-L6-v2"
    embedding_dim: int = 384
    embed_batch_size: int = 32
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    llm_temperature: float = 0.1
    llm_timeout_seconds: float = 30.0

    # Chunking and retrieval parameters
    fixed_chunk_tokens: int = 400
    fixed_chunk_overlap_tokens: int = 60
    max_code_chunk_chars: int = 2400
    retrieval_prefetch_limit: int = 20
    retrieval_top_k: int = 5

    # Cache and rate limiting
    cache_ttl_seconds: int = 3600
    rate_limit_requests: int = 30
    rate_limit_window_seconds: int = 60

    # Ingestion and safety limits
    clone_base_dir: str = "./data/repos"
    max_repo_size_mb: int = 50
    max_file_count: int = 500
    max_file_size_kb: int = 256
    allowed_repo_hosts: str = "github.com"
    allowed_repo_prefixes: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @field_validator("chunker", "retrieval", "rerank", "cache", mode="before")
    @classmethod
    def _lowercase_flag(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("qdrant_api_key", mode="before")
    @classmethod
    def _empty_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    def allowed_hosts_list(self) -> list[str]:
        """Return normalized lowercase allowed git hostnames."""
        return [h.strip().lower() for h in self.allowed_repo_hosts.split(",") if h.strip()]

    def allowed_prefixes_list(self) -> list[str]:
        """Return normalized lowercase owner or owner/repo allow-list entries."""
        return [
            p.strip().lower().strip("/")
            for p in self.allowed_repo_prefixes.split(",")
            if p.strip()
        ]

    def cors_origins_list(self) -> list[str]:
        """Return allowed CORS origin strings."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def config_signature(self) -> str:
        """Compact flag string used in cache keys and evaluation logs."""
        return (
            f"chunker={self.chunker}|retrieval={self.retrieval}|"
            f"rerank={self.rerank}|model={self.groq_model}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance for the process."""
    return Settings()
