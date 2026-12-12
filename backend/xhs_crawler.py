"""Xiaohongshu (小红书 / RedNote) Image & Video Crawler.

Combines strengths of:
  - JoeanAmier/XHS-Downloader: lightweight direct note URL parsing (`xiaohongshu.com/explore/<id>`,
    `xhslink.com/...`), `window.__INITIAL_STATE__` extraction, watermark-free image/video URLs.
  - NanmiCoder/MediaCrawler: Playwright persistent browser context (`data/profiles/xhs`) +
    XHR/Fetch JSON interception (`/api/sns/web/v1/search/notes`, `/api/sns/web/v1/user_posted`,
    `/api/sns/web/v1/feed`) without brittle JS signature reverse-engineering.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
XHS_PROFILE_DIR = REPO_ROOT / "data" / "profiles" / "xhs"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
)

XHS_NOTE_RE = re.compile(
    r"xiaohongshu\.com/(?:explore|discovery/item|user/profile/[^/]+)/([0-9a-fA-F]{20,32})",
    re.IGNORECASE,
)
XHS_USER_RE = re.compile(r"xiaohongshu\.com/user/profile/([0-9a-fA-F]{20,32})", re.IGNORECASE)
XHS_SHORT_RE = re.compile(r"https?://xhslink\.com/[A-Za-z0-9/_-]+", re.IGNORECASE)


@dataclass
class XhsMediaItem:
    note_id: str
    title: str = ""
    desc: str = ""
    author: str = ""
    author_id: str = ""
    media_type: str = "image"  # "image" | "video"
    image_urls: list[str] = field(default_factory=list)
    video_url: str = ""
    tags: list[str] = field(default_factory=list)
    likes: int = 0
    collects: int = 0
    comments: int = 0
    shares: int = 0
    note_url: str = ""
    xsec_token: str = ""

    @property
    def viral_score(self) -> float:
        return self.shares * 6.0 + self.collects * 4.0 + self.comments * 3.0 + self.likes * 1.0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["viral_score"] = self.viral_score
        return d


def _parse_cn_count(val: Any) -> int:
    if isinstance(val, (int, float)):
        return int(val)
    s = str(val or "").strip().replace(",", "").replace("+", "")
    if not s:
        return 0
    try:
        if s.endswith("万") or s.endswith("w") or s.endswith("W"):
            return int(float(s[:-1]) * 10000)
        if s.endswith("千") or s.endswith("k") or s.endswith("K"):
            return int(float(s[:-1]) * 1000)
        return int(float(s))
    except Exception:
        return 0


def is_xhs_url(url: str) -> bool:
    u = (url or "").lower()
    return "xiaohongshu.com" in u or "xhslink.com" in u


def extract_xhs_note_id(url: str) -> str:
    m = XHS_NOTE_RE.search(url or "")
    return m.group(1) if m else ""


def extract_xhs_user_id(url: str) -> str:
    m = XHS_USER_RE.search(url or "")
    return m.group(1) if m else ""


def resolve_xhs_short_url(url: str, timeout: float = 15.0) -> str:
    m = XHS_SHORT_RE.search(url or "")
    target = m.group(0) if m else url.strip()
    if "xhslink.com" not in target.lower():
        return target
    with httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as c:
        r = c.get(target)
        return str(r.url)


def _extract_initial_state(html: str) -> dict[str, Any]:
    m = re.search(r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\})\s*</script>", html, re.DOTALL)
    if not m:
        return {}
    raw = re.sub(r"\bundefined\b", "null", m.group(1))
    try:
        return json.loads(raw)
    except Exception:
        return {}


def parse_note_dict(note: dict[str, Any], note_url: str = "", xsec_token: str = "") -> XhsMediaItem | None:
    """Normalize a Xiaohongshu note object (from __INITIAL_STATE__ or /api/sns/web/v1/feed)."""
    if not isinstance(note, dict):
        return None
    note_id = str(note.get("noteId") or note.get("id") or note.get("note_id") or "").strip()
    if not note_id:
        return None

    user = note.get("user") if isinstance(note.get("user"), dict) else {}
    interact = note.get("interactInfo") if isinstance(note.get("interactInfo"), dict) else (
        note.get("interact_info") if isinstance(note.get("interact_info"), dict) else {}
    )

    image_urls: list[str] = []
    for img in note.get("imageList") or note.get("image_list") or []:
        if not isinstance(img, dict):
            continue
        url = ""
        info_list = img.get("infoList") or img.get("info_list") or []
        if info_list and isinstance(info_list, list):
            # Prefer highest-resolution / WB_DFT variant
            for info in reversed(info_list):
                if isinstance(info, dict) and info.get("url"):
                    url = str(info["url"])
                    break
        if not url:
            url = str(img.get("urlDefault") or img.get("url_default") or img.get("url") or "")
        if not url and img.get("traceId"):
            url = f"https://sns-webpic-qc.xhscdn.com/{img['traceId']}?imageView2/2/w/0/format/jpg"
        if url:
            if url.startswith("http://"):
                url = "https://" + url[7:]
            if url not in image_urls:
                image_urls.append(url)

    video_url = ""
    video = note.get("video") if isinstance(note.get("video"), dict) else {}
    if video:
        consumer = video.get("consumer") if isinstance(video.get("consumer"), dict) else {}
        origin_key = consumer.get("originVideoKey") or consumer.get("origin_video_key") or ""
        if origin_key:
            video_url = f"https://sns-video-bd.xhscdn.com/{origin_key.lstrip('/')}"
        if not video_url:
            streams = (video.get("media") or {}).get("stream") or {}
            for codec in ("h264", "h265", "av1"):
                arr = streams.get(codec) or []
                if isinstance(arr, list) and arr:
                    cand = arr[0].get("masterUrl") or arr[0].get("master_url") or ""
                    if cand:
                        video_url = str(cand)
                        break

    tags: list[str] = []
    for t in note.get("tagList") or note.get("tag_list") or []:
        if isinstance(t, dict) and t.get("name"):
            tags.append(str(t["name"]))

    media_type = "video" if video_url or str(note.get("type", "")).lower() == "video" else "image"
    canonical = note_url or f"https://www.xiaohongshu.com/explore/{note_id}"
    if xsec_token and "xsec_token=" not in canonical:
        sep = "&" if "?" in canonical else "?"
        canonical = f"{canonical}{sep}xsec_token={xsec_token}&xsec_source=pc_search"

    return XhsMediaItem(
        note_id=note_id,
        title=str(note.get("title") or "").strip(),
        desc=str(note.get("desc") or "").strip(),
        author=str(user.get("nickname") or user.get("nick_name") or "").strip(),
        author_id=str(user.get("userId") or user.get("user_id") or "").strip(),
        media_type=media_type,
        image_urls=image_urls,
        video_url=video_url,
        tags=tags,
        likes=_parse_cn_count(interact.get("likedCount") or interact.get("liked_count")),
        collects=_parse_cn_count(interact.get("collectedCount") or interact.get("collected_count")),
        comments=_parse_cn_count(interact.get("commentCount") or interact.get("comment_count")),
        shares=_parse_cn_count(interact.get("shareCount") or interact.get("share_count")),
        note_url=canonical,
        xsec_token=xsec_token,
    )


def fetch_xhs_note_http(url: str, cookie: str = "", timeout: float = 20.0) -> XhsMediaItem | None:
    """Fast-path XHS-Downloader style HTML __INITIAL_STATE__ extraction without launching a browser."""
    resolved = resolve_xhs_short_url(url, timeout=timeout)
    headers = {
        "User-Agent": USER_AGENT,
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://www.xiaohongshu.com/",
    }
    if cookie:
        headers["Cookie"] = cookie
    with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as c:
        r = c.get(resolved)
        if r.status_code != 200:
            return None
        state = _extract_initial_state(r.text)
    note_map = (state.get("note") or {}).get("noteDetailMap") or {}
    note_id = extract_xhs_note_id(resolved)
    entry = note_map.get(note_id) if note_id else (next(iter(note_map.values()), None) if note_map else None)
    if isinstance(entry, dict) and isinstance(entry.get("note"), dict):
        return parse_note_dict(entry["note"], note_url=resolved)
    return None


def _launch_persistent_kwargs(profile_dir: Path, headless: bool) -> dict[str, Any]:
    import os

    profile_dir.mkdir(parents=True, exist_ok=True)
    kw: dict[str, Any] = {
        "user_data_dir": str(profile_dir),
        "headless": headless,
        "viewport": {"width": 1360, "height": 900},
        "locale": "zh-CN",
        "args": ["--disable-blink-features=AutomationControlled"],
    }
    if any(
        Path(p).is_file()
        for p in (
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        )
    ):
        kw["channel"] = "chrome"
    elif any(
        Path(p).is_file()
        for p in (
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        )
    ):
        kw["channel"] = "msedge"
    return kw


async def login_xhs(profile_dir: Path = XHS_PROFILE_DIR, wait_sec: int = 180) -> bool:
    """Open visible Chromium so the user can scan QR to log into Xiaohongshu once."""
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(**_launch_persistent_kwargs(profile_dir, headless=False))
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://www.xiaohongshu.com/explore", wait_until="domcontentloaded")
        print("[XHS] 请在弹出的浏览器窗口中扫码登录小红书，登录成功后直接关闭浏览器窗口即可保存登录态。")
        try:
            await page.wait_for_event("close", timeout=wait_sec * 1000)
        except Exception:
            pass
        try:
            await ctx.close()
        except Exception:
            pass
    return True


class XhsBrowserCrawler:
    """MediaCrawler-style Playwright persistent context + XHR JSON interceptor for Xiaohongshu."""

    def __init__(self, profile_dir: Path = XHS_PROFILE_DIR, headless: bool = True):
        self.profile_dir = Path(profile_dir)
        self.headless = headless

    async def fetch_note(self, url: str) -> XhsMediaItem | None:
        from playwright.async_api import async_playwright

        resolved = resolve_xhs_short_url(url)
        captured: list[dict[str, Any]] = []

        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(**_launch_persistent_kwargs(self.profile_dir, self.headless))
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()

            async def _on_resp(resp):
                if "/api/sns/web/v1/feed" in resp.url and resp.status == 200:
                    try:
                        data = await resp.json()
                        items = (data.get("data") or {}).get("items") or []
                        for it in items:
                            if isinstance(it, dict) and isinstance(it.get("note_card"), dict):
                                captured.append(it["note_card"])
                    except Exception:
                        pass

            page.on("response", _on_resp)
            try:
                await page.goto(resolved, wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(3000)
                if captured:
                    return parse_note_dict(captured[0], note_url=resolved)
                html = await page.content()
                state = _extract_initial_state(html)
                note_map = (state.get("note") or {}).get("noteDetailMap") or {}
                nid = extract_xhs_note_id(resolved)
                entry = note_map.get(nid) if nid else (next(iter(note_map.values()), None) if note_map else None)
                if isinstance(entry, dict) and isinstance(entry.get("note"), dict):
                    return parse_note_dict(entry["note"], note_url=resolved)
            finally:
                await ctx.close()
        return None

    async def search_notes(self, query: str, limit: int = 20, media: str = "all") -> list[XhsMediaItem]:
        """Search Xiaohongshu notes via Playwright XHR interception, then resolve media URLs."""
        from playwright.async_api import async_playwright

        stubs: list[tuple[str, str, dict[str, Any]]] = []
        seen: set[str] = set()

        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(**_launch_persistent_kwargs(self.profile_dir, self.headless))
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()

            async def _on_resp(resp):
                if "/api/sns/web/v1/search/notes" in resp.url and resp.status == 200:
                    try:
                        data = await resp.json()
                        for it in (data.get("data") or {}).get("items") or []:
                            nid = str(it.get("id") or "").strip()
                            if not nid or nid in seen:
                                continue
                            card = it.get("note_card") or {}
                            if not isinstance(card, dict):
                                continue
                            ntype = str(card.get("type") or "normal").lower()
                            if media == "video" and ntype != "video":
                                continue
                            if media == "image" and ntype == "video":
                                continue
                            seen.add(nid)
                            stubs.append((nid, str(it.get("xsec_token") or ""), card))
                    except Exception:
                        pass

            page.on("response", _on_resp)
            try:
                search_url = f"https://www.xiaohongshu.com/search_result?keyword={quote(query)}&source=web_search_result_notes"
                await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(3500)
                for _ in range(8):
                    if len(stubs) >= limit * 2:
                        break
                    await page.mouse.wheel(0, 1400)
                    await page.wait_for_timeout(1500)

                results: list[XhsMediaItem] = []
                for nid, xsec, card in stubs[: limit * 2]:
                    if len(results) >= limit:
                        break
                    note_url = f"https://www.xiaohongshu.com/explore/{nid}"
                    if xsec:
                        note_url += f"?xsec_token={xsec}&xsec_source=pc_search"
                    try:
                        await page.goto(note_url, wait_until="domcontentloaded", timeout=20000)
                        await page.wait_for_timeout(1800)
                        state = _extract_initial_state(await page.content())
                        entry = ((state.get("note") or {}).get("noteDetailMap") or {}).get(nid)
                        if isinstance(entry, dict) and isinstance(entry.get("note"), dict):
                            item = parse_note_dict(entry["note"], note_url=note_url, xsec_token=xsec)
                            if item and (item.image_urls or item.video_url):
                                results.append(item)
                    except Exception:
                        continue
            finally:
                await ctx.close()

        results.sort(key=lambda x: x.viral_score, reverse=True)
        return results[:limit]

    async def crawl_user_profile(self, profile_url: str, limit: int = 30, media: str = "all") -> list[XhsMediaItem]:
        """Crawl notes from a Xiaohongshu creator profile via XHR interception."""
        from playwright.async_api import async_playwright

        stubs: list[tuple[str, str]] = []
        seen: set[str] = set()

        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(**_launch_persistent_kwargs(self.profile_dir, self.headless))
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()

            async def _on_resp(resp):
                if "/api/sns/web/v1/user_posted" in resp.url and resp.status == 200:
                    try:
                        data = await resp.json()
                        for it in (data.get("data") or {}).get("notes") or []:
                            nid = str(it.get("note_id") or "").strip()
                            if not nid or nid in seen:
                                continue
                            ntype = str(it.get("type") or "normal").lower()
                            if media == "video" and ntype != "video":
                                continue
                            if media == "image" and ntype == "video":
                                continue
                            seen.add(nid)
                            stubs.append((nid, str(it.get("xsec_token") or "")))
                    except Exception:
                        pass

            page.on("response", _on_resp)
            try:
                await page.goto(profile_url, wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(3000)
                for _ in range(10):
                    if len(stubs) >= limit:
                        break
                    await page.mouse.wheel(0, 1600)
                    await page.wait_for_timeout(1400)

                results: list[XhsMediaItem] = []
                for nid, xsec in stubs[:limit]:
                    note_url = f"https://www.xiaohongshu.com/explore/{nid}"
                    if xsec:
                        note_url += f"?xsec_token={xsec}&xsec_source=pc_user"
                    try:
                        await page.goto(note_url, wait_until="domcontentloaded", timeout=20000)
                        await page.wait_for_timeout(1600)
                        state = _extract_initial_state(await page.content())
                        entry = ((state.get("note") or {}).get("noteDetailMap") or {}).get(nid)
                        if isinstance(entry, dict) and isinstance(entry.get("note"), dict):
                            item = parse_note_dict(entry["note"], note_url=note_url, xsec_token=xsec)
                            if item and (item.image_urls or item.video_url):
                                results.append(item)
                    except Exception:
                        continue
            finally:
                await ctx.close()

        return results


def download_xhs_item(item: XhsMediaItem, out_dir: Path, max_images: int = 12, timeout: float = 45.0) -> list[Path]:
    """Download original watermark-free images or video for a normalized XhsMediaItem."""
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    headers = {"User-Agent": USER_AGENT, "Referer": "https://www.xiaohongshu.com/"}

    with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as c:
        if item.video_url:
            dest = out_dir / f"xhs_{item.note_id}.mp4"
            if not dest.exists():
                for attempt in range(3):
                    try:
                        r = c.get(item.video_url)
                        if r.status_code == 200 and len(r.content) > 20_000:
                            dest.write_bytes(r.content)
                            saved.append(dest)
                            break
                    except Exception:
                        if attempt < 2:
                            import time as _t
                            _t.sleep(0.8 * (attempt + 1))
            else:
                saved.append(dest)
        for idx, img_url in enumerate(item.image_urls[:max_images], 1):
            ext = ".png" if ".png" in urlsplit(img_url).path.lower() else ".jpg"
            dest = out_dir / f"xhs_{item.note_id}_{idx:02d}{ext}"
            if not dest.exists():
                for attempt in range(3):
                    try:
                        r = c.get(img_url)
                        if r.status_code == 200 and len(r.content) > 8_000:
                            dest.write_bytes(r.content)
                            saved.append(dest)
                            break
                    except Exception:
                        if attempt < 2:
                            import time as _t
                            _t.sleep(0.8 * (attempt + 1))
            else:
                saved.append(dest)
    return saved
