"""Command-line tools for loading and evaluating a larger corpus.

    python -m app.cli ingest path/to/folder_or_file ... --collection 1
    python -m app.cli reembed
    python -m app.cli evaluate --top-k 5 [--hnsw] [--no-log]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import db, embeddings, evaluation, ingest


def _files(paths: list[str]) -> list[Path]:
    found = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            found.extend(sorted(f for f in p.rglob("*") if f.suffix.lower() in ingest.SUPPORTED))
        elif p.is_file():
            found.append(p)
        else:
            print(f"skip: {p} does not exist", file=sys.stderr)
    return found


def cmd_ingest(args) -> int:
    files = _files(args.paths)
    if not files:
        print("No PDF/TXT/MD files found.", file=sys.stderr)
        return 1
    db.startup_maintenance()
    failures = 0
    for path in files:
        try:
            with db.connect() as conn:
                r = ingest.ingest(conn, collection_id=args.collection, filename=path.name, data=path.read_bytes())
            print(f"{r['parse_status']:7} doc {r['document_id']:>5} v{r['version_no']}  {r['chunks']:>4} chunks  {path.name}"
                  + (f"  ({r['error']})" if r.get("error") else ""))
            failures += r["parse_status"] != "parsed"
        except (ingest.IngestError, embeddings.EmbeddingError) as exc:
            failures += 1
            print(f"error   {path.name}: {exc}", file=sys.stderr)
    print(f"{len(files) - failures}/{len(files)} files ingested.")
    return 0 if failures == 0 else 2


def cmd_reembed(_args) -> int:
    status = embeddings.rebuild_all()
    print(json.dumps(status, indent=2, default=str))
    return 0 if status["state"] == "done" else 1


def cmd_evaluate(args) -> int:
    with db.connect() as conn:
        result = evaluation.run(conn, args.strategies, args.top_k, "hnsw" if args.hnsw else "exact",
                                args.min_grade, not args.no_log)
    print(f"Top-{result['top_k']}, {result['vector_index']} vector index, relevant = grade >= {result['min_grade']}")
    print(f"{'strategy':10} {'cases':>5} {'recall':>8} {'mrr':>8} {'ndcg':>8} {'avg ms':>9}")
    for s in result["summary"]:
        fmt = lambda v: "—" if v is None else f"{v:.3f}"  # noqa: E731
        print(f"{s['strategy']:10} {s['cases']:>5} {fmt(s['recall']):>8} {fmt(s['mrr']):>8} {fmt(s['ndcg']):>8} {fmt(s['avg_latency_ms']):>9}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="DataSage corpus tools")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("ingest", help="ingest PDF/TXT/MD files or folders")
    p.add_argument("paths", nargs="+")
    p.add_argument("--collection", type=int, required=True)
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("reembed", help="re-embed every chunk with the configured embedding model")
    p.set_defaults(func=cmd_reembed)

    p = sub.add_parser("evaluate", help="Recall@k / MRR / nDCG for each strategy")
    p.add_argument("--top-k", type=int, default=5)
    p.add_argument("--strategies", nargs="+", default=["keyword", "vector", "hybrid"],
                   choices=["keyword", "vector", "hybrid"])
    p.add_argument("--min-grade", type=int, default=1)
    p.add_argument("--hnsw", action="store_true", help="use the HNSW index instead of exact vector search")
    p.add_argument("--no-log", action="store_true", help="do not store the runs in search_query/retrieval_run")
    p.set_defaults(func=cmd_evaluate)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
