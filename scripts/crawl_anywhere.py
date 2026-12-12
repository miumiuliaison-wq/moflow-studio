r"""Unified 'Point-and-Crawl' CLI across X, Xiaohongshu, BOOTH, Bilibili, Douyin, Pixiv/Booru, & Arbitrary URLs.

Automatically deduplicates and runs MediaPipe PoseLandmarker framing classification
(full_body / three_quarter / half_body) without manual review.

Examples:
  # Login once (QR / browser session)
  uv --directory d:\末流 run python scripts/crawl_anywhere.py --login xhs

  # Point-and-crawl any URL (BOOTH item/shop, X tweet/profile, XHS note/profile, Pixiv, Instagram, arbitrary URL)
  uv --directory d:\末流 run python scripts/crawl_anywhere.py --url "https://booth.pm/en/items/5401234" --classify

  # Search by platform + keyword and keep only full_body & three_quarter (7分)
  uv --directory d:\末流 run python scripts/crawl_anywhere.py --platform booth --query "VRChat avatar" --limit 10 --framing full_body,three_quarter --organize copy

  # Batch URLs from a text file (one URL per line, mixed platforms allowed)
  uv --directory d:\末流 run python scripts/crawl_anywhere.py --urls-file urls.txt --classify --organize copy
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ecom_crawler import EcomLoginRequired, login_ecom, normalize_ecom_platform
from backend.framing_classifier import LABEL_ZH
from backend.universal_crawler import CrawlRecord, UniversalCrawler
from backend.xhs_crawler import login_xhs


def _slug(text: str, max_len: int = 32) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", (text or "").strip()).strip("._")
    return s[:max_len] or "crawl"


async def _run(args: argparse.Namespace) -> int:
    if args.login:
        plat = args.login.strip().lower()
        if plat in ("xhs", "xiaohongshu", "redbook"):
            await login_xhs()
            return 0
        ecom_plat = normalize_ecom_platform(plat)
        if ecom_plat:
            await login_ecom(ecom_plat)
            return 0
        print(f"[INFO] 抖音/快手登录请使用 scripts/crawl_smart.py --login {plat}；X 登录请使用 scripts/crawl_x.py --login")
        return 0

    crawler = UniversalCrawler()
    framing_filter = {x.strip() for x in args.framing.split(",") if x.strip()} if args.framing else None

    if args.out:
        out_dir = Path(args.out).resolve()
    else:
        tag = _slug(args.query or args.platform or "url")
        out_dir = (ROOT / "data" / "library" / "crawled" / f"{tag}_{int(time.time())}").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    urls: list[str] = []
    if args.url:
        urls.extend(args.url)
    if args.urls_file:
        p = Path(args.urls_file)
        if not p.is_file():
            print(f"[ERROR] urls-file not found: {p}", file=sys.stderr)
            return 1
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                urls.append(line)

    all_records: list[CrawlRecord] = []
    t0 = time.time()

    try:
        if urls:
            for u in urls:
                print(f"[CRAWL URL] {u}")
                recs = await crawler.crawl_url(
                    url=u,
                    out_dir=out_dir,
                    limit=args.limit,
                    media=args.media,
                    cookies_browser=args.cookies_from_browser,
                    cookies_file=args.cookies,
                    classify=args.classify or bool(framing_filter) or args.model_only,
                    framing_filter=framing_filter,
                    organize=args.organize,
                    keep_rejected=args.keep_rejected,
                    headed=args.headed,
                    model_only=args.model_only,
                )
                all_records.extend(recs)
        elif args.platform and args.query:
            print(f"[SEARCH] platform={args.platform} query={args.query}")
            recs = await crawler.search_platform(
                platform=args.platform,
                query=args.query,
                out_dir=out_dir,
                limit=args.limit,
                media=args.media,
                classify=args.classify or bool(framing_filter) or args.model_only,
                framing_filter=framing_filter,
                organize=args.organize,
                keep_rejected=args.keep_rejected,
                headed=args.headed,
                model_only=args.model_only,
            )
            all_records.extend(recs)
        else:
            print("[ERROR] 请提供 --url、--urls-file 或 (--platform + --query)，或 --login <platform>", file=sys.stderr)
            return 1
    except EcomLoginRequired as exc:
        print(f"\n[LOGIN REQUIRED] {exc}", file=sys.stderr)
        return 2

    kept = [r for r in all_records if r.kept]
    rejected = [r for r in all_records if not r.kept]
    counts = Counter(r.framing_label or "unclassified" for r in kept)

    manifest = {
        "out_dir": str(out_dir),
        "elapsed_sec": round(time.time() - t0, 2),
        "total_downloaded": len(all_records),
        "kept": len(kept),
        "filtered_out": len(rejected),
        "framing_summary": {k: {"count": v, "zh": LABEL_ZH.get(k, k)} for k, v in counts.most_common()},
        "items": [r.to_dict() for r in all_records],
    }
    manifest_path = out_dir / "crawl_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== Crawl Complete ===")
    print(f"Output Dir : {out_dir}")
    print(f"Downloaded : {len(all_records)} | Kept: {len(kept)} | Filtered: {len(rejected)} | Time: {manifest['elapsed_sec']}s")
    for k, v in counts.most_common():
        print(f"  {k:15s} ({LABEL_ZH.get(k, k):12s}): {v}")
    print(f"Manifest   : {manifest_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Universal Point-and-Crawl Multi-Platform Media Crawler")
    parser.add_argument("--login", default="", help="Open browser to login once (xhs, taobao, pdd, jd, 1688)")
    parser.add_argument("--url", action="append", default=[], help="Target URL to crawl (repeatable)")
    parser.add_argument("--urls-file", default="", help="Text file with one URL per line")
    parser.add_argument("--platform", default="", help="Platform for keyword search (booth, xhs, x, bilibili, taobao, pdd, jd, 1688)")
    parser.add_argument("--query", default="", help="Keyword query for platform search")
    parser.add_argument("--media", choices=("all", "image", "video"), default="all", help="Media type filter")
    parser.add_argument("--limit", type=int, default=15, help="Max items/files to fetch per target")
    parser.add_argument("--cookies-from-browser", default="", help="Browser for gallery-dl/yt-dlp cookies (chrome, edge, firefox)")
    parser.add_argument("--cookies", default="", help="Path to Netscape cookies.txt")
    parser.add_argument("--classify", action="store_true", help="Run programmatic MediaPipe framing classifier")
    parser.add_argument("--framing", default="", help="Comma-separated framing filter (e.g. full_body,three_quarter,half_body)")
    parser.add_argument("--model-only", action="store_true", help="Keep only human model shots (full_body/three_quarter/half_body), auto-filtering flat-lay/size-chart/promo images")
    parser.add_argument("--headed", action="store_true", help="Show visible browser window during crawl")
    parser.add_argument("--organize", choices=("none", "copy", "move"), default="none", help="Organize kept files into framing folders")
    parser.add_argument("--keep-rejected", action="store_true", help="Move filtered-out files into _filtered_out/ instead of deleting")
    parser.add_argument("--out", default="", help="Output directory")
    args = parser.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
