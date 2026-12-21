"""Tests for repository file walking and path traversal safety."""

from pathlib import Path

import pytest
from fastapi import HTTPException

from app.api.routes_repos import resolve_safe_repo_file
from app.services.walker import walk_repo


def test_walk_repo_skips_ignored_dirs_and_bad_files(tmp_path: Path) -> None:
    (tmp_path / "good.py").write_text("def hello():\n    return 1\n", encoding="utf-8")
    (tmp_path / "notes.md").write_text("# ignored\n", encoding="utf-8")
    (tmp_path / "binary.py").write_bytes(b"def x(): pass\n\x00\x01")
    (tmp_path / "gen.pb2.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "mini.py").write_text("x = " + "1" * 2500, encoding="utf-8")

    vendor_dir = tmp_path / "vendor"
    vendor_dir.mkdir()
    (vendor_dir / "lib.py").write_text("y = 2\n", encoding="utf-8")

    pycache_dir = tmp_path / "__pycache__"
    pycache_dir.mkdir()
    (pycache_dir / "cached.py").write_text("z = 3\n", encoding="utf-8")

    files = walk_repo(tmp_path)
    assert [f.rel_path for f in files] == ["good.py"]
    assert len(files[0].content_hash) == 64
    assert files[0].line_count == 2


def test_walk_repo_respects_max_files_cap(tmp_path: Path) -> None:
    for i in range(5):
        (tmp_path / f"m{i}.py").write_text(f"VAL = {i}\n", encoding="utf-8")

    files = walk_repo(tmp_path, max_files=3)
    assert len(files) == 3


def test_resolve_safe_repo_file_blocks_traversal(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("nope", encoding="utf-8")
    good = repo_dir / "app.py"
    good.write_text("print('ok')\n", encoding="utf-8")

    assert resolve_safe_repo_file(str(repo_dir), "app.py") == good.resolve()

    with pytest.raises(HTTPException) as exc:
        resolve_safe_repo_file(str(repo_dir), "../secret.txt")
    assert exc.value.status_code == 403

    with pytest.raises(HTTPException) as exc_abs:
        resolve_safe_repo_file(str(repo_dir), "/etc/passwd")
    assert exc_abs.value.status_code == 400
