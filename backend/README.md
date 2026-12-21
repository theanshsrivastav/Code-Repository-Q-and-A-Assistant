# Backend — Code Repository Q&A Assistant

FastAPI + Celery backend for indexing public Python GitHub repositories and answering questions with programmatically verified citations.

## Local Setup

```bash
cd backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
copy .env.example .env   # Windows (or: cp .env.example .env)
```

Fill in `GROQ_API_KEY` inside `.env`.

## Run Locally (with Postgres, Redis, Qdrant in Docker)

From the project root:

```bash
docker compose up -d postgres redis qdrant
```

Start the API:

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

Start the Celery worker:

```bash
# Linux/macOS:
celery -A app.workers.celery_app:celery_app worker --loglevel=info --concurrency=1

# Windows (prefork isn't supported natively on Windows):
celery -A app.workers.celery_app:celery_app worker --loglevel=info --pool=solo
```

## Run Tests & Lint

```bash
cd backend
ruff check --select E,F,W,I,UP --ignore E501 app eval scripts tests
python -m pytest -v tests
```

## Experiment Flags (set in `.env`)

- `CHUNKER=fixed | code`
- `RETRIEVAL=dense | hybrid`
- `RERANK=off | on`
- `CACHE=on | off`

## Endpoints

- `GET /health` — checks Postgres, Redis, and Qdrant connectivity
- `POST /repos` — `{ "url": "https://github.com/owner/repo" }` → `{ "job_id", "repo_id" }`
- `GET /jobs/{job_id}` — job status (`queued|running|done|failed`), progress %, stage, error
- `GET /repos` — list indexed repositories
- `GET /repos/{repo_id}/file?path=...&start=...&end=...` — safe file read (blocks path traversal)
- `POST /ask` — `{ "repo_id", "question" }` → answer, verified citations, unverified claims, latency, tokens, cached flag
- `POST /feedback` — `{ "ask_id", "thumbs_up" }` → store user feedback
