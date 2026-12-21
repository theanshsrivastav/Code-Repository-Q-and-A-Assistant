"""FastAPI application entrypoint with CORS, routers, and /health checks."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.routes_ask import router as ask_router
from app.api.routes_repos import router as repos_router
from app.config import get_settings
from app.db.session import get_engine, init_db
from app.schemas import HealthResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Ensure database tables exist when the API starts."""
    init_db()
    yield


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    application = FastAPI(
        title="Code Repository Q&A Assistant",
        version="1.0.0",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    application.include_router(repos_router)
    application.include_router(ask_router)

    @application.get("/health", response_model=HealthResponse, tags=["health"])
    def health() -> HealthResponse:
        checks: dict[str, str] = {}

        # Postgres
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            checks["postgres"] = "ok"
        except Exception as exc:
            checks["postgres"] = f"error: {type(exc).__name__}"

        # Redis
        try:
            import redis

            r = redis.Redis.from_url(settings.redis_cache_url, socket_connect_timeout=2)
            r.ping()
            checks["redis"] = "ok"
        except Exception as exc:
            checks["redis"] = f"error: {type(exc).__name__}"

        # Qdrant
        try:
            from qdrant_client import QdrantClient

            qc = QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key, timeout=2)
            qc.get_collections()
            checks["qdrant"] = "ok"
        except Exception as exc:
            checks["qdrant"] = f"error: {type(exc).__name__}"

        overall = "ok" if all(v == "ok" for v in checks.values()) else "degraded"
        return HealthResponse(status=overall, checks=checks)

    return application


app = create_app()
