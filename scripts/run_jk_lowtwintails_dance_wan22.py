"""Ultra-Realistic JK Low-Twin-Tails Campus Dance Motion Transfer (Wan2.2-Animate-V5).

- Anchors on character_anchor_v3_realface.jpg with slightly softer, fuller/rounder oval face (less sharp V-chin / AI look)
- Hair: natural low twin tails with wispy stray bangs
- Outfit: authentic navy college JK shirt + bow tie + knit vest + pleated plaid skirt
- Environment: real Chinese university campus walkway with 2-3 blurred student passersby in diffused natural daylight
- Reference dance: local #17 standing dance (18_BV1NGyrzHEvc_喜欢这个舞蹈.mp4, 9s, 30fps, 720x1280)
- 3-stage pipeline: 2073016097397362689 -> 2013556064565858306 -> 2002895355370958850 + 4-layer CPU Realism Gate
"""
from __future__ import annotations

import json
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

ANCHOR = ROOT / "data" / "character_anchor_v3_realface.jpg"
REF_VIDEO = ROOT / "data" / "library" / "dances" / "college_passed" / "18_BV1NGyrzHEvc_喜欢这个舞蹈.mp4"
OUT_DIR = ROOT / "data" / "outputs" / "jk_lowtwintails_campus_dance_wan22"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    log_file = OUT_DIR / "run.log"

    def log(msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        with log_file.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    if not ANCHOR.is_file():
        raise FileNotFoundError(f"Missing anchor: {ANCHOR}")
    if not REF_VIDEO.is_file():
        raise FileNotFoundError(f"Missing dance video: {REF_VIDEO}")

    runner = WorkflowRunner()
    mem = MemoryStore()
    total_pts = 0.0
    task_ids: dict[str, str] = {}

    hero_i2i = OUT_DIR / "01_jk_hero_i2i.png"
    hero_realskin = OUT_DIR / "02_jk_hero_realskin.png"
    final_mp4 = OUT_DIR / "final_jk_lowtwintails_dance.mp4"

    jk_prompt = (
        "保持人物高度一致性，保留参考图中清秀普通中国女大学生的核心眉眼、神态与辨识度（不要大幅改变长相），"
        "仅将她的鹅蛋脸线条微调得稍微圆润柔和一些（双颊带一点点自然的少女柔和肉感、下巴更圆润自然不尖削，彻底去除尖下巴AI网红脸感），"
        "清淡伪素颜、保留真实细腻的毛孔肤质、自然唇纹与些许碎发；"
        "发型改为自然黑茶色低双马尾（在双耳后下方用简单深色发绳扎起两束低马尾自然垂在双肩胸前，额前留轻薄凌乱八字碎发）；"
        "身穿日常真实的学院风JK制服套装：合身白色长袖学院衬衫、藏青格纹领结、贴身藏青色V领针织背心与深灰藏青格子百褶JK短裙，呈现自然160cm娇小匀称身材；"
        "场景为下午柔和阴天自然光下的真实中国大学校园室外教学楼外浅灰石砖空地：画面左后方是真实的浅灰红砖教学楼外墙、玻璃窗与几棵微黄秋日梧桐树，"
        "右后方是校园林荫人行道与路边停放的几辆共享单车，远处约12-18米处自然有2-3位景深虚化、背着书包穿日常秋装慢慢走过的大学生路人，生活烟火气极其真实不空城；"
        "机位为iPhone后置原相机固定在腰部高度平视拍摄的大腿以上七分站姿中景构图（头顶留有自然呼吸空间，人物居中自然站立面向镜头松弛浅笑，双臂自然轻垂身侧方便完整动作迁移），"
        "真实未修图手机原相机色彩与轻微感光颗粒，柔和漫射自然光无影棚高光、零磨皮、零塑料感、画面绝不出现手机或支架。"
    )

    with httpx.Client(timeout=180, trust_env=False) as client:
        # Stage 1: 2073016097397362689 (图生图真实肤质)
        if hero_i2i.is_file() and hero_i2i.stat().st_size > 50_000:
            log(f"[Stage 1] 复用已有底图: {hero_i2i}")
        else:
            log("[Stage 1] 上传锚点图 -> 提交 2073016097397362689 (图生图真实肤质: 圆润鹅蛋脸+低双马尾+JK校园实景)...")
            face_url = runner.upload(client, ANCHOR)
            nodes_s1 = [
                {"nodeId": "185", "fieldName": "image", "fieldValue": face_url},
                {"nodeId": "180", "fieldName": "prompt", "fieldValue": jk_prompt},
            ]
            tid1 = runner.submit(client, "2073016097397362689", nodes_s1, instance_type="default")
            task_ids["stage1_realskin_i2i"] = tid1
            log(f"[Stage 1] 已提交 taskId={tid1}")
            r1 = runner.poll_and_download(client, tid1, hero_i2i)
            p1 = float(r1.get("charged_points") or 0)
            total_pts += p1
            log(f"[Stage 1] 完成: {hero_i2i.name} ({p1:.2f} pts)")

        # Stage 2: 2013556064565858306 (FLUX.2-Klein 真像造像师)
        if hero_realskin.is_file() and hero_realskin.stat().st_size > 50_000:
            log(f"[Stage 2] 复用已有真像精修图: {hero_realskin}")
        else:
            log("[Stage 2] 上传底图 -> 提交 2013556064565858306 (FLUX.2-Klein 真像造像师)...")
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

        # Stage 3: 2002895355370958850 (Wan2.2-Animate-V5 动作迁移, 720x1280, 9s, 30fps)
        log("[Stage 3] 上传真像JK母版 + #17 站姿舞蹈 -> 提交 2002895355370958850 (Wan2.2-Animate-V5)...")
        hero_url = runner.upload(client, hero_realskin)
        vid_url = runner.upload(client, REF_VIDEO)
        nodes_s3 = [
            {"nodeId": "57", "fieldName": "image", "fieldValue": hero_url},
            {"nodeId": "255", "fieldName": "video", "fieldValue": vid_url},
            {"nodeId": "278", "fieldName": "value", "fieldValue": "30"},
            {"nodeId": "376", "fieldName": "int", "fieldValue": "9"},
            {"nodeId": "375", "fieldName": "value", "fieldValue": "0.3"},
            {"nodeId": "259", "fieldName": "value", "fieldValue": "720"},
            {"nodeId": "260", "fieldName": "value", "fieldValue": "1280"},
        ]
        tid3 = runner.submit(client, "2002895355370958850", nodes_s3, instance_type="default")
        task_ids["stage3_wan22_animate_v5"] = tid3
        log(f"[Stage 3] 已提交 taskId={tid3} (预计耗时 6-11 分钟)")
        r3 = runner.poll_and_download(client, tid3, final_mp4)
        p3 = float(r3.get("charged_points") or 0)
        total_pts += p3
        log(f"[Stage 3] 完成: {final_mp4} ({p3:.2f} pts)")

    # Stage 4: Local 4-layer CPU Realism Audit (against both original anchor and new JK hero)
    hero_audit = audit_realism(hero_realskin, anchor_path=ANCHOR, use_local_onnx=True)
    vid_audit_vs_hero = audit_realism(final_mp4, anchor_path=hero_realskin, use_local_onnx=True)
    vid_audit_vs_anchor = audit_realism(final_mp4, anchor_path=ANCHOR, use_local_onnx=True)
    log(
        f"[Stage 4] 质检完成 -> score={vid_audit_vs_hero.get('realism_score')} ai={vid_audit_vs_hero.get('ai_probability')} "
        f"face_vs_hero={vid_audit_vs_hero.get('face_similarity_avg')} face_vs_anchor={vid_audit_vs_anchor.get('face_similarity_avg')} "
        f"plastic={vid_audit_vs_hero.get('plastic_skin_risk')} flicker={vid_audit_vs_hero.get('temporal_flicker')}"
    )

    mem.record_publish({
        "route": "dance",
        "topic": "低双马尾JK校园站姿跳舞(圆润鹅蛋脸+Wan2.2-Animate-V5)",
        "outfit_tag": "jk_navy_vest_plaid",
        "scene_tag": "campus_walkway_passersby",
        "reference_video": str(REF_VIDEO),
        "output_path": str(final_mp4),
        "charged_points": round(total_pts, 2),
        "task_ids": list(task_ids.values()),
        "notes": "圆润鹅蛋脸+低双马尾+JK+2073016097397362689->2013556064565858306->2002895355370958850",
    })

    result: dict[str, Any] = {
        "status": "SUCCESS",
        "anchor_face": str(ANCHOR),
        "ref_video": str(REF_VIDEO),
        "hero_i2i": str(hero_i2i),
        "hero_realskin": str(hero_realskin),
        "video_path": str(final_mp4),
        "task_ids": task_ids,
        "total_points": round(total_pts, 2),
        "hero_audit": hero_audit,
        "video_audit_vs_hero": vid_audit_vs_hero,
        "video_audit_vs_anchor": vid_audit_vs_anchor,
    }
    (OUT_DIR / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"=== ALL DONE! 总消耗 {total_pts:.2f} pts -> {final_mp4} ===")


if __name__ == "__main__":
    main()
