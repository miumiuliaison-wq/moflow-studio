"""Multi-source public women's full-body outfit image connectors (Domestic + International).

Uses ONLY verified public APIs and search-indexed public e-commerce CDN URLs
(no CAPTCHA solving, no anti-bot/WAF bypass, no credential spoofing):
- International: 9 verified public Shopify women's fashion stores (/products.json)
- Domestic: Public Bing e-commerce CDN index (Taobao/Tmall alicdn, JD 360buyimg, 1688, PDD/Shopee)
            + Public Huaban fashion lookbook search API (api.huaban.com)
- Local: Folder drop connector for user-saved images
"""
from __future__ import annotations

import html
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import certifi
from curl_cffi import requests


@dataclass
class OutfitCandidate:
    url: str
    title: str
    source: str
    region: str  # "domestic" | "intl"
    platform: str  # "taobao" | "jd" | "1688" | "huaban" | "shopify" | "web_cn" | "local"
    style_hint: str = ""
    tags: list[str] = field(default_factory=list)
    local_path: str = ""


# Verified HTTP-200 public Shopify women's fashion storefronts
SHOPIFY_STORES: list[dict[str, Any]] = [
    {"name": "ohpolly", "domain": "us.ohpolly.com", "styles": ["sexy", "all"], "label": "Oh Polly"},
    {"name": "chicme", "domain": "www.chicme.com", "styles": ["sexy", "cute", "all"], "label": "ChicMe"},
    {"name": "whitefox", "domain": "whitefoxboutique.com", "styles": ["sexy", "college", "all"], "label": "White Fox"},
    {"name": "princesspolly", "domain": "us.princesspolly.com", "styles": ["cute", "sexy", "college", "all"], "label": "Princess Polly"},
    {"name": "beginningboutique", "domain": "www.beginningboutique.com", "styles": ["cute", "college", "all"], "label": "Beginning Boutique"},
    {"name": "peppermayo", "domain": "us.peppermayo.com", "styles": ["sexy", "cute", "all"], "label": "Peppermayo"},
    {"name": "kawaiibabe", "domain": "www.kawaiibabe.com", "styles": ["cute", "college", "all"], "label": "KawaiiBabe"},
    {"name": "edikted", "domain": "edikted.com", "styles": ["cute", "sexy", "college", "all"], "label": "Edikted"},
    {"name": "sistersandseekers", "domain": "www.sistersandseekers.com", "styles": ["dorm", "college", "cute", "all"], "label": "Sisters & Seekers"},
]

BAD_TITLE_WORDS = (
    "men", "mens", "boy", "kid", "child", "bag", "shoe", "boot", "heel", "earring",
    "necklace", "ring", "sunglass", "hat", "cap", "belt", "gift card", "scrunchie",
    "男装", "男士", "童装", "女童", "儿童", "小学生", "初中", "高中", "大童", "发育期", "青春期", "青少年",
    "包包", "鞋子", "靴子", "耳环", "项链", "墨镜", "帽子", "手机壳", "胸模", "道具",
)

BAD_IMAGE_DOMAINS = (
    "gstatic.com", "googleusercontent.com", "bing.net", "th.bing.com",
    "baidu.com/it/", "qpic.cn/mmbiz_gif",
)


def build_http_session() -> requests.Session:
    """Create curl_cffi session with ASCII CA bundle path (safe for non-ASCII Windows workspaces)."""
    ca = Path(tempfile.gettempdir()) / "moflow_cacert.pem"
    if not ca.exists():
        shutil.copy2(certifi.where(), ca)
    s = requests.Session(impersonate="chrome124", verify=str(ca))
    s.headers.update({"Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"})
    return s


def _detect_platform(url: str, fallback: str = "web_cn") -> str:
    host = (urlparse(url).netloc or "").lower()
    if "cbu01.alicdn.com" in host:
        return "1688"
    if "alicdn.com" in host or "taobao" in host or "tmall" in host:
        return "taobao"
    if "360buyimg.com" in host or "jd.com" in host:
        return "jd"
    if "pddpic.com" in host or "yangkeduo" in host or "pinduoduo" in host:
        return "pdd"
    if "huaban.com" in host:
        return "huaban"
    if "susercontent.com" in host:
        return "shopee"
    if "shopify.com" in host:
        return "shopify"
    return fallback


def _is_garment_title(title: str) -> bool:
    low = (title or "").lower()
    return not any(bad in low for bad in BAD_TITLE_WORDS)


class ShopifyStoreConnector:
    """Fetches public product catalog images from verified international Shopify fashion stores."""

    def fetch(
        self,
        session: requests.Session,
        prompt: str = "",
        style: str = "all",
        limit: int = 40,
        max_images_per_product: int = 2,
    ) -> list[OutfitCandidate]:
        stores = [st for st in SHOPIFY_STORES if style in st["styles"] or style == "all"]
        if not stores:
            stores = SHOPIFY_STORES
        keywords = [k.strip().lower() for k in re.split(r"[\s,，/]+", prompt) if len(k.strip()) >= 2]
        # Map common Chinese style/garment prompts to English Shopify keywords
        zh_to_en = {
            "毛衣": ["sweater", "knit", "cardigan", "jumper"],
            "连衣裙": ["dress", "mini", "midi"],
            "短裙": ["mini", "skirt"],
            "性感": ["bodycon", "corset", "lace", "cut out", "backless", "mini", "bustier"],
            "可爱": ["bow", "ruffle", "floral", "knit", "pleated", "babydoll", "sweet"],
            "甜妹": ["bow", "ruffle", "pastel", "pink", "white", "pleated"],
            "女大学生": ["knit", "cardigan", "skirt", "dress", "sweater", "top", "set"],
            "冬季": ["sweater", "knit", "cardigan", "coat", "fleece", "hoodie"],
            "内衣": ["lingerie", "corset", "bodysuit", "lace", "bralette"],
            "套装": ["set", "co-ord", "two piece"],
        }
        en_terms: list[str] = []
        for kw in keywords:
            if kw in zh_to_en:
                en_terms.extend(zh_to_en[kw])
            elif kw.isascii():
                en_terms.append(kw)

        out: list[OutfitCandidate] = []
        per_store = max(12, (limit // max(1, len(stores))) + 6)
        for st in stores:
            if len(out) >= limit:
                break
            url = f"https://{st['domain']}/products.json?limit=60&page=1"
            try:
                r = session.get(url, timeout=15)
                if r.status_code != 200:
                    continue
                products = (r.json() or {}).get("products") or []
            except Exception:
                continue

            added = 0
            # Prioritize keyword-matching products first, then fallback to general store items
            scored: list[tuple[int, dict[str, Any]]] = []
            for prod in products:
                title = str(prod.get("title") or "")
                ptype = str(prod.get("product_type") or "")
                tags = prod.get("tags") or []
                if isinstance(tags, str):
                    tags = [t.strip() for t in tags.split(",") if t.strip()]
                blob = f"{title} {ptype} {' '.join(tags)}".lower()
                if not _is_garment_title(blob):
                    continue
                score = sum(1 for t in en_terms if t in blob) if en_terms else 1
                scored.append((score, prod))
            scored.sort(key=lambda x: x[0], reverse=True)

            for score, prod in scored:
                if added >= per_store or len(out) >= limit:
                    break
                title = str(prod.get("title") or "")
                tags = prod.get("tags") or []
                if isinstance(tags, str):
                    tags = [t.strip() for t in tags.split(",") if t.strip()]
                images = prod.get("images") or []
                for img in images[:max_images_per_product]:
                    src = str(img.get("src") or "").strip()
                    if not src:
                        continue
                    out.append(
                        OutfitCandidate(
                            url=src,
                            title=f"[{st['label']}] {title}",
                            source=f"shopify:{st['name']}",
                            region="intl",
                            platform="shopify",
                            style_hint=style,
                            tags=[str(t) for t in tags[:8]],
                        )
                    )
                    added += 1
                    if added >= per_store or len(out) >= limit:
                        break
            time.sleep(0.25)
        return out


class BingEcommerceConnector:
    """Fetches public domestic e-commerce CDN product photos indexed by Bing (Taobao/JD/1688/PDD)."""

    def _build_queries(self, prompt: str, style: str) -> list[str]:
        base = prompt.strip()
        if not base:
            if style == "sexy":
                base = "女大学生 性感 辣妹 修身 连衣裙"
            elif style == "cute":
                base = "女大学生 可爱 甜妹 穿搭"
            elif style == "dorm":
                base = "女大学生 寝室 休闲 毛衣 穿搭"
            else:
                base = "女大学生 可爱 性感 穿搭"
        return [
            f"拼多多 {base} 全身 模特",
            f"拼多多 女装 {base} 实拍",
            f"拼多多 {base} 套装 穿搭",
            f"1688 女装 {base} 全身 模特",
            f"淘宝 女装 {base} 全身 模特",
            f"京东 女装 {base} 全身 模特",
        ]

    def fetch(
        self,
        session: requests.Session,
        prompt: str = "",
        style: str = "all",
        limit: int = 50,
    ) -> list[OutfitCandidate]:
        queries = self._build_queries(prompt, style)
        seen: set[str] = set()
        out: list[OutfitCandidate] = []
        for q in queries:
            if len(out) >= limit:
                break
            try:
                r = session.get(
                    "https://cn.bing.com/images/async",
                    params={"q": q, "first": "1", "count": "35", "mmasync": "1"},
                    headers={"Referer": "https://cn.bing.com/images/search"},
                    timeout=15,
                )
                if r.status_code != 200:
                    continue
                # Extract murl + title pairs
                matches = re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;.*?t&quot;:&quot;([^&]*?)&quot;', r.text)
                if not matches:
                    matches = [(u, q) for u in re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;', r.text)]
                for raw_url, raw_title in matches:
                    u = html.unescape(raw_url).strip()
                    if u in seen or any(bad in u.lower() for bad in BAD_IMAGE_DOMAINS):
                        continue
                    title = html.unescape(raw_title).strip() or q
                    if not _is_garment_title(title):
                        continue
                    seen.add(u)
                    plat = _detect_platform(u, fallback="web_cn")
                    out.append(
                        OutfitCandidate(
                            url=u,
                            title=title[:80],
                            source=f"bing_cn:{plat}",
                            region="domestic",
                            platform=plat,
                            style_hint=style,
                            tags=[plat, style, "domestic"],
                        )
                    )
                    if len(out) >= limit:
                        break
            except Exception:
                continue
            time.sleep(0.35)
        return out


class HuabanConnector:
    """Fetches domestic Chinese fashion lookbook full-body images via public Huaban search API."""

    def fetch(
        self,
        session: requests.Session,
        prompt: str = "",
        style: str = "all",
        limit: int = 30,
    ) -> list[OutfitCandidate]:
        q = prompt.strip() or ("女大学生 甜妹 全身穿搭" if style == "cute" else "女大学生 性感 辣妹 全身穿搭")
        if "全身" not in q:
            q = f"{q} 全身穿搭"
        out: list[OutfitCandidate] = []
        try:
            r = session.get(
                "https://api.huaban.com/search/file",
                params={"text": q, "per_page": str(min(40, limit)), "page": "1"},
                headers={"Referer": "https://huaban.com/"},
                timeout=15,
            )
            if r.status_code != 200:
                return out
            pins = (r.json() or {}).get("pins") or []
            for p in pins:
                fobj = p.get("file") or {}
                key = str(fobj.get("key") or "").strip()
                w = int(fobj.get("width") or 0)
                h = int(fobj.get("height") or 0)
                if not key:
                    continue
                if w and h and (h / max(1, w) < 1.1 or h / max(1, w) > 2.45):
                    continue
                title = str(p.get("raw_text") or (p.get("board") or {}).get("title") or q).strip()
                if not _is_garment_title(title):
                    continue
                url = f"https://gd-hbimg.huaban.com/{key}"
                out.append(
                    OutfitCandidate(
                        url=url,
                        title=title[:80],
                        source="huaban",
                        region="domestic",
                        platform="huaban",
                        style_hint=style,
                        tags=["huaban", style, "domestic"],
                    )
                )
                if len(out) >= limit:
                    break
        except Exception:
            pass
        return out


class LocalDropConnector:
    """Loads user-saved local outfit images for unified QC, tagging, and headless cropping."""

    def fetch(self, folder: Path | str, style: str = "all", limit: int = 100) -> list[OutfitCandidate]:
        root = Path(folder)
        if not root.exists():
            return []
        exts = {".jpg", ".jpeg", ".png", ".webp"}
        out: list[OutfitCandidate] = []
        for p in sorted(root.rglob("*")):
            if p.is_file() and p.suffix.lower() in exts:
                out.append(
                    OutfitCandidate(
                        url=f"file://{p}",
                        title=p.stem,
                        source="local_drop",
                        region="domestic",
                        platform="local",
                        style_hint=style,
                        tags=["local", style],
                        local_path=str(p),
                    )
                )
                if len(out) >= limit:
                    break
        return out


def fetch_outfit_candidates(
    prompt: str = "",
    style: str = "all",
    region: str = "all",  # "domestic" | "intl" | "all"
    limit: int = 80,
    local_dir: str | None = None,
    exclude_words: list[str] | None = None,
) -> list[OutfitCandidate]:
    """Unified multi-source candidate fetcher with URL deduplication."""
    if local_dir:
        return LocalDropConnector().fetch(local_dir, style=style, limit=limit)

    session = build_http_session()
    raw: list[OutfitCandidate] = []
    if region in ("domestic", "all"):
        dom_budget = limit if region == "domestic" else int(limit * 0.6)
        raw.extend(BingEcommerceConnector().fetch(session, prompt=prompt, style=style, limit=int(dom_budget * 0.85)))
        raw.extend(HuabanConnector().fetch(session, prompt=prompt, style=style, limit=max(15, int(dom_budget * 0.35))))
    if region in ("intl", "all"):
        intl_budget = limit if region == "intl" else int(limit * 0.5)
        raw.extend(ShopifyStoreConnector().fetch(session, prompt=prompt, style=style, limit=intl_budget))

    bad_extra = [w.strip().lower() for w in (exclude_words or []) if w.strip()]

    # Deduplicate by normalized URL and prioritize PDD -> 1688 -> taobao -> jd -> others
    prio = {"pdd": 0, "1688": 1, "taobao": 2, "jd": 3, "huaban": 4, "web_cn": 5, "shopify": 6}
    seen: set[str] = set()
    unique: list[OutfitCandidate] = []
    for c in raw:
        norm = c.url.split("?")[0]
        if norm in seen:
            continue
        low_title = (c.title or "").lower()
        if bad_extra and any(b in low_title for b in bad_extra):
            continue
        seen.add(norm)
        unique.append(c)
    unique.sort(key=lambda c: prio.get(c.platform, 9))
    return unique[:limit]
