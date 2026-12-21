"""Evaluation metrics for retrieval quality, citation validity, and latency."""

import math


def spans_overlap(
    a_path: str,
    a_start: int,
    a_end: int,
    b_path: str,
    b_start: int,
    b_end: int,
) -> bool:
    """Return True when two spans reference the same file and intersecting lines."""
    if a_path != b_path:
        return False
    return a_start <= b_end and b_start <= a_end


def is_retrieval_hit(
    retrieved_spans: list[dict[str, object]],
    gold_spans: list[dict[str, object]],
) -> bool:
    """Return True if any retrieved chunk overlaps any gold span."""
    for ret in retrieved_spans:
        for gold in gold_spans:
            if spans_overlap(
                str(ret["path"]),
                int(ret["start_line"]),
                int(ret["end_line"]),
                str(gold["path"]),
                int(gold["start_line"]),
                int(gold["end_line"]),
            ):
                return True
    return False


def recall_at_k(
    retrieved_spans: list[dict[str, object]],
    gold_spans: list[dict[str, object]],
    k: int,
) -> float:
    """Binary hit@k (1.0 if any top-k chunk overlaps a gold span, else 0.0)."""
    if not gold_spans:
        return 0.0
    return 1.0 if is_retrieval_hit(retrieved_spans[:k], gold_spans) else 0.0


def reciprocal_rank(
    retrieved_spans: list[dict[str, object]],
    gold_spans: list[dict[str, object]],
    k: int | None = None,
) -> float:
    """Return 1/rank of the first retrieved chunk overlapping a gold span, else 0.0."""
    if not gold_spans:
        return 0.0
    candidates = retrieved_spans[:k] if k is not None else retrieved_spans
    for rank, ret in enumerate(candidates, start=1):
        if is_retrieval_hit([ret], gold_spans):
            return 1.0 / rank
    return 0.0


def mean_reciprocal_rank(rr_values: list[float]) -> float:
    """Average reciprocal rank across answerable questions."""
    if not rr_values:
        return 0.0
    return sum(rr_values) / len(rr_values)


def citation_validity_rate(valid_citations: int, total_markers: int) -> float:
    """Fraction of citation markers that passed programmatic verification."""
    if total_markers <= 0:
        return 1.0
    return valid_citations / total_markers


def percentile(values: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile (0-100) for a list of numbers."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[low]
    weight = rank - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def summarize_results(records: list[dict[str, object]], k: int) -> dict[str, float | int]:
    """Aggregate per-question evaluation records into summary metrics."""
    answerable = [r for r in records if r.get("answerable", True)]
    unanswerable = [r for r in records if not r.get("answerable", True)]

    recalls = [float(r["recall_at_k"]) for r in answerable]
    rrs = [float(r["reciprocal_rank"]) for r in answerable]
    latencies = [float(r["latency_ms"]) for r in records if "latency_ms" in r]

    valid_cites = sum(int(r.get("valid_citations", 0)) for r in answerable)
    unverified_items = sum(int(r.get("unverified_count", 0)) for r in answerable)
    total_checked = valid_cites + unverified_items

    abstained_ok = sum(1 for r in unanswerable if bool(r.get("abstained_correctly", False)))

    return {
        "k": k,
        "total_questions": len(records),
        "answerable_count": len(answerable),
        "unanswerable_count": len(unanswerable),
        f"recall@{k}": round(sum(recalls) / len(recalls), 4) if recalls else 0.0,
        "mrr": round(mean_reciprocal_rank(rrs), 4),
        "citation_validity": round(citation_validity_rate(valid_cites, total_checked), 4)
        if total_checked > 0
        else 0.0,
        "unanswerable_accuracy": round(abstained_ok / len(unanswerable), 4)
        if unanswerable
        else 0.0,
        "latency_median_ms": round(percentile(latencies, 50), 2),
        "latency_p95_ms": round(percentile(latencies, 95), 2),
    }
