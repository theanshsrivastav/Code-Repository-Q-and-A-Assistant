# Code Repository Q&A Assistant

Paste a public Python GitHub repository URL, index it in the background, and ask questions about the codebase. Every answer cites exact `file:start-end` ranges, and the backend **programmatically verifies** each citation against the retrieved chunks and real files on disk.

> Built as a clean, interview-explainable portfolio project. Every file is small, typed, and documented in [`docs/EXPLAINED.md`](docs/EXPLAINED.md) and [`docs/INTERVIEW_NOTES.md`](docs/INTERVIEW_NOTES.md).

---

## Architecture

```mermaid
flowchart LR
    U[Browser / React + Vite] -->|REST API| API[FastAPI Backend]
    API -->|Rate Limit DB2 / Cache DB1| R[(Redis)]
    API -->|Repos, Jobs, AskLog, Feedback| PG[(PostgreSQL)]
    API -->|Enqueue index_repo DB0| R
    W[Celery Worker] -->|Pop job DB0| R
    W -->|Shallow Clone --depth 1| GH[GitHub Public Repo]
    W -->|Parse & Chunk| TS[tree-sitter / fixed]
    W -->|Dense + Sparse Vectors| Q[(Qdrant)]
    API -->|Dense or Hybrid RRF Search| Q
    API -->|Grounded Prompt + Sources| LLM[Groq API openai/gpt-oss-120b]
    API -->|Verify Citations & Bounds| DISK[(Cloned Repo Volume)]
```

---

## Why Each Technology Exists

| Technology | One-sentence reason it is here |
|---|---|
| **FastAPI + Uvicorn** | Async-ready REST API with automatic Pydantic validation and OpenAPI docs. |
| **Celery** | Runs slow cloning, parsing, and embedding jobs in the background with retries, timeouts, and acks-late reliability. |
| **Redis** | Serves three isolated roles via separate DB numbers: Celery broker (DB 0), verified answer cache (DB 1), and IP rate limiter (DB 2). |
| **PostgreSQL (SQLAlchemy 2.x)** | Stores relational state (`repos`, `index_jobs`, `ask_logs`, `feedback`) with foreign keys and queryable logs. |
| **Qdrant** | Stores both dense semantic vectors and sparse keyword vectors per chunk and fuses them via built-in RRF. |
| **sentence-transformers** | Generates local dense embeddings (`all-MiniLM-L6-v2`) and powers the optional cross-encoder reranker without extra API cost. |
| **tree-sitter (+ python)** | Parses Python into a real AST so chunks split cleanly on classes, methods, and functions with exact line numbers. |
| **Groq SDK (`openai/gpt-oss-120b`)** | Provides fast, low-temperature LLM generation for grounded answers from retrieved snippets. |
| **React + Vite (plain CSS)** | Minimal three-pane UI (repos, chat with citation chips, highlighted code viewer) using only `fetch`. |
| **pytest + ruff + GitHub Actions** | Automates linting, unit tests, eager-mode worker checks, and an offline hybrid retrieval-regression test. |

---

## Experiment Flags (No Code Edits Needed)

Set inside `backend/.env`:

- `CHUNKER=fixed | code` (default: `code`)
- `RETRIEVAL=dense | hybrid` (default: `hybrid`)
- `RERANK=off | on` (default: `off`)
- `CACHE=on | off` (default: `on`)

---

## RUN ME

### Option 1: Full stack with Docker Compose
```bash
docker compose up --build
```
- Frontend: `http://localhost:5173`
- Backend API: `http://localhost:8000` (health: `http://localhost:8000/health`)
- Qdrant dashboard: `http://localhost:6333/dashboard`

*(Add your real `GROQ_API_KEY` in `backend/.env` and update `env_file` in `docker-compose.yml` from `.env.example` to `.env` before asking live questions.)*

### Option 2: Dev mode (infra in Docker, apps locally)
```bash
# 1. Start Postgres, Redis, and Qdrant
docker compose up -d postgres redis qdrant

# 2. Backend setup (one time)
cd backend
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # Linux/macOS: cp .env.example .env
# Edit backend/.env and set GROQ_API_KEY

# 3. Terminal 1: FastAPI server
uvicorn app.main:app --reload --port 8000

# 4. Terminal 2: Celery worker
celery -A app.workers.celery_app:celery_app worker --loglevel=info --pool=solo   # Linux/macOS: --concurrency=1

# 5. Terminal 3: React frontend
cd ../frontend
npm install
npm run dev
```

### Run tests & lint (no external services needed)
```bash
cd backend
ruff check --select E,F,W,I,UP --ignore E501 app eval scripts tests
python -m pytest -v tests
```

### Index a repository from CLI
```bash
cd backend
python scripts/index_repo.py https://github.com/owner/repo --chunker code
```

### Ask a question from CLI
```bash
cd backend
python scripts/ask.py --repo-id <REPO_ID> "Where is configuration loaded?"
```

### Inspect symbols & line ranges (to help write eval questions by hand)
```bash
cd backend
python scripts/list_symbols.py ./data/repos/owner__repo
```

### Run evaluation harness
```bash
cd backend
python eval/run_eval.py --chunker code --retrieval hybrid --rerank off --repo ./data/repos/owner__repo --k 5 --label E2
```

*(Add `--retrieval-only` to measure Recall@k and MRR without calling Groq.)*

---

## Results Table

Populated as you run experiments E0–E4 (see `backend/eval/results.md` for auto-appended rows). **No fake numbers are pre-filled.**

| Exp | Chunker | Retrieval | Rerank | Recall@5 | MRR | Citation Validity | Unanswerable Acc | Median ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|
| E0 | fixed | dense | off | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| E1 | code | dense | off | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| E2 | code | hybrid | off | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| E3 | code | hybrid | on | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| E4 | fixed | hybrid | off | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |

---

## Known Limitations

- **Python only** — other languages are skipped during walking.
- **Structural citation check, not semantic proof** — verifies `[n]` maps to a retrieved chunk and valid file/lines, not whether the LLM interpreted the logic accurately.
- **Hashed sparse TF (not true BM25)** — lacks corpus-level IDF weighting across all chunks.
- **No Alembic migrations** — uses `Base.metadata.create_all()` for simplicity.
- **Exact-match answer cache** — normalized string key misses paraphrased questions.
- **No per-repo distributed lock** — concurrent re-indexes on the same repo could race on `repo.status`.

---

## Checklist: What You Must Do Yourself

- [ ] **Pin 2 public Python repos** (small/medium, clean code, record their commit hashes).
- [ ] **Write 40+ hand-crafted eval questions** across `locate`, `flow`, `callers`, `behavior`, `config`, plus unanswerable questions (use `scripts/list_symbols.py` to get exact line ranges; replace/ignore `example_fake_question.json`).
- [ ] **Run experiments E0–E4** (`fixed` vs `code` chunking, `dense` vs `hybrid`, `rerank off` vs `on`) and copy real metrics from `backend/eval/results.md` into the Results Table above.
- [ ] **Deploy a limited demo** (set `ALLOWED_REPO_PREFIXES`, `MAX_REPO_SIZE_MB`, `MAX_FILE_COUNT`, and strict rate limits so public traffic cannot exhaust your Groq quota).
- [ ] **Record a 2-minute demo video** (index a repo → ask a question → click a citation chip → show highlighted lines → mention one real experiment tradeoff).
