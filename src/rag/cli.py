"""Command line interface.

    python -m rag.cli ingest
    python -m rag.cli search "How many sick days?" --retriever hybrid
    python -m rag.cli ask "How many sick days?" --mode crag
    python -m rag.cli chat
    python -m rag.cli compare-chunking
    python -m rag.cli compare-retrievers
    python -m rag.cli eval --retriever rerank --answers
"""
from __future__ import annotations

import argparse
import json

from rag.chunking import compare_splitters
from rag.loaders import load_path
from rag.pipeline import MODES, RagApp
from rag.retrievers import RETRIEVERS


def _table(rows: list[dict]) -> None:
    if not rows:
        return
    cols = list(rows[0])
    widths = {c: max(len(c), *(len(str(r.get(c, ""))) for r in rows)) for c in cols}
    print("  ".join(c.ljust(widths[c]) for c in cols))
    print("  ".join("-" * widths[c] for c in cols))
    for r in rows:
        print("  ".join(str(r.get(c, "")).ljust(widths[c]) for c in cols))


def _print_answer(result: dict) -> None:
    print(f"\n{result['answer']}\n")
    for s in result.get("sources", []):
        page = f", page {int(s['page']) + 1}" if s.get("page") is not None else ""
        print(f"  [{s['n']}] {s['source']}{page}")
    print(f"\n({result['mode']} / {result['retriever']}, {result['seconds']}s)")


def main() -> None:
    p = argparse.ArgumentParser(prog="rag")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("ingest", help="load, chunk, embed and store documents")
    s.add_argument("--path")
    s.add_argument("--url")
    s.add_argument("--splitter")

    s = sub.add_parser("search", help="retrieval only, no LLM answer")
    s.add_argument("query")
    s.add_argument("--retriever", choices=RETRIEVERS)

    s = sub.add_parser("ask", help="retrieve + generate an answer")
    s.add_argument("question")
    s.add_argument("--retriever", choices=RETRIEVERS)
    s.add_argument("--mode", choices=MODES, default="simple")

    s = sub.add_parser("chat", help="interactive chat with follow-up questions")
    s.add_argument("--retriever", choices=RETRIEVERS)
    s.add_argument("--mode", choices=MODES, default="simple")

    sub.add_parser("compare-chunking", help="run every splitter on the data folder")

    s = sub.add_parser("compare-retrievers", help="hit rate / MRR for several retrievers")
    s.add_argument("--retrievers", nargs="+", default=["similarity", "mmr", "bm25", "hybrid"])

    s = sub.add_parser("eval", help="evaluate one configuration and save it to the scorecard")
    s.add_argument("--retriever", choices=RETRIEVERS)
    s.add_argument("--mode", choices=MODES, default="simple")
    s.add_argument("--answers", action="store_true", help="also judge answers with the LLM")
    s.add_argument("--ragas", action="store_true", help="also run RAGAS metrics (pip install ragas)")

    args = p.parse_args()
    app = RagApp()

    if args.cmd == "ingest":
        print(json.dumps(app.ingest(args.path, args.url, args.splitter), indent=2))
    elif args.cmd == "search":
        for i, d in enumerate(app.search(args.query, args.retriever), start=1):
            print(f"[{i}] {d.metadata.get('file_name')}  #{d.metadata.get('chunk_index')}\n    {d.page_content[:200]!r}")
    elif args.cmd == "ask":
        _print_answer(app.ask(args.question, args.retriever, args.mode))
    elif args.cmd == "chat":
        history: list[dict] = []
        print("Ask questions (empty line to quit).")
        while (q := input("\nyou> ").strip()):
            result = app.ask(q, args.retriever, args.mode, history)
            _print_answer(result)
            history += [{"role": "user", "content": q}, {"role": "assistant", "content": result["answer"]}]
    elif args.cmd == "compare-chunking":
        _table(compare_splitters(load_path(app.s.data_dir), app.s.chunk_size, app.s.chunk_overlap, app.embeddings))
    elif args.cmd == "compare-retrievers":
        from rag.evaluate import evaluate_retrieval, load_questions, save_scorecard

        questions = load_questions()
        rows = [evaluate_retrieval(app, kind, questions) for kind in args.retrievers]
        for r in rows:
            save_scorecard(r)
        _table(rows)
    elif args.cmd == "eval":
        from rag.evaluate import evaluate_answers, evaluate_ragas, evaluate_retrieval, load_questions, save_scorecard

        questions = load_questions()
        kind = args.retriever or app.s.retriever
        row = evaluate_retrieval(app, kind, questions)
        if args.answers:
            row.update({k: v for k, v in evaluate_answers(app, kind, args.mode, questions).items() if k != "details"})
        if args.ragas:
            row.update(evaluate_ragas(app, kind, args.mode, questions))
        save_scorecard(row)
        _table([row])


if __name__ == "__main__":
    main()
