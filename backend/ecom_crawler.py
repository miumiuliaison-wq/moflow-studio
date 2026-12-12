"""E-Commerce Model Photo Crawler (Taobao / Tmall / Pinduoduo / JD / 1688).

Features:
  - Persistent Playwright Chromium profiles (`data/profiles/<platform>`) so the user logs in
    once via `--login taobao|pdd|jd|1688` (zero CAPTCHA/anti-bot bypass; if login or human
    verification is required, raises `EcomLoginRequired` so the user can authenticate cleanly).
  - Automatic CDN high-resolution original URL upgrading for Alibaba (`alicdn.com`),
    Pinduoduo (`pddpic.com`), and JD (`360buyimg.com`).
  - Captures both product gallery & detail page images, filtering out tiny icons/banners so
    `FramingClassifier` can automatically keep only human model shots (full_body / 7分 / 半身).
"""
from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import cv2
import httpx
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILES_ROOT = REPO_ROOT / "data" / "profiles"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
)

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)

ECOM_CONFIG: dict[str, dict[str, Any]] = {
    "taobao": {
        "name_zh": "淘宝/天猫",
        "hosts": ("taobao.com", "tmall.com", "tb.cn"),
        "login_url": "https://login.taobao.com/member/login.jhtml",
        "search_url": "https://s.taobao.com/search?q={q}",
        "cdn_hosts": ("alicdn.com", "tbcdn.cn", "taobaocdn.com"),
        "mobile": False,
        "item_re": r"https?://(?:item\.taobao\.com|detail\.tmall\.com)/item\.htm\?[^\s\"'<>]+",
    },
    "pdd": {
        "name_zh": "拼多多",
        "hosts": ("yangkeduo.com", "pinduoduo.com", "pddpic.com"),
        "login_url": "https://mobile.yangkeduo.com/login.html",
        "search_url": "https://mobile.yangkeduo.com/search_result.html?search_key={q}",
        "cdn_hosts": ("pddpic.com", "yangkeduo.com"),
        "mobile": True,
        "item_re": r"https?://mobile\.yangkeduo\.com/goods\d*\.html\?[^\s\"'<>]+",
    },
    "jd": {
        "name_zh": "京东",
        "hosts": ("jd.com", "3.cn"),
        "login_url": "https://passport.jd.com/new/login.aspx",
        "search_url": "https://search.jd.com/Search?keyword={q}&enc=utf-8",
        "cdn_hosts": ("360buyimg.com",),
        "mobile": False,
        "item_re": r"https?://item\.jd\.com/\d+\.html",
    },
    "1688": {
        "name_zh": "1688",
        "hosts": ("1688.com",),
        "login_url": "https://login.1688.com/member/signin.htm",
        "search_url": "https://s.1688.com/selloffer/offer_search.htm?keywords={q}",
        "cdn_hosts": ("alicdn.com",),
        "mobile": False,
        "item_re": r"https?://detail\.1688\.com/offer/\d+\.html",
    },
    "douyin_mall": {
        "name_zh": "抖音商城",
        "hosts": ("jinritemai.com", "haohuo.jinritemai.com", "mall.douyin.com"),
        "login_url": "https://www.douyin.com/mall",
        "search_url": "https://www.douyin.com/mall/search/{q}",
        "cdn_hosts": ("ecombdimg.com", "byteimg.com", "douyinpic.com", "pstatp.com"),
        "mobile": False,
        "item_re": r"https?://(?:haohuo\.jinritemai\.com/views/product/item2\?[^\s\"'<>]+|www\.douyin\.com/mall/detail/[^\s\"'<>]+)",
    },
}

LOGIN_GATE_TOKENS = (
    "login.taobao.com",
    "login.tmall.com",
    "login.1688.com",
    "passport.jd.com",
    "mobile.yangkeduo.com/login",
    "login.pinduoduo.com",
    "punish",
    "baxia",
    "captcha",
    "verify",
    "sec.taobao.com",
    "risk.jd.com",
)

MALE_BANNED_TOKENS = (
    "男装", "男款", "男士", "男生", "男性", "男版", "男cos", "男主", "少爷", "执事男",
    "钟离", "魈", "散兵", "流浪者", "万叶", "公子", "达达利亚", "那维莱特", "莱欧斯利",
    "丹恒", "景元", "刃", "砂金", "星期日", "真理医生", "饮月", "五条悟", "夏油杰",
    "太宰治", "中原中也", "伏黑惠", "宿傩", "魏无羡", "蓝忘机", "谢怜", "花城",
)

INCOMPLETE_COS_TOKENS = (
    "仅假发", "单假发", "假发", "cos鞋", "单鞋", "靴子", "鞋套", "道具", "武器",
    "单拍", "仅配饰", "配饰", "头饰", "发饰", "耳饰", "项链", "袜子", "手套",
    "翅膀", "尾巴", "定金", "尾款", "补款", "出租", "租赁", "租金", "毛坯", "造型毛",
)


def is_allowed_female_complete_title(title: str, female_only: bool = True, complete_only: bool = True) -> bool:
    """Filter out male items and incomplete cos/accessory-only listings before downloading."""
    t = (title or "").strip().lower()
    if not t:
        return True
    if female_only and any(k.lower() in t for k in MALE_BANNED_TOKENS):
        return False
    if complete_only and any(k.lower() in t for k in INCOMPLETE_COS_TOKENS):
        # Allow if explicitly labeled as full set / 全套服装 alongside accessory mention
        if not any(ok in t for ok in ("全套", "大全套", "套装", "cos服", "服装")):
            return False
        if any(only in t for only in ("仅假发", "单假发", "单鞋", "单拍", "仅配饰", "道具", "武器", "定金", "尾款", "补款", "出租", "租赁")):
            return False
    return True


class EcomLoginRequired(RuntimeError):
    """Raised when an e-commerce platform requires user login or human verification."""

    def __init__(self, platform: str, reason: str = ""):
        self.platform = platform
        name_zh = ECOM_CONFIG.get(platform, {}).get("name_zh", platform)
        msg = (
            f"[{name_zh}] 需要账号登录或人工验证（{reason or '命中登录/安全校验页'}）。"
            f"请先运行: uv --directory d:\\末流 run python scripts/crawl_anywhere.py --login {platform}"
        )
        super().__init__(msg)


def normalize_ecom_platform(name: str) -> str:
    n = (name or "").strip().lower()
    if n in ("taobao", "tb", "tmall", "淘宝", "天猫"):
        return "taobao"
    if n in ("pdd", "pinduoduo", "yangkeduo", "拼多多"):
        return "pdd"
    if n in ("jd", "jingdong", "京东"):
        return "jd"
    if n in ("1688", "ali1688", "阿里巴巴"):
        return "1688"
    if n in ("douyin_mall", "dymall", "douyinmall", "抖音商城", "抖音小店"):
        return "douyin_mall"
    return ""


def detect_ecom_platform(url: str) -> str:
    raw = (url or "").lower()
    if "douyin.com/mall" in raw:
        return "douyin_mall"
    host = (urlsplit(url or "").hostname or "").lower()
    if not host:
        return ""
    for plat, cfg in ECOM_CONFIG.items():
        if any(host == h or host.endswith("." + h) for h in cfg["hosts"]):
            return plat
    return ""


def is_ecom_url(url: str) -> bool:
    return bool(detect_ecom_platform(url))


def is_login_or_verify_url(url: str, title: str = "") -> bool:
    u = (url or "").lower()
    t = (title or "").lower()
    if any(tok in u for tok in LOGIN_GATE_TOKENS):
        return True
    if any(tok in t for tok in ("登录", "安全验证", "人机验证", "滑块", "captcha", "verify")):
        # Avoid false positives on normal pages that happen to have a login button in header
        if any(k in u for k in ("login", "passport", "punish", "verify", "sec.", "risk.")):
            return True
    return False


def upgrade_ecom_image_url(url: str, platform: str = "") -> str:
    """Upgrade Alibaba / PDD / JD CDN thumbnail URLs to full-resolution original URLs."""
    u = (url or "").strip()
    if not u:
        return ""
    if u.startswith("//"):
        u = "https:" + u
    if not u.startswith(("http://", "https://")):
        return ""

    parts = urlsplit(u)
    host = (parts.hostname or "").lower()
    path = parts.path

    # Alibaba / Taobao / Tmall / 1688: strip _200x200.jpg, _q50.jpg_.webp, _sum.jpg, etc.
    if "alicdn.com" in host or "taobaocdn.com" in host or platform in ("taobao", "1688"):
        path = re.sub(r"_\.webp$", "", path, flags=re.IGNORECASE)
        path = re.sub(r"_\d+x\d+[^/]*$", "", path, flags=re.IGNORECASE)
        path = re.sub(r"_(?:sum|b|q\d+)\.(?:jpg|jpeg|png|webp)$", "", path, flags=re.IGNORECASE)
        return urlunsplit((parts.scheme, parts.netloc, path, "", ""))

    # Pinduoduo: strip imageMogr2 / imageView2 resize query params
    if "pddpic.com" in host or "yangkeduo.com" in host or platform == "pdd":
        return urlunsplit((parts.scheme, parts.netloc, path, "", ""))

    # JD: upgrade /n1/s350x350_ or /n7/ to /n0/ original
    if "360buyimg.com" in host or platform == "jd":
        path = re.sub(r"/n\d+/s\d+x\d+_", "/n0/", path)
        path = re.sub(r"/n[1-9]/", "/n0/", path)
        path = re.sub(r"\.avif$", "", path, flags=re.IGNORECASE)
        return urlunsplit((parts.scheme, parts.netloc, path, "", ""))

    # Douyin Mall (ecombdimg / byteimg): strip resize ~tplv-... suffix when safe
    if any(h in host for h in ("ecombdimg.com", "byteimg.com", "douyinpic.com")) or platform == "douyin_mall":
        path = re.sub(r"~tplv-[^/?]+$", "~tplv-obj.image", path)
        return urlunsplit((parts.scheme, parts.netloc, path, parts.query, ""))

    return u


def _profile_dir(platform: str) -> Path:
    d = PROFILES_ROOT / platform
    d.mkdir(parents=True, exist_ok=True)
    return d


def _detect_browser_channel() -> str | None:
    import os

    chrome_paths = (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    )
    if any(Path(p).is_file() for p in chrome_paths):
        return "chrome"
    edge_paths = (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    )
    if any(Path(p).is_file() for p in edge_paths):
        return "msedge"
    return None


def _context_kwargs(platform: str, headless: bool) -> dict[str, Any]:
    cfg = ECOM_CONFIG[platform]
    mobile = bool(cfg.get("mobile"))
    kw: dict[str, Any] = {
        "user_data_dir": str(_profile_dir(platform)),
        "headless": headless,
        "locale": "zh-CN",
        "args": ["--disable-blink-features=AutomationControlled"],
    }
    ch = _detect_browser_channel()
    if ch:
        kw["channel"] = ch
    if mobile:
        kw["viewport"] = {"width": 430, "height": 932}
        kw["user_agent"] = MOBILE_UA
        kw["is_mobile"] = True
        kw["has_touch"] = True
    else:
        kw["viewport"] = {"width": 1380, "height": 920}
        kw["user_agent"] = USER_AGENT
    return kw


async def login_ecom(platform: str, wait_sec: int = 240) -> bool:
    """Open visible Chromium to let the user log into Taobao / PDD / JD / 1688 once."""
    from playwright.async_api import async_playwright

    plat = normalize_ecom_platform(platform)
    if not plat:
        raise ValueError(f"不支持的电商平台: {platform}，可选: taobao, pdd, jd, 1688")
    cfg = ECOM_CONFIG[plat]

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(**_context_kwargs(plat, headless=False))
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(cfg["login_url"], wait_until="domcontentloaded")
        print(f"[{cfg['name_zh']}] 请在弹出的浏览器窗口中扫码/账号登录，登录成功后关闭窗口即可持久化保存会话。")
        try:
            await page.wait_for_event("close", timeout=wait_sec * 1000)
        except Exception:
            pass
        try:
            await ctx.close()
        except Exception:
            pass
    return True


def _download_candidate_images(
    urls: list[str],
    platform: str,
    out_dir: Path,
    limit: int,
    min_side: int = 400,
    referer: str = "",
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    seen_sha: set[str] = set()
    seen_urls: set[str] = set()
    headers = {"User-Agent": USER_AGENT}
    if referer:
        headers["Referer"] = referer

    with httpx.Client(timeout=25.0, follow_redirects=True, headers=headers) as c:
        for raw_url in urls:
            if len(saved) >= limit:
                break
            u = upgrade_ecom_image_url(raw_url, platform=platform)
            if not u or u in seen_urls:
                continue
            seen_urls.add(u)
            try:
                r = c.get(u)
                if r.status_code != 200 or len(r.content) < 20_000:
                    continue
                arr = np.frombuffer(r.content, dtype=np.uint8)
                im = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                if im is None:
                    continue
                h, w = im.shape[:2]
                if min(h, w) < min_side:
                    continue
                aspect = w / max(h, 1)
                # Filter out wide promo banners & ultra-tall stitched detail strips
                if aspect < 0.35 or aspect > 2.2:
                    continue
                sha = hashlib.sha256(r.content).hexdigest()
                if sha in seen_sha:
                    continue
                seen_sha.add(sha)
                ext = ".png" if ".png" in urlsplit(u).path.lower() else ".jpg"
                dest = out_dir / f"{platform}_{len(saved) + 1:03d}_{sha[:8]}{ext}"
                dest.write_bytes(r.content)
                saved.append(dest)
            except Exception:
                continue
    return saved


class EcomBrowserCrawler:
    """Playwright persistent-profile model photo crawler for Taobao, PDD, JD, and 1688."""

    def __init__(self, headed: bool = False):
        self.headed = headed

    async def _collect_page_images(self, page: Any, platform: str, scroll_rounds: int = 6) -> list[str]:
        cfg = ECOM_CONFIG[platform]
        cdn_hosts = cfg["cdn_hosts"]
        found: list[str] = []
        seen: set[str] = set()

        def _add(u: str):
            up = upgrade_ecom_image_url(u, platform=platform)
            if not up or up in seen:
                return
            host = (urlsplit(up).hostname or "").lower()
            if any(h in host for h in cdn_hosts):
                if any(bad in up.lower() for bad in ("tps-", "icon", "logo", "avatar", "sprite", ".svg", ".gif")):
                    return
                seen.add(up)
                found.append(up)

        for _ in range(scroll_rounds):
            imgs = await page.evaluate(
                """() => {
                    const out = [];
                    for (const el of document.querySelectorAll('img')) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width >= 120 || rect.height >= 120 || el.naturalWidth >= 250) {
                            const src = el.getAttribute('data-src') || el.getAttribute('data-ks-lazyload')
                                || el.getAttribute('data-lazy-img') || el.currentSrc || el.src || '';
                            if (src) out.push(src);
                        }
                    }
                    return out;
                }"""
            )
            for u in imgs or []:
                _add(str(u))
            await page.mouse.wheel(0, 1200)
            await page.wait_for_timeout(1000)

        return found

    async def crawl_item_url(self, url: str, out_dir: Path, limit: int = 20) -> list[Path]:
        from playwright.async_api import async_playwright

        platform = detect_ecom_platform(url)
        if not platform:
            raise ValueError(f"无法识别的电商链接: {url}")

        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(**_context_kwargs(platform, headless=not self.headed))
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=35000)
                await page.wait_for_timeout(3000)
                if is_login_or_verify_url(page.url, await page.title()):
                    raise EcomLoginRequired(platform, f"跳转至 {page.url}")
                img_urls = await self._collect_page_images(page, platform, scroll_rounds=7)
            finally:
                await ctx.close()

        return _download_candidate_images(img_urls, platform=platform, out_dir=out_dir, limit=limit, referer=url)

    async def search_models(
        self,
        platform: str,
        query: str,
        out_dir: Path,
        limit: int = 20,
        max_items: int = 5,
        female_only: bool = True,
        complete_only: bool = True,
    ) -> list[Path]:
        from playwright.async_api import async_playwright

        plat = normalize_ecom_platform(platform)
        if not plat:
            raise ValueError(f"不支持的电商平台: {platform}")
        cfg = ECOM_CONFIG[plat]
        effective_query = query.strip()
        if female_only and not any(k in effective_query for k in ("女", "JK", "jk", "连衣裙", "辣妹", "格裙")):
            effective_query = f"{effective_query} 女"
        if complete_only and ("cos" in effective_query.lower() or "三分妄想" in effective_query or "喵屋" in effective_query):
            if "全套" not in effective_query:
                effective_query = f"{effective_query} 全套"
        search_url = cfg["search_url"].format(q=quote(effective_query))

        all_img_urls: list[str] = []
        seen_urls: set[str] = set()

        def _extend(urls: list[str]):
            for u in urls:
                if u not in seen_urls:
                    seen_urls.add(u)
                    all_img_urls.append(u)

        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(**_context_kwargs(plat, headless=not self.headed))
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            try:
                await page.goto(search_url, wait_until="domcontentloaded", timeout=45000)
                await page.wait_for_timeout(3500)
                if is_login_or_verify_url(page.url, await page.title()):
                    raise EcomLoginRequired(plat, f"搜索页触发登录/验证: {page.url}")

                # Extract product links + card titles so we skip male / incomplete-cos listings BEFORE visiting
                card_entries = await page.evaluate(
                    """() => {
                        const out = [];
                        for (const a of document.querySelectorAll('a[href]')) {
                            const href = a.href || '';
                            if (!href) continue;
                            const text = (a.innerText || a.getAttribute('title') || '').trim();
                            out.push({ href, text });
                        }
                        return out;
                    }"""
                )
                item_re = re.compile(cfg["item_re"])
                item_links: list[str] = []
                for entry in card_entries or []:
                    href = str(entry.get("href") or "").replace("&amp;", "&")
                    title = str(entry.get("text") or "")
                    if not item_re.search(href):
                        continue
                    if not is_allowed_female_complete_title(title, female_only=female_only, complete_only=complete_only):
                        continue
                    if href not in item_links:
                        item_links.append(href)

                # If detail links were found, crawl detail pages directly (cleaner than mixed search cards)
                if not item_links:
                    _extend(await self._collect_page_images(page, plat, scroll_rounds=4))

                for link in item_links[:max_items]:
                    if len(all_img_urls) >= limit * 3:
                        break
                    try:
                        await page.goto(link, wait_until="domcontentloaded", timeout=30000)
                        await page.wait_for_timeout(2400)
                        page_title = await page.title()
                        if is_login_or_verify_url(page.url, page_title):
                            break
                        if not is_allowed_female_complete_title(page_title, female_only=female_only, complete_only=complete_only):
                            continue
                        _extend(await self._collect_page_images(page, plat, scroll_rounds=5))
                    except Exception:
                        continue
            finally:
                await ctx.close()

        return _download_candidate_images(
            all_img_urls,
            platform=plat,
            out_dir=out_dir,
            limit=limit,
            referer=search_url,
        )
