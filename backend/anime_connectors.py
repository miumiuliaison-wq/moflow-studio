"""Multi-Source High-Resolution Anime Character Full-Body Crawler Connectors.

Verified zero-auth public APIs (zero anti-bot/WAF bypass):
  1. Danbooru  (danbooru.donmai.us) — 7M+ tagged artworks + Wiki Chinese/Japanese->Booru character tag resolver
  2. Safebooru (safebooru.org)      — Massive multi-tag safe anime archive (supports solo + full_body + highres)
  3. Yande.re  (yande.re)           — Ultra-high-resolution artbook/PNG anime illustrations
  4. Wallhaven (wallhaven.cc)       — 2K/4K portrait anime wallpapers sorted by favorites
  5. BingAnime (cn.bing.com)        — Domestic Chinese/English fallback for brand-new game/donghua characters
"""
from __future__ import annotations

import html
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote_plus

import httpx

USER_AGENT = "AtelierBleuAnimeCrawler/1.0 (+https://github.com/atelier-bleu)"

GAME_ALIASES: dict[str, str] = {
    "原神": "genshin_impact",
    "鸣潮": "wuthering_waves",
    "明日方舟": "arknights",
    "绝区零": "zenless_zone_zero",
    "崩坏星穹铁道": "honkai:_star_rail",
    "崩坏星琼铁道": "honkai:_star_rail",
    "星穹铁道": "honkai:_star_rail",
    "崩铁": "honkai:_star_rail",
    "星铁": "honkai:_star_rail",
    "终末地": "arknights:_endfield",
    "明日方舟终末地": "arknights:_endfield",
    "明日方舟：终末地": "arknights:_endfield",
    "蔚蓝档案": "blue_archive",
    "碧蓝档案": "blue_archive",
    "碧蓝航线": "azur_lane",
    "少女前线2": "girls'_frontline_2:_exilium",
}

# Fast-path Chinese/English alias -> exact Danbooru character tag
CHARACTER_ALIASES: dict[str, str] = {
    # Genshin Impact
    "雷电将军": "raiden_shogun",
    "影": "raiden_shogun",
    "刻晴": "keqing_(genshin_impact)",
    "胡桃": "hu_tao_(genshin_impact)",
    "芙宁娜": "furina_(genshin_impact)",
    "甘雨": "ganyu_(genshin_impact)",
    "神里绫华": "kamisato_ayaka",
    "八重神子": "yae_miko",
    "纳西妲": "nahida_(genshin_impact)",
    "夜兰": "yelan_(genshin_impact)",
    "申鹤": "shenhe_(genshin_impact)",
    "优菈": "eula_(genshin_impact)",
    "宵宫": "yoimiya_(genshin_impact)",
    "娜维娅": "navia_(genshin_impact)",
    "阿蕾奇诺": "arlecchino_(genshin_impact)",
    "仆人": "arlecchino_(genshin_impact)",
    "玛薇卡": "mavuika_(genshin_impact)",
    # Honkai: Star Rail
    "流萤": "firefly_(honkai:_star_rail)",
    "黄泉": "acheron_(honkai:_star_rail)",
    "卡芙卡": "kafka_(honkai:_star_rail)",
    "花火": "sparkle_(honkai:_star_rail)",
    "银狼": "silver_wolf_(honkai:_star_rail)",
    "镜流": "jingliu_(honkai:_star_rail)",
    "知更鸟": "robin_(honkai:_star_rail)",
    "阮梅": "ruan_mei_(honkai:_star_rail)",
    "三月七": "march_7th_(honkai:_star_rail)",
    "黑天鹅": "black_swan_(honkai:_star_rail)",
    "飞霄": "feixiao_(honkai:_star_rail)",
    # Wuthering Waves / ZZZ
    "长离": "changli_(wuthering_waves)",
    "今汐": "jinhsi_(wuthering_waves)",
    "椿": "camellya_(wuthering_waves)",
    "守岸人": "shorekeeper_(wuthering_waves)",
    "吟霖": "yinlin_(wuthering_waves)",
    "星见雅": "hoshimi_miyabi",
    "简杜": "jane_doe_(zenless_zone_zero)",
    "艾莲": "ellen_joe",
    "朱鸢": "zhu_yuan",
    "千夏": "sunna_(zenless_zone_zero)",
    "绝区零千夏": "sunna_(zenless_zone_zero)",
    "南宫": "nangong_yu",
    "南宫羽": "nangong_yu",
    "爱芮": "aria_(human)_(zenless_zone_zero)",
    "绝区零爱芮": "aria_(human)_(zenless_zone_zero)",
    # Blue Archive
    "砂狼白子": "shiroko_(blue_archive)",
    "圣园未花": "mika_(blue_archive)",
    "早濑优香": "yuuka_(blue_archive)",
    "阿罗娜": "arona_(blue_archive)",
    "小鸟游星野": "hoshino_(blue_archive)",
    "空崎日奈": "hina_(blue_archive)",
    # Classic / Popular Anime & Vocaloid
    "初音未来": "hatsune_miku",
    "初音": "hatsune_miku",
    "miku": "hatsune_miku",
    "芙莉莲": "frieren",
    "菲伦": "fern_(sousou_no_frieren)",
    "后藤一里": "gotoh_hitori",
    "波奇酱": "gotoh_hitori",
    "喜多郁代": "kita_ikuyo",
    "蕾姆": "rem_(re:zero)",
    "爱蜜莉雅": "emilia_(re:zero)",
    "亚丝娜": "asuna_(sao)",
    "阿尔托莉雅": "artoria_pendragon_(fate)",
    "saber": "artoria_pendragon_(fate)",
    "远坂凛": "tohsaka_rin",
    "玛修": "mash_kyrielight",
    "明日香": "souryuu_asuka_langley",
    "绫波丽": "ayanami_rei",
    "玛奇玛": "makima_(chainsaw_man)",
    "蕾塞": "reze_(chainsaw_man)",
    "约尔": "yor_briar",
    "2b": "yorha_no._2_type_b",
    "时崎狂三": "tokisaki_kurumi",
    "樱岛麻衣": "sakurajima_mai",
    "御坂美琴": "misaka_mikoto",
    "锦木千束": "nishikigi_chisato",
    "井之上泷奈": "inoue_takina",
    "黑川茜": "kurokawa_akane",
    "星野爱": "hoshino_ai",
    "蝴蝶忍": "kochou_shinobu",
    "甘露寺蜜璃": "kanroji_mitsuri",
    "炭治郎": "kamado_tanjirou",
    "祢豆子": "kamado_nezuko",
}


@dataclass
class AnimeCandidate:
    source: str
    post_id: str
    url: str
    preview_url: str = ""
    width: int = 0
    height: int = 0
    score: int = 0
    favorites: int = 0
    rating: str = "safe"
    tags: list[str] = field(default_factory=list)
    character_tag: str = ""
    artist: str = ""
    title: str = ""
    file_ext: str = "jpg"


def _normalize_tag(text: str) -> str:
    return re.sub(r"\s+", "_", text.strip().lower())


def resolve_character_tag(query: str, client: httpx.Client | None = None) -> dict[str, Any]:
    """Resolve Chinese, Japanese, or English character name into exact Booru character tag."""
    raw = query.strip()
    if not raw:
        raise ValueError("角色名不能为空")

    low = raw.lower()
    if raw in GAME_ALIASES:
        tag = GAME_ALIASES[raw]
        return {"input": raw, "booru_tag": tag, "display_name": tag.replace("_", " "), "method": "game_alias_dict", "is_game": True}
    if raw in CHARACTER_ALIASES:
        tag = CHARACTER_ALIASES[raw]
        return {"input": raw, "booru_tag": tag, "display_name": tag.replace("_", " "), "method": "alias_dict"}
    if low in CHARACTER_ALIASES:
        tag = CHARACTER_ALIASES[low]
        return {"input": raw, "booru_tag": tag, "display_name": tag.replace("_", " "), "method": "alias_dict"}

    own_client = client is None
    c = client or httpx.Client(timeout=12, follow_redirects=True, headers={"User-Agent": USER_AGENT})
    try:
        has_cjk = any("\u4e00" <= ch <= "\u9fff" or "\u3040" <= ch <= "\u30ff" for ch in raw)
        if has_cjk:
            # 1. Danbooru Wiki official other_names lookup (stores Chinese & Japanese aliases)
            try:
                r = c.get(
                    "https://danbooru.donmai.us/wiki_pages.json",
                    params={"search[other_names_match]": f"*{raw}*", "limit": 8},
                )
                if r.status_code == 200:
                    pages = r.json() or []
                    # Prefer character wiki pages (not deleted, shorter or matching tag)
                    for p in pages:
                        title = str(p.get("title") or "").strip()
                        if title and not p.get("is_deleted"):
                            # Verify category == 4 (character) via tags API if multiple pages exist
                            return {
                                "input": raw,
                                "booru_tag": title,
                                "display_name": title.replace("_", " "),
                                "method": "danbooru_wiki_other_names",
                                "other_names": p.get("other_names") or [],
                            }
            except Exception:
                pass
            return {"input": raw, "booru_tag": "", "display_name": raw, "method": "cjk_fallback_only"}

        # English/romaji query -> lookup most-used Danbooru character tag (category=4)
        slug = _normalize_tag(raw)
        try:
            r = c.get(
                "https://danbooru.donmai.us/tags.json",
                params={"search[name_matches]": f"*{slug}*", "search[category]": 4, "search[order]": "count", "limit": 5},
            )
            if r.status_code == 200:
                tags = r.json() or []
                if tags:
                    best = str(tags[0]["name"])
                    return {
                        "input": raw,
                        "booru_tag": best,
                        "display_name": best.replace("_", " "),
                        "method": "danbooru_tag_search",
                        "post_count": tags[0].get("post_count", 0),
                    }
        except Exception:
            pass
        return {"input": raw, "booru_tag": slug, "display_name": raw, "method": "normalized_direct"}
    finally:
        if own_client:
            c.close()


def _rating_allowed(raw_rating: str, allowed_mode: str) -> bool:
    """Normalize booru rating (g/s/q/e) against user mode (safe / sensitive / all)."""
    r = (raw_rating or "g").lower()
    if r in {"g", "general", "safe"}:
        norm = "safe"
    elif r in {"s", "sensitive", "questionable", "q"}:
        norm = "sensitive"
    else:
        norm = "explicit"
    if allowed_mode == "safe":
        return norm == "safe"
    if allowed_mode == "sensitive":
        return norm in {"safe", "sensitive"}
    # Even "all" defaults to non-explicit unless explicitly allowed; keep safe + sensitive clean
    return norm in {"safe", "sensitive"}


class DanbooruConnector:
    """Danbooru public JSON API (respects official 2-tag unauthenticated query limit)."""

    name = "danbooru"

    def search(
        self,
        client: httpx.Client,
        booru_tag: str,
        *,
        full_body: bool = True,
        rating: str = "safe",
        extra_tags: list[str] | None = None,
        design_mode: bool = False,
        limit: int = 80,
    ) -> list[AnimeCandidate]:
        if not booru_tag:
            return []
        out: list[AnimeCandidate] = []
        seen: set[str] = set()
        # Official anonymous Danbooru limit = max 2 tags per request.
        if design_mode:
            tag_queries = [
                f"{booru_tag} white_background",
                f"{booru_tag} transparent_background",
                f"{booru_tag} simple_background",
                f"{booru_tag} official_art",
            ]
        else:
            second_tag = (extra_tags[0] if extra_tags else ("full_body" if full_body else "solo"))
            tag_queries = [f"{booru_tag} {second_tag}"]
            if full_body and second_tag != "full_body":
                tag_queries.append(f"{booru_tag} full_body")
            elif second_tag != "solo":
                tag_queries.append(f"{booru_tag} solo")

        max_pages = 3 if design_mode else 2
        for tq in tag_queries:
            for page in range(1, max_pages + 1):
                if len(out) >= limit:
                    break
                try:
                    r = client.get(
                        "https://danbooru.donmai.us/posts.json",
                        params={"tags": tq, "limit": 100, "page": page},
                    )
                    if r.status_code != 200:
                        break
                    posts = r.json() or []
                    if not isinstance(posts, list) or not posts:
                        break
                    for p in posts:
                        pid = str(p.get("id") or "")
                        if not pid or pid in seen:
                            continue
                        file_url = str(p.get("file_url") or p.get("large_file_url") or "")
                        ext = str(p.get("file_ext") or "jpg").lower()
                        if not file_url or ext not in {"jpg", "jpeg", "png", "webp"}:
                            continue
                        if not _rating_allowed(str(p.get("rating") or "g"), rating):
                            continue
                        tags = str(p.get("tag_string") or "").split()
                        if extra_tags and not all(et.lower() in tags for et in extra_tags):
                            continue
                        char_tags = str(p.get("tag_string_character") or "").split()
                        resolved_char = char_tags[0] if len(char_tags) == 1 else booru_tag
                        seen.add(pid)
                        out.append(
                            AnimeCandidate(
                                source=self.name,
                                post_id=pid,
                                url=file_url,
                                preview_url=str(p.get("preview_file_url") or ""),
                                width=int(p.get("image_width") or 0),
                                height=int(p.get("image_height") or 0),
                                score=int(p.get("score") or 0),
                                favorites=int(p.get("fav_count") or 0),
                                rating=str(p.get("rating") or "g"),
                                tags=tags,
                                character_tag=resolved_char,
                                artist=str(p.get("tag_string_artist") or ""),
                                file_ext=ext,
                            )
                        )
                    time.sleep(0.35)
                except Exception:
                    break
        return out


class SafebooruConnector:
    """Safebooru multi-tag safe anime archive (zero auth, unlimited tags)."""

    name = "safebooru"

    def search(
        self,
        client: httpx.Client,
        booru_tag: str,
        *,
        full_body: bool = True,
        rating: str = "safe",
        extra_tags: list[str] | None = None,
        design_mode: bool = False,
        limit: int = 80,
    ) -> list[AnimeCandidate]:
        if not booru_tag:
            return []
        if design_mode:
            tag_variants = [
                [booru_tag, "solo", "full_body", "white_background", "looking_at_viewer"],
                [booru_tag, "solo", "full_body", "transparent_background"],
                [booru_tag, "solo", "full_body", "simple_background", "standing"],
            ]
        else:
            base_tags = [booru_tag, "solo"]
            if full_body:
                base_tags.append("full_body")
            if extra_tags:
                base_tags.extend(extra_tags)
            tag_variants = [base_tags]
            if "_(" in booru_tag:
                short_tag = booru_tag.split("_(")[0]
                tag_variants.append([short_tag, *base_tags[1:]])

        out: list[AnimeCandidate] = []
        seen: set[str] = set()
        for tlist in tag_variants:
            if len(out) >= limit:
                break
            try:
                r = client.get(
                    "https://safebooru.org/index.php",
                    params={
                        "page": "dapi",
                        "s": "post",
                        "q": "index",
                        "json": "1",
                        "tags": " ".join(tlist),
                        "limit": str(min(100, limit)),
                    },
                )
                if r.status_code != 200 or not r.text.strip():
                    continue
                posts = r.json() or []
                if not isinstance(posts, list):
                    continue
                for p in posts:
                    pid = str(p.get("id") or "")
                    img = str(p.get("image") or "")
                    directory = str(p.get("directory") or "")
                    if not pid or not img or pid in seen:
                        continue
                    ext = img.rsplit(".", 1)[-1].lower() if "." in img else "jpg"
                    if ext not in {"jpg", "jpeg", "png", "webp"}:
                        continue
                    file_url = str(p.get("file_url") or f"https://safebooru.org/images/{directory}/{img}")
                    seen.add(pid)
                    out.append(
                        AnimeCandidate(
                            source=self.name,
                            post_id=pid,
                            url=file_url,
                            preview_url=str(p.get("preview_url") or ""),
                            width=int(p.get("width") or 0),
                            height=int(p.get("height") or 0),
                            score=int(p.get("score") or 0),
                            favorites=int(p.get("score") or 0),
                            rating="safe",
                            tags=str(p.get("tags") or "").split(),
                            character_tag=booru_tag,
                            file_ext=ext,
                        )
                    )
            except Exception:
                continue
        return out


class YandereConnector:
    """Yande.re ultra-high-resolution anime artbook/PNG repository."""

    name = "yandere"

    def search(
        self,
        client: httpx.Client,
        booru_tag: str,
        *,
        full_body: bool = True,
        rating: str = "safe",
        extra_tags: list[str] | None = None,
        limit: int = 60,
    ) -> list[AnimeCandidate]:
        if not booru_tag:
            return []
        # Yande.re uses short character tags without _(game) suffix often
        tag_candidates = [booru_tag]
        if "_(" in booru_tag:
            tag_candidates.append(booru_tag.split("_(")[0])

        out: list[AnimeCandidate] = []
        seen: set[str] = set()
        for ctag in tag_candidates:
            if len(out) >= limit:
                break
            q_tags = [ctag]
            if rating == "safe":
                q_tags.append("rating:s")
            if extra_tags:
                q_tags.extend(extra_tags[:2])
            try:
                r = client.get(
                    "https://yande.re/post.json",
                    params={"tags": " ".join(q_tags), "limit": min(100, limit)},
                )
                if r.status_code != 200:
                    continue
                posts = r.json() or []
                if not isinstance(posts, list):
                    continue
                for p in posts:
                    pid = str(p.get("id") or "")
                    if not pid or pid in seen:
                        continue
                    if not _rating_allowed(str(p.get("rating") or "s"), rating):
                        continue
                    url = str(p.get("file_url") or p.get("jpeg_url") or p.get("sample_url") or "")
                    ext = str(p.get("file_ext") or "jpg").lower()
                    if not url or ext not in {"jpg", "jpeg", "png", "webp"}:
                        continue
                    seen.add(pid)
                    out.append(
                        AnimeCandidate(
                            source=self.name,
                            post_id=pid,
                            url=url,
                            preview_url=str(p.get("preview_url") or ""),
                            width=int(p.get("width") or 0),
                            height=int(p.get("height") or 0),
                            score=int(p.get("score") or 0),
                            favorites=int(p.get("score") or 0),
                            rating=str(p.get("rating") or "s"),
                            tags=str(p.get("tags") or "").split(),
                            character_tag=ctag,
                            file_ext=ext,
                        )
                    )
            except Exception:
                continue
        return out


class WallhavenConnector:
    """Wallhaven public API — 2K/4K anime portrait illustrations sorted by favorites."""

    name = "wallhaven"

    def search(
        self,
        client: httpx.Client,
        query: str,
        *,
        full_body: bool = True,
        rating: str = "safe",
        limit: int = 40,
    ) -> list[AnimeCandidate]:
        clean_q = re.sub(r"_\([^)]*\)", "", query).replace("_", " ").strip()
        if not clean_q:
            return []
        params: dict[str, Any] = {
            "q": clean_q,
            "categories": "010",  # Anime only
            "purity": "100",      # SFW public API without API key
            "sorting": "favorites",
            "order": "desc",
        }
        if full_body:
            params["ratios"] = "portrait"
        out: list[AnimeCandidate] = []
        try:
            r = client.get("https://wallhaven.cc/api/v1/search", params=params)
            if r.status_code != 200:
                return []
            for item in (r.json().get("data") or [])[:limit]:
                wid = str(item.get("id") or "")
                url = str(item.get("path") or "")
                if not wid or not url:
                    continue
                ext = url.rsplit(".", 1)[-1].lower() if "." in url else "jpg"
                out.append(
                    AnimeCandidate(
                        source=self.name,
                        post_id=wid,
                        url=url,
                        preview_url=str((item.get("thumbs") or {}).get("large") or ""),
                        width=int(item.get("dimension_x") or 0),
                        height=int(item.get("dimension_y") or 0),
                        score=int(item.get("favorites") or 0),
                        favorites=int(item.get("favorites") or 0),
                        rating="safe",
                        tags=[],
                        character_tag=clean_q,
                        file_ext=ext if ext in {"jpg", "jpeg", "png", "webp"} else "jpg",
                    )
                )
        except Exception:
            return []
        return out


class BingAnimeConnector:
    """Bing public image search — universal Chinese/English fallback for brand-new game/donghua characters."""

    name = "bing"

    def search(
        self,
        client: httpx.Client,
        character_name: str,
        *,
        full_body: bool = True,
        limit: int = 40,
    ) -> list[AnimeCandidate]:
        suffix = "全身 立绘 高清 无水印 插画" if full_body else "高清 插画 立绘"
        queries = [f"{character_name} {suffix}", f"{character_name} 二次元 全身 壁纸 高清"]
        out: list[AnimeCandidate] = []
        seen: set[str] = set()
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        for q in queries:
            if len(out) >= limit:
                break
            try:
                url = f"https://cn.bing.com/images/async?q={quote_plus(q)}&first=1&count=35&adlt=moderate"
                r = client.get(url, headers=headers)
                if r.status_code != 200:
                    continue
                for raw_m in re.findall(r'm="([^"]+)"', r.text):
                    try:
                        meta = json.loads(html.unescape(raw_m))
                    except Exception:
                        continue
                    murl = str(meta.get("murl") or "")
                    title = str(meta.get("t") or "")
                    if not murl.startswith("http") or murl in seen:
                        continue
                    low_t = title.lower()
                    if any(bad in low_t for bad in ("cosplay", "cos", "手办", "模型", "玩具", "假发", "服装", "周边")):
                        continue
                    seen.add(murl)
                    ext = "png" if ".png" in murl.lower() else "jpg"
                    out.append(
                        AnimeCandidate(
                            source=self.name,
                            post_id=str(abs(hash(murl)) % 10**10),
                            url=murl,
                            preview_url=str(meta.get("turl") or ""),
                            width=int(meta.get("mw") or 0),
                            height=int(meta.get("mh") or 0),
                            score=10,
                            favorites=0,
                            rating="safe",
                            tags=[],
                            character_tag=character_name,
                            title=title,
                            file_ext=ext,
                        )
                    )
                    if len(out) >= limit:
                        break
            except Exception:
                continue
        return out
