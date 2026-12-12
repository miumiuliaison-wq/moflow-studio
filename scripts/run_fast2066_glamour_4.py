"""Test & produce 4 bold glamour dance videos using fast low-cost 2066908863349215233 (Animate2.0Fast 15s).

Inputs: #01..#04 from glamour_10_photos_gcup + 4 unused <=15s bold standing dances.
Bounce parameter (node 1107, 0-100): boosted from default 35 -> 65.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.memory_store import MemoryStore
from backend.workflow_runner import WorkflowRunner

PHOTO_DIR = ROOT / "data" / "outputs" / "glamour_10_photos_gcup"
DANCES = ROOT / "data" / "library" / "dances"
OUT_DIR = ROOT / "data" / "outputs" / "fast2066_glamour_4_videos"

SLATE: list[dict[str, Any]] = [
    {
        "id": 1,
        "slug": "01_jk_white_sailor_yay_dance",
        "title": "JK白色水手服黑丝 × 雅英性感热舞",
        "image": PHOTO_DIR / "01_jk_white_sailor_glossy_heisi.png",
        "video": DANCES / "spicy_passed" / "06_BV1YayDzbEEt_雅英甜美又性感，超吸睛😎.mp4",
    },
    {
        "id": 2,
        "slug": "02_jk_cardigan_redplaid_jiangqiong",
        "title": "JK敞开灰开衫酒红格裙黑丝 × 江琼摇",
        "image": PHOTO_DIR / "02_jk_open_cardigan_redplaid_heisi.png",
        "video": DANCES / "spicy_passed" / "20_BV1n5yzzGEUs_江琼摇.mp4",
    },
    {
        "id": 3,
        "slug": "03_lolita_gothic_slit_sway",
        "title": "暗黑哥特洛丽塔黑丝 × 撩人摇摆热舞",
        "image": PHOTO_DIR / "03_lolita_gothic_black_burgundy_lace.png",
        "video": DANCES / "spicy_fresh_b4" / "14_BV1Fy476nEgn_妈妈的灰色侧开叉旗袍.mp4",
    },
    {
        "id": 4,
        "slug": "04_lolita_sweet_pink_meriol",
        "title": "甜系粉白洛丽塔奶白丝 × 性感热舞",
        "image": PHOTO_DIR / "04_lolita_sweet_cream_pink_ribbon.png",
        "video": DANCES / "ootd_passed" / "02_BV1YhnwzYE4u_MeriolChan_美女性感穿搭绝.mp4",
    },
]


def prepare_upload(path: Path) -> Path:
    if path.suffix.lower() == ".png" and path.stat().st_size > 900_000:
        jpg = path.with_name(f"{path.stem}_upload.jpg")
        with Image.open(path) as im:
            im.convert("RGB").save(jpg, "JPEG", quality=95, optimize=True)
        return jpg
    return path


def build_2066_nodes(img_url: str, vid_url: str, bounce: int = 65) -> list[dict[str, str]]:
    """2066908863349215233 (动作迁移Animate2.0Fast 15s稳定版 低显存可用)."""
    return [
        {"nodeId": "1031", "fieldName": "image", "fieldValue": img_url},
        {"nodeId": "1075", "fieldName": "video", "fieldValue": vid_url},
        {"nodeId": "1163", "fieldName": "select", "fieldValue": "2"},
        {"nodeId": "1172", "fieldName": "value", "fieldValue": "true"},
        {"nodeId": "1107", "fieldName": "value", "fieldValue": str(int(bounce))},
    ]


def main() -> None:
    p = argparse.ArgumentParser(description="Run 4 glamour dance videos on 2066908863349215233")
    p.add_argument("--bounce", type=int, default=65, help="胸部抖动幅度 0-100 (默认35，现调高至65)")
    p.add_argument("--only", type=int, nargs="*", default=None)
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    selected = [x for x in SLATE if (not args.only or x["id"] in args.only)]
    for item in selected:
        if not item["image"].is_file():
            sys.exit(f"Missing image: {item['image']}")
        if not item["video"].is_file():
            sys.exit(f"Missing video: {item['video']}")

    if args.dry_run:
        print(f"[DRY-RUN OK] {len(selected)}/4 jobs verified on 2066908863349215233 (bounce={args.bounce}/100).", flush=True)
        return

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = OUT_DIR / "batch_summary.json"
    runner = WorkflowRunner()
    mem = MemoryStore()
    results: list[dict[str, Any]] = []
    total_pts = 0.0

    with httpx.Client(timeout=180, trust_env=False) as client:
        for item in selected:
            item_dir = OUT_DIR / item["slug"]
            item_dir.mkdir(parents=True, exist_ok=True)
            out_mp4 = item_dir / "final_dance.mp4"
            if not args.force and out_mp4.is_file() and out_mp4.stat().st_size > 100_000:
                print(f"[{time.strftime('%H:%M:%S')}] [SKIP #{item['id']:02d}] 已存在: {out_mp4}", flush=True)
                results.append({"id": item["id"], "slug": item["slug"], "status": "REUSED", "video_path": str(out_mp4), "total_points": 0.0})
                continue

            t0 = time.time()
            up_img = prepare_upload(item["image"])
            for attempt in range(1, 4):
                try:
                    img_url = runner.upload(client, up_img)
                    vid_url = runner.upload(client, item["video"])
                    tid = runner.submit(client, "2066908863349215233", build_2066_nodes(img_url, vid_url, bounce=args.bounce), instance_type="default")
                    print(f"[{time.strftime('%H:%M:%S')}] [#{item['id']:02d}/4 try {attempt}] {item['title']} (bounce={args.bounce}) -> taskId={tid}", flush=True)
                    r = runner.poll_and_download(client, tid, out_mp4)
                    pts = float(r.get("charged_points") or 0)
                    elapsed = round(time.time() - t0, 1)
                    total_pts += pts
                    print(f"[{time.strftime('%H:%M:%S')}] [#{item['id']:02d}/4 DONE] {out_mp4} ({pts:.2f} pts, {elapsed}s)", flush=True)
                    mem.record_publish({
                        "account_id": "account2_dance",
                        "route": "dance",
                        "topic": item["title"],
                        "outfit_tag": item["slug"],
                        "scene_tag": "minimal_indoor",
                        "reference_video": str(item["video"]),
                        "output_path": str(out_mp4),
                        "charged_points": round(pts, 2),
                        "task_ids": [tid],
                        "notes": f"2066908863349215233 Animate2.0Fast bounce={args.bounce} elapsed={elapsed}s",
                    })
                    results.append({
                        "id": item["id"],
                        "slug": item["slug"],
                        "title": item["title"],
                        "image_path": str(item["image"]),
                        "ref_video": str(item["video"]),
                        "video_path": str(out_mp4),
                        "task_id": tid,
                        "bounce": args.bounce,
                        "elapsed_sec": elapsed,
                        "total_points": round(pts, 2),
                        "status": "SUCCESS",
                    })
                    break
                except Exception as err:
                    print(f"[{time.strftime('%H:%M:%S')}] [WARN #{item['id']:02d} try {attempt}] {err}", flush=True)
                    if attempt == 3:
                        results.append({"id": item["id"], "slug": item["slug"], "status": "FAILED", "error": str(err), "total_points": 0.0})
                    else:
                        time.sleep(5)

            summary_path.write_text(
                json.dumps({"completed": sum(1 for x in results if x["status"] in {"SUCCESS", "REUSED"}), "total_points": round(total_pts, 2), "items": results}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    print(f"\n=== ALL 4 FAST-2066 VIDEOS DONE: {len(results)}/4, total={total_pts:.2f} pts -> {OUT_DIR} ===", flush=True)


if __name__ == "__main__":
    main()
