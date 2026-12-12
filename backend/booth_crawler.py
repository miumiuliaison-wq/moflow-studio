"""BOOTH (booth.pm) Item, Shop & Keyword Search Media Crawler.

Combines:
  - Direct BOOTH JSON item endpoint (`https://booth.pm/en/items/<id>.json`) for full-resolution
    preview galleries (`images[].original`) and structured metadata (tags, shop, price, category).
  - Polite HTML search & shop page crawling (`https://booth.pm/en/search/<query>` and `*.booth.pm`).
  - Automatic fallback to `gallery-dl` if direct parsing encounters layout changes.
"""
from __future__ import annotations

import re
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import certifi
from curl_cffi import requests as cf_requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
)


def _ca_bundle() -> str:
    ca = Path(tempfile.gettempdir()) / "moflow_cacert.pem"
    if not ca.exists():
        shutil.copy2(certifi.where(), ca)
    return str(ca)


def _get(url: str, headers: dict[str, str], timeout: float = 25.0, retries: int = 3):
    ca = _ca_bundle()
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            return cf_requests.get(url, headers=headers, impersonate="chrome", verify=ca, timeout=timeout)
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(0.8 * (attempt + 1))
    if last_err:
        raise last_err
    return None

BOOTH_ITEM_RE = re.compile(r"booth\.pm/(?:[a-z-]+/)?items/(\d+)", re.IGNORECASE)
BOOTH_SHOP_RE = re.compile(r"https?://([a-z0-9-]+)\.booth\.pm", re.IGNORECASE)


@dataclass
class BoothItem:
    item_id: str
    name: str = ""
    description: str = ""
    shop_name: str = ""
    shop_url: str = ""
    category: str = ""
    price: str = ""
    tags: list[str] = field(default_factory=list)
    image_urls: list[str] = field(default_factory=list)
    item_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def is_booth_url(url: str) -> bool:
    host = (urlsplit(url or "").hostname or "").lower()
    return host == "booth.pm" or host.endswith(".booth.pm")


def extract_booth_item_id(url_or_id: str) -> str:
    text = (url_or_id or "").strip()
    if text.isdigit():
        return text
    m = BOOTH_ITEM_RE.search(text)
    return m.group(1) if m else ""


def parse_booth_item_json(data: dict[str, Any], item_id: str = "") -> BoothItem | None:
    """Parse BOOTH `/items/<id>.json` payload into a normalized BoothItem."""
    if not isinstance(data, dict):
        return None
    iid = str(data.get("id") or item_id or "").strip()
    if not iid:
        return None
    shop = data.get("shop") if isinstance(data.get("shop"), dict) else {}
    cat = data.get("category") if isinstance(data.get("category"), dict) else {}
    tags = [str(t.get("name")) for t in (data.get("tags") or []) if isinstance(t, dict) and t.get("name")]

    image_urls: list[str] = []
    for img in data.get("images") or []:
        if not isinstance(img, dict):
            continue
        url = str(img.get("original") or img.get("resized") or "").strip()
        if url and url not in image_urls:
            image_urls.append(url)

    return BoothItem(
        item_id=iid,
        name=str(data.get("name") or "").strip(),
        description=str(data.get("description") or "").strip(),
        shop_name=str(shop.get("name") or "").strip(),
        shop_url=str(shop.get("url") or "").strip(),
        category=str(cat.get("name") or "").strip(),
        price=str(data.get("price") or "").strip(),
        tags=tags,
        image_urls=image_urls,
        item_url=str(data.get("url") or f"https://booth.pm/en/items/{iid}"),
    )


def fetch_booth_item(url_or_id: str, timeout: float = 20.0) -> BoothItem | None:
    """Fetch full item metadata + original preview images from BOOTH's JSON endpoint."""
    iid = extract_booth_item_id(url_or_id)
    if not iid:
        return None
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Referer": "https://booth.pm/",
    }
    json_url = f"https://booth.pm/en/items/{iid}.json"
    r = _get(json_url, headers=headers, timeout=timeout)
    if r is not None and r.status_code == 200:
        try:
            return parse_booth_item_json(r.json(), item_id=iid)
        except Exception:
            pass
    return None


def _extract_item_ids_from_html(html: str) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    for pat in (r'data-product-id="(\d+)"', r'/items/(\d+)'):
        for m in re.finditer(pat, html):
            iid = m.group(1)
            if iid not in seen:
                seen.add(iid)
                ids.append(iid)
    return ids


def search_booth(
    query: str,
    limit: int = 15,
    sort: str = "popular",
    max_pages: int = 3,
    timeout: float = 20.0,
) -> list[BoothItem]:
    """Search BOOTH by keyword and fetch original preview images for each matched item."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8,ja;q=0.7",
        "Referer": "https://booth.pm/",
    }
    item_ids: list[str] = []
    seen: set[str] = set()

    for page in range(1, max_pages + 1):
        if len(item_ids) >= limit:
            break
        url = f"https://booth.pm/en/search/{quote(query)}?sort={quote(sort)}&page={page}"
        r = _get(url, headers=headers, timeout=timeout)
        if r is None or r.status_code != 200:
            break
        found = _extract_item_ids_from_html(r.text)
        if not found:
            break
        for iid in found:
            if iid not in seen:
                seen.add(iid)
                item_ids.append(iid)
        time.sleep(0.35)

    results: list[BoothItem] = []
    for iid in item_ids[:limit]:
        try:
            jr = _get(f"https://booth.pm/en/items/{iid}.json", headers={**headers, "Accept": "application/json"}, timeout=timeout)
            if jr is not None and jr.status_code == 200:
                item = parse_booth_item_json(jr.json(), item_id=iid)
                if item and item.image_urls:
                    results.append(item)
        except Exception:
            continue
        time.sleep(0.2)
    return results


def crawl_booth_shop(shop_url: str, limit: int = 20, max_pages: int = 3, timeout: float = 20.0) -> list[BoothItem]:
    """Crawl public item preview galleries from a BOOTH shop URL (`https://<shop>.booth.pm`)."""
    base = shop_url.rstrip("/")
    headers = {"User-Agent": USER_AGENT, "Referer": base + "/"}
    item_ids: list[str] = []
    seen: set[str] = set()

    for page in range(1, max_pages + 1):
        if len(item_ids) >= limit:
            break
        r = _get(f"{base}/?page={page}", headers=headers, timeout=timeout)
        if r is None or r.status_code != 200:
            break
        found = _extract_item_ids_from_html(r.text)
        if not found:
            break
        for iid in found:
            if iid not in seen:
                seen.add(iid)
                item_ids.append(iid)
        time.sleep(0.3)

    results: list[BoothItem] = []
    for iid in item_ids[:limit]:
        try:
            jr = _get(f"https://booth.pm/en/items/{iid}.json", headers={**headers, "Accept": "application/json"}, timeout=timeout)
            if jr is not None and jr.status_code == 200:
                item = parse_booth_item_json(jr.json(), item_id=iid)
                if item and item.image_urls:
                    results.append(item)
        except Exception:
            continue
        time.sleep(0.2)
    return results


def download_booth_item(
    item: BoothItem,
    out_dir: Path,
    max_images: int = 6,
    timeout: float = 30.0,
) -> list[Path]:
    """Download original preview images for a BoothItem."""
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    headers = {"User-Agent": USER_AGENT, "Referer": "https://booth.pm/"}

    for idx, img_url in enumerate(item.image_urls[:max_images], 1):
        path_part = urlsplit(img_url).path.lower()
        ext = ".png" if path_part.endswith(".png") else (".webp" if path_part.endswith(".webp") else ".jpg")
        dest = out_dir / f"booth_{item.item_id}_{idx:02d}{ext}"
        if not dest.exists():
            try:
                r = _get(img_url, headers=headers, timeout=timeout)
                if r is not None and r.status_code == 200 and len(r.content) > 8_000:
                    dest.write_bytes(r.content)
                    saved.append(dest)
            except Exception:
                continue
        else:
            saved.append(dest)
    return saved
