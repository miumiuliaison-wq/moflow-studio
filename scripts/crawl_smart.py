"""Smart Multi-Platform Scene-Aware Crawler CLI (Douyin + Kuaishou + Bilibili).

Capabilities:
1. Algorithm-ranked video & image-text carousel crawling across Douyin, Kuaishou, and Bilibili
   (Share > Collect >= Comment > Like + freshness velocity).
2. Scene-aware query expansion & local small-VLM background verification (e.g. "客厅",
   "农村泥土地", "卧室", "街头", "咖啡馆").
3. Broad solo female showcase mode (outfits, OOTD, body showcase, casual clips, dance)
   plus full viral copywriting & hashtag corpus capture (data/library/copywriting_corpus.jsonl).
4. Cross-library triple deduplication (Platform ID + SHA256 + 3-frame perceptual dHash).

Usage examples:
  # Open visible Chrome once to log into Douyin or Kuaishou
  uv --directory d:\末流 run python scripts/crawl_smart.py --login douyin
  uv --directory d:\末流 run python scripts/crawl_smart.py --login kuaishou

  # Crawl living-room / rural dirt yard broad solo showcase videos ranked by viral score
  uv --directory d:\末流 run python scripts/crawl_smart.py --platforms bilibili,douyin --media video --scene "客厅" --target 15 --use-vlm
  uv --directory d:\末流 run python scripts/crawl_smart.py --platforms bilibili,kuaishou --media video --scene "农村泥土地" --target 15 --use-vlm

  # Crawl trending women's fashion carousels + copywriting across Douyin/Kuaishou/Bilibili
  uv --directory d:\末流 run python scripts/crawl_smart.py --platforms bilibili,douyin,kuaishou --media carousel --query "流行女性穿搭 OOTD" --target 20
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.asset_catalog import AssetCatalog
from backend.bili_crawler import (
    build_bili_session,
    compute_video_dhashes,
    download_bili_video,
    download_carousel_images,
    fetch_bili_opus_space,
    is_visual_duplicate,
    iter_bili_creator_videos,
    resolve_bili_creator,
    search_bili_articles,
    search_bili_videos,
)
from backend.core import LoginRequired, Store
from backend.kuaishou_crawler import KuaishouBrowserCrawler
from backend.local_vision_qc import audit_carousel_image, audit_dance_video
from backend.platform import Douyin
from backend.scene_vision_filter import discover_local_vlm, expand_scene_queries, scene_required_tokens
from backend.viral_ranker import CopywritingCorpus, CrawledPost, rank_candidates


def _clean_slug(raw: str, max_len: int = 36) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", str(raw or "")).strip("._")
    return s[:max_len] or "item"


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _index_existing_videos(library_root: Path) -> tuple[set[str], set[str], list[list[int]]]:
    seen_ids: set[str] = set()
    seen_sha: set[str] = set()
    seen_dhash: list[list[int]] = []
    for sub in ("dances", "showcases", "creators"):
        base = library_root / sub
        if not base.is_dir():
            continue
        for mp4 in base.rglob("*.mp4"):
            m = re.search(r"(BV[0-9A-Za-z]{8,12})", mp4.name)
            if m:
                seen_ids.add(m.group(1))
            try:
                seen_sha.add(_file_sha256(mp4))
                dh = compute_video_dhashes(mp4)
                if dh:
                    seen_dhash.append(dh)
            except Exception:
                continue
    return seen_ids, seen_sha, seen_dhash


def _download_direct_video(session, urls: list[str], dest: Path, referer: str) -> bool:
    for url in urls:
        if not url.startswith("http"):
            continue
        try:
            r = session.get(url, headers={"Referer": referer}, timeout=90, stream=True)
            if r.status_code != 200:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("wb") as f:
                for chunk in r.iter_content(65536):
                    if chunk:
                        f.write(chunk)
            if dest.is_file() and dest.stat().st_size > 40_000:
                return True
        except Exception:
            continue
    return False


def _save_contact_sheet(media_files: list[Path], out_path: Path) -> None:
    import cv2
    tiles: list[Image.Image] = []
    tw, th = 220, 390
    for idx, p in enumerate(media_files[:24], 1):
        img: Image.Image | None = None
        if p.suffix.lower() == ".mp4":
            cap = cv2.VideoCapture(str(p))
            if cap.isOpened():
                total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, total // 2))
                ok, fr = cap.read()
                cap.release()
                if ok and fr is not None:
                    img = Image.fromarray(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB))
        else:
            try:
                with Image.open(p) as im:
                    img = im.convert("RGB").copy()
            except Exception:
                img = None
        if img is None:
            continue
        img.thumbnail((tw, th), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (tw, th), (18, 18, 18))
        canvas.paste(img, ((tw - img.width) // 2, (th - img.height) // 2))
        draw = ImageDraw.Draw(canvas)
        draw.rectangle([0, 0, tw, 24], fill=(0, 0, 0))
        draw.text((6, 5), f"#{idx:02d} {p.stem[:20]}", fill=(255, 255, 255))
        tiles.append(canvas)
    if not tiles:
        return
    cols = min(5, len(tiles))
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw, rows * th), (18, 18, 18))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * tw, (i // cols) * th))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="JPEG", quality=90)


async def _do_login(platform: str, account: str) -> None:
    if platform == "douyin":
        db = Store()
        dy = Douyin(db)
        await dy.login(account)
        print("[LOGIN] 抖音独立 Chrome 窗口已打开，请完成扫码登录后按回车键结束会话...", flush=True)
        await asyncio.to_thread(input)
        await dy.close()
    elif platform == "kuaishou":
        ks = KuaishouBrowserCrawler()
        await ks.open_login(account)
        print("[LOGIN] 快手独立 Chrome 窗口已打开，请完成扫码登录后按回车键结束会话...", flush=True)
        await asyncio.to_thread(input)
        await ks.close()
    else:
        print(f"平台 {platform} 无需浏览器登录。", flush=True)


async def run_crawl(args: argparse.Namespace) -> dict[str, Any]:
    platforms = [p.strip().lower() for p in args.platforms.split(",") if p.strip()]
    queries = expand_scene_queries(
        args.scene,
        topic=args.query,
        subject_mode=args.mode,
        max_queries=args.max_queries,
    )
    print(f"[PLAN] platforms={platforms} media={args.media} scene='{args.scene}' mode={args.mode}", flush=True)
    print(f"[QUERIES] {queries}", flush=True)

    vlm_cfg = discover_local_vlm(base_url=args.vlm_url, model=args.vlm_model) if (args.use_vlm or args.scene) else None
    print(f"[VLM] {'ACTIVE ' + str(vlm_cfg) if vlm_cfg else 'OFFLINE/DISABLED (Tier-1 CPU only)'}", flush=True)

    session = build_bili_session()
    candidates: list[CrawledPost] = []
    warnings: list[str] = []

    # 1) Bilibili (no login needed)
    if "bilibili" in platforms:
        bili_mids: list[str] = []
        req_tokens = scene_required_tokens(args.scene)
        for q in queries:
            if args.media in {"video", "all"}:
                vids = search_bili_videos(
                    session, q,
                    orders=("totalrank", "click", "stow"),
                    pages=args.pages,
                    min_duration=args.min_duration,
                    max_duration=args.max_duration,
                    required_any_tokens=req_tokens,
                    enrich_top=min(18, args.target * 2),
                )
                candidates.extend(vids)
                for v in vids[:5]:
                    if v.author_id and v.author_id not in bili_mids:
                        bili_mids.append(v.author_id)
            if args.media in {"carousel", "all"}:
                arts = search_bili_articles(session, q, order="click", pages=args.pages, max_articles=12)
                candidates.extend(arts)
        # Also pull creator opus image-text dynamics from top discovered fashion/showcase UP creators
        if args.media in {"carousel", "all"}:
            for mid in bili_mids[:6]:
                candidates.extend(fetch_bili_opus_space(session, mid, limit=8))

    # 2) Douyin (logged-in persistent Chrome + native_api)
    if "douyin" in platforms:
        db = Store()
        dy = Douyin(db)
        try:
            for q in queries[:4]:
                rows = await dy.smart_search(
                    q, account=args.account, media_type=args.media,
                    sort_type=args.sort_type, publish_time=args.publish_time, count=25,
                )
                for r in rows:
                    candidates.append(CrawledPost(
                        platform="douyin",
                        post_id=str(r["id"]),
                        media_type=r.get("media_type") or ("carousel" if r.get("images") else "video"),
                        title=str(r.get("title") or "")[:160],
                        caption_full=str(r.get("caption_full") or r.get("title") or ""),
                        hashtags=list(r.get("hashtags") or []),
                        author=str(r.get("author") or ""),
                        author_id=str(r.get("author_id") or ""),
                        source_url=str(r.get("source") or ""),
                        cover_url=str(r.get("cover") or ""),
                        video_urls=list(r.get("urls") or []),
                        image_urls=list(r.get("images") or []),
                        duration=float(r.get("duration") or 0),
                        width=int(r.get("width") or 0),
                        height=int(r.get("height") or 0),
                        published_ts=int(r.get("published") or 0),
                        stats={k: int(v or 0) for k, v in (r.get("stats") or {}).items() if str(v).isdigit()},
                    ))
        except LoginRequired as exc:
            warnings.append(f"douyin: {exc}")
            print(f"[NEED LOGIN] {exc}", flush=True)
        except Exception as exc:
            msg = "抖音 Chrome 配置正被另一窗口占用，请先关闭刚才登录的抖音浏览器窗口" if "ProcessSingleton" in str(exc) else str(exc)
            warnings.append(f"douyin: {msg}")
            print(f"[WARN DOUYIN] {msg}", flush=True)
        finally:
            await dy.close()

    # 3) Kuaishou (logged-in persistent Chrome + GraphQL observer)
    if "kuaishou" in platforms:
        ks = KuaishouBrowserCrawler()
        try:
            for q in queries[:4]:
                posts = await ks.search(q, account=args.account, media_type=args.media, count=25)
                candidates.extend(posts)
        except LoginRequired as exc:
            warnings.append(f"kuaishou: {exc}")
            print(f"[NEED LOGIN] {exc}", flush=True)
        except Exception as exc:
            msg = "快手 Chrome 配置正被另一窗口占用，请先关闭刚才登录的快手浏览器窗口" if "ProcessSingleton" in str(exc) else str(exc)
            warnings.append(f"kuaishou: {msg}")
            print(f"[WARN KUAISHOU] {msg}", flush=True)
        finally:
            await ks.close()

    ranked = rank_candidates(
        candidates,
        min_score=args.min_score,
        min_likes=args.min_likes,
        media_type=args.media,
    )
    print(f"[RANKED] total_raw={len(candidates)} -> unique_ranked={len(ranked)}", flush=True)

    lib_root = ROOT / "data" / "library"
    seen_ids, seen_sha, seen_dhash = _index_existing_videos(lib_root)
    corpus = CopywritingCorpus(lib_root / "copywriting_corpus.jsonl")
    catalog = AssetCatalog(lib_root)

    tag_slug = _clean_slug(args.out_name or args.scene or args.query or args.mode)
    video_out_dir = lib_root / "showcases" / tag_slug
    carousel_root = lib_root / "carousels"
    saved_videos: list[dict[str, Any]] = []
    saved_carousels: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    preview_files: list[Path] = []

    with tempfile.TemporaryDirectory(prefix="moflow_smart_") as tmp:
        tmp_dir = Path(tmp)
        for post in ranked:
            if len(saved_videos) + len(saved_carousels) >= args.target:
                break
            post.scene_tag = args.scene

            if post.media_type == "video":
                if post.post_id in seen_ids:
                    continue
                dl_path = tmp_dir / f"{post.platform}_{post.post_id}.mp4"
                if post.platform == "bilibili":
                    ok_dl = download_bili_video(session, post.post_id, dl_path)
                else:
                    ref = "https://www.douyin.com/" if post.platform == "douyin" else "https://www.kuaishou.com/"
                    ok_dl = _download_direct_video(session, post.video_urls, dl_path, referer=ref)
                if not ok_dl:
                    continue

                sha = _file_sha256(dl_path)
                dh = compute_video_dhashes(dl_path)
                if sha in seen_sha or is_visual_duplicate(dh, seen_dhash):
                    rejected.append({"id": post.post_id, "platform": post.platform, "reasons": ["跨库视觉/哈希去重跳过"]})
                    continue

                qc = audit_dance_video(
                    dl_path,
                    min_duration=args.min_duration,
                    max_duration=args.max_duration,
                    require_vertical=not args.allow_landscape,
                    use_ollama=bool(vlm_cfg),
                    ollama_model=(vlm_cfg or {}).get("model", ""),
                    subject_mode="dance_strict" if args.mode == "dance_strict" else "broad_showcase",
                    target_scene=args.scene,
                    vlm_base_url=(vlm_cfg or {}).get("base_url"),
                )
                if not qc.get("passed"):
                    rejected.append({"id": post.post_id, "platform": post.platform, "title": post.title, "reasons": qc.get("reasons", [])})
                    continue

                video_out_dir.mkdir(parents=True, exist_ok=True)
                idx = len(saved_videos) + 1
                final_mp4 = video_out_dir / f"{idx:02d}_{post.platform}_{post.post_id}_{_clean_slug(post.title, 24)}.mp4"
                shutil.copy2(dl_path, final_mp4)
                seen_ids.add(post.post_id)
                seen_sha.add(sha)
                if dh:
                    seen_dhash.append(dh)
                post.vision_tags = qc.get("tier2_vlm") or {}
                corpus.append(post, local_media=[str(final_mp4)])
                catalog.register(final_mp4, "dances", tag_slug, title=post.title, prompt_hint=args.scene or args.query, qc_report=qc, copy_file=False)
                saved_videos.append({"file": str(final_mp4), "post": post.model_dump(), "qc": qc})
                preview_files.append(final_mp4)
                print(f"[PASS VID #{idx:02d}] [{post.platform}] score={post.viral_score} {final_mp4.name}", flush=True)

            elif post.media_type == "carousel" and post.image_urls:
                cdir = carousel_root / f"{post.platform}_{_clean_slug(post.post_id, 32)}"
                if cdir.is_dir() and any(cdir.glob("*.jpg")):
                    continue
                ref = {"bilibili": "https://www.bilibili.com/", "douyin": "https://www.douyin.com/", "kuaishou": "https://www.kuaishou.com/"}.get(post.platform, "")
                imgs = download_carousel_images(session, post.image_urls, cdir, referer=ref, max_images=args.max_carousel_images)
                if not imgs:
                    shutil.rmtree(cdir, ignore_errors=True)
                    continue
                # Audit cover/first image with CPU + optional local VLM
                qc = audit_carousel_image(
                    imgs[0],
                    target_scene=args.scene,
                    use_vlm=bool(vlm_cfg),
                    vlm_base_url=(vlm_cfg or {}).get("base_url"),
                    vlm_model=(vlm_cfg or {}).get("model"),
                )
                if not qc.get("passed"):
                    shutil.rmtree(cdir, ignore_errors=True)
                    rejected.append({"id": post.post_id, "platform": post.platform, "title": post.title, "reasons": qc.get("reasons", [])})
                    continue
                post.vision_tags = qc.get("tier2_vlm") or {}
                meta_path = cdir / "post_meta.json"
                meta_path.write_text(json.dumps({**post.model_dump(), "qc": qc, "images_local": [str(p) for p in imgs]}, ensure_ascii=False, indent=2), encoding="utf-8")
                corpus.append(post, local_media=[str(p) for p in imgs])
                saved_carousels.append({"dir": str(cdir), "image_count": len(imgs), "post": post.model_dump(), "qc": qc})
                preview_files.append(imgs[0])
                print(f"[PASS CAROUSEL #{len(saved_carousels):02d}] [{post.platform}] imgs={len(imgs)} score={post.viral_score} {post.title[:30]}", flush=True)

    report_dir = video_out_dir if saved_videos else (carousel_root / f"_report_{tag_slug}")
    report_dir.mkdir(parents=True, exist_ok=True)
    grid_path = report_dir / "qc_grid.jpg"
    _save_contact_sheet(preview_files, grid_path)

    report = {
        "platforms": platforms,
        "media": args.media,
        "scene": args.scene,
        "query": args.query,
        "mode": args.mode,
        "vlm_used": bool(vlm_cfg),
        "queries": queries,
        "warnings": warnings,
        "saved_videos_count": len(saved_videos),
        "saved_carousels_count": len(saved_carousels),
        "rejected_count": len(rejected),
        "grid_path": str(grid_path) if grid_path.is_file() else "",
        "corpus_path": str(corpus.path),
        "saved_videos": saved_videos,
        "saved_carousels": saved_carousels,
        "rejected_sample": rejected[:30],
    }
    report_path = report_dir / "crawl_smart_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"\n=== CRAWL SMART DONE ===\n"
        f"Videos={len(saved_videos)} | Carousels={len(saved_carousels)} | Rejected={len(rejected)}\n"
        f"Corpus={corpus.path}\nReport={report_path}",
        flush=True,
    )
    return report


def run_creator_crawl(args: argparse.Namespace) -> dict[str, Any]:
    """Crawl all solo dance/showcase videos of a Bilibili creator (from local file, BVID, or MID) with resume checkpoint."""
    session = build_bili_session()
    source_ref = args.from_file or args.creator_bvid or args.creator_mid
    creator = resolve_bili_creator(session, source_ref)
    mid = creator["mid"]
    name = creator["name"]

    sort_map = {"latest": "1", "play": "2", "fav": "3"}
    sort_field = sort_map.get(args.creator_sort, "2")
    unlimited = bool(args.creator_all or args.target <= 0)
    target = 0 if unlimited else int(args.target)

    lib_root = ROOT / "data" / "library"
    out_dir = lib_root / "creators" / f"bilibili_{mid}_{_clean_slug(args.out_name or name, 24)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    state_path = out_dir / "creator_checkpoint.json"

    start_oid = ""
    if args.resume and state_path.is_file():
        try:
            saved_state = json.loads(state_path.read_text(encoding="utf-8"))
            if saved_state.get("sort_field") == sort_field:
                start_oid = str(saved_state.get("next_oid") or "")
        except Exception:
            start_oid = ""

    seen_ids, seen_sha, seen_dhash = _index_existing_videos(lib_root)
    existing_count = len(list(out_dir.glob("*.mp4")))
    corpus = CopywritingCorpus(lib_root / "copywriting_corpus.jsonl")
    catalog = AssetCatalog(lib_root)
    vlm_cfg = discover_local_vlm(base_url=args.vlm_url, model=args.vlm_model) if (args.use_vlm or args.scene) else None

    print(
        f"[CREATOR] {name} (mid={mid}) | sort={args.creator_sort} | target={'ALL' if unlimited else target} "
        f"| existing_in_folder={existing_count} | resume_oid={start_oid or 'START'}",
        flush=True,
    )

    saved: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    total_creator_videos = 0
    last_oid = start_oid
    pages_scanned = 0

    with tempfile.TemporaryDirectory(prefix="moflow_creator_") as tmp:
        tmp_dir = Path(tmp)
        stop = False
        for page_num, total_count, next_oid, posts in iter_bili_creator_videos(
            session,
            mid,
            creator_name=name,
            sort_field=sort_field,
            start_oid=start_oid,
            max_pages=0 if unlimited else max(args.pages * 4, 20),
            min_duration=args.min_duration,
            max_duration=args.max_duration,
            keyword_filter=args.query,
        ):
            total_creator_videos = total_count or total_creator_videos
            pages_scanned = page_num
            last_oid = next_oid
            print(
                f"[PAGE {page_num}] creator_total={total_creator_videos} fetched={len(posts)} saved_this_run={len(saved)}",
                flush=True,
            )
            for post in posts:
                if not unlimited and len(saved) >= target:
                    stop = True
                    break
                if post.post_id in seen_ids:
                    continue
                dl_path = tmp_dir / f"{post.post_id}.mp4"
                if not download_bili_video(session, post.post_id, dl_path):
                    continue
                sha = _file_sha256(dl_path)
                dh = compute_video_dhashes(dl_path)
                if sha in seen_sha or is_visual_duplicate(dh, seen_dhash):
                    rejected.append({"id": post.post_id, "title": post.title, "reasons": ["跨库去重跳过"]})
                    continue
                qc = audit_dance_video(
                    dl_path,
                    min_duration=args.min_duration,
                    max_duration=args.max_duration,
                    require_vertical=not args.allow_landscape,
                    use_ollama=bool(vlm_cfg),
                    ollama_model=(vlm_cfg or {}).get("model", ""),
                    subject_mode="dance_strict" if args.mode == "dance_strict" else "broad_showcase",
                    target_scene=args.scene,
                    vlm_base_url=(vlm_cfg or {}).get("base_url"),
                )
                if not qc.get("passed"):
                    rejected.append({"id": post.post_id, "title": post.title, "reasons": qc.get("reasons", [])})
                    continue

                seq = existing_count + len(saved) + 1
                final_mp4 = out_dir / f"{seq:04d}_{post.post_id}_{_clean_slug(post.title, 26)}.mp4"
                shutil.copy2(dl_path, final_mp4)
                seen_ids.add(post.post_id)
                seen_sha.add(sha)
                if dh:
                    seen_dhash.append(dh)
                post.scene_tag = args.scene or f"creator:{name}"
                post.vision_tags = qc.get("tier2_vlm") or {}
                corpus.append(post, local_media=[str(final_mp4)])
                catalog.register(final_mp4, "dances", f"creator_{mid}", title=post.title, prompt_hint=name, qc_report=qc, copy_file=False)
                saved.append({"file": str(final_mp4), "post": post.model_dump(), "qc": qc})
                print(
                    f"[PASS #{seq:04d}] {post.post_id} play={post.stats.get('view', 0)} "
                    f"score={post.viral_score} {final_mp4.name}",
                    flush=True,
                )

            # Save resumable cursor checkpoint after every page
            state_path.write_text(
                json.dumps(
                    {
                        "mid": mid,
                        "name": name,
                        "sort_field": sort_field,
                        "total_creator_videos": total_creator_videos,
                        "pages_scanned": pages_scanned,
                        "next_oid": last_oid,
                        "total_saved_in_folder": existing_count + len(saved),
                        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            if stop:
                break

    all_mp4s = sorted(out_dir.glob("*.mp4"))
    grid_path = out_dir / "qc_grid.jpg"
    _save_contact_sheet(all_mp4s[-24:], grid_path)

    report = {
        "creator": creator,
        "total_creator_videos": total_creator_videos,
        "sort": args.creator_sort,
        "out_dir": str(out_dir),
        "saved_this_run": len(saved),
        "total_in_folder": len(all_mp4s),
        "rejected_this_run": len(rejected),
        "next_oid": last_oid,
        "grid_path": str(grid_path) if grid_path.is_file() else "",
        "corpus_path": str(corpus.path),
        "items": saved,
        "rejected_sample": rejected[:30],
    }
    report_path = out_dir / "creator_crawl_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"\n=== CREATOR CRAWL DONE ===\n"
        f"Creator={name} (mid={mid}, total={total_creator_videos})\n"
        f"SavedThisRun={len(saved)} | TotalInFolder={len(all_mp4s)} | Rejected={len(rejected)}\n"
        f"OutDir={out_dir}\nGrid={grid_path}",
        flush=True,
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Atelier Bleu Smart Scene & Viral-Ranked Multi-Platform Crawler")
    parser.add_argument("--login", choices=["douyin", "kuaishou"], default=None, help="Open visible Chrome to sign in")
    parser.add_argument("--from-file", default="", help="Resolve creator from a local video file (containing BV id) and crawl their solo dances")
    parser.add_argument("--creator-bvid", default="", help="Resolve Bilibili creator from a BVID/URL and crawl their solo dances")
    parser.add_argument("--creator-mid", default="", help="Crawl all solo dance videos of a Bilibili creator by numeric mid")
    parser.add_argument("--creator-sort", choices=["latest", "play", "fav"], default="play", help="Sort order when crawling a creator")
    parser.add_argument("--creator-all", action="store_true", help="Crawl ALL pages of the creator with resumable checkpointing (no cap)")
    parser.add_argument("--resume", action="store_true", help="Resume creator crawl from saved checkpoint cursor")
    parser.add_argument("--account", default="default")
    parser.add_argument("--platforms", default="bilibili", help="Comma-separated: bilibili,douyin,kuaishou")
    parser.add_argument("--media", choices=["video", "carousel", "all"], default="all")
    parser.add_argument("--scene", default="", help="Target background scene, e.g. 客厅 / 农村泥土地 / 卧室 / 街头")
    parser.add_argument("--query", default="", help="Optional fashion/topic keyword, e.g. 流行女性穿搭")
    parser.add_argument("--mode", choices=["broad_showcase", "dance_strict", "outfit_carousel"], default="broad_showcase")
    parser.add_argument("--target", type=int, default=12)
    parser.add_argument("--pages", type=int, default=2)
    parser.add_argument("--max-queries", type=int, default=6)
    parser.add_argument("--min-duration", type=float, default=5.0)
    parser.add_argument("--max-duration", type=float, default=45.0)
    parser.add_argument("--allow-landscape", action="store_true")
    parser.add_argument("--min-likes", type=int, default=0)
    parser.add_argument("--min-score", type=float, default=0.0)
    parser.add_argument("--sort-type", default="1", help="Douyin sort_type: 0综合 1最多点赞 2最新")
    parser.add_argument("--publish-time", default="180", help="Douyin publish_time: 0不限 1/7/180天")
    parser.add_argument("--max-carousel-images", type=int, default=9)
    parser.add_argument("--use-vlm", action="store_true", help="Enable local small vision model verification")
    parser.add_argument("--vlm-url", default=None)
    parser.add_argument("--vlm-model", default=None)
    parser.add_argument("--out-name", default="")
    args = parser.parse_args()

    if args.login:
        asyncio.run(_do_login(args.login, args.account))
        return
    if args.from_file or args.creator_bvid or args.creator_mid:
        run_creator_crawl(args)
        return
    asyncio.run(run_crawl(args))


if __name__ == "__main__":
    main()
