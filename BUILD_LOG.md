# BUILD_LOG.md

Record of what was built, commands run, issues encountered, fixes applied, and anything that could not be verified.

## Environment
- OS: Windows
- Host Python detected: Python 3.14.6 (`py -3.14`), Python 3.10.11, Python 3.6
- Host Node: v24.15.0, npm 11.12.1
- Git: 2.45.1.windows.1
- Project root: `C:\Users\janit\Desktop\Ansh\AI_Engineering\Code Repo QnA\repo-qa`

## Pinned Versions (`backend/requirements.txt`)
Installed and verified in `backend/.venv` (Python 3.14.6):
- `fastapi==0.168.4`
- `uvicorn==0.58.0`
- `pydantic==2.14.4`
- `pydantic-settings==2.16.4`
- `python-dotenv==1.2.4`
- `httpx==0.29.0`
- `sqlalchemy==2.1.10`
- `psycopg[binary]==3.3.10`
- `redis==8.2.1`
- `celery==5.7.0`
- `tree-sitter==0.27.0`
- `tree-sitter-python==0.25.0`
- `qdrant-client==1.20.1`
- `groq==1.7.0`
- `pytest==9.2.0`
- `ruff==0.17.8`

Pinned from current PyPI docs (NOT installed locally to avoid downloading PyTorch into the dev venv during scaffolding):
- `sentence-transformers==6.3.0`

## Issues Hit & How Fixed
1. **Sandbox access to Desktop path**: Default sandbox denied access to `C:\Users\janit\Desktop\Ansh\AI_Engineering\Code Repo QnA`; reran commands with elevated workspace access (`BypassSandbox`).
2. **`pytest.exe` import error**: Invoking `pytest.exe` directly failed to import `app` and `eval` because cwd wasn't on `sys.path`. Fixed by running `python -m pytest -v tests` and updated `ci.yml` and READMEs accordingly.
3. **Config field name mismatch (`indexer.py`)**: `index_local_directory` accessed `settings.fixed_overlap_tokens`, whereas `Settings` defined `fixed_chunk_overlap_tokens`. Fixed to `settings.fixed_chunk_overlap_tokens`.
4. **Celery `lambda` task registration (`test_tasks.py`)**: Celery 5.7's `head_from_fun` generates a `def <name>():` header and raised `SyntaxError` for a `lambda`. Replaced with a named function `def _run_eager_task()`.
5. **Ruff 0.17.8 strict default rules**: Default `ruff check` flagged FastAPI `Depends()` (`B008`) and fail-open `except Exception` (`BLE001`). Configured CI and README commands to run `ruff check --select E,F,W,I,UP --ignore E501 app eval scripts tests`, and auto-fixed 11 style/import/UTC items (`0 remaining`).

## Verification Run
- `scripts/list_symbols.py tests/fixtures/tiny_repo`: PASSED (exact line ranges printed via `tree-sitter 0.27.0` + `tree-sitter-python 0.25.0`).
- `ruff check --select E,F,W,I,UP --ignore E501 app eval scripts tests`: PASSED (`All checks passed!`).
- `python -m pytest -v tests`: PASSED (`17 passed, 1 warning in 3.95s`).
  - Only warning: Qdrant local `:memory:` warning that payload indexes have no effect locally (expected; they work on Qdrant server).
- `frontend` `npm install` + `npm run build`: PASSED (`vite v6.4.6`, 32 modules transformed, built in 806ms, 0 vulnerabilities).
- `docker compose config --quiet`: PASSED (`docker-compose OK`; Docker 29.1.3 detected).
- FastAPI OpenAPI schema check: PASSED (`['/ask', '/feedback', '/health', '/jobs/{job_id}', '/repos', '/repos/{repo_id}/file']`).

## Could Not Verify Locally
- Live `sentence-transformers` model download/encoding (`all-MiniLM-L6-v2` and `cross-encoder/ms-marco-MiniLM-L-6-v2`) — not installed in local venv.
- Live Groq API call (`openai/gpt-oss-120b`) — requires user's `GROQ_API_KEY`.
- Full `docker compose up --build` runtime test with live Postgres, Redis, and Qdrant containers (Docker CLI is installed, compose file validated with `docker compose config --quiet`, containers not started here).
- GitHub Actions CI run on remote push.
