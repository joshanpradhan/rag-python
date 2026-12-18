"""Operations CLI.

    python -m ragservice.cli migrate
    python -m ragservice.cli crawl [--sync] [--max-pages N]           # website -> data/web/*.md
    python -m ragservice.cli sync [--no-prune]                       # run from cron / CronJob
    python -m ragservice.cli create-key alice --groups employees      # prints the key once
    python -m ragservice.cli create-key admin --groups employees,hr --admin
    python -m ragservice.cli eval --min-hit-rate 0.8                  # quality gate for CI
"""
from __future__ import annotations

import argparse
import json
import sys
from statistics import mean

from ragservice.auth import ApiKeyAuth, Principal
from ragservice.settings import get_settings


def main() -> None:
    p = argparse.ArgumentParser(prog="ragservice")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    s = sub.add_parser("sync")
    s.add_argument("--no-prune", action="store_true")
    s = sub.add_parser("crawl", help="crawl the website in config/crawl.json into Markdown files")
    s.add_argument("--config", default=None)
    s.add_argument("--max-pages", type=int, default=None)
    s.add_argument("--sync", action="store_true", help="index the changes after crawling")
    s = sub.add_parser("create-key")
    s.add_argument("name")
    s.add_argument("--groups", default="employees")
    s.add_argument("--admin", action="store_true")
    s = sub.add_parser("eval")
    s.add_argument("--questions", default="eval/ablenet_questions.json")
    s.add_argument("--min-hit-rate", type=float, default=0.0)
    args = p.parse_args()
    settings = get_settings()

    if args.cmd == "create-key":
        key = ApiKeyAuth(settings.api_keys_file).create_key(
            args.name, [g.strip() for g in args.groups.split(",") if g.strip()], "admin" if args.admin else "user")
        print(f"API key for {args.name} (store it now, it is not shown again):\n{key}")
        return

    from ragservice.container import Container
    from ragservice.observability import setup_logging

    setup_logging(settings.log_level)
    if args.cmd == "crawl":
        from ragservice.crawler import CrawlConfig, Crawler

        print(json.dumps(Crawler(CrawlConfig.load(args.config or settings.crawl_config)).run(args.max_pages), indent=2))
        if not args.sync:
            return
        args.cmd, args.no_prune = "sync", False
    c = Container.build(settings)
    try:
        if args.cmd == "migrate":
            print("schema ready")
        elif args.cmd == "sync":
            print(json.dumps(c.ingestion.sync(settings.data_dir, prune=not args.no_prune), indent=2))
        elif args.cmd == "eval":
            sys.exit(run_eval(c, args.questions, args.min_hit_rate))
    finally:
        c.close()


def run_eval(c, path: str, min_hit_rate: float) -> int:
    """Retrieval quality gate: fail the build if hit rate drops below the threshold."""
    questions = json.loads(open(path, encoding="utf-8").read())
    admin = Principal("eval", (), "admin")
    hits, rr = [], []
    for q in questions:
        files = [h["file"] for h in c.qa.search(admin, q["question"], q.get("services"))]
        expected = q.get("expected_sources") or [q["expected_source"]]
        rank = next((i + 1 for i, f in enumerate(files) if f and any(f.endswith(e) for e in expected)), None)
        hits.append(rank is not None)
        rr.append(1 / rank if rank else 0.0)
        if rank is None:
            print(f"MISS  {q['question']}  (expected {expected}, got {files[:3]})")
    hit_rate, mrr = mean(hits), mean(rr)
    print(json.dumps({"questions": len(questions), "hit_rate": round(hit_rate, 3), "mrr": round(mrr, 3),
                      "min_hit_rate": min_hit_rate}))
    return 0 if hit_rate >= min_hit_rate else 1


if __name__ == "__main__":
    main()
