"""Run 6 HD 720x1280 30fps Quality-Mode spicy dance motion-transfer videos on Qwen2.1 restored portraits (#01, #02, #03, #05, #06, #07 — excluding #04).

Workflow: RunningHub 2076665141367066626 ([SCAIL2-V3] Pose Transfer & Character Replacement)
Settings: Quality mode (441=false), 720x1280 HD, 30fps, 10.8-12.5s, bounce=0.72 (0.80 for #07).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import httpx
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.memory_store import MemoryStore
from backend.workflow_runner import WorkflowRunner

IMG_DIR = ROOT / "data" / "outputs" / "qwen21_restored_7"
DANCE_DIR = ROOT / "data" / "library" / "dances"
OUT_DIR = ROOT / "data" / "outputs" / "qwen21_6_spicy_hd30"
APP_ID = "2076665141367066626"

SLATE: list[dict[str, Any]] = [
    {
        "id": 1,
        "slug": "01_night_puffer_kuaiyao",
        "image": IMG_DIR / "01_night_puffer.png",
        "video": DANCE_DIR / "spicy_fresh_b4" / "02_BV1LisJ62E5G_快摇.mp4",
        "duration": 12,
        "bounce": 0.70,
        "label": "夜路灰羽绒双麻花辫 + 高能快摇扭胯",
    },
    {
        "id": 2,
        "slug": "02_dark_jk_glasses_garter_sway",
        "image": IMG_DIR / "02_dark_jk_glasses.png",
        "video": DANCE_DIR / "college_passed" / "20_BV1MLyLzWEvN_【羊崽崽女大】Up主探索中，欢迎收看求三连！.mp4",
        "duration": 11,
        "bounce": 0.70,
        "label": "暗调眼镜短发JK格裙 + 纯欲扭胯热舞",
    },
    {
        "id": 3,
        "slug": "03_bedroom_lolita_sweet_spicy",
        "image": IMG_DIR / "03_bedroom_lolita.png",
        "video": DANCE_DIR / "college_passed" / "10_BV1YQhgzjEHC_请和这样的我恋爱吧手势舞.mp4",
        "duration": 12,
        "bounce": 0.65,
        "label": "粉白卧室洛丽塔白丝 + 全身甜辣扭舞",
    },
    {
        "id": 5,
        "slug": "05_catear_maid_meriol_sexy",
        "image": IMG_DIR / "05_catear_maid.png",
        "video": DANCE_DIR / "ootd_passed" / "02_BV1YhnwzYE4u_MeriolChan_美女性感穿搭绝.mp4",
        "duration": 12,
        "bounce": 0.72,
        "label": "黑猫耳双辫粉白女仆裙 + 性感扭胯热舞",
    },
    {
        "id": 6,
        "slug": "06_alley_bob_skirt_rewu",
        "image": IMG_DIR / "06_alley_bob_skirt.png",
        "video": DANCE_DIR / "spicy_fresh_b4" / "08_BV1f7yzzuE8j_热舞.mp4",
        "duration": 12,
        "bounce": 0.72,
        "label": "暖阳老砖巷短发蝴蝶裙白丝 + 高能卡点热舞",
    },
    {
        "id": 7,
        "slug": "07_room_tube_green_dabaichui",
        "image": IMG_DIR / "07_room_tube_green.png",
        "video": DANCE_DIR / "spicy_passed" / "03_BV1CKy5z6E2h_经典大摆锤.mp4",
        "duration": 12,
        "bounce": 0.80,
        "label": "室内盘发抹胸墨绿包臀裙 + 经典大摆锤热舞",
    },
]


def _prepare_upload_image(src: Path, work_dir: Path) -> Path:
    if src.stat().st_size <= 900_000 and src.suffix.lower() in {".jpg", ".jpeg"}:
        return src
    dst = work_dir / f"{src.stem}_upload.jpg"
    with Image.open(src) as im:
        im.convert("RGB").save(dst, format="JPEG", quality=94, optimize=True)
    return dst


def _video_meta(path: Path) -> dict[str, Any]:
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    n = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    return {"width": w, "height": h, "fps": round(fps, 2), "duration": round(n / fps, 2) if fps > 0 else 0.0}


def build_nodes(img_url: str, vid_url: str, duration: int, bounce: float) -> list[dict[str, str]]:
    return [
        {"nodeId": "30", "fieldName": "image", "fieldValue": img_url},
        {"nodeId": "33", "fieldName": "video", "fieldValue": vid_url},
        {"nodeId": "431", "fieldName": "value", "fieldValue": "false"},
        {"nodeId": "443", "fieldName": "prompt", "fieldValue": "女人"},
        {"nodeId": "320", "fieldName": "value", "fieldValue": "1"},
        {"nodeId": "451", "fieldName": "value", "fieldValue": str(bounce)},
        {"nodeId": "427", "fieldName": "value", "fieldValue": "720"},
        {"nodeId": "428", "fieldName": "value", "fieldValue": "1280"},
        {"nodeId": "430", "fieldName": "value", "fieldValue": str(duration)},
        {"nodeId": "429", "fieldName": "value", "fieldValue": "30"},
        {"nodeId": "441", "fieldName": "value", "fieldValue": "false"},
        {"nodeId": "446", "fieldName": "value", "fieldValue": "false"},
    ]


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = OUT_DIR / "batch_summary.json"
    runner = WorkflowRunner()
    mem = MemoryStore()
    results: list[dict[str, Any]] = []
    total_pts = 0.0

    for item in SLATE:
        assert item["image"].is_file(), f"Missing image: {item['image']}"
        assert item["video"].is_file(), f"Missing video: {item['video']}"

    with httpx.Client(timeout=300, trust_env=False) as client:
        for idx, item in enumerate(SLATE, start=1):
            item_dir = OUT_DIR / item["slug"]
            item_dir.mkdir(parents=True, exist_ok=True)
            out_mp4 = item_dir / "final_dance.mp4"
            if out_mp4.is_file() and out_mp4.stat().st_size > 200_000:
                meta = _video_meta(out_mp4)
                print(f"[{time.strftime('%H:%M:%S')}] [SKIP {idx}/6] 复用已有: {out_mp4}", flush=True)
                results.append({"id": item["id"], "slug": item["slug"], "label": item["label"], "path": str(out_mp4), "meta": meta, "points": 0.0, "status": "REUSED"})
                continue

            up_img_file = _prepare_upload_image(item["image"], item_dir)
            preset_tid = str(item.get("existing_tid") or "")
            for attempt in range(1, 4):
                try:
                    if preset_tid and attempt == 1:
                        tid = preset_tid
                        print(f"[{time.strftime('%H:%M:%S')}] [{idx}/6 resume] {item['label']} -> polling existing taskId={tid}", flush=True)
                    else:
                        img_url = runner.upload(client, up_img_file)
                        vid_url = runner.upload(client, item["video"])
                        nodes = build_nodes(img_url, vid_url, item["duration"], item["bounce"])
                        tid = runner.submit(client, APP_ID, nodes, instance_type="default")
                        print(f"[{time.strftime('%H:%M:%S')}] [{idx}/6 try {attempt}] {item['label']} ({item['duration']}s 720x1280 30fps bounce={item['bounce']}) -> taskId={tid}", flush=True)
                    # Poll up to 45 min (keep polling same taskId if 25-min poll window expires; never duplicate-submit!)
                    r = None
                    for poll_round in range(2):
                        try:
                            r = runner.poll_and_download(client, tid, out_mp4)
                            break
                        except TimeoutError:
                            if poll_round == 1:
                                raise
                            print(f"[{time.strftime('%H:%M:%S')}] [{idx}/6] taskId={tid} 仍在云端渲染，继续等待（不重复提交）...", flush=True)
                    assert r is not None
                    pts = float(r.get("charged_points") or 0)
                    total_pts += pts
                    meta = _video_meta(out_mp4)
                    print(f"[{time.strftime('%H:%M:%S')}] [{idx}/6 DONE] {out_mp4.name} {meta['width']}x{meta['height']} {meta['fps']}fps {meta['duration']}s ({pts:.2f} pts)", flush=True)
                    mem.record_publish({
                        "account_id": "account2_dance",
                        "route": "dance",
                        "topic": item["label"],
                        "outfit_tag": item["slug"],
                        "reference_video": str(item["video"]),
                        "output_path": str(out_mp4),
                        "charged_points": round(pts, 2),
                    })
                    results.append({
                        "id": item["id"],
                        "slug": item["slug"],
                        "label": item["label"],
                        "source_image": str(item["image"]),
                        "ref_video": str(item["video"]),
                        "path": str(out_mp4),
                        "task_id": tid,
                        "meta": meta,
                        "points": round(pts, 2),
                        "status": "SUCCESS",
                    })
                    break
                except Exception as exc:
                    print(f"[{time.strftime('%H:%M:%S')}] [WARN {idx}/6 try {attempt}] {exc}", flush=True)
                    if attempt == 3:
                        results.append({"id": item["id"], "slug": item["slug"], "label": item["label"], "status": "FAILED", "error": str(exc)})
                    else:
                        time.sleep(5)

            summary_path.write_text(
                json.dumps(
                    {
                        "app_id": APP_ID,
                        "quality_mode": "HD 720x1280 30fps (441=false)",
                        "completed": sum(1 for x in results if x["status"] in {"SUCCESS", "REUSED"}),
                        "total_points": round(total_pts, 2),
                        "items": results,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

    print(f"\n=== ALL 6 HD 30FPS SPICY VIDEOS DONE: {sum(1 for x in results if x['status'] in {'SUCCESS', 'REUSED'})}/6, total={total_pts:.2f} pts -> {OUT_DIR} ===", flush=True)


if __name__ == "__main__":
    main()
