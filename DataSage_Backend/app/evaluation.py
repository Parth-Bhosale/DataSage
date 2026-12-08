"""Retrieval evaluation against evaluation_case / relevance_label.

For every evaluation case and strategy, run the same retrieval SQL as the
Research Assistant and score the ranked chunks:

- Recall@k : share of relevant chunks (grade >= min_grade) found in the top k
- MRR      : 1 / rank of the first relevant chunk (0 if none)
- nDCG@k   : graded relevance, gain = 2^grade - 1

Runs can be logged as search_query rows linked through evaluation_case_id,
so evaluation history stays queryable in SQL.
"""

from __future__ import annotations

import math
from statistics import mean

from . import config, embeddings, retrieval


def _dcg(grades: list[int]) -> float:
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(grades))


def score(ranked_chunk_ids: list[int], labels: dict[int, int], k: int, min_grade: int) -> dict:
    relevant = {c for c, g in labels.items() if g >= min_grade}
    top = ranked_chunk_ids[:k]
    found = [c for c in top if c in relevant]
    first = next((i for i, c in enumerate(top, start=1) if c in relevant), None)
    ideal = _dcg(sorted(labels.values(), reverse=True)[:k])
    return {
        "recall": len(found) / len(relevant) if relevant else None,
        "mrr": 1 / first if first else 0.0,
        "ndcg": _dcg([labels.get(c, 0) for c in top]) / ideal if ideal else None,
        "relevant_found": len(found),
        "relevant_total": len(relevant),
    }


def run(conn, strategies: list[str], top_k: int, vector_index: str, min_grade: int, log: bool) -> dict:
    cases = conn.execute(
        """
        SELECT e.case_id, e.question, e.category,
               json_object_agg(l.chunk_id, l.relevance_grade) AS labels,
               (SELECT d.collection_id
                FROM datasage.relevance_label AS l2
                JOIN datasage.document_chunk AS ch ON ch.chunk_id = l2.chunk_id
                JOIN datasage.document_version AS dv ON dv.version_id = ch.version_id
                JOIN datasage.document AS d ON d.document_id = dv.document_id
                WHERE l2.case_id = e.case_id
                GROUP BY d.collection_id ORDER BY COUNT(*) DESC LIMIT 1) AS collection_id
        FROM datasage.evaluation_case AS e
        JOIN datasage.relevance_label AS l ON l.case_id = e.case_id
        GROUP BY e.case_id
        ORDER BY e.case_id
        """
    ).fetchall()

    needs_vectors = any(s != "keyword" for s in strategies)
    results, per_strategy = [], {s: [] for s in strategies}
    for case in cases:
        labels = {int(k): int(v) for k, v in case["labels"].items()}
        embedding = embeddings.embed_query(case["question"]) if needs_vectors else None
        query_id = None
        if log:
            query_id = retrieval.log_query(conn, config.demo_user_id(), case["collection_id"], case["question"], case["case_id"])
        row = {"case_id": case["case_id"], "question": case["question"], "category": case["category"], "by_strategy": {}}
        for strategy in strategies:
            index_mode = retrieval.resolve_index_mode(conn, strategy, vector_index)
            hits, latency = retrieval.retrieve(conn, strategy, case["question"], case["collection_id"], top_k,
                                               embedding, vector_index)
            if log:
                retrieval.log_run(conn, query_id, strategy, index_mode, top_k, latency, hits)
            metrics = score([h["chunk_id"] for h in hits], labels, top_k, min_grade)
            metrics.update(latency_ms=latency, index_mode=index_mode, retrieved=[h["chunk_id"] for h in hits])
            row["by_strategy"][strategy] = metrics
            per_strategy[strategy].append(metrics)
        results.append(row)

    def avg(items, key):
        values = [m[key] for m in items if m[key] is not None]
        return round(mean(values), 4) if values else None

    summary = [
        {"strategy": s, "cases": len(items), "recall": avg(items, "recall"), "mrr": avg(items, "mrr"),
         "ndcg": avg(items, "ndcg"), "avg_latency_ms": avg(items, "latency_ms")}
        for s, items in per_strategy.items()
    ]
    return {"top_k": top_k, "min_grade": min_grade, "vector_index": vector_index, "logged": log,
            "summary": summary, "cases": results}
