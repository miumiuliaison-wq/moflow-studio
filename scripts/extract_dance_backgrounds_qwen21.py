"""Extract 10 clean, empty, 9:16 dance-ready Chinese background plates from real dance frames
using RunningHub 2102758266219864065 (QwenImage2.1 Image Editing).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.cn_asset_library import build_review_grid
from backend.workflow_runner import APPS, WorkflowRunner

RAW1 = ROOT / "data" / "library" / "scenes" / "douyin_dance_bg_raw"
RAW2 = ROOT / "data" / "library" / "scenes" / "douyin_dance_bg_raw2"
OUT_DIR = ROOT / "data" / "library" / "scenes" / "douyin_dance_empty_bg"

BASE_PROMPT = (
    "仅以图1为唯一参考，彻底移除画面中的全部人物、人物身体部位、人物投影、手持手机以及所有文字字幕贴纸水印；"
    "在人物原本遮挡的位置自然无缝补全真实连续的地面瓷砖/木地板/水泥泥土地、墙面、踢脚线、门框、家具与背景细节。"
    "严格保持原图真实手机原相机拍摄机位、相机高度、广角透视、原有房间/院子布局、自然光线色温与清晰度100%不变，"
    "输出一张干净无人的9:16竖屏实拍空场景底板，适合后续用于人物全身舞蹈背景，绝不新增无关摆设或文字。"
)

TASKS: list[dict[str, Any]] = [
    {"id": 1, "slug": "01_dorm_bunk_hallway", "tag": "dorm", "src": RAW1 / "01_dorm_7708627360056965099.jpg", "extra": "彻底清除中间两名女生及画面上的红心与全部文字，完整补全中国大学宿舍瓷砖过道、两侧木质上床下桌书桌与白色护栏床架。"},
    {"id": 2, "slug": "02_dorm_green_door", "tag": "dorm", "src": RAW1 / "05_dorm_7693915123186000282.jpg", "extra": "彻底清除中间女生、白色卡通贴纸与文字气泡，完整补全绿色老式宿舍木门、上床下桌梯子、床帘与干净瓷砖地面。"},
    {"id": 3, "slug": "03_dorm_bunny_curtain", "tag": "dorm", "src": RAW1 / "06_dorm_7709826340342561137.jpg", "extra": "彻底清除前景举手机的手和镜前站立人物，完整补全明亮的高校女生宿舍白色铁柜、卡通兔床帘、地面与自然日光。"},
    {"id": 4, "slug": "04_living_modern_sofa", "tag": "living", "src": RAW2 / "02_living_girl_7713502648969081306.jpg", "extra": "彻底清除中间站立的女性及阴影，完整补全落地浅灰窗帘、米灰色布艺沙发、黑白格纹沙发巾与干净明亮的客厅木地板。"},
    {"id": 5, "slug": "05_living_cozy_ac", "tag": "living", "src": RAW2 / "04_living_girl_7713884578231032393.jpg", "extra": "彻底清除中间站立的女性及地面影子，完整补全中国普通家庭白墙、左侧壁挂空调、白色褶皱沙发巾布艺沙发、茶几边角与木地板。"},
    {"id": 6, "slug": "06_living_curtain_darksofa", "tag": "living", "src": RAW2 / "05_bedroom_girl_7713528945967358607.jpg", "extra": "彻底清除站立女性及阴影，完整补全大面积灰白色落地垂感窗帘、左侧深色皮沙发与干净通透的客厅地面。"},
    {"id": 7, "slug": "07_bedroom_warm_lamp", "tag": "bedroom", "src": RAW1 / "04_dorm_7706082472153615743.jpg", "extra": "彻底清除画面中所有人物与动态模糊人影，完整补全暖黄灯光下的温馨居家/房间木质家具、床铺、窗帘与完整空旷地面。"},
    {"id": 8, "slug": "08_rural_clay_reddoor", "tag": "rural", "src": RAW2 / "08_bedroom_girl_7660320723148026745.jpg", "extra": "彻底清除中间小女孩及阴影，完整保留并补全中国农村真实斑驳黄泥土墙、贴着红色福字的老木门框、门内昏暗老屋与门前朴素水泥泥土地面。"},
    {"id": 9, "slug": "09_rural_farm_doorway", "tag": "rural", "src": RAW2 / "15_local_rural_door.jpg", "extra": "彻底清除中间女性及右上角B站水印文字，完整补全中国农村自建房白墙、壁挂空调、敞开的玻璃防盗门、门外乡村绿树泥土院子与室内瓷砖地面。"},
    {"id": 10, "slug": "10_rural_brick_firewood", "tag": "rural", "src": RAW2 / "18_local_rural_brick.jpg", "extra": "彻底清除中间穿黄裙女性、底部字幕及右上角水印，完整补全中国农村真实红砖老墙、墙角木柴柴火垛、上方垂落绿树枝叶与老旧水泥泥土院子地面。"},
]


def _make_before_after(items: list[dict[str, Any]], out_path: Path) -> None:
    tw, th = 240, 420
    pairs: list[Image.Image] = []
    for it in items:
        src_p, dst_p = Path(it["src"]), Path(it["dst"])
        if not src_p.is_file() or not dst_p.is_file():
            continue
        pair = Image.new("RGB", (tw * 2 + 6, th + 28), (18, 18, 20))
        draw = ImageDraw.Draw(pair)
        draw.text((8, 6), f"#{it['id']:02d} [{it['tag']}] BEFORE -> AFTER", fill=(255, 240, 140))
        for j, p in enumerate((src_p, dst_p)):
            with Image.open(p) as im:
                rgb = im.convert("RGB")
                rgb.thumbnail((tw, th), Image.Resampling.LANCZOS)
                x0 = j * (tw + 6) + (tw - rgb.width) // 2
                y0 = 28 + (th - rgb.height) // 2
                pair.paste(rgb, (x0, y0))
        pairs.append(pair)
    if not pairs:
        return
    cols = 2
    rows = (len(pairs) + cols - 1) // cols
    pw, ph = pairs[0].size
    canvas = Image.new("RGB", (cols * pw + 12, rows * ph + 12), (12, 12, 14))
    for i, pr in enumerate(pairs):
        canvas.paste(pr, ((i % cols) * (pw + 6) + 3, (i // cols) * (ph + 6) + 3))
    canvas.save(out_path, format="JPEG", quality=92)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    wf = WorkflowRunner()
    total_pts = 0.0
    results: list[dict[str, Any]] = []

    with httpx.Client(timeout=240, trust_env=False) as client:
        for t in TASKS:
            src: Path = t["src"]
            if not src.is_file():
                print(f"[SKIP] missing source: {src}", flush=True)
                continue
            out_img = OUT_DIR / f"{t['slug']}.png"
            if out_img.is_file() and out_img.stat().st_size > 80_000:
                with Image.open(out_img) as im:
                    w, h = im.size
                print(f"[{time.strftime('%H:%M:%S')}] [REUSE #{t['id']:02d}] {out_img.name}", flush=True)
                results.append({"id": t["id"], "slug": t["slug"], "tag": t["tag"], "sub_tag": t["tag"], "src": str(src), "dst": str(out_img), "path": str(out_img), "width": w, "height": h, "points": 0.0, "status": "REUSED"})
                continue

            up_path = wf.prepare_upload_image(src)
            prompt = f"{BASE_PROMPT} {t['extra']}"
            for attempt in range(1, 3):
                try:
                    url = wf.upload(client, up_path)
                    nodes = wf.build_qwen21_edit_nodes(url, prompt, aspect_ratio="9:16 (Portrait Widescreen)", megapixels="2")
                    tid = wf.submit(client, APPS["qwen21_edit"], nodes, instance_type="default")
                    print(f"[{time.strftime('%H:%M:%S')}] [#{t['id']:02d}/10] {t['slug']} -> taskId={tid}", flush=True)
                    res = wf.poll_and_download(client, tid, out_img)
                    pts = float(res.get("charged_points") or 0.0)
                    total_pts += pts
                    with Image.open(out_img) as im:
                        w, h = im.size
                    print(f"[{time.strftime('%H:%M:%S')}] [#{t['id']:02d}/10 DONE] {out_img.name} {w}x{h} ({pts:.2f} pts)", flush=True)
                    results.append({"id": t["id"], "slug": t["slug"], "tag": t["tag"], "sub_tag": t["tag"], "src": str(src), "dst": str(out_img), "path": str(out_img), "width": w, "height": h, "task_id": tid, "points": round(pts, 2), "status": "SUCCESS"})
                    break
                except Exception as exc:
                    print(f"[{time.strftime('%H:%M:%S')}] [WARN #{t['id']:02d} try {attempt}] {exc}", flush=True)
                    if attempt == 2:
                        results.append({"id": t["id"], "slug": t["slug"], "tag": t["tag"], "src": str(src), "status": "FAILED", "error": str(exc)})
                    else:
                        time.sleep(3)

    ok_items = [x for x in results if x.get("status") in {"SUCCESS", "REUSED"}]
    grid_path = OUT_DIR / "empty_bg_review_grid.jpg"
    ba_path = OUT_DIR / "before_after_grid.jpg"
    build_review_grid(ok_items, grid_path, cols=5, thumb_w=280, thumb_h=480)
    _make_before_after(ok_items, ba_path)
    (OUT_DIR / "manifest.json").write_text(
        json.dumps({"completed": len(ok_items), "total_points": round(total_pts, 2), "grid": str(grid_path), "before_after": str(ba_path), "items": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n=== ALL 10 DANCE EMPTY BACKGROUNDS DONE: {len(ok_items)}/10 | pts={total_pts:.2f} ===\nGrid={grid_path}\nBeforeAfter={ba_path}", flush=True)


if __name__ == "__main__":
    main()
