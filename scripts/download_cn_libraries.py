"""Download high-quality domestic Chinese Scene / Character / Outfit libraries for visual review.

Usage:
  uv --directory d:\末流 run python scripts/download_cn_libraries.py --category all
  uv --directory d:\末流 run python scripts/download_cn_libraries.py --category scenes --scene-count 20
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.asset_catalog import AssetCatalog
from backend.cn_asset_library import (
    AssetCandidate,
    audit_cn_outfit_image,
    audit_cn_portrait_image,
    audit_cn_scene_image,
    build_review_grid,
    compute_image_dhash,
    download_image_bytes,
    fetch_bing_cn_clean,
    fetch_hf_viton_candidates,
    fetch_huaban_hd,
    is_dhash_duplicate,
)
from backend.outfit_connectors import build_http_session

SCENE_BUCKETS: list[tuple[str, list[str]]] = [
    ("living_room", ["中国客厅 装修实景 无人", "现代奶油风 客厅实景 空景", "家用客厅 沙发 实拍"]),
    ("rural_yard", ["中国农村 院子 实景 无人", "乡村 老房子 泥土地 实拍", "江南农村 老巷子 实景"]),
    ("bedroom", ["温馨卧室 室内实景 无人", "现代女生卧室 装修实拍", "阳光卧室 窗边 实景"]),
    ("street_night", ["中国城市 街景 实拍 夜景", "上海 街道 复古街角 实景", "傍晚城市 林荫街道 实拍"]),
    ("cafe_park", ["复古咖啡馆 室内临窗 实景", "城市公园 树荫步道 实景空景"]),
]

CHARACTER_BUCKETS: list[tuple[str, list[str]]] = [
    ("sweet_college", ["中国甜妹 人像写真 高清", "女大学生 日常人像 摄影", "清纯少女 室内写真 竖屏"]),
    ("pure_glamour", ["纯欲风 女生人像 写真", "氛围感 御姐 人像摄影", "温柔女生 窗边人像 高清"]),
    ("guofeng", ["新中式 女生人像 写真", "国风 汉服美女 人像高清"]),
    ("street_candid", ["中国女生 街拍 人像全身", "日系清透 女生人像 实拍"]),
]

OUTFIT_BUCKETS: list[tuple[str, list[str]]] = [
    ("sweet_knit", ["甜妹 针织开衫 短裙 穿搭", "春装 少女连衣裙 穿搭 全身"]),
    ("spicy_bodycon", ["辣妹 修身连衣裙 穿搭", "纯欲 短上衣 短裙 穿搭"]),
    ("jk_campus", ["JK制服 学院风 百褶裙 穿搭", "女大学生 校园穿搭 全身"]),
    ("new_chinese", ["新中式 改良旗袍 连衣裙 穿搭", "新中式 盘扣上衣 穿搭"]),
]


def _save_verified_jpg(raw_bytes: bytes, dest: Path) -> bool:
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as tf:
            tf.write(raw_bytes)
            tmp = Path(tf.name)
        try:
            with Image.open(tmp) as im:
                im.convert("RGB").save(dest, format="JPEG", quality=93, optimize=True)
            return dest.is_file()
        finally:
            tmp.unlink(missing_ok=True)
    except Exception:
        return False


def _collect_bucket(
    session,
    *,
    category: str,
    buckets: list[tuple[str, list[str]]],
    target_total: int,
    out_dir: Path,
    catalog: AssetCatalog,
    require_empty_scene: bool = True,
    flatlay_bonus: int = 0,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    headless_dir = out_dir / "headless_crops"
    if category == "outfits":
        headless_dir.mkdir(parents=True, exist_ok=True)

    # Index any existing images in out_dir for resume/dedup
    seen_sha: set[str] = set()
    seen_dhash: list[int] = []
    saved_items: list[dict[str, Any]] = []

    manifest_path = out_dir / "manifest.json"
    if manifest_path.is_file():
        try:
            prev = json.loads(manifest_path.read_text(encoding="utf-8"))
            for it in prev.get("items") or []:
                p = Path(str(it.get("path") or ""))
                if p.is_file():
                    saved_items.append(it)
                    seen_sha.add(hashlib.sha256(p.read_bytes()).hexdigest())
                    dh = int(it.get("dhash") or compute_image_dhash(p))
                    if dh:
                        seen_dhash.append(dh)
        except Exception:
            pass

    target_model = max(0, target_total - (flatlay_bonus if category == "outfits" else 0))
    per_bucket = max(1, (target_model + len(buckets) - 1) // max(1, len(buckets)))
    orientation = "portrait" if category == "characters" else "any"
    min_edge = 600 if category == "outfits" else 720

    with tempfile.TemporaryDirectory(prefix=f"moflow_cn_{category}_") as tmp:
        tmp_dir = Path(tmp)
        for sub_tag, queries in buckets:
            if len(saved_items) >= target_model:
                break
            already_sub = sum(1 for x in saved_items if x.get("sub_tag") == sub_tag)
            need_sub = max(0, per_bucket - already_sub)
            if need_sub == 0:
                continue

            cands: list[AssetCandidate] = []
            for q in queries:
                cands.extend(fetch_huaban_hd(
                    session, q, category=category, sub_tag=sub_tag,
                    min_short_edge=min_edge, orientation=orientation, pages=2, limit=25,
                ))
            if len(cands) < need_sub * 3:
                for q in queries[:2]:
                    cands.extend(fetch_bing_cn_clean(session, q, category=category, sub_tag=sub_tag, limit=18))

            got_sub = 0
            for cand in cands:
                if got_sub >= need_sub or len(saved_items) >= target_model:
                    break
                referer = "https://huaban.com/" if cand.source == "huaban" else "https://cn.bing.com/"
                raw = download_image_bytes(session, cand.url, referer=referer)
                if not raw:
                    continue
                sha = hashlib.sha256(raw).hexdigest()
                if sha in seen_sha:
                    continue
                tmp_jpg = tmp_dir / f"{sha[:16]}.jpg"
                if not _save_verified_jpg(raw, tmp_jpg):
                    continue

                if category == "scenes":
                    qc = audit_cn_scene_image(tmp_jpg, min_short_edge=min_edge, require_empty=require_empty_scene)
                elif category == "characters":
                    qc = audit_cn_portrait_image(tmp_jpg, min_short_edge=min_edge)
                else:
                    h_out = headless_dir / f"{len(saved_items)+1:02d}_{sub_tag}_{sha[:8]}_headless.jpg"
                    qc = audit_cn_outfit_image(tmp_jpg, min_short_edge=min_edge, is_flatlay=False, headless_out=h_out)

                if not qc.get("passed"):
                    continue
                dh = int(qc.get("dhash") or 0)
                if is_dhash_duplicate(dh, seen_dhash):
                    continue

                seq = len(saved_items) + 1
                final_jpg = out_dir / f"{seq:02d}_{sub_tag}_{cand.source}_{sha[:8]}.jpg"
                final_jpg.write_bytes(tmp_jpg.read_bytes())
                seen_sha.add(sha)
                if dh:
                    seen_dhash.append(dh)

                entry = {
                    "id": seq,
                    "category": category,
                    "sub_tag": sub_tag,
                    "source": cand.source,
                    "url": cand.url,
                    "title": cand.title,
                    "path": str(final_jpg),
                    "width": qc["width"],
                    "height": qc["height"],
                    "sharpness": qc["sharpness"],
                    "dhash": dh,
                    "headless": qc.get("headless", ""),
                }
                saved_items.append(entry)
                catalog.register(final_jpg, category, sub_tag, title=cand.title, prompt_hint=sub_tag, qc_report=qc, copy_file=False)
                got_sub += 1
                print(
                    f"[{category.upper()} #{seq:02d}/{target_total}] ({sub_tag}) {qc['width']}x{qc['height']} "
                    f"sharp={qc['sharpness']} {cand.source} -> {final_jpg.name}",
                    flush=True,
                )

        # Optional clean zero-watermark flat-lay outfits from HF VITON-HD
        if category == "outfits" and flatlay_bonus > 0 and len(saved_items) < target_total:
            fl_cands = fetch_hf_viton_candidates(count=flatlay_bonus * 2)
            for cand in fl_cands:
                if len(saved_items) >= target_total:
                    break
                raw = download_image_bytes(session, cand.url)
                if not raw:
                    continue
                sha = hashlib.sha256(raw).hexdigest()
                if sha in seen_sha:
                    continue
                tmp_jpg = tmp_dir / f"fl_{sha[:16]}.jpg"
                if not _save_verified_jpg(raw, tmp_jpg):
                    continue
                qc = audit_cn_outfit_image(tmp_jpg, min_short_edge=512, is_flatlay=True)
                if not qc.get("passed"):
                    continue
                dh = int(qc.get("dhash") or 0)
                if is_dhash_duplicate(dh, seen_dhash):
                    continue
                seq = len(saved_items) + 1
                final_jpg = out_dir / f"{seq:02d}_flatlay_viton_{sha[:8]}.jpg"
                final_jpg.write_bytes(tmp_jpg.read_bytes())
                seen_sha.add(sha)
                if dh:
                    seen_dhash.append(dh)
                entry = {
                    "id": seq,
                    "category": category,
                    "sub_tag": "flatlay",
                    "source": cand.source,
                    "url": cand.url,
                    "title": cand.title,
                    "path": str(final_jpg),
                    "width": qc["width"],
                    "height": qc["height"],
                    "sharpness": qc["sharpness"],
                    "dhash": dh,
                    "headless": "",
                }
                saved_items.append(entry)
                catalog.register(final_jpg, "outfits", "flatlay", title=cand.title, prompt_hint="flatlay", qc_report=qc, copy_file=False)
                print(
                    f"[OUTFITS #{seq:02d}/{target_total}] (flatlay) {qc['width']}x{qc['height']} {final_jpg.name}",
                    flush=True,
                )

    grid_path = out_dir / f"review_grid_{category}.jpg"
    build_review_grid(saved_items, grid_path, cols=5)
    summary = {
        "category": category,
        "count": len(saved_items),
        "target": target_total,
        "out_dir": str(out_dir),
        "review_grid": str(grid_path) if grid_path.is_file() else "",
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "items": saved_items,
    }
    manifest_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"=== {category.upper()} DONE: {len(saved_items)}/{target_total} -> {grid_path} ===", flush=True)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Download Domestic Chinese Scene/Character/Outfit Review Libraries")
    parser.add_argument("--category", choices=["scenes", "characters", "outfits", "all"], default="all")
    parser.add_argument("--scene-count", type=int, default=20)
    parser.add_argument("--char-count", type=int, default=15)
    parser.add_argument("--outfit-count", type=int, default=20)
    parser.add_argument("--flatlay-bonus", type=int, default=4)
    parser.add_argument("--allow-people-in-scenes", action="store_true")
    parser.add_argument("--subdir", default="cn_review")
    args = parser.parse_args()

    session = build_http_session()
    lib_root = ROOT / "data" / "library"
    catalog = AssetCatalog(lib_root)
    results: dict[str, Any] = {}

    if args.category in {"scenes", "all"}:
        results["scenes"] = _collect_bucket(
            session, category="scenes", buckets=SCENE_BUCKETS,
            target_total=args.scene_count, out_dir=lib_root / "scenes" / args.subdir,
            catalog=catalog, require_empty_scene=not args.allow_people_in_scenes,
        )
    if args.category in {"characters", "all"}:
        results["characters"] = _collect_bucket(
            session, category="characters", buckets=CHARACTER_BUCKETS,
            target_total=args.char_count, out_dir=lib_root / "characters" / args.subdir,
            catalog=catalog,
        )
    if args.category in {"outfits", "all"}:
        results["outfits"] = _collect_bucket(
            session, category="outfits", buckets=OUTFIT_BUCKETS,
            target_total=args.outfit_count, out_dir=lib_root / "outfits" / args.subdir,
            catalog=catalog, flatlay_bonus=args.flatlay_bonus,
        )

    print("\n=== ALL REQUESTED CN LIBRARIES COMPLETE ===", flush=True)
    for k, v in results.items():
        print(f"  {k:12s}: {v['count']}/{v['target']} | grid={v['review_grid']}", flush=True)


if __name__ == "__main__":
    main()
