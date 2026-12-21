"""Tests for evaluation metrics calculations."""

from eval.metrics import (
    citation_validity_rate,
    mean_reciprocal_rank,
    percentile,
    recall_at_k,
    reciprocal_rank,
    spans_overlap,
    summarize_results,
)


def test_spans_overlap_rules() -> None:
    assert spans_overlap("a.py", 10, 20, "a.py", 15, 25) is True
    assert spans_overlap("a.py", 10, 20, "a.py", 20, 30) is True
    assert spans_overlap("a.py", 10, 19, "a.py", 20, 30) is False
    assert spans_overlap("a.py", 10, 20, "b.py", 10, 20) is False


def test_recall_and_mrr() -> None:
    gold = [{"path": "auth.py", "start_line": 22, "end_line": 28}]
    retrieved = [
        {"path": "store.py", "start_line": 1, "end_line": 10},
        {"path": "auth.py", "start_line": 25, "end_line": 30},
    ]
    assert recall_at_k(retrieved, gold, k=1) == 0.0
    assert recall_at_k(retrieved, gold, k=2) == 1.0
    assert reciprocal_rank(retrieved, gold, k=5) == 0.5
    assert mean_reciprocal_rank([1.0, 0.5, 0.0]) == 0.5


def test_percentile_and_summary() -> None:
    assert percentile([10, 20, 30, 40, 50], 50) == 30.0
    assert percentile([10, 20, 30, 40, 50], 95) == 48.0
    assert citation_validity_rate(3, 4) == 0.75

    summary = summarize_results(
        [
            {
                "answerable": True,
                "recall_at_k": 1.0,
                "reciprocal_rank": 1.0,
                "valid_citations": 2,
                "unverified_count": 0,
                "latency_ms": 100.0,
            },
            {
                "answerable": False,
                "abstained_correctly": True,
                "latency_ms": 200.0,
            },
        ],
        k=5,
    )
    assert summary["recall@5"] == 1.0
    assert summary["mrr"] == 1.0
    assert summary["citation_validity"] == 1.0
    assert summary["unanswerable_accuracy"] == 1.0
