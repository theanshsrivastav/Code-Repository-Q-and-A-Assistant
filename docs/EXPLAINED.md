# How This Project Works (Plain English)

## End-to-End Data Flow

### 1. Indexing a Repository (Background)
1. You paste a public GitHub URL in the browser and click **Index repository**.
2. The React frontend sends `POST /repos` to the FastAPI backend.
3. FastAPI checks the URL (must be `https://github.com/<owner>/<repo>` and pass any allow-list), saves a `Repo` row and a `queued` `IndexJob` row in Postgres, and pushes a job message into Redis (Celery broker, DB 0). It returns `{job_id, repo_id}` immediately so the browser doesn't hang.
4. The frontend polls `GET /jobs/{job_id}` every 1.5 seconds to show a live progress bar.
5. The Celery worker picks up the job, shallow-clones the repo (`--depth 1`, no hooks, never executing repo code), enforces repo size limits, and records the commit hash.
6. The walker collects only `.py` files (skipping binaries, vendored/generated/minified files) and hashes each file's contents so unchanged files are skipped on re-index.
7. The chunker splits each changed file into chunks (`fixed` token windows or `code` AST blocks via tree-sitter) with deterministic UUIDs derived from `repo + commit + path + start_line + end_line`.
8. The worker embeds every chunk into a dense vector (`sentence-transformers`) AND builds a sparse keyword vector (`sparse.py`) so exact identifiers like `hash_password` are easy to find.
9. Both vectors and the chunk metadata are upserted into Qdrant. The job row in Postgres is updated to `done` (`100%`).

### 2. Asking a Question
1. You type a question and click **Ask** (`POST /ask`).
2. FastAPI checks the per-IP rate limit in Redis (DB 2).
3. If caching is enabled (`CACHE=on`), FastAPI checks Redis (DB 1) using a key built from `repo + commit + active config flags + normalized question`. On a hit, it returns immediately with `cached: true`.
4. On a miss, the retriever embeds the question and searches Qdrant using either `dense` or `hybrid` (dense + sparse combined with Reciprocal Rank Fusion). If `RERANK=on`, a cross-encoder re-scores the top candidates.
5. `prompts.py` formats the top 5 chunks as numbered sources `[1] path:start-end` and tells the Groq LLM (`openai/gpt-oss-120b`) to treat the code as untrusted data, answer only from the sources, cite claims with `[n]`, or say `"Not found in the retrieved code."`.
6. `citations.py` checks every `[n]` in the answer in Python: does source `n` exist in the retrieved list? Does the file and line range actually exist on disk? Are there uncited factual sentences?
7. Only answers with **zero** unverified items are written into the Redis cache.
8. Every request writes a structured JSON log line (without source code content) and saves an `AskLog` row in Postgres.
9. In the browser, clicking any citation chip calls `GET /repos/{id}/file?path&start&end` (with strict path-traversal protection) and highlights those exact lines in the Code Viewer.

---

## Every File in 1–2 Sentences

### Root & Config
- `README.md` — Project overview, architecture diagram, tech justifications, RUN ME commands, results table, limitations, and your self-work checklist.
- `docker-compose.yml` — Runs Postgres, Redis, Qdrant, FastAPI, Celery worker, and the React frontend together with health checks.
- `.gitignore` — Keeps secrets (`.env`), virtualenvs, caches, cloned repos, and raw eval JSON files out of git.
- `.github/workflows/ci.yml` — Runs `ruff`, `pytest`, and the offline retrieval-regression check on every push and PR.
- `BUILD_LOG.md` — Running log of what was built, commands run, problems hit, and what could/could not be verified.

### Backend Core (`backend/app/`)
- `main.py` — Creates the FastAPI app, attaches CORS and routers, initializes tables on startup, and exposes `GET /health`.
- `config.py` — Single `Settings` class loading env vars and experiment flags (`CHUNKER`, `RETRIEVAL`, `RERANK`, `CACHE`).
- `schemas.py` — Pydantic request/response models defining the exact REST API contract.
- `db/session.py` — Creates the SQLAlchemy engine, session factory, `init_db()`, and FastAPI `get_db()` dependency.
- `db/models.py` — SQLAlchemy 2.x ORM tables: `Repo`, `IndexJob`, `AskLog`, and `Feedback`.
- `api/routes_repos.py` — Endpoints for queueing repo indexing, listing repos, polling job status, and safely reading cited files (blocking `../` traversal).
- `api/routes_ask.py` — Endpoints for asking questions (`POST /ask`) with structured logging and recording thumbs up/down feedback (`POST /feedback`).
- `api/rate_limit.py` — Per-IP fixed-window rate limiter stored in Redis DB 2 (fails open if Redis is down).

### Background Worker (`backend/app/workers/`)
- `celery_app.py` — Configures Celery with Redis broker DB 0, late acks, prefetch=1, and preloads the embedding model once per worker process.
- `tasks.py` — Defines the `index_repo` task with time limits, exponential backoff retries on clone errors, idempotency, and Postgres progress updates.

### Services (`backend/app/services/`)
- `cloner.py` — Validates HTTPS GitHub URLs (with optional allow-list), shallow-clones with `--depth 1` and disabled hooks, enforces repo size caps, and reads the commit hash.
- `walker.py` — Walks Python files only while skipping binaries, vendored/generated/minified files, and computing SHA-256 content hashes.
- `chunkers/base.py` — Shared `CodeChunk` dataclass, deterministic UUID `make_chunk_id()`, context-header builder, and `BaseChunker` protocol.
- `chunkers/fixed.py` — Baseline ~400-token overlapping line-aligned chunker for experiment comparisons.
- `chunkers/code_aware.py` — Tree-sitter Python chunker separating class signature+docstrings, methods, functions, and module code, and splitting oversized functions with repeated signatures.
- `embedder.py` — Lazy-loading `sentence-transformers` wrapper with batched encoding and L2 normalization.
- `sparse.py` — Identifier-aware tokenizer (splits `snake_case` and `camelCase`) converting code/queries into sublinear-TF sparse vectors for Qdrant.
- `vector_store.py` — Manages the Qdrant collection (dense + sparse named vectors, payload indexes), idempotent upserts, per-file deletes, and dense/RRF hybrid search.
- `retriever.py` — Flag-driven retriever (`dense` or `hybrid`) with optional cross-encoder reranking.
- `reranker.py` — Lazy-loading `CrossEncoder` second-stage reranker (off by default).
- `cache.py` — Redis answer cache keyed by repo, commit, question, and config flags with configurable TTL.
- `prompts.py` — Strict grounded system prompt, prompt-injection defense, and numbered source formatter.
- `llm.py` — Groq SDK wrapper (`openai/gpt-oss-120b`), temperature 0–0.2, timeout, and one retry.
- `citations.py` — Verifies every `[n]` marker against retrieved chunks and real files/line ranges on disk, and flags uncited claims.
- `answerer.py` — Orchestrates cache lookup, retrieval, generation, citation verification, and safe caching.
- `indexer.py` — Full indexing pipeline (`clone -> walk -> skip unchanged -> chunk -> embed -> store`) with progress callbacks.

### Evaluation & Scripts (`backend/eval/`, `backend/scripts/`)
- `eval/metrics.py` — Pure functions for span overlap, recall@k, MRR, citation validity rate, and median/p95 latency.
- `eval/run_eval.py` — CLI benchmark runner writing timestamped JSON files and appending rows to `eval/results.md`.
- `eval/questions/example_fake_question.json` — One clearly fake example illustrating the exact question JSON schema.
- `eval/results.md` — Markdown table collecting experiment runs E0–E4.
- `scripts/index_repo.py` — CLI to index a public GitHub repo directly without the web UI.
- `scripts/ask.py` — CLI to send a question to the running FastAPI server and print answer + citations.
- `scripts/list_symbols.py` — Prints files and tree-sitter function/class line ranges to help you write eval questions by hand.

### Tests (`backend/tests/`)
- `fixtures/tiny_repo/` — Small 4-file committed Python codebase used for deterministic offline tests.
- `test_walker.py` — Tests ignore rules, max file caps, and path-traversal blocking.
- `test_chunkers.py` — Tests deterministic IDs, fixed overlap, class/method splitting, and oversized function splitting.
- `test_citations.py` — Tests valid/invalid citations, abstention, and cache-only-verified rules.
- `test_metrics.py` — Tests overlap, recall@k, MRR, percentiles, and summary aggregation.
- `test_retrieval_regression.py` — Uses Qdrant in-memory mode + `tiny_repo`; fails CI if hybrid recall@5 drops below 0.80.
- `test_tasks.py` — Runs the indexing job logic in Celery eager mode against SQLite + in-memory Qdrant.

### Frontend (`frontend/`)
- `src/main.jsx` — React entrypoint mounting `App`.
- `src/App.jsx` — Holds selected repo and active cited file state; wires the 3-pane layout.
- `src/api/client.js` — All `fetch` requests to the backend REST API.
- `src/components/RepoForm.jsx` — URL submission form, job progress polling, and repo list.
- `src/components/Chat.jsx` — Question input, answer history, clickable citation chips, warnings, and feedback buttons.
- `src/components/CodeViewer.jsx` — Displays the cited file and highlights/scrolls to cited lines.
- `src/components/StatusBadge.jsx` — Styled status pill (`queued`, `running`, `done`, `failed`).
- `src/styles.css` — Plain CSS responsive 3-column layout and syntax-friendly code viewer theme.

---

## Glossary

- **Chunk**: A small slice of a source file (e.g., one function or ~400-token window) stored with its file path and exact start/end line numbers.
- **Embedding**: A list of numbers (384 floats for `all-MiniLM-L6-v2`) representing the meaning of text so similar code and questions sit close together in vector space.
- **Sparse Vector**: A mostly-zero keyword vector storing exact term IDs and weights (here, code identifiers split on `snake_case`/`camelCase`) to catch exact symbol matches that dense embeddings miss.
- **RRF (Reciprocal Rank Fusion)**: A formula combining multiple ranked result lists by position (`1 / (k + rank)`) so dense cosine scores and sparse keyword scores don't need manual rescaling.
- **Recall@k**: Fraction of answerable questions where at least one of the top `k` retrieved chunks overlaps the true gold line range.
- **MRR (Mean Reciprocal Rank)**: Average of `1 / rank` of the first correct retrieved chunk across questions (rewards putting the right chunk at rank 1 instead of rank 5).
- **Idempotent**: Safe to run more than once with the same input without creating duplicate rows or vectors (achieved here with deterministic chunk UUIDs + Qdrant `upsert`).
- **Broker**: The message queue (Redis DB 0) where the API drops background job messages for workers to pick up asynchronously.
- **Worker**: A separate background process (Celery) that pulls jobs from the broker and runs slow work like cloning and embedding without blocking API requests.
