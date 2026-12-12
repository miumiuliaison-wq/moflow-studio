"""Kuaishou compliant logged-in browser crawler (Videos + Atlas Carousels + Captions + Viral Score).

Uses the same architecture as backend/platform.py (Douyin):
- Persistent Chrome profile under profiles/kuaishou_<account> where the user logs in once
  in a visible window.
- Passively observes Kuaishou Web GraphQL responses (`visionSearchPhoto` / `brilliantTypeData`)
  while browsing search results; never bypasses CAPTCHAs or verification walls (raises
  LoginRequired so the user can complete login/verification in the visible browser).
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .core import ROOT, LoginRequired
from .viral_ranker import CrawledPost, extract_hashtags, rank_candidates, score_post


def _walk_dicts(obj: Any, limit: int = 30000):
    stack = [obj]
    seen = 0
    while stack and seen < limit:
        cur = stack.pop()
        seen += 1
        if isinstance(cur, dict):
            yield cur
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            stack.extend(cur)


def _extract_atlas_urls(photo: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    atlas = photo.get("atlas") or (photo.get("ext_params") or {}).get("atlas") or {}
    if not isinstance(atlas, dict):
        return urls
    cdn_list = atlas.get("cdn") or []
    cdn_host = ""
    if isinstance(cdn_list, list) and cdn_list:
        first = cdn_list[0]
        cdn_host = str(first.get("cdn") if isinstance(first, dict) else first or "").strip()
    raw_list = atlas.get("list") or []
    for item in raw_list:
        if isinstance(item, dict):
            u = str(item.get("url") or item.get("path") or "").strip()
        else:
            u = str(item or "").strip()
        if not u:
            continue
        if u.startswith("//"):
            u = "https:" + u
        elif not u.startswith("http") and cdn_host:
            prefix = cdn_host if cdn_host.startswith("http") else f"https://{cdn_host}"
            u = f"{prefix.rstrip('/')}/{u.lstrip('/')}"
        if u.startswith("http"):
            urls.append(u)
    return list(dict.fromkeys(urls))


def _extract_video_urls(photo: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    for key in ("photoUrl", "photoH265Url"):
        u = str(photo.get(key) or "").strip()
        if u.startswith("http"):
            urls.append(u)
    manifest = photo.get("manifest") or {}
    if isinstance(manifest, dict):
        for aset in manifest.get("adaptationSet") or []:
            reps = sorted(
                aset.get("representation") or [],
                key=lambda x: int(x.get("avgBitrate") or x.get("maxBitrate") or 0),
                reverse=True,
            )
            for rep in reps:
                u = str(rep.get("url") or "").strip()
                if u.startswith("http"):
                    urls.append(u)
    return list(dict.fromkeys(urls))


def normalize_kuaishou_graphql(payload: Any) -> list[CrawledPost]:
    """Parse Kuaishou GraphQL search/feed JSON into scored CrawledPost objects."""
    by_id: dict[str, CrawledPost] = {}
    for node in _walk_dicts(payload):
        photo = node.get("photo")
        if not isinstance(photo, dict):
            continue
        pid = str(photo.get("id") or "").strip()
        if not pid:
            continue
        author = node.get("author") or {}
        caption = str(photo.get("originCaption") or photo.get("caption") or "").strip()
        atlas_urls = _extract_atlas_urls(photo)
        vid_urls = _extract_video_urls(photo)
        if not atlas_urls and not vid_urls:
            continue
        media_type = "carousel" if atlas_urls else "video"
        raw_dur = float(photo.get("duration") or 0)
        duration = round(raw_dur / 1000.0, 2) if raw_dur > 300 else round(raw_dur, 2)
        stats = {
            "likeCount": _safe_int(photo.get("likeCount")),
            "realLikeCount": _safe_int(photo.get("realLikeCount") or photo.get("likeCount")),
            "viewCount": _safe_int(photo.get("viewCount")),
            "commentCount": _safe_int(photo.get("commentCount")),
            "shareCount": _safe_int(photo.get("shareCount")),
        }
        ts = _safe_int(photo.get("timestamp"))
        if ts > 1e12:
            ts //= 1000
        cover = str(photo.get("coverUrl") or (atlas_urls[0] if atlas_urls else "")).strip()
        post = CrawledPost(
            platform="kuaishou",
            post_id=pid,
            media_type=media_type,
            title=caption[:160] or f"kuaishou_{pid}",
            caption_full=caption,
            hashtags=extract_hashtags(caption),
            author=str(author.get("name") or ""),
            author_id=str(author.get("id") or ""),
            source_url=f"https://www.kuaishou.com/short-video/{pid}",
            cover_url=cover,
            video_urls=vid_urls,
            image_urls=atlas_urls,
            duration=duration,
            width=_safe_int(photo.get("width")),
            height=_safe_int(photo.get("height")),
            published_ts=ts,
            stats=stats,
        )
        score_post(post)
        by_id[pid] = post
    return list(by_id.values())


def _safe_int(val: Any) -> int:
    from .viral_ranker import _to_int
    return _to_int(val)


class KuaishouBrowserCrawler:
    """Persistent Chrome session crawler for Kuaishou search (videos + atlas + captions)."""

    def __init__(self, profiles_root: Path | None = None):
        self.profiles_root = profiles_root or (ROOT / "profiles")
        self._pw = None
        self._contexts: dict[str, tuple[Any, bool]] = {}

    async def _context(self, account: str = "default", *, visible: bool = False):
        from patchright.async_api import async_playwright
        if self._pw is None:
            self._pw = await async_playwright().start()
        existing = self._contexts.get(account)
        if existing and visible and not existing[1]:
            await existing[0].close()
            self._contexts.pop(account, None)
            existing = None
        if existing:
            return existing[0]
        pdir = self.profiles_root / f"kuaishou_{account}"
        pdir.mkdir(parents=True, exist_ok=True)
        args = [] if visible else ["--start-minimized"]
        ctx = await self._pw.chromium.launch_persistent_context(
            str(pdir),
            channel="chrome",
            headless=False,
            no_viewport=True,
            accept_downloads=False,
            args=args,
        )
        self._contexts[account] = (ctx, visible)
        ctx.on("close", lambda *_: self._contexts.pop(account, None))
        return ctx

    async def open_login(self, account: str = "default") -> dict[str, Any]:
        """Open a visible Chrome window to kuaishou.com so the user can sign in once."""
        ctx = await self._context(account, visible=True)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://www.kuaishou.com/", wait_until="domcontentloaded", timeout=30000)
        await page.bring_to_front()
        return {"opened": True, "platform": "kuaishou", "account": account}

    async def search(
        self,
        keyword: str,
        *,
        account: str = "default",
        media_type: str = "all",
        count: int = 25,
        scroll_rounds: int = 4,
    ) -> list[CrawledPost]:
        """Search Kuaishou via the user's logged-in browser and passively collect GraphQL feeds."""
        ctx = await self._context(account, visible=False)
        page = await ctx.new_page()
        captured: list[CrawledPost] = []

        async def on_response(response):
            try:
                if response.status != 200:
                    return
                if "graphql" not in response.url and "search" not in response.url:
                    return
                if "json" not in (response.headers.get("content-type") or "").lower():
                    return
                data = await response.json()
                items = normalize_kuaishou_graphql(data)
                if items:
                    captured.extend(items)
            except Exception:
                pass

        page.on("response", on_response)
        try:
            url = f"https://www.kuaishou.com/search/video?searchKey={quote(keyword)}"
            await page.goto(url, wait_until="domcontentloaded", timeout=35000)
            await page.wait_for_timeout(2500)

            for _ in range(max(1, scroll_rounds)):
                body_text = (await page.locator("body").inner_text())[:8000]
                if any(k in body_text for k in ("安全验证", "拖动滑块", "请完成验证", "滑动拼图")):
                    raise LoginRequired("快手触发安全验证，请在可见 Chrome 窗口完成验证后重试")
                if not captured and any(k in body_text for k in ("扫码登录", "立即登录", "登录后查看更多")):
                    raise LoginRequired("快手需要登录账号，请先执行快手扫码登录")
                if len(captured) >= count * 2:
                    break
                await page.mouse.wheel(0, 1600)
                await page.wait_for_timeout(1400)
        finally:
            await page.close()

        ranked = rank_candidates(
            captured,
            media_type=media_type if media_type in {"video", "carousel"} else "all",
        )
        return ranked[:count]

    async def close(self) -> None:
        for ctx, _ in list(self._contexts.values()):
            try:
                await ctx.close()
            except Exception:
                pass
        self._contexts.clear()
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                pass
            self._pw = None
