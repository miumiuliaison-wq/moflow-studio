"""Multi-Source High-Resolution Anime Character Full-Body Crawler CLI.

Usage examples:
  uv --directory d:\末流 run python scripts/crawl_anime.py --character "雷电将军" --target 20
  uv --directory d:\末流 run python scripts/crawl_anime.py --character "初音未来" --target 15 --rating safe
  uv --directory d:\末流 run python scripts/crawl_anime.py --character "frieren" --extra-tags standing --min-height 1200
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.anime_connectors import (
    USER_AGENT,
    AnimeCandidate,
    BingAnimeConnector,
    DanbooruConnector,
    SafebooruConnector,
    WallhavenConnector,
    YandereConnector,
    resolve_character_tag,
)
from backend.anime_qc import audit_anime_bytes, decode_and_flatten_bg, prefilter_candidate_tags
from backend.asset_catalog import AssetCatalog
import cv2

ALL_SOURCES = ("danbooru", "safebooru", "yandere", "wallhaven", "bing")


def _safe_slug(text: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", text.strip()).strip("._")
    return s[:48] or "anime_char"


def run_anime_crawl(
    character: str,
    *,
    target: int = 20,
    mode: str = "fanart",
    full_body: bool = True,
    rating: str = "safe",
    extra_tags: list[str] | None = None,
    sources: list[str] | None = None,
    min_width: int = 650,
    min_height: int = 900,
    max_per_char: int = 0,
    out_dir: Path | str | None = None,
    register_catalog: bool = True,
) -> dict[str, Any]:
    """Search across verified public anime sources, audit full-body & clean-bg quality, dedup, and save."""
    started = time.monotonic()
    design_mode = mode == "design"
    default_sources = ["danbooru", "safebooru"] if design_mode else list(ALL_SOURCES)
    active_sources = list(sources) if sources else default_sources
    extra = [t.strip().lower().replace(" ", "_") for t in (extra_tags or []) if t.strip()]

    with httpx.Client(timeout=25, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        resolved = resolve_character_tag(character, client=client)
        booru_tag = resolved.get("booru_tag") or ""
        print(
            f"[RESOLVE] '{character}' -> booru_tag='{booru_tag or '(none)'}' (mode={mode}, method={resolved['method']})",
            flush=True,
        )

        # 1. Gather candidates from all selected sources
        raw_candidates: list[AnimeCandidate] = []
        source_counts: dict[str, int] = {}

        if "danbooru" in active_sources and booru_tag:
            rows = DanbooruConnector().search(
                client, booru_tag, full_body=full_body, rating=rating, extra_tags=extra,
                design_mode=design_mode, limit=max(120, target * 8) if design_mode else max(60, target * 4),
            )
            raw_candidates.extend(rows)
            source_counts["danbooru"] = len(rows)

        if "safebooru" in active_sources and booru_tag:
            rows = SafebooruConnector().search(
                client, booru_tag, full_body=full_body, rating=rating, extra_tags=extra,
                design_mode=design_mode, limit=max(100, target * 6) if design_mode else max(60, target * 4),
            )
            raw_candidates.extend(rows)
            source_counts["safebooru"] = len(rows)

        if "yandere" in active_sources and booru_tag:
            rows = YandereConnector().search(client, booru_tag, full_body=full_body, rating=rating, extra_tags=extra, limit=max(50, target * 3))
            raw_candidates.extend(rows)
            source_counts["yandere"] = len(rows)

        if "wallhaven" in active_sources and not design_mode:
            q_wh = booru_tag or character
            rows = WallhavenConnector().search(client, q_wh, full_body=full_body, rating=rating, limit=max(30, target * 2))
            raw_candidates.extend(rows)
            source_counts["wallhaven"] = len(rows)

        if "bing" in active_sources and not design_mode:
            rows = BingAnimeConnector().search(client, character, full_body=full_body, limit=max(30, target * 2))
            raw_candidates.extend(rows)
            source_counts["bing"] = len(rows)

        print(f"[SEARCH] 候选总数 {len(raw_candidates)} | 分源统计: {source_counts}", flush=True)

        # 2. Pre-filter metadata & rank highest-confidence / highest-score candidates first
        filtered: list[AnimeCandidate] = []
        skipped_pre = 0
        seen_urls: set[str] = set()
        for cand in raw_candidates:
            if cand.url in seen_urls:
                continue
            seen_urls.add(cand.url)
            ok, _ = prefilter_candidate_tags(cand, require_full_body=full_body, require_solo=True, design_mode=design_mode)
            if ok:
                filtered.append(cand)
            else:
                skipped_pre += 1

        def _pre_rank(c: AnimeCandidate) -> tuple[int, int, int, int, int]:
            tset = set(t.lower() for t in c.tags)
            if design_mode:
                off = 1 if ("official_art" in tset or "reference_sheet" in tset or "character_sheet" in tset) else 0
                clean_bg = 2 if ("white_background" in tset or "transparent_background" in tset) else (1 if "simple_background" in tset else 0)
                pose = (1 if "looking_at_viewer" in tset else 0) + (1 if "standing" in tset else 0) + (1 if ("outstretched_arms" in tset or "arms_at_sides" in tset or "straight-on" in tset) else 0)
                src_prio = {"danbooru": 3, "safebooru": 2}.get(c.source, 1)
                return (off, clean_bg, pose, src_prio, c.score + c.favorites)
            full_flag = 1 if "full_body" in tset else 0
            solo_flag = 1 if "solo" in tset else 0
            src_prio = {"danbooru": 4, "yandere": 4, "safebooru": 3, "wallhaven": 2, "bing": 1}.get(c.source, 0)
            return (full_flag, solo_flag, src_prio, 0, c.score + c.favorites)

        filtered.sort(key=_pre_rank, reverse=True)
        print(f"[PREFILTER] 通过初筛 {len(filtered)} 条（拦截 {skipped_pre} 条复杂背景/非全身/复杂姿势/多人/杂图）", flush=True)

        # 3. Download, pure-CPU quality audit, clean-bg enforcement, per-character cap & perceptual dedup
        default_root = (ROOT / "data" / "library" / "anime_designs") if design_mode else (ROOT / "data" / "library" / "anime")
        save_dir = Path(out_dir) if out_dir else (default_root / _safe_slug(booru_tag or character))
        save_dir.mkdir(parents=True, exist_ok=True)

        passed_records: list[dict[str, Any]] = []
        rejected_records: list[dict[str, Any]] = []
        seen_hashes: list[int] = []
        char_counts: dict[str, int] = {}
        cat = AssetCatalog() if register_catalog else None

        pool_limit = max(target, int(target * 1.25))
        temp_passed: list[tuple[float, bytes, AnimeCandidate, dict[str, Any]]] = []

        for cand in filtered:
            if len(temp_passed) >= pool_limit:
                break
            ckey = (cand.character_tag or "unknown").lower()
            if max_per_char > 0 and ckey != booru_tag.lower() and char_counts.get(ckey, 0) >= max_per_char:
                continue
            try:
                dl_headers = {"User-Agent": USER_AGENT}
                if cand.source == "yandere":
                    dl_headers["Referer"] = "https://yande.re/"
                elif cand.source == "danbooru":
                    dl_headers["Referer"] = "https://danbooru.donmai.us/"
                elif cand.source == "safebooru":
                    dl_headers["Referer"] = "https://safebooru.org/"
                resp = client.get(cand.url, headers=dl_headers, timeout=25)
                if resp.status_code != 200 or len(resp.content) < 25_000:
                    rejected_records.append({"source": cand.source, "id": cand.post_id, "url": cand.url, "reasons": [f"http_{resp.status_code}"]})
                    continue
                qc = audit_anime_bytes(
                    resp.content,
                    cand,
                    min_width=min_width,
                    min_height=min_height,
                    require_full_body=full_body,
                    design_mode=design_mode,
                    seen_hashes=seen_hashes,
                )
                if not qc["passed"]:
                    rejected_records.append({"source": cand.source, "id": cand.post_id, "url": cand.url, "reasons": qc["reasons"]})
                    continue
                seen_hashes.append(qc["dhash_int"])
                char_counts[ckey] = char_counts.get(ckey, 0) + 1
                temp_passed.append((qc["quality_score"], resp.content, cand, qc))
                print(
                    f"  [PASS {len(temp_passed):02d}/{target}] score={qc['quality_score']:4.1f} | bg={qc['bg_simplicity']:.2f} | "
                    f"{cand.source:9s} | {qc['width']}x{qc['height']} | char={cand.character_tag[:26]} | off={qc['is_official_art']}",
                    flush=True,
                )
            except Exception as exc:
                rejected_records.append({"source": cand.source, "id": cand.post_id, "url": cand.url, "reasons": [f"err:{type(exc).__name__}"]})

        temp_passed.sort(key=lambda x: x[0], reverse=True)
        winners = temp_passed[:target]

        for idx, (qscore, raw_bytes, cand, qc) in enumerate(winners, 1):
            c_slug = _safe_slug(cand.character_tag.split("_(")[0] if cand.character_tag else character)[:24]
            if design_mode and qc.get("has_transparency"):
                # Flatten RGBA transparent PNG onto clean pure white background so AI tools don't see black alpha artifacts
                flat_bgr, _ = decode_and_flatten_bg(raw_bytes)
                ok_enc, buf = cv2.imencode(".png", flat_bgr)
                out_bytes = buf.tobytes() if ok_enc else raw_bytes
                ext = "png"
            else:
                out_bytes = raw_bytes
                ext = cand.file_ext if cand.file_ext in {"jpg", "jpeg", "png", "webp"} else "jpg"

            fname = f"{idx:02d}_{c_slug}_s{int(round(qscore))}_{cand.source}_{cand.post_id}.{ext}"
            fpath = save_dir / fname
            fpath.write_bytes(out_bytes)
            qc_clean = {k: v for k, v in qc.items() if k != "dhash_int"}
            rec = {
                "rank": idx,
                "path": str(fpath),
                "source": cand.source,
                "post_id": cand.post_id,
                "url": cand.url,
                "character_tag": cand.character_tag,
                "artist": cand.artist,
                "community_score": cand.score,
                "favorites": cand.favorites,
                "rating": cand.rating,
                "tags": cand.tags[:30],
                "qc": qc_clean,
            }
            passed_records.append(rec)
            if cat is not None:
                cat.register(
                    fpath,
                    category="characters",
                    tag=f"{'design' if design_mode else 'anime'}_{_safe_slug(booru_tag or character)}",
                    title=f"{cand.character_tag or character} ({cand.source} #{cand.post_id})",
                    prompt_hint=", ".join(cand.tags[:15]),
                    qc_report=qc_clean,
                    copy_file=False,
                )

    summary = {
        "character": character,
        "mode": mode,
        "resolved": resolved,
        "target": target,
        "saved_count": len(passed_records),
        "rejected_count": len(rejected_records),
        "out_dir": str(save_dir),
        "source_counts": source_counts,
        "elapsed_sec": round(time.monotonic() - started, 1),
        "items": passed_records,
    }
    report_path = save_dir / "report.json"
    report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["report_path"] = str(report_path)
    print(f"\n[DONE] '{character}' ({mode}) 采集完成: {len(passed_records)}/{target} 张 -> {save_dir} ({summary['elapsed_sec']}s)", flush=True)
    return summary


def main() -> None:
    p = argparse.ArgumentParser(description="多源高画质二次元角色全身图 & 纯净背景角色设计图爬虫")
    p.add_argument("--character", "-c", default="", help="单个角色名或游戏名（如 雷电将军 / 原神 / 终末地）")
    p.add_argument("--games", nargs="+", default=None, help="批量抓取多个游戏（如 --games 原神 鸣潮 明日方舟 绝区零 崩坏星穹铁道 终末地）")
    p.add_argument("--mode", choices=["fanart", "design"], default="fanart", help="fanart=高分插画 | design=纯白/透明极简底+正面简单站姿角色设计图")
    p.add_argument("--target", "-n", type=int, default=20, help="每个角色/游戏的目标数量")
    p.add_argument("--max-per-char", type=int, default=0, help="design 模式下同一角色最多保留张数（默认 design=2）")
    p.add_argument("--rating", choices=["safe", "sensitive", "all"], default="safe")
    p.add_argument("--extra-tags", nargs="*", default=None)
    p.add_argument("--sources", nargs="*", choices=list(ALL_SOURCES), default=None)
    p.add_argument("--allow-half-body", action="store_true")
    p.add_argument("--min-width", type=int, default=650)
    p.add_argument("--min-height", type=int, default=900)
    p.add_argument("--out-dir", default=None)
    p.add_argument("--no-catalog", action="store_true")
    args = p.parse_args()

    targets = args.games if args.games else ([args.character] if args.character else [])
    if not targets:
        p.error("请提供 --character 或 --games")

    per_char = args.max_per_char if args.max_per_char > 0 else (2 if args.mode == "design" else 0)
    for t in targets:
        run_anime_crawl(
            character=t,
            target=args.target,
            mode=args.mode,
            full_body=not args.allow_half_body,
            rating=args.rating,
            extra_tags=args.extra_tags,
            sources=args.sources,
            min_width=args.min_width,
            min_height=args.min_height,
            max_per_char=per_char,
            out_dir=args.out_dir if len(targets) == 1 else None,
            register_catalog=not args.no_catalog,
        )


if __name__ == "__main__":
    main()
