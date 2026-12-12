"""Universal 'Point-and-Crawl' Multi-Platform Media Engine.

Combines the best open-source crawler engines into a single URL/platform router:
  1. Xiaohongshu (小红书) : xhs_crawler (XHS-Downloader fast-path + MediaCrawler Playwright XHR)
  2. BOOTH (booth.pm)     : booth_crawler (JSON API + search/shop) + gallery-dl fallback
  3. X / Twitter          : x_crawler (FxTwitter / Playwright) + gallery-dl / yt-dlp
  4. Bilibili / Douyin / Kuaishou : existing specialized crawlers + yt-dlp fallback
  5. 300+ Image Galleries : gallery-dl (Pixiv, Danbooru, Gelbooru, Instagram, Pinterest, Weibo, Fantia, Kemono, etc.)
  6. 1000+ Video Sites    : yt-dlp (YouTube, TikTok, Reels, Bilibili, X Video, etc.)
  7. Any Arbitrary URL    : GenericMediaSniffer (Playwright scroll + network image/video sniffer)

Every crawled file automatically passes through SHA256 deduplication and
programmatic MediaPipe PoseLandmarker framing classification (full_body / three_quarter / half_body).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import cv2
import numpy as np

from .booth_crawler import (
    crawl_booth_shop,
    download_booth_item,
    extract_booth_item_id,
    fetch_booth_item,
    is_booth_url,
    search_booth,
)
from .ecom_crawler import (
    EcomBrowserCrawler,
    detect_ecom_platform,
    normalize_ecom_platform,
)
from .framing_classifier import IMAGE_EXTS, VIDEO_EXTS, classify_media_file
from .xhs_crawler import (
    XhsBrowserCrawler,
    download_xhs_item,
    extract_xhs_user_id,
    fetch_xhs_note_http,
    is_xhs_url,
)

ALL_MEDIA_EXTS = IMAGE_EXTS | VIDEO_EXTS

GALLERY_DL_HOSTS = (
    "pixiv.net",
    "danbooru.donmai.us",
    "safebooru.org",
    "gelbooru.com",
    "yande.re",
    "konachan.com",
    "instagram.com",
    "pinterest.com",
    "pin.it",
    "weibo.com",
    "weibo.cn",
    "fantia.jp",
    "kemono.su",
    "kemono.cr",
    "reddit.com",
    "tumblr.com",
    "deviantart.com",
    "artstation.com",
    "patreon.com",
    "lofter.com",
)

VIDEO_FIRST_HOSTS = (
    "youtube.com",
    "youtu.be",
    "tiktok.com",
    "twitch.tv",
    "vimeo.com",
)


@dataclass
class CrawlRecord:
    file_path: str
    platform: str
    source_url: str
    sha256: str = ""
    framing_label: str = ""
    framing_subtag: str = ""
    framing_confidence: float = 0.0
    width: int = 0
    height: int = 0
    media_type: str = ""
    kept: bool = True
    organized_path: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def detect_platform(url: str) -> str:
    """Detect canonical platform name from any URL."""
    raw = (url or "").strip()
    if not raw:
        return "unknown"
    if is_booth_url(raw):
        return "booth"
    if is_xhs_url(raw):
        return "xhs"
    ecom = detect_ecom_platform(raw)
    if ecom:
        return ecom

    host = (urlsplit(raw).hostname or "").lower()
    if any(host == h or host.endswith("." + h) for h in ("x.com", "twitter.com", "fxtwitter.com", "vxtwitter.com")):
        return "x"
    if any(host == h or host.endswith("." + h) for h in ("bilibili.com", "b23.tv")):
        return "bilibili"
    if any(host == h or host.endswith("." + h) for h in ("douyin.com", "iesdouyin.com")):
        return "douyin"
    if any(host == h or host.endswith("." + h) for h in ("kuaishou.com", "chenzhongtech.com")):
        return "kuaishou"
    for h in GALLERY_DL_HOSTS:
        if host == h or host.endswith("." + h):
            return h.split(".")[0]
    for h in VIDEO_FIRST_HOSTS:
        if host == h or host.endswith("." + h):
            return h.split(".")[0]
    return "generic"


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _snapshot_media_files(root: Path) -> set[Path]:
    if not root.exists():
        return set()
    return {p.resolve() for p in root.rglob("*") if p.is_file() and p.suffix.lower() in ALL_MEDIA_EXTS}


class GalleryDLAdapter:
    """Wraps installed `gallery-dl` (300+ image/gallery sites) using the current Python venv."""

    def run(
        self,
        url: str,
        out_dir: Path,
        limit: int = 30,
        cookies_browser: str = "",
        cookies_file: str = "",
        timeout: int = 180,
    ) -> list[Path]:
        out_dir.mkdir(parents=True, exist_ok=True)
        before = _snapshot_media_files(out_dir)

        cmd = [
            sys.executable,
            "-m",
            "gallery_dl",
            "-D",
            str(out_dir),
            "--range",
            f"1-{max(1, limit)}",
            "--no-mtime",
        ]
        if cookies_file:
            cmd += ["--cookies", cookies_file]
        elif cookies_browser:
            cmd += ["--cookies-from-browser", cookies_browser]
        cmd.append(url)

        flags = 0x08000000 if os.name == "nt" else 0
        try:
            subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=flags)
        except Exception:
            pass

        after = _snapshot_media_files(out_dir)
        return sorted(after - before)


class YtDlpAdapter:
    """Wraps installed `yt-dlp` (1000+ video sites) using the current Python venv."""

    def run(
        self,
        url: str,
        out_dir: Path,
        limit: int = 10,
        cookies_browser: str = "",
        cookies_file: str = "",
        timeout: int = 240,
    ) -> list[Path]:
        out_dir.mkdir(parents=True, exist_ok=True)
        before = _snapshot_media_files(out_dir)

        cmd = [
            sys.executable,
            "-m",
            "yt_dlp",
            "-o",
            str(out_dir / "%(extractor)s_%(id)s.%(ext)s"),
            "-f",
            "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
            "--merge-output-format",
            "mp4",
            "--playlist-end",
            str(max(1, limit)),
            "--no-overwrites",
            "--no-warnings",
        ]
        if cookies_file:
            cmd += ["--cookies", cookies_file]
        elif cookies_browser:
            cmd += ["--cookies-from-browser", cookies_browser]
        cmd.append(url)

        flags = 0x08000000 if os.name == "nt" else 0
        try:
            subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=flags)
        except Exception:
            pass

        after = _snapshot_media_files(out_dir)
        return sorted(after - before)


class GenericMediaSniffer:
    """Playwright network-response media sniffer for arbitrary/unknown websites."""

    async def sniff(
        self,
        url: str,
        out_dir: Path,
        limit: int = 25,
        media: str = "all",
        min_image_px: int = 360,
        scroll_rounds: int = 5,
    ) -> list[Path]:
        from playwright.async_api import async_playwright

        out_dir.mkdir(parents=True, exist_ok=True)
        saved: list[Path] = []
        seen_hashes: set[str] = set()
        counter = 0

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
            ctx = await browser.new_context(viewport={"width": 1440, "height": 960})
            page = await ctx.new_page()

            async def _on_response(resp):
                nonlocal counter
                if len(saved) >= limit or resp.status != 200:
                    return
                ctype = (resp.headers.get("content-type") or "").lower()
                is_img = ctype.startswith("image/") and not any(x in ctype for x in ("svg", "icon", "gif"))
                is_vid = ctype.startswith("video/")
                if media == "image" and not is_img:
                    return
                if media == "video" and not is_vid:
                    return
                if not (is_img or is_vid):
                    return
                try:
                    body = await resp.body()
                except Exception:
                    return
                if is_img and len(body) < 18_000:
                    return
                if is_vid and len(body) < 60_000:
                    return
                digest = hashlib.sha256(body).hexdigest()
                if digest in seen_hashes:
                    return

                if is_img:
                    arr = np.frombuffer(body, dtype=np.uint8)
                    im = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                    if im is None or min(im.shape[:2]) < min_image_px:
                        return
                    ext = ".png" if "png" in ctype else (".webp" if "webp" in ctype else ".jpg")
                else:
                    ext = ".mp4"

                seen_hashes.add(digest)
                counter += 1
                dest = out_dir / f"sniff_{counter:03d}_{digest[:8]}{ext}"
                dest.write_bytes(body)
                saved.append(dest)

            page.on("response", _on_response)
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(3000)
                for _ in range(scroll_rounds):
                    if len(saved) >= limit:
                        break
                    await page.mouse.wheel(0, 1500)
                    await page.wait_for_timeout(1200)
            finally:
                await browser.close()

        return saved


class UniversalCrawler:
    """Unified multi-platform point-and-crawl orchestrator with auto-dedup & framing classification."""

    def __init__(self):
        self.gallery_dl = GalleryDLAdapter()
        self.yt_dlp = YtDlpAdapter()
        self.sniffer = GenericMediaSniffer()

    @staticmethod
    def metadata_engine(settings, *, check_url):
        """Use OmniCrawler's metadata-only route for quality-ranked acquisitions."""
        from .omnicrawler.engine import Engine
        return Engine(settings.model_copy(update={"metadata_only": True}), check_url=check_url)

    @staticmethod
    def metadata_candidates(page):
        from .quality_metadata import extract_posts
        return extract_posts(page, detect_platform(page.url))

    async def crawl_quality_theme(self, request, *, root, config, personas=None, should_continue=None):
        from .quality_pipeline import QualityPipeline
        return await QualityPipeline(self, root, config, personas, should_continue).run(request)

    def _postprocess(
        self,
        files: list[Path],
        platform: str,
        source_url: str,
        out_dir: Path,
        classify: bool = True,
        framing_filter: set[str] | None = None,
        organize: str = "none",
        keep_rejected: bool = False,
        sample_frames: int = 5,
    ) -> list[CrawlRecord]:
        records: list[CrawlRecord] = []
        seen_sha: set[str] = set()

        for f in files:
            if not f.is_file() or f.suffix.lower() not in ALL_MEDIA_EXTS:
                continue
            sha = _file_sha256(f)
            if sha in seen_sha:
                try:
                    f.unlink()
                except Exception:
                    pass
                continue
            seen_sha.add(sha)

            rec = CrawlRecord(
                file_path=str(f),
                platform=platform,
                source_url=source_url,
                sha256=sha,
                media_type="video" if f.suffix.lower() in VIDEO_EXTS else "image",
            )

            if classify or framing_filter:
                fr = classify_media_file(f, sample_frames=sample_frames)
                rec.framing_label = fr.label
                rec.framing_subtag = fr.subtag
                rec.framing_confidence = fr.confidence
                rec.width = fr.width
                rec.height = fr.height

                if framing_filter and fr.label not in framing_filter:
                    rec.kept = False
                    if keep_rejected:
                        rej_dir = out_dir / "_filtered_out" / fr.label
                        rej_dir.mkdir(parents=True, exist_ok=True)
                        dest = rej_dir / f.name
                        shutil.move(str(f), str(dest))
                        rec.file_path = str(dest)
                    else:
                        try:
                            f.unlink()
                        except Exception:
                            pass
                    records.append(rec)
                    continue

                if organize in ("copy", "move") and fr.label:
                    bucket_dir = out_dir / fr.label
                    bucket_dir.mkdir(parents=True, exist_ok=True)
                    dest = bucket_dir / f.name
                    if dest.resolve() != f.resolve():
                        if organize == "copy":
                            shutil.copy2(f, dest)
                        else:
                            shutil.move(str(f), str(dest))
                            rec.file_path = str(dest)
                    rec.organized_path = str(dest)

            records.append(rec)
        return records

    async def crawl_url(
        self,
        url: str,
        out_dir: Path,
        limit: int = 20,
        media: str = "all",
        cookies_browser: str = "",
        cookies_file: str = "",
        classify: bool = True,
        framing_filter: set[str] | None = None,
        organize: str = "none",
        keep_rejected: bool = False,
        headed: bool = False,
        model_only: bool = False,
    ) -> list[CrawlRecord]:
        out_dir.mkdir(parents=True, exist_ok=True)
        platform = detect_platform(url)
        raw_files: list[Path] = []
        effective_filter = set(framing_filter) if framing_filter else None

        if platform in ("taobao", "pdd", "jd", "1688", "douyin_mall"):
            raw_files = await EcomBrowserCrawler(headed=headed).crawl_item_url(url, out_dir=out_dir, limit=limit)
            if not effective_filter and model_only:
                effective_filter = {"full_body", "three_quarter", "half_body"}

        elif platform == "booth":
            iid = extract_booth_item_id(url)
            if iid:
                item = fetch_booth_item(iid)
                if item:
                    raw_files = download_booth_item(item, out_dir, max_images=limit)
            else:
                items = crawl_booth_shop(url, limit=limit)
                for it in items:
                    raw_files.extend(download_booth_item(it, out_dir, max_images=4))
                    if len(raw_files) >= limit:
                        break
            if not raw_files:
                raw_files = self.gallery_dl.run(url, out_dir, limit=limit, cookies_browser=cookies_browser, cookies_file=cookies_file)

        elif platform == "xhs":
            if extract_xhs_user_id(url) and "/explore/" not in url:
                items = await XhsBrowserCrawler().crawl_user_profile(url, limit=limit, media=media)
                for it in items:
                    raw_files.extend(download_xhs_item(it, out_dir))
            else:
                item = fetch_xhs_note_http(url)
                if not item or not (item.image_urls or item.video_url):
                    item = await XhsBrowserCrawler().fetch_note(url)
                if item:
                    raw_files = download_xhs_item(item, out_dir)

        elif platform == "x":
            # Try zero-login x_crawler first for tweet URLs, then gallery-dl / yt-dlp
            if "/status/" in url:
                try:
                    from .x_crawler import download_x_media, fetch_tweet_media

                    items = fetch_tweet_media(url, media_filter=media)  # type: ignore[arg-type]
                    for it in items[:limit]:
                        p = download_x_media(it, out_dir)
                        if p:
                            raw_files.append(p)
                except Exception:
                    pass
            if not raw_files:
                if media in ("all", "image"):
                    raw_files.extend(self.gallery_dl.run(url, out_dir, limit=limit, cookies_browser=cookies_browser, cookies_file=cookies_file))
                if media in ("all", "video") and not raw_files:
                    raw_files.extend(self.yt_dlp.run(url, out_dir, limit=limit, cookies_browser=cookies_browser, cookies_file=cookies_file))

        elif platform in ("bilibili", "youtube", "tiktok", "douyin", "kuaishou", "twitch", "vimeo"):
            raw_files = self.yt_dlp.run(url, out_dir, limit=limit, cookies_browser=cookies_browser, cookies_file=cookies_file)

        elif platform != "generic":
            if media in ("all", "image"):
                raw_files.extend(self.gallery_dl.run(url, out_dir, limit=limit, cookies_browser=cookies_browser, cookies_file=cookies_file))
            if media in ("all", "video") and not raw_files:
                raw_files.extend(self.yt_dlp.run(url, out_dir, limit=limit, cookies_browser=cookies_browser, cookies_file=cookies_file))

        else:
            # Generic unknown URL: try gallery-dl -> yt-dlp -> Playwright GenericMediaSniffer
            raw_files = self.gallery_dl.run(url, out_dir, limit=limit, cookies_browser=cookies_browser, cookies_file=cookies_file)
            if not raw_files and media in ("all", "video"):
                raw_files = self.yt_dlp.run(url, out_dir, limit=limit, cookies_browser=cookies_browser, cookies_file=cookies_file)
            if not raw_files:
                raw_files = await self.sniffer.sniff(url, out_dir, limit=limit, media=media)

        return self._postprocess(
            raw_files,
            platform=platform,
            source_url=url,
            out_dir=out_dir,
            classify=classify or bool(effective_filter),
            framing_filter=effective_filter,
            organize=organize,
            keep_rejected=keep_rejected,
        )

    async def search_platform(
        self,
        platform: str,
        query: str,
        out_dir: Path,
        limit: int = 15,
        media: str = "all",
        classify: bool = True,
        framing_filter: set[str] | None = None,
        organize: str = "none",
        keep_rejected: bool = False,
        headed: bool = False,
        model_only: bool = False,
    ) -> list[CrawlRecord]:
        out_dir.mkdir(parents=True, exist_ok=True)
        plat = platform.strip().lower()
        raw_files: list[Path] = []
        effective_filter = set(framing_filter) if framing_filter else None

        ecom_plat = normalize_ecom_platform(plat)
        if ecom_plat:
            plat = ecom_plat
            raw_files = await EcomBrowserCrawler(headed=headed).search_models(
                ecom_plat,
                query,
                out_dir=out_dir,
                limit=limit * 2 if (model_only or effective_filter) else limit,
            )
            if not effective_filter and model_only:
                effective_filter = {"full_body", "three_quarter", "half_body"}

        elif plat == "booth":
            items = search_booth(query, limit=limit)
            for it in items:
                raw_files.extend(download_booth_item(it, out_dir, max_images=4))
                if len(raw_files) >= limit * 2:
                    break

        elif plat in ("xhs", "xiaohongshu", "redbook"):
            items = await XhsBrowserCrawler().search_notes(query, limit=limit, media=media)
            for it in items:
                raw_files.extend(download_xhs_item(it, out_dir))

        elif plat in ("x", "twitter"):
            from .x_crawler import XBrowserCrawler, download_x_media

            items = await XBrowserCrawler().search(query, limit=limit, media_filter=media)  # type: ignore[arg-type]
            for it in items[:limit]:
                p = download_x_media(it, out_dir)
                if p:
                    raw_files.append(p)

        elif plat == "bilibili":
            from .bili_crawler import build_bili_session, download_bili_video, search_bili_videos

            sess = build_bili_session()
            posts = search_bili_videos(sess, query, pages=2)
            for post in posts[:limit]:
                dest = out_dir / f"bili_{post.post_id}.mp4"
                ok = download_bili_video(sess, post.post_id, dest)
                if ok and dest.exists():
                    raw_files.append(dest)
        else:
            raise ValueError(f"平台 '{platform}' 暂不支持关键词搜索，请改用 --url 直接传入页面链接")

        return self._postprocess(
            raw_files,
            platform=plat,
            source_url=f"{plat}://search?q={query}",
            out_dir=out_dir,
            classify=classify or bool(effective_filter),
            framing_filter=effective_filter,
            organize=organize,
            keep_rejected=keep_rejected,
        )
