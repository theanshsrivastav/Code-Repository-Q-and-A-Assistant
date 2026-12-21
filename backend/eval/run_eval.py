"""CLI evaluation harness comparing chunker, retrieval, and rerank settings.

Example:
    python eval/run_eval.py --chunker code --retrieval hybrid --rerank off --repo ./data/repos/owner__name --k 5
"""

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.services.answerer import Answerer
from app.services.embedder import SentenceTransformerEmbedder
from app.services.indexer import index_local_directory
from app.services.llm import GroqLLMClient
from app.services.prompts import NOT_FOUND_TEXT
from app.services.reranker import CrossEncoderReranker
from app.services.retriever import Retriever
from app.services.vector_store import QdrantVectorStore
from eval.metrics import recall_at_k, reciprocal_rank, summarize_results

EVAL_DIR = Path(__file__).resolve().parent
DEFAULT_QUESTIONS_DIR = EVAL_DIR / "questions"
RESULTS_DIR = EVAL_DIR / "results"
RESULTS_MD = EVAL_DIR / "results.md"


def load_questions(questions_dir: Path, include_examples: bool = False) -> list[dict]:
    """Load question JSON files (skips *_fake_* examples unless explicitly requested)."""
    items: list[dict] = []
    for path in sorted(questions_dir.glob("*.json")):
        if not include_examples and "fake" in path.name.lower():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            items.extend(data)
        elif isinstance(data, dict):
            items.append(data)
    return items


def append_results_markdown(summary: dict, run_label: str, results_file: Path) -> None:
    """Append one Markdown row for the completed evaluation run."""
    k = summary["k"]
    header = (
        "# Evaluation Results\n\n"
        "| Timestamp (UTC) | Run | Chunker | Retrieval | Rerank | N | Recall@k | MRR | "
        "Citation Validity | Unanswerable Acc | Median ms | p95 ms | Details |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|\n"
    )
    if not RESULTS_MD.exists():
        RESULTS_MD.write_text(header, encoding="utf-8")

    row = (
        f"| {summary['timestamp']} | {run_label} | {summary['chunker']} | "
        f"{summary['retrieval']} | {summary['rerank']} | {summary['total_questions']} | "
        f"{summary[f'recall@{k}']:.4f} | {summary['mrr']:.4f} | "
        f"{summary['citation_validity']:.4f} | {summary['unanswerable_accuracy']:.4f} | "
        f"{summary['latency_median_ms']:.1f} | {summary['latency_p95_ms']:.1f} | "
        f"`{results_file.name}` |\n"
    )
    with RESULTS_MD.open("a", encoding="utf-8") as handle:
        handle.write(row)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run retrieval + answer evaluation harness.")
    parser.add_argument("--chunker", choices=["fixed", "code"], required=True)
    parser.add_argument("--retrieval", choices=["dense", "hybrid"], required=True)
    parser.add_argument("--rerank", choices=["off", "on"], default="off")
    parser.add_argument("--repo", required=True, help="Path to local cloned repo to evaluate")
    parser.add_argument("--repo-name", default=None, help="Logical repo key used in question JSON")
    parser.add_argument("--commit", default="eval", help="Commit hash string")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--questions-dir", default=str(DEFAULT_QUESTIONS_DIR))
    parser.add_argument("--retrieval-only", action="store_true", help="Skip Groq LLM generation")
    parser.add_argument("--include-examples", action="store_true")
    parser.add_argument("--label", default="experiment")
    args = parser.parse_args()

    repo_dir = Path(args.repo).resolve()
    if not repo_dir.is_dir():
        print(f"Repo directory not found: {repo_dir}", file=sys.stderr)
        sys.exit(1)

    questions = load_questions(Path(args.questions_dir), include_examples=args.include_examples)
    if not questions:
        print(
            "No evaluation questions found (fake example files are skipped by default). "
            "Add your hand-written JSON files under eval/questions/.",
            file=sys.stderr,
        )
        sys.exit(1)

    settings = get_settings().model_copy(
        update={
            "chunker": args.chunker,
            "retrieval": args.retrieval,
            "rerank": args.rerank,
            "cache": "off",
            "retrieval_top_k": args.k,
        }
    )

    repo_key = args.repo_name or repo_dir.name
    embedder = SentenceTransformerEmbedder(
        model_name=settings.embedding_model,
        batch_size=settings.embed_batch_size,
        dim=settings.embedding_dim,
    )
    store = QdrantVectorStore.in_memory(
        collection_name=f"eval_{args.chunker}",
        dense_dim=settings.embedding_dim,
    )
    index_local_directory(
        repo_key=repo_key,
        commit_hash=args.commit,
        repo_dir=repo_dir,
        settings=settings,
        embedder=embedder,
        store=store,
        chunker_override=args.chunker,
    )

    retriever = Retriever(
        store=store,
        embedder=embedder,
        mode=args.retrieval,
        rerank=(args.rerank == "on"),
        prefetch_limit=settings.retrieval_prefetch_limit,
        top_k=args.k,
        reranker=CrossEncoderReranker(model_name=settings.reranker_model),
    )

    answerer = None
    if not args.retrieval_only:
        llm = GroqLLMClient(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            temperature=settings.llm_temperature,
            timeout_seconds=settings.llm_timeout_seconds,
        )
        answerer = Answerer(settings=settings, retriever=retriever, llm=llm, cache=None)

    records: list[dict] = []
    for q in questions:
        q_text = str(q["question"])
        gold_spans = list(q.get("gold_spans", []))
        answerable = bool(q.get("answerable", True))

        started = time.perf_counter()
        hits = retriever.retrieve(repo=repo_key, query=q_text, top_k=args.k)
        latency_ms = (time.perf_counter() - started) * 1000.0
        ret_spans = [
            {
                "path": h.payload.get("path", ""),
                "start_line": h.payload.get("start_line", 0),
                "end_line": h.payload.get("end_line", 0),
            }
            for h in hits
        ]

        record: dict = {
            "id": q.get("id"),
            "type": q.get("type"),
            "answerable": answerable,
            "recall_at_k": recall_at_k(ret_spans, gold_spans, args.k),
            "reciprocal_rank": reciprocal_rank(ret_spans, gold_spans, args.k),
            "retrieved_spans": ret_spans,
            "latency_ms": round(latency_ms, 2),
        }

        if answerer is not None:
            outcome = answerer.answer(
                repo_id=repo_key,
                commit_hash=args.commit,
                question=q_text,
                repo_root=repo_dir,
            )
            record["latency_ms"] = outcome.latency_ms
            record["valid_citations"] = len(outcome.citations)
            record["unverified_count"] = len(outcome.unverified)
            record["tokens"] = outcome.tokens
            record["abstained_correctly"] = (
                NOT_FOUND_TEXT.lower() in outcome.answer.lower()
            )
        records.append(record)

    summary = summarize_results(records, k=args.k)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    summary.update(
        {
            "timestamp": timestamp,
            "label": args.label,
            "chunker": args.chunker,
            "retrieval": args.retrieval,
            "rerank": args.rerank,
            "repo": repo_key,
            "commit": args.commit,
            "retrieval_only": args.retrieval_only,
        }
    )

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = RESULTS_DIR / f"{timestamp}_{args.chunker}_{args.retrieval}_{args.rerank}.json"
    out_file.write_text(json.dumps({"summary": summary, "records": records}, indent=2), encoding="utf-8")
    append_results_markdown(summary, args.label, out_file)

    print(json.dumps(summary, indent=2))
    print(f"Saved details to {out_file}")


if __name__ == "__main__":
    main()
