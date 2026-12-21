"""Safe shallow git cloning with URL validation and size enforcement."""

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


class CloneError(RuntimeError):
    """Raised when URL validation or git cloning fails."""


@dataclass(frozen=True)
class RepoRef:
    """Validated GitHub repository reference."""

    url: str
    owner: str
    name: str

    @property
    def full_name(self) -> str:
        """Return canonical owner/name slug."""
        return f"{self.owner}/{self.name}"


_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def parse_github_url(
    raw_url: str,
    allowed_hosts: list[str] | None = None,
    allowed_prefixes: list[str] | None = None,
) -> RepoRef:
    """Validate and normalize a public HTTPS GitHub repository URL."""
    url = raw_url.strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise CloneError("Only https:// repository URLs are allowed.")
    host = (parsed.hostname or "").lower()
    hosts = [h.lower() for h in (allowed_hosts or ["github.com"])]
    if host not in hosts:
        raise CloneError(f"Host '{host}' is not allowed. Allowed: {', '.join(hosts)}.")

    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) != 2:
        raise CloneError("URL must match https://github.com/<owner>/<repo>.")
    owner, repo_name = parts
    if repo_name.endswith(".git"):
        repo_name = repo_name[:-4]
    if not _SEGMENT_RE.match(owner) or not _SEGMENT_RE.match(repo_name):
        raise CloneError("Repository owner or name contains invalid characters.")

    full_lower = f"{owner}/{repo_name}".lower()
    if allowed_prefixes:
        normalized = [p.lower().strip("/") for p in allowed_prefixes if p.strip()]
        if normalized and not any(
            full_lower == p or full_lower.startswith(f"{p}/") for p in normalized
        ):
            raise CloneError(
                f"Repository '{owner}/{repo_name}' is not in ALLOWED_REPO_PREFIXES."
            )

    canonical_url = f"https://{host}/{owner}/{repo_name}"
    return RepoRef(url=canonical_url, owner=owner, name=repo_name)


def directory_size_bytes(root: Path) -> int:
    """Calculate total size of regular files inside root (excluding .git)."""
    total = 0
    for path in root.rglob("*"):
        if ".git" in path.parts:
            continue
        if path.is_file() and not path.is_symlink():
            total += path.stat().st_size
    return total


def get_commit_hash(repo_dir: Path) -> str:
    """Read HEAD commit hash from a cloned git repository."""
    result = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    return result.stdout.strip()


def shallow_clone(
    ref: RepoRef,
    dest_dir: Path,
    max_size_mb: int = 50,
    timeout_seconds: int = 120,
) -> str:
    """Shallow-clone (depth=1) a repo safely without running hooks, returning commit hash."""
    dest_dir.parent.mkdir(parents=True, exist_ok=True)
    if dest_dir.exists():
        # Update existing clone cleanly instead of failing on re-index.
        try:
            subprocess.run(
                ["git", "-C", str(dest_dir), "fetch", "--depth", "1", "origin"],
                capture_output=True,
                text=True,
                check=True,
                timeout=timeout_seconds,
            )
            subprocess.run(
                ["git", "-C", str(dest_dir), "reset", "--hard", "FETCH_HEAD"],
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise CloneError(f"Failed to refresh existing clone: {exc}") from exc
    else:
        try:
            subprocess.run(
                [
                    "git",
                    "clone",
                    "--depth",
                    "1",
                    "--no-tags",
                    "--single-branch",
                    "-c",
                    "core.hooksPath=/dev/null",
                    ref.url,
                    str(dest_dir),
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=timeout_seconds,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            if dest_dir.exists():
                shutil.rmtree(dest_dir, ignore_errors=True)
            detail = getattr(exc, "stderr", "") or str(exc)
            raise CloneError(f"Git clone failed: {detail.strip()[:400]}") from exc

    max_bytes = max_size_mb * 1024 * 1024
    size = directory_size_bytes(dest_dir)
    if size > max_bytes:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise CloneError(
            f"Repository size ({size / (1024 * 1024):.1f} MB) exceeds limit ({max_size_mb} MB)."
        )

    try:
        return get_commit_hash(dest_dir)
    except (subprocess.SubprocessError, OSError) as exc:
        raise CloneError(f"Failed to read commit hash: {exc}") from exc
