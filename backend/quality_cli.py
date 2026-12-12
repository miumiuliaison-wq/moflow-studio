"""Run a quality theme crawl or record measured publishing feedback."""
import argparse
import asyncio
import json
from pathlib import Path

from .quality_config import PublishFeedback, QualityConfig, QualityRequest, ROOT


def add_crawl_arguments(parser):
    parser.add_argument("--theme", required=True)
    parser.add_argument("--seed", required=True, action="append")
    parser.add_argument("--account-id", default="")
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--run-id")
    parser.add_argument("--resume-blocked", action="store_true")
    parser.add_argument("--confirm-reuse-rights", action="store_true")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--workspace", type=Path, default=ROOT)
    parser.add_argument("--account-db", type=Path)


def run_crawl(args):
    from .universal_crawler import UniversalCrawler

    settings = QualityConfig.load(args.config)
    request = QualityRequest(theme=args.theme, seeds=args.seed, account_id=args.account_id, limit=args.limit,
                             run_id=args.run_id, resume_blocked=args.resume_blocked,
                             confirm_reuse_rights=args.confirm_reuse_rights)
    personas = None
    if request.account_id:
        from .core import Store
        from .persona_store import Personas
        personas = Personas(Store(args.account_db))
    result = asyncio.run(UniversalCrawler().crawl_quality_theme(
        request, root=args.workspace, config=settings, personas=personas,
    ))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "completed" else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="action", required=True)
    crawl = subcommands.add_parser("crawl", help="启动或续跑高质量主题采集")
    add_crawl_arguments(crawl)
    feedback = subcommands.add_parser("feedback", help="写入已发布作品的实测指标")
    feedback.add_argument("payload", type=Path)
    feedback.add_argument("--workspace", type=Path, default=ROOT)
    args = parser.parse_args()
    if args.action == "crawl":
        raise SystemExit(run_crawl(args))
    from .quality_feedback import save_feedback

    data = PublishFeedback.model_validate_json(args.payload.read_text(encoding="utf-8-sig"))
    print(json.dumps({"saved": save_feedback(args.workspace / "data" / "quality_crawl", data)}))


if __name__ == "__main__":
    main()
