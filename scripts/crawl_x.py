"""Standalone CLI for crawling X (Twitter) images & videos.

Examples:
  # Zero-login single or batch tweet URLs (images + videos)
  uv run python scripts/crawl_x.py --urls https://x.com/user/status/123456 --folder x_refs

  # Interactive browser login (opens real Chrome/Edge, saves encrypted session in DPAPI)
  uv run python scripts/crawl_x.py --login

  # Crawl @username media tab (images/videos) using saved X session
  uv run python scripts/crawl_x.py --user some_handle --media-type video --max 15 --folder x_dances

  # Crawl X keyword search media/videos using saved X session
  uv run python scripts/crawl_x.py --query "dance cover" --media-type video --max 10 --folder x_search
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.x_crawler import (
    DEFAULT_X_DIR,
    XBrowserSession,
    XMediaItem,
    download_x_media,
    fetch_tweet_media,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Crawl X (Twitter) images and videos.")
    parser.add_argument("--urls", nargs="*", default=[], help="Tweet URLs or numeric tweet IDs (zero-login)")
    parser.add_argument("--user", default="", help="X @username to crawl media tab (requires X login)")
    parser.add_argument("--query", default="", help="X keyword search query (requires X login)")
    parser.add_argument("--media-type", choices=["all", "image", "video"], default="all")
    parser.add_argument("--max", type=int, default=20, help="Max media items to collect")
    parser.add_argument("--folder", default="", help="Subfolder name under data/library/x_media/")
    parser.add_argument("--out-dir", default="", help="Explicit output directory override")
    parser.add_argument("--qc", action="store_true", help="Run CPU dance QC on downloaded videos")
    parser.add_argument("--dry-run", action="store_true", help="Only extract media metadata without downloading")
    parser.add_argument("--login", action="store_true", help="Open Chrome/Edge for manual X sign-in")
    parser.add_argument("--status", action="store_true", help="Check saved X session status")
    args = parser.parse_args()

    session = XBrowserSession()

    if args.status:
        print(json.dumps(session.status(), ensure_ascii=False, indent=2))
        return 0

    if args.login:
        result = asyncio.run(session.login())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("authenticated") else 1

    if not args.urls and not args.user and not args.query:
        parser.error("请至少提供 --urls、--user、--query、--login 或 --status 之一")

    items: list[XMediaItem] = []
    for raw_url in args.urls:
        try:
            found = fetch_tweet_media(raw_url, media_type=args.media_type)
            print(f"[x-crawl] {raw_url} -> 提取到 {len(found)} 个媒体", flush=True)
            items.extend(found)
        except Exception as exc:
            print(f"[x-crawl] {raw_url} 失败: {exc}", flush=True)

    if args.user:
        print(f"[x-crawl] 开始抓取 @{args.user.lstrip('@')} 媒体页 (media_type={args.media_type}, max={args.max})", flush=True)
        found = asyncio.run(session.crawl_user_media(args.user, media_type=args.media_type, limit=args.max))
        print(f"[x-crawl] @{args.user.lstrip('@')} 提取到 {len(found)} 个媒体", flush=True)
        items.extend(found)

    if args.query:
        print(f"[x-crawl] 开始抓取关键词「{args.query}」 (media_type={args.media_type}, max={args.max})", flush=True)
        found = asyncio.run(session.crawl_search(args.query, media_type=args.media_type, limit=args.max))
        print(f"[x-crawl] 关键词「{args.query}」提取到 {len(found)} 个媒体", flush=True)
        items.extend(found)

    items = items[: max(1, args.max)]

    if args.dry_run:
        print(json.dumps({"count": len(items), "items": [vars(x) for x in items]}, ensure_ascii=False, indent=2))
        return 0

    folder = args.folder
    if not folder:
        if args.user:
            folder = f"user_{args.user.lstrip('@')}"
        elif args.query:
            folder = f"search_{args.query[:24]}"
        else:
            folder = "tweets"

    summary = download_x_media(
        items,
        out_dir=Path(args.out_dir) if args.out_dir else None,
        folder=folder,
        dedup_root=DEFAULT_X_DIR,
        run_qc=args.qc,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
