"""Ultra-Realistic Dorm Finger-Dance Motion Transfer Pipeline (3-Stage RunningHub Top Workflows).

Stage 1: 2073016097397362689 (图生图真实肤质, 77.8K runs, ~14 pts)
         Uses the user's favorite non-AI real face from morning_classroom_v2_7s to create
         a candid, lived-in Chinese university loft-bed dorm chest-up hero image.
Stage 2: 2013556064565858306 (FLUX.2-Klein 真像造像师, 21.6K runs, ~6 pts)
         Identity-locked realistic skin pore / flyaway hair restoration (anti-plastic).
Stage 3: 2002895355370958850 (Wan2.2-Animate-V5 动作迁移, 39.2K runs, ~73 pts, 720x1280)
         Drives the exact dorm hero image with local finger-dance reference #08 (9s, 30fps).
Stage 4: Pure-CPU 4-layer AI Realism & Face Consistency Gate (0 pts).
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ai_realism_gate import audit_realism
from backend.memory_store import MemoryStore
from backend.workflow_runner import WorkflowRunner

SOURCE_FACE = Path(r"C:\Users\LENOVO\.gemini\antigravity\brain\1693da79-ea98-49af-aad0-9690714e7b1c\scratch\fav_classroom_1.jpg")
NEW_ANCHOR = ROOT / "data" / "character_anchor_v3_realface.jpg"
REF_VIDEO = ROOT / "data" / "library" / "dances" / "college_passed" / "09_BV1Yqh16YELt_谈天谈地谈恋爱～.mp4"
OUT_DIR = ROOT / "data" / "outputs" / "dorm_finger_dance_wan22_real"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    log_file = OUT_DIR / "run.log"

    def log(msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        with log_file.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    if not NEW_ANCHOR.is_file():
        if not SOURCE_FACE.is_file():
            raise FileNotFoundError(f"Missing source face: {SOURCE_FACE}")
        shutil.copy2(SOURCE_FACE, NEW_ANCHOR)
    if not REF_VIDEO.is_file():
        raise FileNotFoundError(f"Missing finger-dance video: {REF_VIDEO}")

    shutil.copy2(NEW_ANCHOR, OUT_DIR / "00_source_face.jpg")

    runner = WorkflowRunner()
    mem = MemoryStore()
    total_pts = 0.0
    task_ids: dict[str, str] = {}

    hero_i2i = OUT_DIR / "01_dorm_hero_i2i.png"
    hero_realskin = OUT_DIR / "02_dorm_hero_realskin.png"
    final_mp4 = OUT_DIR / "final_dorm_finger_dance.mp4"

    dorm_prompt = (
        "保持人物一致性，100%严格保留参考图中这位清秀普通中国女大学生的真实长相、自然鹅蛋脸、微困清透眼神、真实发缝碎发与细腻真实毛孔肤质"
        "（绝不变成网红AI脸，保留极淡自然肤色纹理与松弛邻家感），"
        "将背景完整替换为真实的中国大学女生四人寝上床下桌宿舍书桌前：身后紧挨着插满课本、水杯与白色收纳盒的浅木色下铺书架，"
        "画面左侧是半开的白色宿舍衣柜隐约挂着日常外套，头顶正上方可见上铺原木床板底面、蓝白金属护栏与拉着的素色米白布艺遮光床帘；"
        "她身穿柔软贴身的浅灰白色日常长袖针织上衣，松弛自然地坐在书桌前正对镜头轻微笑着（嘴唇自然轻闭），"
        "iPhone前置原相机室内宿舍冷白吸顶灯与暖色桌面小台灯混合自然光直出，真实手机微广角胸上近景自拍构图（头顶留有自然呼吸空间、肩膀与上胸完整清晰方便手指舞），"
        "带细微真实手机感光颗粒与暗部噪点，零磨皮、零影棚光、零塑料感、画面中绝不出现手机或支架。"
    )

    with httpx.Client(timeout=180, trust_env=False) as client:
        # Stage 1: 2073016097397362689 (图生图真实肤质)
        if hero_i2i.is_file() and hero_i2i.stat().st_size > 50_000:
            log(f"[Stage 1] 复用已有宿舍底图: {hero_i2i}")
        else:
            log("[Stage 1] 上传新真人锚点图 -> 提交 2073016097397362689 (图生图真实肤质)...")
            face_url = runner.upload(client, NEW_ANCHOR)
            nodes_s1 = [
                {"nodeId": "185", "fieldName": "image", "fieldValue": face_url},
                {"nodeId": "180", "fieldName": "prompt", "fieldValue": dorm_prompt},
            ]
            tid1 = runner.submit(client, "2073016097397362689", nodes_s1, instance_type="default")
            task_ids["stage1_realskin_i2i"] = tid1
            log(f"[Stage 1] 已提交 taskId={tid1}")
            r1 = runner.poll_and_download(client, tid1, hero_i2i)
            p1 = float(r1.get("charged_points") or 0)
            total_pts += p1
            log(f"[Stage 1] 完成: {hero_i2i.name} ({p1:.2f} pts)")

        # Stage 2: 2013556064565858306 (FLUX.2-Klein 真像造像师, ~6 pts)
        if hero_realskin.is_file() and hero_realskin.stat().st_size > 50_000:
            log(f"[Stage 2] 复用已有真像精修图: {hero_realskin}")
        else:
            log("[Stage 2] 上传宿舍底图 -> 提交 2013556064565858306 (FLUX.2-Klein 真像造像师)...")
            s1_url = runner.upload(client, hero_i2i)
            nodes_s2 = [
                {"nodeId": "1", "fieldName": "image", "fieldValue": s1_url},
                {"nodeId": "38", "fieldName": "select", "fieldValue": "4"},
                {"nodeId": "40", "fieldName": "strength_model", "fieldValue": "0.65"},
            ]
            tid2 = runner.submit(client, "2013556064565858306", nodes_s2, instance_type="default")
            task_ids["stage2_flux2_klein_fix"] = tid2
            log(f"[Stage 2] 已提交 taskId={tid2}")
            r2 = runner.poll_and_download(client, tid2, hero_realskin)
            p2 = float(r2.get("charged_points") or 0)
            total_pts += p2
            log(f"[Stage 2] 完成: {hero_realskin.name} ({p2:.2f} pts)")

        # Stage 3: 2002895355370958850 (Wan2.2-Animate-V5 动作迁移, 720x1280, 9s)
        log("[Stage 3] 上传真像宿舍母版 + #08 手指舞 -> 提交 2002895355370958850 (Wan2.2-Animate-V5)...")
        hero_url = runner.upload(client, hero_realskin)
        vid_url = runner.upload(client, REF_VIDEO)
        nodes_s3 = [
            {"nodeId": "57", "fieldName": "image", "fieldValue": hero_url},
            {"nodeId": "255", "fieldName": "video", "fieldValue": vid_url},
            {"nodeId": "278", "fieldName": "value", "fieldValue": "30"},
            {"nodeId": "376", "fieldName": "int", "fieldValue": "9"},
            {"nodeId": "375", "fieldName": "value", "fieldValue": "0.25"},
            {"nodeId": "259", "fieldName": "value", "fieldValue": "720"},
            {"nodeId": "260", "fieldName": "value", "fieldValue": "1280"},
        ]
        tid3 = runner.submit(client, "2002895355370958850", nodes_s3, instance_type="default")
        task_ids["stage3_wan22_animate_v5"] = tid3
        log(f"[Stage 3] 已提交 taskId={tid3} (预计耗时 4-8 分钟)")
        r3 = runner.poll_and_download(client, tid3, final_mp4)
        p3 = float(r3.get("charged_points") or 0)
        total_pts += p3
        log(f"[Stage 3] 完成: {final_mp4} ({p3:.2f} pts)")

    # Stage 4: Local 4-layer Realism & Face Consistency Gate (compared against NEW_ANCHOR)
    hero_audit = audit_realism(hero_realskin, anchor_path=NEW_ANCHOR, use_local_onnx=True)
    vid_audit = audit_realism(final_mp4, anchor_path=NEW_ANCHOR, use_local_onnx=True)
    log(
        f"[Stage 4] 质检完成 -> 视频 score={vid_audit.get('realism_score')} ai={vid_audit.get('ai_probability')} "
        f"face={vid_audit.get('face_similarity_avg')} (min {vid_audit.get('face_similarity_min')}) "
        f"plastic={vid_audit.get('plastic_skin_risk')} flicker={vid_audit.get('temporal_flicker')} verdict={vid_audit.get('verdict')}"
    )

    mem.record_publish({
        "route": "dance",
        "topic": "宿舍上床下桌手指舞(Wan2.2-Animate-V5+新真人脸)",
        "outfit_tag": "dorm_casual_knit",
        "scene_tag": "dorm_desk_real",
        "reference_video": str(REF_VIDEO),
        "output_path": str(final_mp4),
        "charged_points": round(total_pts, 2),
        "task_ids": list(task_ids.values()),
        "notes": "2073016097397362689 -> 2013556064565858306 -> 2002895355370958850",
    })

    result: dict[str, Any] = {
        "status": "SUCCESS",
        "anchor_face": str(NEW_ANCHOR),
        "ref_video": str(REF_VIDEO),
        "hero_i2i": str(hero_i2i),
        "hero_realskin": str(hero_realskin),
        "video_path": str(final_mp4),
        "task_ids": task_ids,
        "total_points": round(total_pts, 2),
        "hero_audit": hero_audit,
        "video_audit": vid_audit,
    }
    (OUT_DIR / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"=== ALL DONE! 总消耗 {total_pts:.2f} pts -> {final_mp4} ===")


if __name__ == "__main__":
    main()
