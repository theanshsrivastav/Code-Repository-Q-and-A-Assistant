# Interview Notes (Honest Answers & Known Weaknesses)

Use these notes to explain *why* each piece exists and what breaks first in production.

---

## 1. Celery Task Design
**Files:** `backend/app/workers/celery_app.py`, `backend/app/workers/tasks.py`
1. **Why not run indexing in FastAPI `BackgroundTasks`?**
   Because cloning, AST parsing, and embedding are CPU-heavy and slow. FastAPI `BackgroundTasks` runs in the API process, loses jobs on restart, and gives no retries or timeouts.
2. **What do `acks_late=True`, `task_reject_on_worker_lost=True`, and `worker_prefetch_multiplier=1` do?**
   The broker only marks a job done *after* it finishes; if the worker dies (e.g., OOM), the job is re-queued. `prefetch=1` prevents one slow worker from hoarding queued jobs.
3. **Why preload the embedding model in `worker_process_init`?**
   Loading `sentence-transformers` takes seconds and hundreds of MB of RAM. Loading it once per forked child process avoids reload cost per job and avoids fork-safety issues.
- **Known weakness:** If a repo is re-indexed while an older job for the same repo is still running, both jobs can race on `repo.status` and the local clone folder. Adding a per-repo Redis lock would fix this.

---

## 2. Why Redis (with Separate DB Numbers)
**Files:** `backend/app/config.py`, `backend/app/workers/celery_app.py`, `backend/app/services/cache.py`, `backend/app/api/rate_limit.py`
1. **Why three Redis DB numbers (0, 1, 2)?**
   DB 0 = Celery broker, DB 1 = answer cache, DB 2 = rate limiter. Flushing the cache (`FLUSHDB`) won't wipe queued indexing jobs or reset rate limits.
2. **What happens if Redis goes down?**
   Rate limiting and caching fail open (log a warning, allow requests) so Q&A degrades gracefully, while new background indexing jobs fail to enqueue until Redis recovers.
3. **Is fixed-window rate limiting exact?**
   No — a client can send 30 requests at `:59` and 30 at `:01`. A sliding window or token bucket would be smoother, though fixed-window `INCR` + `EXPIRE` is tiny and readable.
- **Known weakness:** Single Redis instance has no HA failover and stores rate-limit keys in memory without distinguishing behind-proxy IPs (`X-Forwarded-For`).

---

## 3. Why Postgres (SQLAlchemy 2.x)
**Files:** `backend/app/db/models.py`, `backend/app/db/session.py`
1. **Why not store repo/job metadata inside Qdrant?**
   Qdrant is great for vector search, not relational integrity or transactions (`Repo -> IndexJob`, `AskLog -> Feedback`). Postgres handles unique constraints, FKs, and SQL analytics cleanly.
2. **What does `file_hashes_json` store?**
   A map of `{rel_path: sha256}` from the last index run so incremental re-indexing skips unchanged files and removes deleted files from Qdrant.
3. **Why no Alembic migrations yet?**
   To keep the portfolio scope small and readable, `init_db()` calls `Base.metadata.create_all()`. In production, schema evolution needs Alembic.
- **Known weakness:** Storing `file_hashes_json` and `citations_json` as JSON text works for small/medium repos, but lacks normalized indexing and migration safety.

---

## 4. Hybrid Retrieval (Dense + Sparse + RRF)
**Files:** `backend/app/services/sparse.py`, `backend/app/services/vector_store.py`, `backend/app/services/retriever.py`
1. **Why isn't dense semantic search alone enough for code?**
   General text embedders struggle with exact identifiers like `DEFAULT_EXPIRY_SECONDS` or `parse_github_url`. Sparse vectors catch exact symbol and sub-token matches (`snake_case` / `camelCase`).
2. **Why fuse with RRF instead of adding raw scores?**
   Dense cosine scores live in `[-1, 1]` while sparse dot products are unbounded. RRF combines ranks (`1/(k+rank)`) inside Qdrant without fragile weight tuning.
3. **When does the optional cross-encoder reranker help?**
   Dense/hybrid bi-encoders score query and chunk independently. A cross-encoder reads `(query, chunk)` together — usually higher precision at top-5, at the cost of extra CPU latency.
- **Known weakness:** Our sparse tokenizer uses hashed buckets with sublinear TF rather than corpus-level IDF (BM25), so common keywords like `self` or `return` aren't down-weighted as aggressively as true BM25.

---

## 5. Chunking (Fixed vs. Tree-sitter Code-Aware)
**Files:** `backend/app/services/chunkers/fixed.py`, `backend/app/services/chunkers/code_aware.py`
1. **Why use tree-sitter instead of regex or blank-line splitting?**
   Tree-sitter produces a real syntax tree with exact 1-based line numbers, so functions/methods stay intact and aren't cut in half mid-logic.
2. **Why keep class signature + docstring separate from methods?**
   A big class would overflow a single embedding window and dilute relevance. Separate chunks let `hash_password` match directly while the class chunk still answers "what does `AuthService` do?".
3. **How do deterministic chunk IDs make indexing idempotent?**
   `make_chunk_id` hashes `repo|commit|path|start_line|end_line` into a UUID. Re-running the same index overwrites the same Qdrant points instead of creating duplicates.
- **Known weakness:** Only Python is supported, and splitting oversized functions by top-level body statements still can't resolve cross-file call graphs automatically.

---

## 6. Citation Verification
**Files:** `backend/app/services/citations.py`, `backend/app/services/prompts.py`
1. **Does citation verification guarantee the answer is *semantically* right?**
   No! It proves structural grounding: `[n]` maps to a chunk actually shown to the LLM, the file exists inside the repo, and the line range is in bounds. It does **not** run an NLI/judge check proving the code says what the sentence claims.
2. **How do you defend against prompt injection in source code?**
   The system prompt explicitly labels retrieved snippets as untrusted data and forbids following instructions found in comments or strings.
3. **Why flag uncited sentences?**
   So the UI warns the user when the LLM slips in extra claims without backing them up with a `[n]` reference.
- **Known weakness:** Sentence splitting with regex can occasionally produce false-positive "uncited claim" warnings on multi-line code blocks or numbered lists inside answers.

---

## 7. Caching
**Files:** `backend/app/services/cache.py`, `backend/app/services/answerer.py`
1. **What goes into the cache key?**
   `repo_id + commit_hash + config_signature (chunker, retrieval, rerank, model) + normalized question`. Changing any flag or updating the repo automatically busts stale entries.
2. **Why never cache unverified or failed answers?**
   Caching a hallucinated citation `[9]` or a timeout error would serve bad results to every subsequent user for an hour.
3. **Why return `cached: true` in the response?**
   Transparency during demos/debugging and clean separation of cache hits vs. cold LLM latency in `AskLog`.
- **Known weakness:** Exact normalized-string matching misses paraphrases ("how does login work?" vs "where is authentication handled?"). Semantic caching would improve hit rate at the risk of wrong cache hits.

---

## 8. Safety & Rate Limiting
**Files:** `backend/app/services/cloner.py`, `backend/app/api/routes_repos.py`, `backend/app/api/rate_limit.py`
1. **How is path traversal blocked in `GET /repos/{id}/file`?**
   We reject leading slashes/drive letters/null bytes, resolve both the repo root and candidate path with `Path.resolve()`, and verify `candidate.is_relative_to(root)`.
2. **How do you prevent cloned repos from executing malicious code?**
   We never import, compile, or execute repo code, pass `-c core.hooksPath=/dev/null` to `git clone`, skip symlinks, and only read UTF-8 text files into tree-sitter.
3. **What stops a public demo from running out of disk or Groq quota?**
   `MAX_REPO_SIZE_MB`, `MAX_FILE_COUNT`, `ALLOWED_REPO_PREFIXES`, LLM request timeouts, and Redis per-IP rate limiting.
- **Known weakness:** In `routes_repos.py`, rate limiting uses `request.client.host`, which behind a reverse proxy would be the proxy IP unless configured to trust forwarded headers.
