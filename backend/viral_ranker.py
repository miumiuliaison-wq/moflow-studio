"""Platform recommendation-signal viral ranker & searchable copywriting corpus.

Scores candidates from Douyin, Kuaishou, and Bilibili using each platform's
documented engagement hierarchy (Share > Collect >= Comment > Like + freshness
velocity) and stores structured captions/hashtags into a reusable JSONL corpus.
"""
from __future__ import annotations

import json
import math
import os
import re
from tempfile import NamedTemporaryFile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CORPUS_PATH = ROOT / "data" / "library" / "copywriting_corpus.jsonl"

PlatformName = str
COMMERCE_PLATFORMS = {"taobao", "douyin_mall", "jd", "pdd", "1688", "booth", "commerce"}
SIGNAL_ALIASES = {
    "like": ("like", "likes", "digg_count", "realLikeCount", "likeCount", "likedCount"),
    "comment": ("comment", "comments", "comment_count", "commentCount", "reply", "review"),
    "collect": ("collect", "collect_count", "collectCount", "collectedCount", "favorite", "favorites"),
    "share": ("share", "share_count", "shareCount", "shares"),
    "coin": ("coin", "coins"),
    "views": ("views", "view", "viewCount", "play", "play_count", "playCount"),
    "followers": ("followers", "follower_count", "followerCount", "fanCount", "fans"),
    "sales": ("sales", "saleCount", "soldCount", "sold"),
    "review": ("review", "reviewCount", "ratingCount")
}
MediaKind = Literal["video", "carousel", "image"]


def extract_hashtags(text: str, extra: list[str] | None = None) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    for raw in extra or []:
        t = str(raw or "").strip().lstrip("#").strip()
        if t and t not in seen:
            seen.add(t)
            tags.append(t)
    for m in re.findall(r"#([^\s#@#\[\]【】]{1,40})", str(text or "")):
        t = m.strip()
        if t and t not in seen:
            seen.add(t)
            tags.append(t)
    return tags


def extract_hook_line(caption: str) -> str:
    clean = re.sub(r"#[^\s#]+", "", str(caption or "")).strip()
    if not clean:
        return ""
    first = re.split(r"[\r\n。！？!?]+", clean, maxsplit=1)[0].strip()
    return first[:80]


def _to_int(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, (int, float)):
        return max(0, int(value))
    s = str(value).strip().replace(",", "")
    if not s:
        return 0
    mult = 1.0
    if s.endswith(("万", "w", "W")):
        mult = 10_000.0
        s = s[:-1]
    elif s.endswith(("亿",)):
        mult = 100_000_000.0
        s = s[:-1]
    elif s.endswith(("k", "K")):
        mult = 1_000.0
        s = s[:-1]
    try:
        return max(0, int(float(s) * mult))
    except ValueError:
        return 0


def _age_days(published_ts: int | float | str | None, now_ts: float | None = None) -> float | None:
    if published_ts is None or published_ts == "":
        return None
    now_val = time.time() if now_ts is None else float(now_ts)
    try:
        if isinstance(published_ts, (int, float)):
            ts = float(published_ts)
            if ts > 1e12:
                ts /= 1000.0
        else:
            s = str(published_ts).strip()
            if s.isdigit():
                ts = float(s)
                if ts > 1e12:
                    ts /= 1000.0
            else:
                ts = datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        return max(0.0, (now_val - ts) / 86400.0)
    except Exception:
        return None


def freshness_factor(age_days: float | None) -> float:
    """Boost recent rising hits while softly decaying stale multi-year posts."""
    if age_days is None:
        return 1.0
    if age_days <= 3:
        return 1.35
    if age_days <= 14:
        return 1.22
    if age_days <= 45:
        return 1.08
    if age_days <= 180:
        return 0.95
    if age_days <= 365:
        return 0.82
    return 0.68


class CrawledPost(BaseModel):
    model_config = ConfigDict(extra="allow")
    platform: PlatformName
    post_id: str
    media_type: MediaKind = "video"
    title: str = ""
    caption_full: str = ""
    hashtags: list[str] = Field(default_factory=list)
    hook_line: str = ""
    author: str = ""
    author_id: str = ""
    source_url: str = ""
    cover_url: str = ""
    video_urls: list[str] = Field(default_factory=list)
    image_urls: list[str] = Field(default_factory=list)
    duration: float = 0.0
    width: int = 0
    height: int = 0
    published_ts: int = 0
    stats: dict[str, int] = Field(default_factory=dict)
    viral_score: float = 0.0
    engagement_ratios: dict[str, float] = Field(default_factory=dict)
    scene_tag: str = ""
    vision_tags: dict[str, Any] = Field(default_factory=dict)
    traffic: dict[str, Any] = Field(default_factory=dict)
    reuse_license: str = ""
    series: list[dict[str, float]] = Field(default_factory=list)


def observed_counts(raw: dict[str, Any]) -> dict[str, int]:
    signals: dict[str, int] = {}
    for signal, keys in SIGNAL_ALIASES.items():
        for key in keys:
            value = raw.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                continue
            if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?[万亿kKwW]?", str(value).strip().replace(",", "")):
                try:
                    signals[signal] = _to_int(value)
                except OverflowError:
                    continue
                break
    return signals


def score_traffic(post: CrawledPost, config, *, at: float, match: float = 0, feedback: float = 0) -> dict[str, Any]:
    """Rank observable proxies and distinguish snapshot momentum from measured velocity."""
    stats = observed_counts(post.stats)
    commerce = post.platform in COMMERCE_PLATFORMS
    weights = config.weights.get(post.platform, config.weights["commerce" if commerce else "default"])
    weighted = sum(stats[k] * weight for k, weight in weights.items() if k in stats)
    engagement = sum(stats.get(k, 0) for k in ("like", "comment", "collect", "share", "coin"))
    age = _age_days(post.published_ts, at) if 0 < post.published_ts <= at + 300 else None
    hours = age * 24 if age is not None else None
    velocity = weighted / max(hours, 6) if hours is not None and weights.keys() & stats.keys() else None
    velocity_kind = "snapshot_per_hour" if velocity is not None else "missing"
    points = sorted((s["ts"], score) for s in post.series if 0 < s.get("ts", 0) <= at
                    and (score := s.get("weighted")) is not None and math.isfinite(score) and score >= 0)
    if len(points) >= 2 and points[-1][0] - points[-2][0] >= 300 and points[-1][1] >= points[-2][1]:
        velocity = (points[-1][1] - points[-2][1]) / ((points[-1][0] - points[-2][0]) / 3600)
        velocity_kind = "observed_delta_per_hour"
    fan_ratio = engagement / max(stats["followers"], 500) if "followers" in stats and not commerce else None
    view_rate = engagement / stats["views"] if stats.get("views", 0) > 0 and not commerce else None
    in_window = hours is not None and config.min_age_hours <= hours <= config.max_age_hours
    freshness = (1 if in_window else 0.48 if hours is None else 0.72 if hours < config.min_age_hours else 0.32)
    text = f"{post.title} {post.caption_full}".lower()
    style = min(6, sum(2 for term in config.commerce_style_terms if term in text)) if commerce else 0
    score = freshness * (
        9 * math.log10(1 + weighted) + 9 * math.log10(1 + (velocity or 0))
        + 9 * math.log10(1 + (fan_ratio or 0)) + 7 * min(1, view_rate or 0)
    ) + 10 * match + style + feedback
    score = round(min(100, score), 3)
    reason = ""
    if re.search(config.bait_pattern, text, re.I):
        reason = "engagement_bait"
    elif commerce and re.search(config.commerce_reject_pattern, text, re.I):
        reason = "commerce_low_quality"
    elif "like" in stats and stats.get("comment", 0) >= max(30, 3 * stats["like"]):
        reason = "comment_like_imbalance"
    elif not weights.keys() & stats.keys():
        reason = "no_observed_engagement"
    elif score < config.min_score:
        reason = "below_score_threshold"

    tracked = ("sales", "review") if commerce else ("views", "followers")
    missing = [key for key in tracked if key not in stats]
    if hours is None:
        missing.append("published_ts")
    confidence = ("low" if hours is None or not weights.keys() & stats.keys()
                  else "medium" if missing else "high")
    post.viral_score = score
    post.hashtags = extract_hashtags(post.caption_full or post.title, post.hashtags)
    post.hook_line = post.hook_line or extract_hook_line(post.caption_full or post.title)
    post.traffic = {
        "score": score, "confidence": confidence, "missing": missing, "observed": stats,
        "missing_weighted_metrics": sorted(weights.keys() - stats.keys()),
        "hours_since_publish": round(hours, 2) if hours is not None else None,
        "in_rising_window": in_window, "weighted_engagement": weighted,
        "velocity_per_hour": round(velocity, 4) if velocity is not None else None,
        "velocity_kind": velocity_kind, "engagement_per_follower": fan_ratio,
        "engagement_per_view": view_rate, "persona_match": match, "feedback_bonus": feedback,
        "rejection": reason,
    }
    return post.traffic


def score_douyin(stats: dict[str, Any], published_ts: int | float | None = None, now_ts: float | None = None) -> tuple[float, dict[str, float]]:
    """Douyin 2025-2026 ranking proxy: Share > Collect > Comment > Digg + rising freshness."""
    digg = _to_int(stats.get("digg_count") or stats.get("like") or stats.get("likes"))
    collect = _to_int(stats.get("collect_count") or stats.get("favorite"))
    share = _to_int(stats.get("share_count") or stats.get("share"))
    comment = _to_int(stats.get("comment_count") or stats.get("comment"))

    denom = digg + 50.0
    share_ratio = share / denom
    collect_ratio = collect / denom
    comment_ratio = comment / denom

    base = math.log10(1.0 + digg)
    engagement_boost = 1.0 + 3.5 * share_ratio + 2.5 * collect_ratio + 1.5 * comment_ratio
    age = _age_days(published_ts, now_ts)
    fresh = freshness_factor(age)
    # Rising dark-horse bonus: fresh <=14d post with strong collect/share density
    rising_bonus = 1.15 if (age is not None and age <= 14 and digg >= 300 and (collect_ratio + share_ratio) >= 0.25) else 1.0
    score = round(base * engagement_boost * fresh * rising_bonus * 10.0, 2)
    return score, {
        "share_to_like": round(share_ratio, 4),
        "collect_to_like": round(collect_ratio, 4),
        "comment_to_like": round(comment_ratio, 4),
        "freshness": round(fresh, 3),
    }


def score_kuaishou(stats: dict[str, Any], published_ts: int | float | None = None, now_ts: float | None = None) -> tuple[float, dict[str, float]]:
    """Kuaishou ranking proxy: social comment density + effective like-to-view rate + freshness."""
    like = _to_int(stats.get("realLikeCount") or stats.get("likeCount") or stats.get("like"))
    view = _to_int(stats.get("viewCount") or stats.get("view") or stats.get("play"))
    comment = _to_int(stats.get("commentCount") or stats.get("comment"))
    share = _to_int(stats.get("shareCount") or stats.get("share"))

    comment_ratio = comment / (like + 40.0)
    like_rate = like / max(float(view), 500.0) if view > 0 else 0.0
    share_ratio = share / (like + 40.0)

    base = math.log10(1.0 + max(like, int(view * 0.03)))
    engagement_boost = 1.0 + 2.8 * comment_ratio + 6.0 * min(like_rate, 0.35) + 3.0 * share_ratio
    fresh = freshness_factor(_age_days(published_ts, now_ts))
    score = round(base * engagement_boost * fresh * 10.0, 2)
    return score, {
        "comment_to_like": round(comment_ratio, 4),
        "like_to_view": round(like_rate, 4),
        "share_to_like": round(share_ratio, 4),
        "freshness": round(fresh, 3),
    }


def score_bilibili(stats: dict[str, Any], published_ts: int | float | None = None, now_ts: float | None = None) -> tuple[float, dict[str, float]]:
    """Bilibili ranking proxy: triple-action (favorite/coin/share) rate + like rate + freshness."""
    view = _to_int(stats.get("view") or stats.get("play"))
    like = _to_int(stats.get("like"))
    coin = _to_int(stats.get("coin"))
    fav = _to_int(stats.get("favorite") or stats.get("favorites"))
    share = _to_int(stats.get("share"))
    reply = _to_int(stats.get("reply") or stats.get("review") or stats.get("comment"))

    denom = max(float(view), 500.0)
    triple_rate = (fav + 1.5 * coin + 2.0 * share) / denom
    like_rate = like / denom
    reply_rate = reply / denom

    base = math.log10(1.0 + max(view, like * 15))
    engagement_boost = 1.0 + 12.0 * min(triple_rate, 0.5) + 4.0 * min(like_rate, 0.3) + 5.0 * min(reply_rate, 0.2)
    fresh = freshness_factor(_age_days(published_ts, now_ts))
    score = round(base * engagement_boost * fresh * 10.0, 2)
    return score, {
        "triple_rate": round(triple_rate, 4),
        "like_rate": round(like_rate, 4),
        "reply_rate": round(reply_rate, 4),
        "freshness": round(fresh, 3),
    }


def score_post(post: CrawledPost, now_ts: float | None = None) -> CrawledPost:
    if post.platform == "douyin":
        sc, ratios = score_douyin(post.stats, post.published_ts, now_ts)
    elif post.platform == "kuaishou":
        sc, ratios = score_kuaishou(post.stats, post.published_ts, now_ts)
    elif post.platform == "bilibili":
        sc, ratios = score_bilibili(post.stats, post.published_ts, now_ts)
    else:
        sc, ratios = score_douyin(post.stats, post.published_ts, now_ts)
    post.viral_score = sc
    post.engagement_ratios = ratios
    if not post.hashtags:
        post.hashtags = extract_hashtags(post.caption_full or post.title)
    if not post.hook_line:
        post.hook_line = extract_hook_line(post.caption_full or post.title)
    return post


def rank_candidates(
    posts: list[CrawledPost],
    *,
    min_score: float = 0.0,
    min_likes: int = 0,
    max_age_days: float | None = None,
    media_type: Literal["all", "video", "carousel"] = "all",
    now_ts: float | None = None,
) -> list[CrawledPost]:
    """Score, filter by quality/freshness thresholds, and sort descending by viral_score."""
    scored: list[CrawledPost] = []
    seen: set[tuple[str, str]] = set()
    for p in posts:
        key = (p.platform, p.post_id)
        if key in seen:
            continue
        seen.add(key)
        if media_type != "all" and p.media_type != media_type:
            continue
        score_post(p, now_ts=now_ts)
        likes = _to_int(
            p.stats.get("digg_count")
            or p.stats.get("realLikeCount")
            or p.stats.get("likeCount")
            or p.stats.get("like")
        )
        if likes < min_likes:
            continue
        if max_age_days is not None:
            age = _age_days(p.published_ts, now_ts)
            if age is not None and age > max_age_days:
                continue
        if p.viral_score < min_score:
            continue
        scored.append(p)
    scored.sort(key=lambda x: x.viral_score, reverse=True)
    return scored


class CopywritingCorpus:
    """Append-only deduplicated viral copywriting & hashtag store (JSONL)."""

    def __init__(self, path: Path | str = DEFAULT_CORPUS_PATH):
        self.path = Path(path)

    def _load_all(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        rows: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows

    def append(self, post: CrawledPost, local_media: list[str] | None = None) -> bool:
        from .quality_queue import workspace_lock

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with workspace_lock(self.path.with_suffix(".lock"), blocking=True):
            return self._append_locked(post, local_media)

    def _append_locked(self, post: CrawledPost, local_media: list[str] | None) -> bool:
        rows = self._load_all()
        existing = next((r for r in rows if (r.get("platform"), r.get("post_id")) ==
                         (post.platform, post.post_id)), None)
        if existing is not None and not post.traffic:
            return False
        if not post.traffic:
            score_post(post)
        entry = {
            "platform": post.platform,
            "post_id": post.post_id,
            "media_type": post.media_type,
            "author": post.author,
            "source_url": post.source_url,
            "title": post.title,
            "caption_full": post.caption_full or post.title,
            "hook_line": post.hook_line,
            "hashtags": post.hashtags,
            "stats": post.stats,
            "viral_score": post.viral_score,
            "traffic": post.traffic,
            "reuse_license": post.reuse_license,
            "engagement_ratios": post.engagement_ratios,
            "scene_tag": post.scene_tag,
            "vision_tags": post.vision_tags,
            "local_media": local_media or [],
            "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        if existing is not None:
            entry["saved_at"] = existing.get("saved_at", entry["saved_at"])
            entry["local_media"] = list(dict.fromkeys([*(existing.get("local_media") or ()), *entry["local_media"]]))
            if all(existing.get(key) == value for key, value in entry.items()):
                return False
            existing.update(entry)
            with NamedTemporaryFile(dir=self.path.parent, delete=False, mode="w", encoding="utf-8") as output:
                temporary = Path(output.name)
                for row in rows:
                    output.write(json.dumps(row, ensure_ascii=False) + "\n")
            try:
                os.replace(temporary, self.path)
            finally:
                temporary.unlink(missing_ok=True)
        else:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return True

    def search(
        self,
        *,
        query: str = "",
        platform: str = "",
        scene: str = "",
        media_type: str = "",
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        rows = self._load_all()
        q = query.strip().lower()
        sc = scene.strip().lower()
        out: list[dict[str, Any]] = []
        for r in rows:
            if platform and r.get("platform") != platform:
                continue
            if media_type and media_type != "all" and r.get("media_type") != media_type:
                continue
            if sc:
                blob_sc = f"{r.get('scene_tag', '')} {(r.get('vision_tags') or {}).get('detected_scene', '')} {r.get('caption_full', '')}".lower()
                if sc not in blob_sc:
                    continue
            if q:
                blob = f"{r.get('title', '')} {r.get('caption_full', '')} {' '.join(r.get('hashtags') or [])} {' '.join((r.get('vision_tags') or {}).get('outfit_tags') or [])}".lower()
                if q not in blob:
                    continue
            out.append(r)
        out.sort(key=lambda x: float(x.get("viral_score") or 0.0), reverse=True)
        return out[: max(1, min(limit, 200))]
