"""Repository indexing, job polling, and safe file-slice endpoints."""

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.rate_limit import enforce_rate_limit
from app.config import get_settings
from app.db.models import IndexJob, Repo
from app.db.session import get_db
from app.schemas import (
    FileSliceResponse,
    JobResponse,
    RepoCreateRequest,
    RepoCreateResponse,
    RepoSummary,
)
from app.services.cloner import CloneError, parse_github_url
from app.workers.tasks import index_repo

router = APIRouter(tags=["repos"])


@router.post(
    "/repos",
    response_model=RepoCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(enforce_rate_limit)],
)
def create_repo_index_job(
    body: RepoCreateRequest,
    db: Session = Depends(get_db),
) -> RepoCreateResponse:
    """Validate a public GitHub URL, create/reuse a Repo row, and enqueue indexing."""
    settings = get_settings()
    try:
        ref = parse_github_url(
            body.url,
            allowed_hosts=settings.allowed_hosts_list(),
            allowed_prefixes=settings.allowed_prefixes_list(),
        )
    except CloneError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    repo = db.execute(select(Repo).where(Repo.url == ref.url)).scalar_one_or_none()
    if repo is None:
        repo = Repo(
            id=str(uuid.uuid4()),
            url=ref.url,
            owner=ref.owner,
            name=ref.name,
            status="queued",
        )
        db.add(repo)
    else:
        repo.status = "queued"

    job = IndexJob(
        id=str(uuid.uuid4()),
        repo_id=repo.id,
        status="queued",
        progress=0,
        stage="queued",
    )
    db.add(job)
    db.commit()

    index_repo.delay(job.id, repo.id)
    return RepoCreateResponse(job_id=job.id, repo_id=repo.id)


@router.get("/repos", response_model=list[RepoSummary])
def list_repos(db: Session = Depends(get_db)) -> list[RepoSummary]:
    """List all registered repositories ordered by most recently updated."""
    rows = db.execute(select(Repo).order_by(Repo.updated_at.desc())).scalars().all()
    return [
        RepoSummary(
            id=r.id,
            url=r.url,
            owner=r.owner,
            name=r.name,
            commit_hash=r.commit_hash,
            file_count=r.file_count,
            chunk_count=r.chunk_count,
            status=r.status,
            updated_at=r.updated_at,
        )
        for r in rows
    ]


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(job_id: str, db: Session = Depends(get_db)) -> JobResponse:
    """Fetch current status, progress percentage, stage, and error for a job."""
    job = db.get(IndexJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    return JobResponse(
        job_id=job.id,
        repo_id=job.repo_id,
        status=job.status,
        progress=job.progress,
        stage=job.stage,
        error=job.error or None,
        updated_at=job.updated_at,
    )


def resolve_safe_repo_file(local_path: str, requested_path: str) -> Path:
    """Resolve requested_path inside local_path and block any path traversal attempt."""
    if not requested_path or "\x00" in requested_path:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid file path.")
    if requested_path.startswith(("/", "\\")) or ":" in requested_path:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid file path.")

    root = Path(local_path).resolve()
    candidate = (root / requested_path).resolve()
    if not candidate.is_relative_to(root):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Path traversal blocked.")
    if not candidate.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")
    return candidate


@router.get("/repos/{repo_id}/file", response_model=FileSliceResponse)
def get_repo_file(
    repo_id: str,
    path: str = Query(..., min_length=1),
    start: int = Query(1, ge=1),
    end: int | None = Query(None, ge=1),
    db: Session = Depends(get_db),
) -> FileSliceResponse:
    """Return full file content (or requested line slice metadata) for citation viewing."""
    repo = db.get(Repo, repo_id)
    if repo is None or not repo.local_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not indexed.")

    file_path = resolve_safe_repo_file(repo.local_path, path)
    text = file_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    total_lines = len(lines)
    safe_start = min(start, max(total_lines, 1))
    safe_end = min(end if end is not None else total_lines, max(total_lines, 1))
    if safe_end < safe_start:
        safe_end = safe_start

    return FileSliceResponse(
        repo_id=repo_id,
        path=path,
        start_line=safe_start,
        end_line=safe_end,
        total_lines=total_lines,
        content="\n".join(lines),
    )
