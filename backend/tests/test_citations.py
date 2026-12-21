"""Tests for citation verification and answer caching rules."""

from pathlib import Path

from app.config import Settings
from app.services.answerer import Answerer
from app.services.citations import verify_citations
from app.services.llm import LLMResult
from app.services.prompts import NOT_FOUND_TEXT
from app.services.vector_store import SearchHit

TINY_REPO = Path(__file__).parent / "fixtures" / "tiny_repo"


def _sample_hits() -> list[SearchHit]:
    return [
        SearchHit(
            chunk_id="id-1",
            score=0.9,
            payload={
                "path": "auth.py",
                "start_line": 22,
                "end_line": 26,
                "symbol": "AuthService.hash_password",
                "kind": "method",
                "text": "def hash_password(self, raw_password: str, salt: str) -> str: ...",
            },
        ),
        SearchHit(
            chunk_id="id-2",
            score=0.8,
            payload={
                "path": "config.py",
                "start_line": 5,
                "end_line": 7,
                "symbol": None,
                "kind": "module",
                "text": "APP_NAME = 'tiny-notes'",
            },
        ),
    ]


def test_verify_citations_accepts_valid_refs_on_disk() -> None:
    answer = "Passwords are hashed with SHA-256 and a salt [1]. The default app name is defined in config [2]."
    res = verify_citations(answer, _sample_hits(), repo_root=TINY_REPO)
    assert [c.number for c in res.citations] == [1, 2]
    assert res.unverified == []


def test_verify_citations_flags_out_of_range_and_missing_lines() -> None:
    answer = "This references a real chunk [1] and a hallucinated chunk [9]."
    res = verify_citations(answer, _sample_hits(), repo_root=TINY_REPO)
    assert [c.number for c in res.citations] == [1]
    assert any("[9]" in msg for msg in res.unverified)

    bad_hit = SearchHit(
        chunk_id="id-bad",
        score=0.5,
        payload={"path": "auth.py", "start_line": 1, "end_line": 9999, "text": "x"},
    )
    res_bad = verify_citations("Line range is huge [1].", [bad_hit], repo_root=TINY_REPO)
    assert res_bad.citations == []
    assert any("missing file or line range" in msg for msg in res_bad.unverified)


def test_verify_citations_allows_not_found_abstention() -> None:
    res = verify_citations(NOT_FOUND_TEXT, _sample_hits(), repo_root=TINY_REPO)
    assert res.citations == []
    assert res.unverified == []


class _FakeCache:
    def __init__(self) -> None:
        self.data: dict[str, dict] = {}

    def get(self, key: str):
        return self.data.get(key)

    def set(self, key: str, payload: dict) -> None:
        self.data[key] = payload


class _FakeRetriever:
    def retrieve(self, repo: str, query: str, top_k: int | None = None):
        return _sample_hits()


class _FakeLLM:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    def generate(self, messages: list[dict[str, str]]) -> LLMResult:
        self.calls += 1
        return LLMResult(text=self.text, tokens=42)


def test_answerer_caches_verified_but_not_unverified_answers() -> None:
    settings = Settings(cache="on")
    cache = _FakeCache()
    llm_ok = _FakeLLM("Passwords use salted SHA-256 hashing [1].")
    answerer = Answerer(settings=settings, retriever=_FakeRetriever(), llm=llm_ok, cache=cache)

    first = answerer.answer("r1", "abc", "How are passwords hashed?", repo_root=TINY_REPO)
    assert first.cached is False
    assert first.unverified == []
    assert llm_ok.calls == 1

    second = answerer.answer("r1", "abc", "How are passwords hashed?", repo_root=TINY_REPO)
    assert second.cached is True
    assert llm_ok.calls == 1  # served from cache

    cache_bad = _FakeCache()
    llm_bad = _FakeLLM("Made up citation [7].")
    bad_answerer = Answerer(settings=settings, retriever=_FakeRetriever(), llm=llm_bad, cache=cache_bad)
    out = bad_answerer.answer("r1", "abc", "Something else?", repo_root=TINY_REPO)
    assert out.unverified
    assert len(cache_bad.data) == 0  # never cached
