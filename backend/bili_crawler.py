"""Upgraded Bilibili multi-modal crawler (Viral-Ranked Videos + Articles + Opus Carousels + Captions).

Builds on the verified public Bilibili Chrome-TLS + buvid3/buvid4 SPI session (zero login required):
- Videos: Multi-order search (`totalrank`, `click`, `stow`, `pubdate`) + `/x/web-interface/view`
  enrichment (full desc caption + exact stat view/like/coin/favorite/share/reply) ranked by
  Bilibili's recommendation signals (triple-action rate + like rate + freshness).
- Image-Text Carousels & Copywriting:
  1) `search_type=article` (专栏图文 + 高清配图提取 + 完整文案)
  2) `x/polymer/web-dynamic/v1/opus/feed/space` (优质穿搭/美女 UP 主图文动态 + 原图数组 + 文案)
- Cross-library triple deduplication (ID + SHA256 + 3-frame perceptual dHash).
"""
from __future__ import annotations

import hashlib
import html
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

import certifi
import cv2
from curl_cffi import requests
from PIL import Image

from .scene_vision_filter import BROAD_EXCLUDE_WORDS
from .viral_ranker import CrawledPost, extract_hashtags, rank_candidates, score_post

ROOT = Path(__file__).resolve().parent.parent


def parse_bili_duration(val: Any) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    text = str(val or "").strip()
    if ":" in text:
        parts = [int(p) for p in text.split(":") if p.isdigit()]
        if len(parts) == 2:
            return float(parts[0] * 60 + parts[1])
        if len(parts) == 3:
            return float(parts[0] * 3600 + parts[1] * 60 + parts[2])
    return float(text) if text.isdigit() else 0.0


def strip_html(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", str(raw or ""))
    txt = html.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def build_bili_session() -> requests.Session:
    ca = Path(tempfile.gettempdir()) / "moflow_cacert.pem"
    if not ca.exists():
        shutil.copy2(certifi.where(), ca)
    s = requests.Session(impersonate="chrome124", verify=str(ca))
    s.headers.update({
        "Referer": "https://www.bilibili.com/",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    for attempt in range(3):
        try:
            spi = s.get("https://api.bilibili.com/x/frontend/finger/spi", timeout=15).json()
            if spi.get("code") == 0:
                data = spi.get("data") or {}
                if data.get("b_3"):
                    s.cookies.set("buvid3", data["b_3"], domain=".bilibili.com")
                if data.get("b_4"):
                    s.cookies.set("buvid4", data["b_4"], domain=".bilibili.com")
                break
        except Exception:
            if attempt < 2:
                time.sleep(1.2)
    return s


def search_bili_videos(
    session: requests.Session,
    keyword: str,
    *,
    orders: tuple[str, ...] = ("totalrank", "click", "stow"),
    pages: int = 2,
    min_duration: float = 5.0,
    max_duration: float = 45.0,
    exclude_words: tuple[str, ...] = BROAD_EXCLUDE_WORDS,
    required_any_tokens: tuple[str, ...] = (),
    enrich_top: int = 24,
) -> list[CrawledPost]:
    """Search Bilibili videos across recommendation sort orders, enrich stats/captions, and rank."""
    by_bvid: dict[str, CrawledPost] = {}

    for order in orders:
        for page in range(1, pages + 1):
            try:
                r = session.get(
                    "https://api.bilibili.com/x/web-interface/search/type",
                    params={
                        "search_type": "video",
                        "keyword": keyword,
                        "order": order,
                        "duration": "1",  # <10min
                        "page": str(page),
                    },
                    timeout=20,
                )
                if r.status_code != 200:
                    break
                body = r.json()
                if body.get("code") != 0:
                    break
                results = (body.get("data") or {}).get("result") or []
                if not results:
                    break
                for item in results:
                    bvid = str(item.get("bvid") or "").strip()
                    if not bvid or bvid in by_bvid:
                        continue
                    title = strip_html(item.get("title") or "")
                    tag_str = str(item.get("tag") or "")
                    desc = strip_html(item.get("description") or "")
                    low = f"{title} {tag_str}".lower()
                    if any(w in low for w in exclude_words):
                        continue
                    if required_any_tokens:
                        scene_blob = f"{title} {tag_str} {desc}".lower()
                        if not any(tok.lower() in scene_blob for tok in required_any_tokens):
                            continue
                    dur = parse_bili_duration(item.get("duration"))
                    if dur and not (min_duration <= dur <= max_duration):
                        continue
                    tag_raw = [t.strip() for t in tag_str.split(",") if t.strip()]
                    pic = str(item.get("pic") or "")
                    if pic.startswith("//"):
                        pic = "https:" + pic
                    stats = {
                        "view": int(item.get("play") or 0),
                        "like": int(item.get("like") or 0),
                        "favorite": int(item.get("favorites") or 0),
                        "reply": int(item.get("review") or 0),
                        "coin": 0,
                        "share": 0,
                    }
                    caption = f"{title}\n{desc}".strip() if desc and desc != title else title
                    post = CrawledPost(
                        platform="bilibili",
                        post_id=bvid,
                        media_type="video",
                        title=title,
                        caption_full=caption,
                        hashtags=extract_hashtags(caption, tag_raw),
                        author=str(item.get("author") or ""),
                        author_id=str(item.get("mid") or ""),
                        source_url=f"https://www.bilibili.com/video/{bvid}",
                        cover_url=pic,
                        duration=dur,
                        published_ts=int(item.get("pubdate") or 0),
                        stats=stats,
                    )
                    score_post(post)
                    by_bvid[bvid] = post
            except Exception:
                break
            time.sleep(0.35)

    # Pre-rank and enrich top candidates via /x/web-interface/view for exact full caption + triple stats
    prelim = rank_candidates(list(by_bvid.values()))
    for post in prelim[:enrich_top]:
        try:
            vr = session.get(
                "https://api.bilibili.com/x/web-interface/view",
                params={"bvid": post.post_id},
                timeout=15,
            )
            if vr.status_code == 200:
                vbody = vr.json()
                if vbody.get("code") == 0:
                    data = vbody.get("data") or {}
                    stat = data.get("stat") or {}
                    dim = data.get("dimension") or {}
                    full_desc = strip_html(data.get("desc") or "")
                    post.stats = {
                        "view": int(stat.get("view") or post.stats.get("view", 0)),
                        "like": int(stat.get("like") or post.stats.get("like", 0)),
                        "coin": int(stat.get("coin") or 0),
                        "favorite": int(stat.get("favorite") or post.stats.get("favorite", 0)),
                        "share": int(stat.get("share") or 0),
                        "reply": int(stat.get("reply") or post.stats.get("reply", 0)),
                    }
                    post.width = int(dim.get("width") or 0)
                    post.height = int(dim.get("height") or 0)
                    post.duration = float(data.get("duration") or post.duration)
                    if full_desc and full_desc not in post.caption_full:
                        post.caption_full = f"{post.title}\n{full_desc}".strip()
                        post.hashtags = extract_hashtags(post.caption_full, post.hashtags)
                    score_post(post)
            time.sleep(0.2)
        except Exception:
            continue

    return rank_candidates(prelim)


def parse_bili_opus_items(raw_json: dict[str, Any], host_mid: str = "") -> list[CrawledPost]:
    """Parse Bilibili /x/polymer/web-dynamic/v1/opus/feed/space JSON into CrawledPost carousels."""
    items = ((raw_json.get("data") or {}).get("items") or []) if isinstance(raw_json, dict) else []
    posts: list[CrawledPost] = []
    for item in items:
        opus_id = str(item.get("opus_id") or "").strip()
        if not opus_id:
            continue
        content = strip_html((item.get("content") or {}).get("text") if isinstance(item.get("content"), dict) else str(item.get("content") or ""))
        img_urls: list[str] = []
        cover = item.get("cover") or {}
        if isinstance(cover, dict) and cover.get("url"):
            u = str(cover["url"])
            img_urls.append("https:" + u if u.startswith("//") else u)
        for pic in item.get("pics") or []:
            u = str(pic.get("url") if isinstance(pic, dict) else pic or "")
            if u:
                img_urls.append("https:" + u if u.startswith("//") else u)
        img_urls = list(dict.fromkeys(u for u in img_urls if u.startswith("http")))
        if not img_urls:
            continue
        stat = item.get("stat") or {}
        post = CrawledPost(
            platform="bilibili",
            post_id=f"opus_{opus_id}",
            media_type="carousel",
            title=content[:120] or f"opus_{opus_id}",
            caption_full=content,
            hashtags=extract_hashtags(content),
            author_id=str(host_mid or ""),
            source_url=f"https://www.bilibili.com/opus/{opus_id}",
            cover_url=img_urls[0],
            image_urls=img_urls,
            stats={
                "like": int(stat.get("like") or 0) if str(stat.get("like") or "").isdigit() else 0,
                "view": int(stat.get("view") or 0) if str(stat.get("view") or "").isdigit() else 0,
            },
        )
        score_post(post)
        posts.append(post)
    return posts


def fetch_bili_opus_space(session: requests.Session, host_mid: str | int, limit: int = 15) -> list[CrawledPost]:
    """Fetch image-text opus dynamics from a creator's Bilibili space."""
    try:
        r = session.get(
            "https://api.bilibili.com/x/polymer/web-dynamic/v1/opus/feed/space",
            params={"host_mid": str(host_mid), "type": "all", "page": "1"},
            timeout=20,
        )
        if r.status_code != 200:
            return []
        posts = parse_bili_opus_items(r.json(), host_mid=str(host_mid))
        return rank_candidates(posts)[:limit]
    except Exception:
        return []


def search_bili_articles(
    session: requests.Session,
    keyword: str,
    *,
    order: str = "click",
    pages: int = 2,
    max_articles: int = 15,
) -> list[CrawledPost]:
    """Search Bilibili article (专栏图文) posts and extract full copywriting + HD images."""
    posts: list[CrawledPost] = []
    seen: set[str] = set()
    for page in range(1, pages + 1):
        if len(posts) >= max_articles:
            break
        try:
            r = session.get(
                "https://api.bilibili.com/x/web-interface/search/type",
                params={"search_type": "article", "keyword": keyword, "order": order, "page": str(page)},
                timeout=20,
            )
            if r.status_code != 200:
                break
            body = r.json()
            if body.get("code") != 0:
                break
            results = (body.get("data") or {}).get("result") or []
            if not results:
                break
            for item in results:
                if len(posts) >= max_articles:
                    break
                cvid = str(item.get("id") or "").strip()
                if not cvid or cvid in seen:
                    continue
                seen.add(cvid)
                title = strip_html(item.get("title") or "")
                low = title.lower()
                if any(w in low for w in BROAD_EXCLUDE_WORDS):
                    continue
                desc = strip_html(item.get("desc") or "")
                img_urls: list[str] = []
                for u in item.get("image_urls") or []:
                    u_s = str(u or "").strip()
                    if u_s.startswith("//"):
                        u_s = "https:" + u_s
                    if u_s.startswith("http"):
                        img_urls.append(u_s)
                # Fetch article page to collect full inline HD images & copywriting if needed
                page_url = f"https://www.bilibili.com/read/cv{cvid}"
                try:
                    pr = session.get(page_url, timeout=15)
                    if pr.status_code == 200:
                        found_imgs = re.findall(
                            r'(?:https?:)?//i[0-2]\.hdslb\.com/bfs/(?:article|new_dyn|opus)/[A-Za-z0-9_./-]+\.(?:jpg|jpeg|png|webp)',
                            pr.text,
                            flags=re.I,
                        )
                        for u in found_imgs:
                            norm = "https:" + u if u.startswith("//") else u
                            if norm not in img_urls:
                                img_urls.append(norm)
                except Exception:
                    pass
                img_urls = list(dict.fromkeys(img_urls))[:12]
                if not img_urls:
                    continue
                caption = f"{title}\n{desc}".strip() if desc else title
                post = CrawledPost(
                    platform="bilibili",
                    post_id=f"cv{cvid}",
                    media_type="carousel",
                    title=title,
                    caption_full=caption,
                    hashtags=extract_hashtags(caption),
                    author=str(item.get("author") or ""),
                    author_id=str(item.get("mid") or ""),
                    source_url=page_url,
                    cover_url=img_urls[0],
                    image_urls=img_urls,
                    published_ts=int(item.get("pub_time") or 0),
                    stats={
                        "view": int(item.get("view") or 0),
                        "like": int(item.get("like") or 0),
                        "reply": int(item.get("reply") or 0),
                        "favorite": int(item.get("like") or 0) // 4,
                    },
                )
                score_post(post)
                posts.append(post)
                time.sleep(0.25)
        except Exception:
            break
    return rank_candidates(posts)


def download_bili_video(session: requests.Session, bvid: str, dest: Path) -> bool:
    """Download highest available single-stream MP4 for a Bilibili bvid."""
    vr = session.get("https://api.bilibili.com/x/web-interface/view", params={"bvid": bvid}, timeout=20).json()
    if vr.get("code") != 0:
        return False
    cid = (vr.get("data") or {}).get("cid")
    if not cid:
        return False
    pr = session.get(
        "https://api.bilibili.com/x/player/playurl",
        params={"bvid": bvid, "cid": str(cid), "qn": "80", "fnval": "1", "platform": "html5", "high_quality": "1"},
        timeout=20,
    ).json()
    durl = (pr.get("data") or {}).get("durl") or []
    if not durl:
        return False
    mp4_url = durl[0].get("url")
    if not mp4_url:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    resp = session.get(
        mp4_url,
        headers={"Referer": f"https://www.bilibili.com/video/{bvid}"},
        timeout=90,
        stream=True,
    )
    if resp.status_code != 200:
        return False
    with dest.open("wb") as f:
        for chunk in resp.iter_content(65536):
            if chunk:
                f.write(chunk)
    return dest.is_file() and dest.stat().st_size > 40_000


def download_carousel_images(
    session: requests.Session,
    image_urls: list[str],
    dest_dir: Path,
    *,
    referer: str = "https://www.bilibili.com/",
    max_images: int = 9,
) -> list[Path]:
    """Download ordered carousel images, validate integrity, and drop tiny icons/duplicates."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    seen_sha: set[str] = set()
    for url in image_urls:
        if len(saved) >= max_images:
            break
        try:
            r = session.get(url, headers={"Referer": referer}, timeout=25)
            if r.status_code != 200 or len(r.content) < 15_000:
                continue
            sha = hashlib.sha256(r.content).hexdigest()
            if sha in seen_sha:
                continue
            tmp = dest_dir / f"_tmp_{len(saved)+1}.bin"
            tmp.write_bytes(r.content)
            with Image.open(tmp) as im:
                if min(im.width, im.height) < 400:
                    tmp.unlink(missing_ok=True)
                    continue
                out = dest_dir / f"{len(saved)+1:02d}.jpg"
                im.convert("RGB").save(out, format="JPEG", quality=92, optimize=True)
            tmp.unlink(missing_ok=True)
            seen_sha.add(sha)
            saved.append(out)
        except Exception:
            continue
    return saved


def compute_video_dhashes(path: Path) -> list[int]:
    """3-frame perceptual 64-bit dHash signature (20%/50%/80%) for cross-library dedup."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return []
    hashes: list[int] = []
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        indices = [max(0, int(total * f)) for f in (0.2, 0.5, 0.8)] if total > 5 else [0]
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
            bits = 0
            for y in range(8):
                row = small[y]
                for x in range(8):
                    bits = (bits << 1) | (1 if int(row[x]) > int(row[x + 1]) else 0)
            hashes.append(bits)
    finally:
        cap.release()
    return hashes


def is_visual_duplicate(new_hashes: list[int], existing: list[list[int]], max_hamming: int = 8) -> bool:
    if not new_hashes:
        return False
    for old in existing:
        if len(old) != len(new_hashes):
            continue
        matches = sum(1 for a, b in zip(new_hashes, old) if (a ^ b).bit_count() <= max_hamming)
        if matches >= 2 or (len(new_hashes) == 1 and matches == 1):
            return True
    return False


def extract_bvid(source_or_path: str | Path) -> str:
    m = re.search(r"(BV[0-9A-Za-z]{8,12})", str(source_or_path or ""))
    return m.group(1) if m else ""


def resolve_bili_creator(session: requests.Session, source_or_path: str | Path) -> dict[str, Any]:
    """Resolve a Bilibili creator's mid & name from a local video filename, BVID, URL, or numeric mid."""
    raw = str(source_or_path or "").strip()
    if raw.isdigit():
        return {"mid": raw, "name": f"up_{raw}", "bvid": ""}
    bvid = extract_bvid(raw)
    if not bvid:
        raise ValueError(f"无法从输入中提取 BVID 或 UP 主 MID: {raw}")
    r = session.get("https://api.bilibili.com/x/web-interface/view", params={"bvid": bvid}, timeout=20).json()
    if r.get("code") != 0:
        raise RuntimeError(f"查询 BVID {bvid} 失败: {r.get('message')}")
    data = r.get("data") or {}
    owner = data.get("owner") or {}
    mid = str(owner.get("mid") or "").strip()
    if not mid:
        raise RuntimeError(f"未获取到 BVID {bvid} 的作者 MID")
    return {
        "mid": mid,
        "name": str(owner.get("name") or f"up_{mid}"),
        "bvid": bvid,
        "source_title": str(data.get("title") or ""),
    }


def parse_medialist_items(
    raw_json: dict[str, Any],
    *,
    creator_mid: str = "",
    creator_name: str = "",
    min_duration: float = 5.0,
    max_duration: float = 60.0,
    keyword_filter: str = "",
    exclude_words: tuple[str, ...] = BROAD_EXCLUDE_WORDS,
) -> tuple[list[CrawledPost], str, bool, int]:
    """Parse /x/v2/medialist/resource/list response into (posts, next_oid, has_more, total_count)."""
    data = (raw_json.get("data") or {}) if isinstance(raw_json, dict) else {}
    ml = data.get("media_list") or []
    has_more = bool(data.get("has_more"))
    total_count = int(data.get("total_count") or 0)
    next_oid = str(ml[-1].get("id") or "") if ml else ""

    kw = keyword_filter.strip().lower()
    posts: list[CrawledPost] = []
    for item in ml:
        bvid = str(item.get("bv_id") or "").strip()
        if not bvid:
            continue
        title = strip_html(item.get("title") or "")
        intro = strip_html(item.get("intro") or "")
        blob_low = f"{title} {intro}".lower()
        if any(w in blob_low for w in exclude_words):
            continue
        if kw and kw not in blob_low:
            continue
        dur = float(item.get("duration") or 0)
        if dur and not (min_duration <= dur <= max_duration):
            continue
        cnt = item.get("cnt_info") or {}
        upper = item.get("upper") or {}
        cover = str(item.get("cover") or "")
        if cover.startswith("//"):
            cover = "https:" + cover
        caption = f"{title}\n{intro}".strip() if (intro and intro != "-" and intro != title) else title
        post = CrawledPost(
            platform="bilibili",
            post_id=bvid,
            media_type="video",
            title=title,
            caption_full=caption,
            hashtags=extract_hashtags(caption),
            author=str(upper.get("name") or creator_name or ""),
            author_id=str(upper.get("mid") or creator_mid or ""),
            source_url=f"https://www.bilibili.com/video/{bvid}",
            cover_url=cover,
            duration=dur,
            published_ts=int(item.get("pubtime") or 0),
            stats={
                "view": int(cnt.get("play") or 0),
                "like": int(cnt.get("thumb_up") or 0),
                "coin": int(cnt.get("coin") or 0),
                "favorite": int(cnt.get("collect") or 0),
                "share": int(cnt.get("share") or 0),
                "reply": int(cnt.get("reply") or 0),
            },
        )
        score_post(post)
        posts.append(post)
    return posts, next_oid, has_more, total_count


def iter_bili_creator_videos(
    session: requests.Session,
    mid: str | int,
    *,
    creator_name: str = "",
    sort_field: str = "2",  # 1=最新, 2=最多播放, 3=最多收藏
    start_oid: str = "",
    max_pages: int = 0,  # 0 = all pages until exhausted
    page_size: int = 30,
    min_duration: float = 5.0,
    max_duration: float = 60.0,
    keyword_filter: str = "",
    exclude_words: tuple[str, ...] = BROAD_EXCLUDE_WORDS,
):
    """Stream all videos of a Bilibili creator via public medialist cursor pagination.

    Yields `(page_num, total_count, next_oid, posts)` so callers can checkpoint progress.
    """
    oid = start_oid
    page_num = 0
    seen_oids: set[str] = set()
    while True:
        if max_pages > 0 and page_num >= max_pages:
            break
        page_num += 1
        r = session.get(
            "https://api.bilibili.com/x/v2/medialist/resource/list",
            params={
                "type": "1",
                "biz_id": str(mid),
                "oid": oid,
                "otype": "2",
                "ps": str(page_size),
                "direction": "false",
                "desc": "true",
                "sort_field": str(sort_field),
                "tid": "0",
                "with_current": "false",
            },
            headers={"Referer": f"https://space.bilibili.com/{mid}/video"},
            timeout=20,
        )
        if r.status_code != 200:
            break
        body = r.json()
        if body.get("code") != 0:
            break
        posts, next_oid, has_more, total_count = parse_medialist_items(
            body,
            creator_mid=str(mid),
            creator_name=creator_name,
            min_duration=min_duration,
            max_duration=max_duration,
            keyword_filter=keyword_filter,
            exclude_words=exclude_words,
        )
        yield page_num, total_count, next_oid, posts
        if not has_more or not next_oid or next_oid in seen_oids:
            break
        seen_oids.add(next_oid)
        oid = next_oid
        time.sleep(0.45)
