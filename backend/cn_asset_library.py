"""Domestic Chinese High-Quality Scene, Character/Portrait, and Outfit Asset Library.

Uses live-verified, watermark-filtered public domestic sources (zero CAPTCHA bypass):
1. Huaban public search API (`api.huaban.com/search/file` + `gd-hbimg.huaban.com`):
   Pre-filters by native width/height directly in JSON before downloading (1080p-2K+ assets).
2. Watermark-filtered Bing CN domestic image index (`cn.bing.com/images/async`):
   Strictly blocks commercial watermark stock domains (Nipic nximg/ntimg, 58pic, 699pic, VCG, etc.).
3. Open-source zero-watermark flat-lay garment dataset (`forgeml/viton_hd` via HF Datasets Server).

All downloaded images pass pure-CPU resolution, sharpness, scene/portrait/outfit QC, and
perceptual dHash deduplication, and emit numbered review grids for fast human approval.
"""
from __future__ import annotations

import hashlib
import html
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import cv2
import httpx
import numpy as np
from curl_cffi import requests
from PIL import Image, ImageDraw

from .outfit_connectors import build_http_session
from .outfit_qc import _get_face_cascade, imread_unicode, make_headless_crop

LibraryCategory = Literal["scenes", "characters", "outfits"]

WATERMARK_BLOCK_DOMAINS: tuple[str, ...] = (
    "nximg.cn", "ntimg.cn", "nipic.com", "58pic.com", "699pic.com", "vcg.com",
    "veer.com", "quanjing.com", "ooopic.com", "ibaotu.com", "tukuppt.com",
    "shutterstock.com", "gettyimages.com", "istockphoto.com", "alamy.com",
    "123rf.com", "dreamstime.com", "photock", "shetu", "qiantu", "redocn.com",
    "huitu.com", "ivsky.com", "tooopen.com", "pconline.com.cn", "bing.net",
    "th.bing.com", "gstatic.com", "googleusercontent.com", "qpic.cn/mmbiz_gif",
)

BAD_TITLE_TOKENS: tuple[str, ...] = (
    "水印", "素材网", "千图", "摄图", "昵图", "视觉中国", "矢量", "平面图", "户型图",
    "CAD", "施工图", "海报", "宣传单", "广告", "logo", "图标", "卡通", "插画",
    "动漫", "二次元", "漫画", "游戏", "男装", "男士", "童装", "儿童", "宝宝", "婚纱照广告",
)


@dataclass
class AssetCandidate:
    url: str
    title: str
    source: str
    sub_tag: str
    category: LibraryCategory
    width: int = 0
    height: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


def is_clean_url(url: str) -> bool:
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        return False
    low = u.lower()
    host = (urlparse(low).hostname or "")
    if any(bad in host or bad in low for bad in WATERMARK_BLOCK_DOMAINS):
        return False
    if any(tok in low for tok in ("watermark", "shuiyin", "_wm.", "/wm/")):
        return False
    return True


def is_clean_title(title: str) -> bool:
    low = (title or "").lower()
    return not any(tok.lower() in low for tok in BAD_TITLE_TOKENS)


def compute_image_dhash(path: Path | str) -> int:
    bgr = imread_unicode(path)
    if bgr is None:
        return 0
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    bits = 0
    for y in range(8):
        row = small[y]
        for x in range(8):
            bits = (bits << 1) | (1 if int(row[x]) > int(row[x + 1]) else 0)
    return bits


def is_dhash_duplicate(new_hash: int, existing_hashes: list[int], max_hamming: int = 6) -> bool:
    if not new_hash:
        return False
    return any((new_hash ^ old).bit_count() <= max_hamming for old in existing_hashes if old)


def fetch_huaban_hd(
    session: requests.Session,
    query: str,
    *,
    category: LibraryCategory,
    sub_tag: str,
    min_short_edge: int = 720,
    orientation: Literal["any", "portrait", "landscape"] = "any",
    pages: int = 2,
    limit: int = 25,
) -> list[AssetCandidate]:
    """Query public Huaban search API and pre-filter by native pixel dimensions before downloading."""
    out: list[AssetCandidate] = []
    seen: set[str] = set()
    for page in range(1, pages + 1):
        if len(out) >= limit:
            break
        try:
            r = session.get(
                "https://api.huaban.com/search/file",
                params={"text": query, "per_page": "40", "page": str(page)},
                headers={"Referer": "https://huaban.com/"},
                timeout=15,
            )
            if r.status_code != 200:
                break
            pins = (r.json() or {}).get("pins") or []
            if not pins:
                break
            for p in pins:
                fobj = p.get("file") or {}
                key = str(fobj.get("key") or "").strip()
                w = int(fobj.get("width") or 0)
                h = int(fobj.get("height") or 0)
                if not key:
                    continue
                if w and h:
                    if min(w, h) < min_short_edge:
                        continue
                    ratio = w / float(max(h, 1))
                    if orientation == "portrait" and not (0.42 <= ratio <= 0.92):
                        continue
                    if orientation == "landscape" and not (1.05 <= ratio <= 2.3):
                        continue
                    if ratio < 0.35 or ratio > 2.6:
                        continue  # skip long stitched banners/collages
                title = str(p.get("raw_text") or (p.get("board") or {}).get("title") or query).strip()
                if not is_clean_title(title):
                    continue
                url = f"https://gd-hbimg.huaban.com/{key}"
                if url in seen or not is_clean_url(url):
                    continue
                seen.add(url)
                out.append(AssetCandidate(
                    url=url,
                    title=title[:80],
                    source="huaban",
                    sub_tag=sub_tag,
                    category=category,
                    width=w,
                    height=h,
                ))
                if len(out) >= limit:
                    break
        except Exception:
            break
        time.sleep(0.35)
    # Prefer highest resolution first
    out.sort(key=lambda c: min(c.width, c.height), reverse=True)
    return out


def fetch_bing_cn_clean(
    session: requests.Session,
    query: str,
    *,
    category: LibraryCategory,
    sub_tag: str,
    limit: int = 20,
) -> list[AssetCandidate]:
    """Query Bing CN image index with strict commercial watermark-domain blocking."""
    out: list[AssetCandidate] = []
    seen: set[str] = set()
    try:
        r = session.get(
            "https://cn.bing.com/images/async",
            params={"q": query, "first": "1", "count": "40", "mmasync": "1"},
            headers={"Referer": "https://cn.bing.com/images/search"},
            timeout=15,
        )
        if r.status_code != 200:
            return out
        matches = re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;.*?t&quot;:&quot;([^&]*?)&quot;', r.text)
        if not matches:
            matches = [(u, query) for u in re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;', r.text)]
        for raw_url, raw_title in matches:
            url = html.unescape(raw_url).strip()
            if url in seen or not is_clean_url(url):
                continue
            title = html.unescape(raw_title).strip() or query
            if not is_clean_title(title):
                continue
            seen.add(url)
            out.append(AssetCandidate(
                url=url,
                title=title[:80],
                source="bing_cn_clean",
                sub_tag=sub_tag,
                category=category,
            ))
            if len(out) >= limit:
                break
    except Exception:
        pass
    return out


def fetch_hf_viton_candidates(count: int = 4, offset: int = 0) -> list[AssetCandidate]:
    """Fetch clean 1024x768 flat-lay garment URLs from forgeml/viton_hd via HF Datasets Server."""
    out: list[AssetCandidate] = []
    try:
        with httpx.Client(timeout=25, follow_redirects=True, trust_env=False) as client:
            r = client.get(
                "https://datasets-server.huggingface.co/rows",
                params={"dataset": "forgeml/viton_hd", "config": "default", "split": "train", "offset": offset, "length": max(count * 2, 10)},
            )
            if r.status_code != 200:
                return out
            for entry in (r.json() or {}).get("rows") or []:
                row = entry.get("row") or {}
                cloth = row.get("cloth") or row.get("image") or {}
                src = str(cloth.get("src") or "").strip()
                if not src.startswith("http"):
                    continue
                cap = str(row.get("caption") or f"viton_flatlay_{entry.get('row_idx', 0)}")
                out.append(AssetCandidate(
                    url=src,
                    title=cap[:80],
                    source="hf_viton_hd",
                    sub_tag="flatlay",
                    category="outfits",
                    width=int(cloth.get("width") or 768),
                    height=int(cloth.get("height") or 1024),
                    extra={"is_flatlay": True},
                ))
                if len(out) >= count:
                    break
    except Exception:
        pass
    return out


def _detect_faces_boxes(bgr: np.ndarray) -> list[tuple[int, int, int, int]]:
    cascade = _get_face_cascade()
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    min_dim = max(48, int(min(bgr.shape[:2]) * 0.07))
    faces = cascade.detectMultiScale(gray, scaleFactor=1.12, minNeighbors=5, minSize=(min_dim, min_dim))
    return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces] if len(faces) else []


def _sharpness(bgr: np.ndarray) -> float:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    return round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 1)


def audit_cn_scene_image(
    path: Path | str,
    *,
    min_short_edge: int = 720,
    min_sharpness: float = 30.0,
    require_empty: bool = True,
) -> dict[str, Any]:
    """Pure-CPU audit for domestic empty scene plates (HD, sharp, zero faces/passersby)."""
    bgr = imread_unicode(path)
    if bgr is None:
        return {"passed": False, "reasons": ["图片无法解码"]}
    h, w = bgr.shape[:2]
    ratio = w / float(max(h, 1))
    sharp = _sharpness(bgr)
    faces = _detect_faces_boxes(bgr)
    reasons: list[str] = []
    if min(w, h) < min_short_edge:
        reasons.append(f"分辨率过低 ({w}x{h})")
    if ratio < 0.40 or ratio > 2.35:
        reasons.append(f"长宽比异常 ({w}x{h})")
    if sharp < min_sharpness:
        reasons.append(f"清晰度偏低 ({sharp})")
    if require_empty and len(faces) > 0:
        reasons.append(f"画面检测到人物 ({len(faces)} 张人脸)，非纯空景")
    return {
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "width": w,
        "height": h,
        "sharpness": sharp,
        "faces": len(faces),
        "dhash": compute_image_dhash(path),
    }


def audit_cn_portrait_image(
    path: Path | str,
    *,
    min_short_edge: int = 720,
    min_sharpness: float = 28.0,
) -> dict[str, Any]:
    """Pure-CPU audit for domestic vertical HD single-person face-clear portrait reference."""
    bgr = imread_unicode(path)
    if bgr is None:
        return {"passed": False, "reasons": ["图片无法解码"]}
    h, w = bgr.shape[:2]
    ratio = w / float(max(h, 1))
    sharp = _sharpness(bgr)
    faces = _detect_faces_boxes(bgr)
    reasons: list[str] = []
    if min(w, h) < min_short_edge:
        reasons.append(f"分辨率过低 ({w}x{h})")
    if not (0.42 <= ratio <= 0.92):
        reasons.append(f"非竖屏人像比例 ({w}x{h})")
    if sharp < min_sharpness:
        reasons.append(f"画面偏模糊 ({sharp})")
    if len(faces) == 0:
        reasons.append("未检测到清晰正面人脸")
    elif len(faces) > 1:
        reasons.append(f"检测到多人 ({len(faces)} 张人脸)")
    return {
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "width": w,
        "height": h,
        "sharpness": sharp,
        "faces": len(faces),
        "dhash": compute_image_dhash(path),
    }


def audit_cn_outfit_image(
    path: Path | str,
    *,
    min_short_edge: int = 600,
    min_sharpness: float = 25.0,
    is_flatlay: bool = False,
    headless_out: Path | None = None,
) -> dict[str, Any]:
    """Pure-CPU audit for domestic fashion outfit images (model full-body + auto headless crop, or flat-lay)."""
    bgr = imread_unicode(path)
    if bgr is None:
        return {"passed": False, "reasons": ["图片无法解码"]}
    h, w = bgr.shape[:2]
    ratio = w / float(max(h, 1))
    sharp = _sharpness(bgr)
    faces = _detect_faces_boxes(bgr)
    reasons: list[str] = []
    if min(w, h) < min_short_edge:
        reasons.append(f"分辨率过低 ({w}x{h})")
    if not (0.40 <= ratio <= 1.25):
        reasons.append(f"服装比例异常 ({w}x{h})")
    if sharp < min_sharpness:
        reasons.append(f"画面偏模糊 ({sharp})")
    if not is_flatlay and len(faces) > 1:
        reasons.append(f"检测到多人 ({len(faces)} 张人脸)")

    headless_path = ""
    if not reasons and not is_flatlay and headless_out is not None and len(faces) == 1:
        fx, fy, fw, fh = faces[0]
        neck_y_ratio = min(0.45, max(0.08, (fy + fh * 1.15) / float(max(h, 1))))
        if make_headless_crop(path, headless_out, neck_y_ratio):
            headless_path = str(headless_out)

    return {
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "width": w,
        "height": h,
        "sharpness": sharp,
        "faces": len(faces),
        "is_flatlay": is_flatlay,
        "headless": headless_path,
        "dhash": compute_image_dhash(path),
    }


def download_image_bytes(session: requests.Session, url: str, *, referer: str = "", timeout: int = 18) -> bytes | None:
    hdrs = {"Referer": referer} if referer else {}
    try:
        r = session.get(url, headers=hdrs, timeout=timeout)
        if r.status_code != 200 or len(r.content) < 12_000 or len(r.content) > 18_000_000:
            return None
        ct = (r.headers.get("content-type") or "").lower()
        if ct and "image" not in ct and "octet-stream" not in ct:
            return None
        return r.content
    except Exception:
        return None


def build_review_grid(
    entries: list[dict[str, Any]],
    out_path: Path | str,
    *,
    cols: int = 5,
    thumb_w: int = 300,
    thumb_h: int = 420,
) -> Path | None:
    """Render a numbered high-clarity contact sheet (#01 1152x2048 [tag]) for user review."""
    tiles: list[Image.Image] = []
    for idx, item in enumerate(entries, 1):
        p = Path(str(item.get("path") or ""))
        if not p.is_file():
            continue
        try:
            with Image.open(p) as im:
                rgb = im.convert("RGB")
                rgb.thumbnail((thumb_w, thumb_h - 30), Image.Resampling.LANCZOS)
                canvas = Image.new("RGB", (thumb_w, thumb_h), (20, 20, 22))
                canvas.paste(rgb, ((thumb_w - rgb.width) // 2, 30 + (thumb_h - 30 - rgb.height) // 2))
                draw = ImageDraw.Draw(canvas)
                draw.rectangle([0, 0, thumb_w, 30], fill=(12, 12, 14))
                w = item.get("width", im.width)
                h = item.get("height", im.height)
                tag = str(item.get("sub_tag") or "")[:14]
                draw.text((8, 8), f"#{idx:02d} {w}x{h} [{tag}]", fill=(255, 240, 140))
                tiles.append(canvas)
        except Exception:
            continue
    if not tiles:
        return None
    use_cols = min(cols, len(tiles))
    rows = (len(tiles) + use_cols - 1) // use_cols
    sheet = Image.new("RGB", (use_cols * thumb_w, rows * thumb_h), (20, 20, 22))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % use_cols) * thumb_w, (i // use_cols) * thumb_h))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, format="JPEG", quality=92)
    return out
