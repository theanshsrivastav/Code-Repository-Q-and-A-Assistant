"""Pydantic request and response schemas for the REST API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class RepoCreateRequest(BaseModel):
    """Body for POST /repos."""

    url: str = Field(..., min_length=10, max_length=300)


class RepoCreateResponse(BaseModel):
    """Response for POST /repos."""

    job_id: str
    repo_id: str


class JobResponse(BaseModel):
    """Response for GET /jobs/{id}."""

    job_id: str
    repo_id: str
    status: Literal["queued", "running", "done", "failed"]
    progress: int
    stage: str
    error: str | None = None
    updated_at: datetime


class RepoSummary(BaseModel):
    """Item returned by GET /repos."""

    id: str
    url: str
    owner: str
    name: str
    commit_hash: str | None = None
    file_count: int
    chunk_count: int
    status: str
    updated_at: datetime


class FileSliceResponse(BaseModel):
    """Response for GET /repos/{id}/file."""

    repo_id: str
    path: str
    start_line: int
    end_line: int
    total_lines: int
    content: str


class AskRequest(BaseModel):
    """Body for POST /ask."""

    repo_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=2, max_length=2000)


class Citation(BaseModel):
    """Verified citation pointing to a retrieved code chunk."""

    number: int
    chunk_id: str
    path: str
    start_line: int
    end_line: int
    symbol: str | None = None
    kind: str | None = None


class AskResponse(BaseModel):
    """Response for POST /ask."""

    ask_id: str
    answer: str
    citations: list[Citation]
    unverified: list[str]
    latency_ms: float
    tokens: int
    cached: bool


class FeedbackRequest(BaseModel):
    """Body for POST /feedback."""

    ask_id: str = Field(..., min_length=1)
    thumbs_up: bool


class FeedbackResponse(BaseModel):
    """Response for POST /feedback."""

    id: str
    ask_id: str
    thumbs_up: bool


class HealthResponse(BaseModel):
    """Response for GET /health."""

    status: str
    checks: dict[str, str]
