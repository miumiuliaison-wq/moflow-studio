"""Pure-Python adapter for atuizz/posewear (衣姿 PoseWear) 12-library AI reference catalog.

Loads published catalog JSONs directly from https://posewear.pages.dev/ (with local disk cache),
searches outfits/scenes/poses/expressions/lighting by Chinese or English keywords, and downloads
selected reference images straight into Moflow's AssetCatalog (d:/末流/data/library/).
"""
from __future__ import annotations
import json, re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin
import httpx
from .asset_catalog import AssetCatalog

PUBLISHED_SITE = "https://posewear.pages.dev/"
COLLECTIONS = {
    "costume":  {"file": "costumes",    "zh": "服装",     "catalog_category": "outfits"},
    "anime":    {"file": "anime",       "zh": "动画服装", "catalog_category": "outfits"},
    "scene":    {"file": "scenes",      "zh": "场景",     "catalog_category": "scenes"},
    "light":    {"file": "lights",      "zh": "光影",     "catalog_category": "scenes"},
    "pose":     {"file": "poses",       "zh": "姿势",     "catalog_category": "characters"},
    "depth":    {"file": "depths",      "zh": "深度姿势", "catalog_category": "characters"},
    "portrait": {"file": "portraits",   "zh": "人像",     "catalog_category": "characters"},
    "expr":     {"file": "expressions", "zh": "表情",     "catalog_category": "characters"},
    "hair":     {"file": "hair",        "zh": "发型",     "catalog_category": "characters"},
    "dyn":      {"file": "dynasties",   "zh": "历代服饰", "catalog_category": "outfits"},
    "prop":     {"file": "props",       "zh": "道具",     "catalog_category": "scenes"},
    "furn":     {"file": "furniture",   "zh": "家具",     "catalog_category": "scenes"},
}


class PoseWearAdapter:
    """Zero-Node pure-Python client for PoseWear's published 12-collection catalog."""

    def __init__(self, site: str = PUBLISHED_SITE, cache_dir: Path | str | None = None):
        self.site = site.rstrip("/") + "/"
        self.cache_dir = Path(cache_dir) if cache_dir else Path(__file__).resolve().parent.parent / "data" / "cache" / "posewear"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._index: dict[str, Any] | None = None

    def _load_index(self, refresh: bool = False) -> dict[str, Any]:
        cache_file = self.cache_dir / "index.json"
        if not refresh and self._index:
            return self._index
        if not refresh and cache_file.is_file():
            self._index = json.loads(cache_file.read_text(encoding="utf-8"))
            return self._index

        with httpx.Client(timeout=25, follow_redirects=True) as c:
            html = c.get(self.site).text
            m = re.search(r'<script\b[^>]*\bsrc=["\']((?:/assets/app\.[a-f0-9]+|/?app)\.js)["\']', html)
            if not m:
                raise RuntimeError("无法解析 PoseWear 前端脚本地址")
            app_js_url = urljoin(self.site, m.group(1))
            script = c.get(app_js_url).text

        files: dict[str, str] = {}
        for match in re.finditer(r'["\']((?:/assets/)?([a-z]+)(?:\.([a-f0-9]+))?\.json)["\']', script):
            files[match.group(2)] = urljoin(self.site, match.group(1))

        asset_match = re.search(r'\bconst AH=["\']([^"\']*)["\']', script)
        asset_host = urljoin(self.site, asset_match.group(1)) if asset_match and asset_match.group(1) else self.site

        idx = {"site": self.site, "asset_host": asset_host.rstrip("/") + "/", "files": files}
        cache_file.write_text(json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8")
        self._index = idx
        return idx

    def read_collection(self, collection: str, refresh: bool = False) -> list[dict[str, Any]]:
        if collection not in COLLECTIONS:
            raise ValueError(f"未知 PoseWear 图库: {collection}，可选 {list(COLLECTIONS)}")
        file_key = COLLECTIONS[collection]["file"]
        cache_file = self.cache_dir / f"{file_key}.json"
        if not refresh and cache_file.is_file():
            payload = json.loads(cache_file.read_text(encoding="utf-8"))
            return payload if isinstance(payload, list) else payload.get("items", [])

        idx = self._load_index(refresh=refresh)
        url = idx["files"].get(file_key)
        if not url:
            raise RuntimeError(f"PoseWear 目录缺少 {file_key}.json")
        with httpx.Client(timeout=30, follow_redirects=True) as c:
            r = c.get(url)
            r.raise_for_status()
            text = r.text
        cache_file.write_text(text, encoding="utf-8")
        payload = json.loads(text)
        return payload if isinstance(payload, list) else payload.get("items", [])

    def _resolve_image_urls(self, item: dict[str, Any]) -> list[str]:
        idx = self._load_index()
        host = idx["asset_host"]
        raw_urls: list[str] = []
        # PoseWear compact schema: o=original png, i=full webp, m=medium, t=thumb, a=angles list
        if isinstance(item.get("a"), list):
            for entry in item["a"]:
                if isinstance(entry, str):
                    raw_urls.append(entry)
                elif isinstance(entry, dict):
                    for k in ("o", "i", "m", "t", "url", "src"):
                        if entry.get(k):
                            raw_urls.append(str(entry[k]))
                            break
        for field in ("o", "i", "m", "t", "img", "image", "url", "src", "path", "file", "thumb"):
            val = item.get(field)
            if isinstance(val, str) and val:
                raw_urls.append(val)
                if field in ("o", "i"):
                    break
        for field in ("imgs", "images", "urls", "files", "thumbs"):
            val = item.get(field)
            if isinstance(val, list):
                for x in val:
                    if isinstance(x, str):
                        raw_urls.append(x)
                    elif isinstance(x, dict):
                        u = x.get("o") or x.get("i") or x.get("url") or x.get("src") or x.get("img") or x.get("path")
                        if u:
                            raw_urls.append(str(u))
        resolved = []
        for u in dict.fromkeys(raw_urls):
            if u.startswith("http://") or u.startswith("https://"):
                resolved.append(u)
            else:
                resolved.append(urljoin(host, u.lstrip("/")))
        return resolved

    def search(self, collection: str = "costume", keyword: str = "", limit: int = 12, refresh: bool = False) -> list[dict[str, Any]]:
        items = self.read_collection(collection, refresh=refresh)
        kw = keyword.strip().lower()
        terms = [t for t in re.split(r"[\s,，]+", kw) if t]
        matches: list[dict[str, Any]] = []
        for it in items:
            if it.get("adult") or it.get("nsfw"):
                continue
            blob = json.dumps(it, ensure_ascii=False).lower()
            if terms and not all(t in blob for t in terms):
                continue
            urls = self._resolve_image_urls(it)
            matches.append({
                "collection": collection,
                "id": str(it.get("id") or it.get("code") or ""),
                "title": str(it.get("zh") or it.get("name_zh") or it.get("title") or it.get("name") or it.get("en") or it.get("id") or ""),
                "en": str(it.get("en") or it.get("name_en") or ""),
                "category": str(it.get("cat") or it.get("category") or ""),
                "prompt_zh": str(it.get("p_zh") or it.get("prompt_zh") or it.get("zh") or ""),
                "prompt_en": str(it.get("p_en") or it.get("prompt_en") or it.get("en") or ""),
                "urls": urls,
                "angle_count": len(urls),
            })
            if len(matches) >= limit:
                break
        return matches

    def download_to_catalog(
        self,
        collection: str,
        item_id: str,
        angle: int = 0,
        tag: str = "sweet",
        catalog: AssetCatalog | None = None,
    ) -> dict[str, Any]:
        items = self.read_collection(collection)
        found = next((x for x in items if str(x.get("id") or x.get("code") or "") == str(item_id)), None)
        if not found:
            raise ValueError(f"在 PoseWear/{collection} 中未找到条目: {item_id}")
        urls = self._resolve_image_urls(found)
        if not urls:
            raise ValueError(f"条目 {item_id} 不包含可下载图片地址")
        chosen_url = urls[min(max(0, angle), len(urls) - 1)]

        cat = catalog or AssetCatalog()
        target_category = COLLECTIONS[collection]["catalog_category"]
        dest_dir = cat.root / target_category / tag
        dest_dir.mkdir(parents=True, exist_ok=True)
        ext = Path(chosen_url.split("?")[0]).suffix.lower()
        if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
            ext = ".jpg"
        safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(item_id))
        dest = dest_dir / f"pw_{collection}_{safe_id}_{angle}{ext}"

        with httpx.Client(timeout=30, follow_redirects=True) as c:
            r = c.get(chosen_url)
            r.raise_for_status()
            dest.write_bytes(r.content)

        title = str(found.get("zh") or found.get("name_zh") or found.get("title") or item_id)
        prompt_hint = str(found.get("p_zh") or found.get("prompt_zh") or found.get("zh") or found.get("en") or "")
        return cat.register(dest, category=target_category, tag=tag, title=title, prompt_hint=prompt_hint, copy_file=False)
