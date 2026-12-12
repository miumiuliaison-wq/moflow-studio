"""X (Twitter) image & video crawler.

Supports:
1. Zero-login single/batch tweet URL extraction via FxTwitter JSON API (primary),
   Twitter Syndication fallback, and yt-dlp fallback for videos.
2. User-authenticated @username media timeline & keyword search crawling via
   installed Chrome/Edge (Playwright) with Windows DPAPI SecretVault storage.
3. Pure-CPU deduplication (tweet_id + media_index + 64-bit dHash for images),
   media integrity validation, and optional dance/outfit QC.
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit

import httpx
from PIL import Image

from .core import ROOT, SecretVault, now
from .kuaishou_adapter import CreatorBrowser

MediaFilter = Literal["all", "image", "video"]

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_X_DIR = REPO_ROOT / "data" / "library" / "x_media"
X_VAULT_KEY = "atelier:x:default:browser"

TWEET_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.|mobile\.|m\.)?"
    r"(?:x\.com|twitter\.com|fxtwitter\.com|vxtwitter\.com|fixupx\.com|fixvx\.com)"
    r"/(?:(?P<user>[A-Za-z0-9_]{1,32})|i/web)/status(?:es)?/(?P<id>\d{5,25})",
    re.IGNORECASE,
)
RAW_ID_RE = re.compile(r"^\d{5,25}$")
HANDLE_RE = re.compile(r"^@?([A-Za-z0-9_]{1,32})$")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
)


@dataclass(frozen=True)
class TweetRef:
    username: str
    tweet_id: str

    @property
    def canonical_url(self) -> str:
        user = self.username or "i"
        return f"https://x.com/{user}/status/{self.tweet_id}"


@dataclass
class XMediaItem:
    tweet_id: str
    author: str
    media_index: int
    media_type: Literal["image", "video"]
    url: str
    width: int = 0
    height: int = 0
    duration: float = 0.0
    bitrate: int = 0
    text: str = ""
    created_at: str = ""
    tweet_url: str = ""
    source: str = "fxtwitter"

    @property
    def dedup_key(self) -> str:
        return f"{self.tweet_id}_{self.media_index:02d}"


def parse_tweet_url(raw: str) -> TweetRef:
    text = (raw or "").strip()
    if RAW_ID_RE.match(text):
        return TweetRef(username="i", tweet_id=text)
    match = TWEET_URL_RE.search(text)
    if not match:
        raise ValueError(f"无法识别的 X/Twitter 推文链接或 ID: {raw}")
    user = match.group("user") or "i"
    tweet_id = match.group("id")
    return TweetRef(username=user, tweet_id=tweet_id)


def normalize_handle(raw: str) -> str:
    text = (raw or "").strip()
    if "x.com/" in text or "twitter.com/" in text:
        path = urlsplit(text).path.strip("/").split("/")[0]
        text = path
    match = HANDLE_RE.match(text)
    if not match:
        raise ValueError(f"无效的 X 用户名: {raw}")
    return match.group(1)


def to_orig_image_url(url: str) -> str:
    """Rewrite pbs.twimg.com media URL to request original resolution (`name=orig`)."""
    if not url:
        return url
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not (host == "pbs.twimg.com" or host.endswith(".twimg.com")):
        return url
    if "/media/" not in parts.path:
        return url
    qs = parse_qs(parts.query, keep_blank_values=False)
    path = parts.path
    fmt = (qs.get("format") or [""])[0]
    if not fmt:
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            if path.lower().endswith(ext):
                fmt = "jpg" if ext == ".jpeg" else ext.lstrip(".")
                path = path[: -len(ext)]
                break
    new_qs: dict[str, str] = {"name": "orig"}
    if fmt:
        new_qs["format"] = fmt
    return urlunsplit((parts.scheme or "https", parts.netloc, path, urlencode(new_qs), ""))


def _pick_best_mp4_variant(variants: list[dict[str, Any]]) -> tuple[str, int]:
    best_url = ""
    best_bitrate = -1
    for var in variants or []:
        if not isinstance(var, dict):
            continue
        ctype = str(var.get("content_type") or var.get("contentType") or "").lower()
        url = str(var.get("url") or "")
        if not url:
            continue
        if "mp4" not in ctype and ".mp4" not in url.lower():
            continue
        bitrate = int(var.get("bitrate") or 0)
        if bitrate >= best_bitrate:
            best_bitrate = bitrate
            best_url = url
    return best_url, max(best_bitrate, 0)


def parse_fxtwitter_payload(payload: dict[str, Any], fallback_ref: TweetRef | None = None) -> list[XMediaItem]:
    """Parse https://api.fxtwitter.com/<user>/status/<id> JSON into XMediaItem list."""
    tweet = payload.get("tweet") if isinstance(payload, dict) else None
    if not isinstance(tweet, dict):
        return []

    def _extract_from_tweet(obj: dict[str, Any]) -> list[XMediaItem]:
        tid = str(obj.get("id") or (fallback_ref.tweet_id if fallback_ref else ""))
        author_obj = obj.get("author") or {}
        author = str(author_obj.get("screen_name") or (fallback_ref.username if fallback_ref else "xuser"))
        text = str(obj.get("text") or "")
        created_at = str(obj.get("created_at") or "")
        tweet_url = str(obj.get("url") or f"https://x.com/{author}/status/{tid}")
        media = obj.get("media") or {}
        if not isinstance(media, dict):
            return []

        items: list[XMediaItem] = []
        seen_urls: set[str] = set()
        idx = 0

        for photo in media.get("photos") or []:
            if not isinstance(photo, dict):
                continue
            raw_url = str(photo.get("url") or "")
            if not raw_url:
                continue
            orig_url = to_orig_image_url(raw_url)
            if orig_url in seen_urls:
                continue
            seen_urls.add(orig_url)
            idx += 1
            items.append(XMediaItem(
                tweet_id=tid,
                author=author,
                media_index=idx,
                media_type="image",
                url=orig_url,
                width=int(photo.get("width") or 0),
                height=int(photo.get("height") or 0),
                text=text,
                created_at=created_at,
                tweet_url=tweet_url,
                source="fxtwitter",
            ))

        for video in media.get("videos") or []:
            if not isinstance(video, dict):
                continue
            best_url, bitrate = _pick_best_mp4_variant(video.get("variants") or [])
            if not best_url:
                best_url = str(video.get("url") or "")
            if not best_url or best_url in seen_urls:
                continue
            seen_urls.add(best_url)
            idx += 1
            items.append(XMediaItem(
                tweet_id=tid,
                author=author,
                media_index=idx,
                media_type="video",
                url=best_url,
                width=int(video.get("width") or 0),
                height=int(video.get("height") or 0),
                duration=float(video.get("duration") or 0.0),
                bitrate=bitrate,
                text=text,
                created_at=created_at,
                tweet_url=tweet_url,
                source="fxtwitter",
            ))

        # Fallback: some GIFs/mixed media appear only in media.all
        if not items:
            for entry in media.get("all") or []:
                if not isinstance(entry, dict):
                    continue
                etype = str(entry.get("type") or "").lower()
                if etype == "photo":
                    url = to_orig_image_url(str(entry.get("url") or ""))
                    if url and url not in seen_urls:
                        seen_urls.add(url)
                        idx += 1
                        items.append(XMediaItem(
                            tweet_id=tid, author=author, media_index=idx, media_type="image",
                            url=url, width=int(entry.get("width") or 0), height=int(entry.get("height") or 0),
                            text=text, created_at=created_at, tweet_url=tweet_url, source="fxtwitter",
                        ))
                elif etype in {"video", "gif", "animated_gif"}:
                    best_url, bitrate = _pick_best_mp4_variant(entry.get("variants") or [])
                    best_url = best_url or str(entry.get("url") or "")
                    if best_url and best_url not in seen_urls:
                        seen_urls.add(best_url)
                        idx += 1
                        items.append(XMediaItem(
                            tweet_id=tid, author=author, media_index=idx, media_type="video",
                            url=best_url, width=int(entry.get("width") or 0), height=int(entry.get("height") or 0),
                            duration=float(entry.get("duration") or 0.0), bitrate=bitrate,
                            text=text, created_at=created_at, tweet_url=tweet_url, source="fxtwitter",
                        ))
        return items

    result = _extract_from_tweet(tweet)
    if not result and isinstance(tweet.get("quote"), dict):
        result = _extract_from_tweet(tweet["quote"])
    return result


def parse_syndication_payload(payload: dict[str, Any], fallback_ref: TweetRef | None = None) -> list[XMediaItem]:
    """Parse https://cdn.syndication.twimg.com/tweet-result JSON into XMediaItem list."""
    if not isinstance(payload, dict) or not payload.get("id_str"):
        return []
    tid = str(payload.get("id_str") or (fallback_ref.tweet_id if fallback_ref else ""))
    user = payload.get("user") or {}
    author = str(user.get("screen_name") or (fallback_ref.username if fallback_ref else "xuser"))
    text = str(payload.get("text") or "")
    created_at = str(payload.get("created_at") or "")
    tweet_url = f"https://x.com/{author}/status/{tid}"

    items: list[XMediaItem] = []
    idx = 0
    for media in payload.get("mediaDetails") or []:
        if not isinstance(media, dict):
            continue
        mtype = str(media.get("type") or "").lower()
        orig = media.get("original_info") or {}
        w, h = int(orig.get("width") or 0), int(orig.get("height") or 0)
        if mtype == "photo":
            url = to_orig_image_url(str(media.get("media_url_https") or ""))
            if url:
                idx += 1
                items.append(XMediaItem(
                    tweet_id=tid, author=author, media_index=idx, media_type="image",
                    url=url, width=w, height=h, text=text, created_at=created_at,
                    tweet_url=tweet_url, source="syndication",
                ))
        elif mtype in {"video", "animated_gif"}:
            vinfo = media.get("video_info") or {}
            best_url, bitrate = _pick_best_mp4_variant(vinfo.get("variants") or [])
            dur = float(vinfo.get("duration_millis") or 0) / 1000.0
            if best_url:
                idx += 1
                items.append(XMediaItem(
                    tweet_id=tid, author=author, media_index=idx, media_type="video",
                    url=best_url, width=w, height=h, duration=dur, bitrate=bitrate,
                    text=text, created_at=created_at, tweet_url=tweet_url, source="syndication",
                ))
    return items


def extract_media_from_graphql(payload: Any) -> list[XMediaItem]:
    """Recursively extract media items from X GraphQL JSON (UserMedia / SearchTimeline / UserTweets)."""
    items: list[XMediaItem] = []
    seen: set[str] = set()

    def _walk(node: Any) -> None:
        if isinstance(node, list):
            for entry in node:
                _walk(entry)
            return
        if not isinstance(node, dict):
            return

        # Standard GraphQL Tweet node shape: {"rest_id": "...", "core": ..., "legacy": {...}}
        legacy = node.get("legacy")
        if isinstance(legacy, dict) and ("extended_entities" in legacy or "entities" in legacy):
            tid = str(node.get("rest_id") or legacy.get("id_str") or "")
            author = "xuser"
            core = node.get("core") or {}
            user_res = ((core.get("user_results") or {}).get("result")) if isinstance(core, dict) else None
            if isinstance(user_res, dict):
                u_legacy = user_res.get("legacy") or {}
                u_core = user_res.get("core") or {}
                author = str(u_legacy.get("screen_name") or u_core.get("screen_name") or author)
            text = str(legacy.get("full_text") or legacy.get("text") or "")
            created_at = str(legacy.get("created_at") or "")
            tweet_url = f"https://x.com/{author}/status/{tid}" if tid else ""

            ext = legacy.get("extended_entities") or legacy.get("entities") or {}
            media_list = ext.get("media") if isinstance(ext, dict) else None
            if tid and isinstance(media_list, list):
                idx = 0
                for media in media_list:
                    if not isinstance(media, dict):
                        continue
                    mtype = str(media.get("type") or "").lower()
                    orig = media.get("original_info") or {}
                    w, h = int(orig.get("width") or 0), int(orig.get("height") or 0)
                    if mtype == "photo":
                        url = to_orig_image_url(str(media.get("media_url_https") or ""))
                        if not url:
                            continue
                        idx += 1
                        key = f"{tid}:{idx}:{url}"
                        if key not in seen:
                            seen.add(key)
                            items.append(XMediaItem(
                                tweet_id=tid, author=author, media_index=idx, media_type="image",
                                url=url, width=w, height=h, text=text, created_at=created_at,
                                tweet_url=tweet_url, source="x_graphql",
                            ))
                    elif mtype in {"video", "animated_gif"}:
                        vinfo = media.get("video_info") or {}
                        best_url, bitrate = _pick_best_mp4_variant(vinfo.get("variants") or [])
                        dur = float(vinfo.get("duration_millis") or 0) / 1000.0
                        if not best_url:
                            continue
                        idx += 1
                        key = f"{tid}:{idx}:{best_url}"
                        if key not in seen:
                            seen.add(key)
                            items.append(XMediaItem(
                                tweet_id=tid, author=author, media_index=idx, media_type="video",
                                url=best_url, width=w, height=h, duration=dur, bitrate=bitrate,
                                text=text, created_at=created_at, tweet_url=tweet_url, source="x_graphql",
                            ))

        for val in node.values():
            if isinstance(val, (dict, list)):
                _walk(val)

    _walk(payload)
    return items


def _fetch_via_ytdlp(ref: TweetRef) -> list[XMediaItem]:
    ytdlp = shutil.which("yt-dlp")
    if not ytdlp:
        return []
    try:
        proc = subprocess.run(
            [ytdlp, "--dump-single-json", "--no-warnings", "--skip-download", ref.canonical_url],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        data = json.loads(proc.stdout)
    except Exception:
        return []

    entries = data.get("entries") if isinstance(data.get("entries"), list) else [data]
    items: list[XMediaItem] = []
    idx = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        formats = entry.get("formats") or []
        best_url = ""
        best_score = (-1, -1)
        for f in formats:
            if not isinstance(f, dict):
                continue
            url = str(f.get("url") or "")
            ext = str(f.get("ext") or "").lower()
            proto = str(f.get("protocol") or "").lower()
            if not url or ext != "mp4" or "m3u8" in proto:
                continue
            has_audio = 1 if f.get("acodec") not in (None, "none") else 0
            tbr = int(f.get("tbr") or f.get("vbr") or f.get("height") or 0)
            score = (has_audio, tbr)
            if score > best_score:
                best_score = score
                best_url = url
        if not best_url:
            cand = str(entry.get("url") or "")
            if cand.startswith("https://") and ".mp4" in cand.lower():
                best_url = cand
        if best_url:
            idx += 1
            items.append(XMediaItem(
                tweet_id=ref.tweet_id,
                author=str(entry.get("uploader_id") or ref.username or "xuser"),
                media_index=idx,
                media_type="video",
                url=best_url,
                width=int(entry.get("width") or 0),
                height=int(entry.get("height") or 0),
                duration=float(entry.get("duration") or 0.0),
                text=str(entry.get("description") or entry.get("title") or ""),
                tweet_url=ref.canonical_url,
                source="yt-dlp",
            ))
    return items


def fetch_tweet_media(
    url_or_id: str,
    *,
    media_type: MediaFilter = "all",
    client: httpx.Client | None = None,
    use_ytdlp_fallback: bool = True,
) -> list[XMediaItem]:
    """Fetch images and/or videos for a public X/Twitter tweet without requiring login."""
    ref = parse_tweet_url(url_or_id)
    owns_client = client is None
    http = client or httpx.Client(
        timeout=20.0,
        follow_redirects=True,
        trust_env=True,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    items: list[XMediaItem] = []
    try:
        # 1. Primary: FxTwitter public JSON API
        fx_url = f"https://api.fxtwitter.com/{ref.username}/status/{ref.tweet_id}"
        for attempt in range(3):
            try:
                resp = http.get(fx_url)
                if resp.status_code == 200:
                    items = parse_fxtwitter_payload(resp.json(), fallback_ref=ref)
                    break
                if resp.status_code in {401, 404}:
                    break
            except Exception:
                pass
            if attempt < 2:
                time.sleep(0.8 * (attempt + 1))

        # 2. Fallback: Twitter Syndication public endpoint
        if not items:
            try:
                syn_url = f"https://cdn.syndication.twimg.com/tweet-result?id={ref.tweet_id}&token=x"
                resp = http.get(syn_url)
                if resp.status_code == 200 and resp.text.strip().startswith("{"):
                    items = parse_syndication_payload(resp.json(), fallback_ref=ref)
            except Exception:
                pass
    finally:
        if owns_client:
            http.close()

    # 3. Fallback: yt-dlp (great for videos / GIFs)
    if not items and use_ytdlp_fallback and media_type in {"all", "video"}:
        items = _fetch_via_ytdlp(ref)

    if media_type != "all":
        items = [x for x in items if x.media_type == media_type]
    return items


class XBrowserSession:
    """User-authenticated X browser session stored encrypted in Windows DPAPI SecretVault."""

    def __init__(self, vault: SecretVault | None = None):
        self.vault = vault or SecretVault()
        self._login_task: asyncio.Task[dict[str, Any]] | None = None

    def _load_state(self) -> dict[str, Any] | None:
        raw = self.vault.get(X_VAULT_KEY)
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def has_auth_cookie(self, state: dict[str, Any] | None = None) -> bool:
        data = state if state is not None else self._load_state()
        if not isinstance(data, dict):
            return False
        for cookie in data.get("cookies") or []:
            if not isinstance(cookie, dict):
                continue
            domain = str(cookie.get("domain") or "").lower()
            if cookie.get("name") == "auth_token" and ("x.com" in domain or "twitter.com" in domain) and cookie.get("value"):
                return True
        return False

    def status(self) -> dict[str, Any]:
        if self._login_task is not None and not self._login_task.done():
            return {"state": "waiting_login", "authenticated": False}
        authed = self.has_auth_cookie()
        return {
            "state": "connected" if authed else "not_logged_in",
            "authenticated": authed,
        }

    def start_login_async(self, timeout_sec: int = 240) -> dict[str, Any]:
        if self._login_task is None or self._login_task.done():
            self._login_task = asyncio.create_task(self.login(timeout_sec=timeout_sec))
        return {"state": "waiting_login", "message": "已弹出本机 Chrome/Edge 登录窗口，请手动登录 X 账号，登录成功后将自动加密保存。"}

    async def login(self, timeout_sec: int = 240) -> dict[str, Any]:
        """Open a visible browser window to x.com/i/flow/login for manual user sign-in."""
        from playwright.async_api import async_playwright

        async with async_playwright() as driver:
            browser = await CreatorBrowser._launch_browser(driver, interactive=True)
            try:
                stored = self._load_state()
                ctx_opts: dict[str, Any] = {
                    "storage_state": stored,
                    "no_viewport": True,
                    "accept_downloads": False,
                }
                context = await browser.new_context(**ctx_opts)
                page = await context.new_page()
                await page.goto("https://x.com/i/flow/login", wait_until="domcontentloaded", timeout=30000)

                deadline = time.monotonic() + timeout_sec
                while time.monotonic() < deadline and not page.is_closed():
                    cookies = await context.cookies(["https://x.com", "https://twitter.com"])
                    if any(c.get("name") == "auth_token" and c.get("value") for c in cookies):
                        state = await context.storage_state()
                        self.vault.set(X_VAULT_KEY, json.dumps(state))
                        return {"state": "connected", "authenticated": True, "saved_at": now()}
                    await asyncio.sleep(1.2)
            finally:
                await browser.close()
        return {"state": "not_logged_in", "authenticated": False, "message": "登录超时或窗口已关闭"}

    async def _crawl_timeline(
        self,
        url: str,
        *,
        media_type: MediaFilter = "all",
        limit: int = 20,
        max_scrolls: int = 18,
    ) -> list[XMediaItem]:
        state = self._load_state()
        if not self.has_auth_cookie(state):
            raise RuntimeError(
                "抓取 X 博主主页媒体或关键词搜索需要先登录 X 账号：请先运行 `python scripts/crawl_x.py --login` 或在 DSH 中调用 `atelier_crawl_x(action=\"login\")`。"
            )

        from playwright.async_api import async_playwright

        collected: list[XMediaItem] = []
        seen_keys: set[str] = set()
        seen_status_urls: list[str] = []

        def _append_items(new_items: list[XMediaItem]) -> None:
            for item in new_items:
                if media_type != "all" and item.media_type != media_type:
                    continue
                if item.dedup_key in seen_keys:
                    continue
                seen_keys.add(item.dedup_key)
                collected.append(item)

        async def _on_response(response) -> None:
            try:
                rurl = response.url
                if response.status != 200 or "/graphql/" not in rurl:
                    return
                if not any(tag in rurl for tag in ("UserMedia", "UserTweets", "SearchTimeline", "TweetDetail", "Bookmarks")):
                    return
                ctype = (response.headers.get("content-type") or "").lower()
                if "json" not in ctype:
                    return
                payload = await response.json()
                _append_items(extract_media_from_graphql(payload))
            except Exception:
                return

        async with async_playwright() as driver:
            browser = await CreatorBrowser._launch_browser(driver, interactive=False)
            try:
                context = await browser.new_context(
                    storage_state=state,
                    viewport={"width": 1280, "height": 900},
                    accept_downloads=False,
                )
                page = await context.new_page()
                page.on("response", lambda resp: asyncio.create_task(_on_response(resp)))
                await page.goto(url, wait_until="domcontentloaded", timeout=35000)
                await asyncio.sleep(3.0)

                if "/i/flow/login" in page.url or "/login" in page.url:
                    raise RuntimeError("X 登录态已过期，请重新运行登录流程。")

                stagnant = 0
                for _ in range(max_scrolls):
                    before = len(collected)
                    try:
                        hrefs = await page.eval_on_selector_all(
                            'a[href*="/status/"]',
                            "els => Array.from(new Set(els.map(e => e.href)))",
                        )
                        for href in hrefs:
                            if href not in seen_status_urls:
                                seen_status_urls.append(href)
                    except Exception:
                        pass

                    if len(collected) >= limit:
                        break
                    await page.evaluate("window.scrollBy(0, Math.floor(window.innerHeight * 1.4))")
                    await asyncio.sleep(1.8)
                    if len(collected) == before:
                        stagnant += 1
                        if stagnant >= 3:
                            break
                    else:
                        stagnant = 0
            finally:
                await browser.close()

        # Supplement via public FxTwitter if GraphQL yielded fewer items than discovered status links
        if len(collected) < limit and seen_status_urls:
            with httpx.Client(
                timeout=20.0,
                follow_redirects=True,
                trust_env=True,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            ) as http:
                for status_url in seen_status_urls:
                    if len(collected) >= limit:
                        break
                    try:
                        ref = parse_tweet_url(status_url)
                    except ValueError:
                        continue
                    if any(item.tweet_id == ref.tweet_id for item in collected):
                        continue
                    _append_items(fetch_tweet_media(status_url, media_type=media_type, client=http, use_ytdlp_fallback=False))

        return collected[:limit]

    async def crawl_user_media(self, username: str, *, media_type: MediaFilter = "all", limit: int = 20) -> list[XMediaItem]:
        handle = normalize_handle(username)
        return await self._crawl_timeline(f"https://x.com/{handle}/media", media_type=media_type, limit=limit)

    async def crawl_search(self, query: str, *, media_type: MediaFilter = "all", limit: int = 20) -> list[XMediaItem]:
        q = (query or "").strip()
        if not q:
            raise ValueError("搜索关键词不能为空")
        tab = "video" if media_type == "video" else "media"
        search_url = f"https://x.com/search?q={quote(q)}&src=typed_query&f={tab}"
        return await self._crawl_timeline(search_url, media_type=media_type, limit=limit)


def compute_dhash(image_path: Path) -> int:
    """Pure-CPU 64-bit perceptual difference hash (dHash) via Pillow."""
    with Image.open(image_path) as img:
        gray = img.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
        pixels = list(gray.tobytes())
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return bits


def hamming_distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def _safe_slug(text: str, fallback: str = "x") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff-]+", "_", (text or "").strip()).strip("_")
    return cleaned[:48] or fallback


def _guess_extension(item: XMediaItem, content_type: str = "") -> str:
    if item.media_type == "video":
        return ".mp4"
    ctype = (content_type or "").lower()
    if "png" in ctype:
        return ".png"
    if "webp" in ctype:
        return ".webp"
    if "jpeg" in ctype or "jpg" in ctype:
        return ".jpg"
    qs = parse_qs(urlsplit(item.url).query)
    fmt = (qs.get("format") or [""])[0].lower()
    if fmt in {"jpg", "jpeg"}:
        return ".jpg"
    if fmt in {"png", "webp"}:
        return f".{fmt}"
    path = urlsplit(item.url).path.lower()
    for ext in (".png", ".webp", ".jpg", ".jpeg"):
        if path.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    return ".jpg"


def _validate_media_file(path: Path, media_type: Literal["image", "video"]) -> tuple[bool, str]:
    min_bytes = 128 if media_type == "image" else 1024
    if not path.is_file() or path.stat().st_size < min_bytes:
        return False, "文件过小或为空"
    if media_type == "image":
        try:
            with Image.open(path) as img:
                img.verify()
            return True, "ok"
        except Exception as exc:
            return False, f"图片损坏: {exc}"
    # Video header check (MP4 ftyp or WebM EBML)
    head = path.read_bytes()[:64]
    if b"ftyp" in head or head.startswith(b"\x1a\x45\xdf\xa3"):
        return True, "ok"
    return False, "非有效 MP4/WebM 视频文件"


def _existing_dedup_keys(root: Path) -> set[str]:
    keys: set[str] = set()
    if not root.is_dir():
        return keys
    key_re = re.compile(r"_(\d{5,25}_\d{2})\.")
    for p in root.rglob("*"):
        if p.is_file():
            m = key_re.search(p.name)
            if m:
                keys.add(m.group(1))
    return keys


def _existing_dhashes(folder: Path) -> list[int]:
    hashes: list[int] = []
    if not folder.is_dir():
        return hashes
    for p in folder.iterdir():
        if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
            try:
                hashes.append(compute_dhash(p))
            except Exception:
                pass
    return hashes


def download_x_media(
    items: list[XMediaItem],
    *,
    out_dir: Path | str | None = None,
    folder: str = "general",
    dedup_root: Path | str | None = None,
    run_qc: bool = False,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Download X media items with tweet_id + dHash deduplication, validation, and manifest logging."""
    base_root = Path(dedup_root) if dedup_root else DEFAULT_X_DIR
    target_dir = Path(out_dir) if out_dir else (base_root / _safe_slug(folder, "general"))
    target_dir.mkdir(parents=True, exist_ok=True)

    known_keys = _existing_dedup_keys(base_root)
    known_hashes = _existing_dhashes(target_dir)

    manifest_path = target_dir / "manifest.json"
    manifest: list[dict[str, Any]] = []
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                manifest = loaded
        except Exception:
            manifest = []

    saved: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    owns_client = client is None
    http = client or httpx.Client(
        timeout=60.0,
        follow_redirects=True,
        trust_env=True,
        headers={"User-Agent": USER_AGENT, "Referer": "https://x.com/"},
    )

    try:
        for item in items:
            if item.dedup_key in known_keys:
                skipped.append({"dedup_key": item.dedup_key, "reason": "already_downloaded", "url": item.url})
                continue

            tmp_path = target_dir / f".tmp_{item.dedup_key}"
            try:
                with http.stream("GET", item.url) as resp:
                    if resp.status_code != 200:
                        failed.append({"dedup_key": item.dedup_key, "url": item.url, "error": f"HTTP {resp.status_code}"})
                        continue
                    ctype = resp.headers.get("content-type", "")
                    ext = _guess_extension(item, ctype)
                    with tmp_path.open("wb") as fh:
                        for chunk in resp.iter_bytes(65536):
                            fh.write(chunk)
            except Exception as exc:
                tmp_path.unlink(missing_ok=True)
                failed.append({"dedup_key": item.dedup_key, "url": item.url, "error": str(exc)})
                continue

            ok, reason = _validate_media_file(tmp_path, item.media_type)
            if not ok:
                tmp_path.unlink(missing_ok=True)
                failed.append({"dedup_key": item.dedup_key, "url": item.url, "error": reason})
                continue

            if item.media_type == "image":
                try:
                    dh = compute_dhash(tmp_path)
                    if any(hamming_distance(dh, prev) <= 4 for prev in known_hashes):
                        tmp_path.unlink(missing_ok=True)
                        skipped.append({"dedup_key": item.dedup_key, "reason": "dhash_duplicate", "url": item.url})
                        continue
                    known_hashes.append(dh)
                except Exception:
                    pass

            safe_author = _safe_slug(item.author, "xuser")
            final_path = target_dir / f"{safe_author}_{item.dedup_key}{ext}"
            tmp_path.replace(final_path)
            known_keys.add(item.dedup_key)

            qc_result: dict[str, Any] | None = None
            if run_qc and item.media_type == "video":
                try:
                    from .video_qc import audit_dance_video
                    qc_result = audit_dance_video(final_path)
                except Exception as exc:
                    qc_result = {"error": str(exc)}

            record = {
                **asdict(item),
                "local_path": str(final_path),
                "size_mb": round(final_path.stat().st_size / (1024 * 1024), 3),
                "downloaded_at": now(),
                **({"qc": qc_result} if qc_result is not None else {}),
            }
            saved.append(record)
            manifest.append(record)
    finally:
        if owns_client:
            http.close()

    if saved:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "out_dir": str(target_dir),
        "requested": len(items),
        "downloaded": len(saved),
        "skipped": len(skipped),
        "failed": len(failed),
        "items": saved,
        "skipped_details": skipped,
        "failed_details": failed,
    }
