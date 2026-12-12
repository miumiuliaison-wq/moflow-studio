"""Reusable 3-Stage Anime-Character-to-Real-Life Video Pipeline.

Stage 1: 2097718173339865089 (二次元角色设计图 -> 真人 Cosplay 图)
         node 78=image, node 605=denoise(0.4~0.7), node 592=age_range("20-22岁成年年轻女性。"), node 569=false
Stage 2: High-Consistency Life-Scene Background Replacement (keeps face + cosplay outfit 100% locked!)
         - Default: 2073016097397362689 (图生图真实肤质, 77.8K runs, 100% success, ~14-17 pts)
         - Optional (--bg-app kontext): 1938430896678572034 (Flux-Kontext 单图场景编辑, 53.9K runs)
         Automatically runs CPU SFace similarity check between Stage 1 & Stage 2 to verify identity lock.
Stage 3: 2076665141367066626 (SCAIL2-V3 极速动作迁移, 98% success, 576x1024, 24fps, full dance duration)
         Keeps the real-life park/bedroom background from Stage 2 and animates with clean standing dance.
Stage 4: Pure-CPU 4-layer Realism & Face Consistency Audit + MemoryStore logging.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ai_realism_gate import audit_realism
from backend.memory_store import MemoryStore
from backend.workflow_runner import WorkflowRunner

SCENE_PROMPTS: dict[str, str] = {
    "park": (
        "保持人物高度一致性，100%严格保留参考图中这位20岁真人女生的五官长相、发型发色、头饰配饰与整套二次元还原服装细节"
        "（绝不改脸、绝不改服装款式和配色），仅将纯色背景自然替换为阳光柔和的城市公园林荫步道生活实景："
        "画面左侧是浅绿色草坪与微黄秋日树木，右侧是公园浅灰石砖人行道与木质长椅，远处约15米外隐约有2位景深柔和虚化的散步路人；"
        "下午三点半柔和自然日光均匀照亮人物与地面并投下真实柔和阴影，全身/七分正面站姿居中入镜，iPhone后置原相机自然实拍质感，"
        "真实细腻皮肤肌理与自然发丝，完全融入真实环境无贴图抠图感，零塑料感。"
    ),
    "bedroom": (
        "保持人物高度一致性，100%严格保留参考图中这位20岁真人女生的五官长相、发型发色、头饰配饰与整套二次元还原服装细节"
        "（绝不改脸、绝不改服装款式和配色），仅将纯色背景自然替换为真实温馨的现代少女卧室生活场景："
        "柔和午后自然窗光透过半透明米白色落地纱帘洒入室内，背景可见整洁的浅木色地板、奶白色床尾与素雅靠枕、简约原木梳妆台与绿植盆栽；"
        "室内柔和自然漫射光照亮人物面部与衣料纹理，全身/七分正面站姿居中入镜，iPhone原相机日常室内实拍质感，"
        "真实自然肤质与光影过渡，完全融入卧室环境无贴图感，零塑料感。"
    ),
    "campus_street": (
        "保持人物高度一致性，100%严格保留参考图中这位20岁真人女生的五官长相、发型发色、头饰配饰与整套二次元还原服装细节"
        "（绝不改脸、绝不改服装款式和配色），仅将纯色背景自然替换为下午柔光下的真实日系/现代商业街区林荫步道生活实景："
        "背景是柔和虚化的浅色咖啡店橱窗、绿植行道树与干净人行地砖，远处12米外有2位模糊虚化的普通行人经过；"
        "柔和阴天自然散射光均匀照亮人物，全身/七分正面站姿居中入镜，iPhone后置原相机直出实拍质感，人物与背景光影完全融合无贴图感。"
    ),
}


def get_video_duration_sec(path: Path) -> int:
    cap = cv2.VideoCapture(str(path))
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if fps > 0 and frames > 0:
            return max(5, int(math.ceil(frames / fps)))
        return 12
    finally:
        cap.release()


def _prepare_upload_image(path: Path) -> Path:
    """Compress >900KB PNGs to high-quality JPEG for reliable RunningHub LoadImageFromUrl fetches."""
    if path.suffix.lower() == ".png" and path.stat().st_size > 900_000:
        from PIL import Image

        jpg_path = path.with_name(f"{path.stem}_upload.jpg")
        with Image.open(path) as im:
            im.convert("RGB").save(jpg_path, "JPEG", quality=95, optimize=True)
        return jpg_path
    return path


def build_2097_anime_to_real_nodes(image_url: str, denoise: float = 0.55, age_text: str = "20-22岁成年年轻女性。") -> list[dict[str, str]]:
    """2097718173339865089: Anime character design -> Real-life human portrait."""
    return [
        {"nodeId": "78", "fieldName": "image", "fieldValue": image_url},
        {"nodeId": "605", "fieldName": "value", "fieldValue": str(denoise)},
        {"nodeId": "592", "fieldName": "text", "fieldValue": age_text},
        {"nodeId": "569", "fieldName": "value", "fieldValue": "false"},
    ]


def build_bg_swap_nodes(image_url: str, prompt: str, bg_app: str = "realskin") -> tuple[str, list[dict[str, str]]]:
    """Build background-replacement nodes for either 2073016097397362689 (realskin) or 1938430896678572034 (kontext)."""
    if bg_app == "kontext":
        return "1938430896678572034", WorkflowRunner.build_scene_single_nodes(image_url, prompt, aspect_ratio="9:16 (Slim Vertical)")
    return "2073016097397362689", [
        {"nodeId": "185", "fieldName": "image", "fieldValue": image_url},
        {"nodeId": "180", "fieldName": "prompt", "fieldValue": prompt},
    ]


def build_scail2_fast_nodes(video_url: str, image_url: str, seconds: int, bounce: float = 0.35) -> list[dict[str, str]]:
    """2076665141367066626 (SCAIL2-V3) Fast Motion Transfer Mode (431=false, 441=false, 576x1024, 24fps)."""
    return [
        {"nodeId": "33", "fieldName": "video", "fieldValue": video_url},
        {"nodeId": "30", "fieldName": "image", "fieldValue": image_url},
        {"nodeId": "431", "fieldName": "value", "fieldValue": "false"},
        {"nodeId": "443", "fieldName": "prompt", "fieldValue": "女人"},
        {"nodeId": "320", "fieldName": "value", "fieldValue": "1"},
        {"nodeId": "451", "fieldName": "value", "fieldValue": str(bounce)},
        {"nodeId": "427", "fieldName": "value", "fieldValue": "576"},
        {"nodeId": "428", "fieldName": "value", "fieldValue": "1024"},
        {"nodeId": "430", "fieldName": "value", "fieldValue": str(int(seconds))},
        {"nodeId": "429", "fieldName": "value", "fieldValue": "24"},
        {"nodeId": "441", "fieldName": "value", "fieldValue": "false"},
        {"nodeId": "446", "fieldName": "value", "fieldValue": "false"},
    ]


def run_single_character(
    *,
    name: str,
    design_image: Path,
    ref_video: Path,
    scene: str,
    out_dir: Path,
    bg_app: str = "realskin",
    denoise: float = 0.55,
    bounce: float = 0.35,
    max_seconds: int = 0,
    custom_scene_prompt: str = "",
    skip_bg_swap: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    log_file = out_dir / "run.log"

    def log(msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] [{name}] {msg}"
        print(line, flush=True)
        with log_file.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    if not design_image.is_file():
        raise FileNotFoundError(f"设计图不存在: {design_image}")
    if not ref_video.is_file():
        raise FileNotFoundError(f"舞蹈视频不存在: {ref_video}")

    real_base = out_dir / "01_real_base.png"
    scene_locked = out_dir / "02_scene_locked.png"
    final_mp4 = out_dir / "final_video.mp4"

    full_sec = get_video_duration_sec(ref_video)
    target_sec = min(full_sec, max_seconds) if max_seconds > 0 else full_sec
    scene_prompt = custom_scene_prompt or SCENE_PROMPTS.get(scene, SCENE_PROMPTS["park"])

    runner = WorkflowRunner()
    mem = MemoryStore()
    total_pts = 0.0
    task_ids: dict[str, str] = {}

    with httpx.Client(timeout=180, trust_env=False) as client:
        # Stage 1: Anime Design -> Real Human Portrait (2097718173339865089)
        if not force and real_base.is_file() and real_base.stat().st_size > 50_000:
            log(f"[Stage 1] 复用已有真人底图: {real_base.name}")
        else:
            upload_design = _prepare_upload_image(design_image)
            for attempt in range(1, 4):
                try:
                    log(f"[Stage 1 try {attempt}] 上传设计图 {upload_design.name} -> 提交 2097718173339865089 (denoise={denoise})...")
                    d_url = runner.upload(client, upload_design)
                    tid1 = runner.submit(client, "2097718173339865089", build_2097_anime_to_real_nodes(d_url, denoise=denoise))
                    task_ids["stage1_anime_to_real"] = tid1
                    log(f"[Stage 1] 已提交 taskId={tid1}")
                    r1 = runner.poll_and_download(client, tid1, real_base)
                    p1 = float(r1.get("charged_points") or 0)
                    total_pts += p1
                    log(f"[Stage 1] 完成: {real_base.name} ({p1:.2f} pts)")
                    break
                except Exception as err:
                    log(f"[Stage 1 WARN try {attempt}] {err}")
                    if attempt == 3:
                        raise
                    time.sleep(5)

        # Stage 2: High-Consistency Real-Life Background Replacement (optional)
        if skip_bg_swap:
            log(f"[Stage 2] 已省略背景替换，直接使用真人底图: {real_base.name}")
            video_source_img = real_base
        else:
            video_source_img = scene_locked
            if not force and scene_locked.is_file() and scene_locked.stat().st_size > 50_000:
                log(f"[Stage 2] 复用已有生活场景图: {scene_locked.name}")
            else:
                upload_base = _prepare_upload_image(real_base)
                for attempt in range(1, 4):
                    try:
                        log(f"[Stage 2 try {attempt}] 上传真人底图({upload_base.name}) -> 换背景({scene}) via {bg_app}...")
                        rb_url = runner.upload(client, upload_base)
                        bg_app_id, bg_nodes = build_bg_swap_nodes(rb_url, scene_prompt, bg_app=bg_app)
                        tid2 = runner.submit(client, bg_app_id, bg_nodes)
                        task_ids["stage2_bg_swap"] = tid2
                        log(f"[Stage 2] 已提交 {bg_app_id} taskId={tid2}")
                        r2 = runner.poll_and_download(client, tid2, scene_locked)
                        p2 = float(r2.get("charged_points") or 0)
                        total_pts += p2
                        log(f"[Stage 2] 完成: {scene_locked.name} ({p2:.2f} pts)")
                        break
                    except Exception as err:
                        log(f"[Stage 2 WARN try {attempt}] {err}")
                        if attempt == 3:
                            raise
                        time.sleep(5)

        # Stage 3: Fast Motion Transfer (SCAIL2-V3 Fast Mode)
        if not force and final_mp4.is_file() and final_mp4.stat().st_size > 100_000:
            log(f"[Stage 3] 复用已有成品视频: {final_mp4.name}")
        else:
            upload_scene = _prepare_upload_image(video_source_img)
            log(f"[Stage 3] 上传角色图({upload_scene.name}) + {ref_video.name} ({target_sec}s) -> SCAIL2-V3 极速动作迁移...")
            sc_url = runner.upload(client, upload_scene)
            v_url = runner.upload(client, ref_video)
            for attempt in range(1, 3):
                try:
                    tid3 = runner.submit(
                        client,
                        "2076665141367066626",
                        build_scail2_fast_nodes(v_url, sc_url, seconds=target_sec, bounce=bounce),
                    )
                    task_ids["stage3_scail2_fast"] = tid3
                    log(f"[Stage 3 try {attempt}] 已提交 taskId={tid3}")
                    r3 = runner.poll_and_download(client, tid3, final_mp4)
                    p3 = float(r3.get("charged_points") or 0)
                    total_pts += p3
                    log(f"[Stage 3] 完成: {final_mp4} ({p3:.2f} pts)")
                    break
                except Exception as err:
                    log(f"[WARN try {attempt}] {err}")
                    if attempt == 2:
                        raise
                    time.sleep(5)

    # Stage 4: Local CPU Face Consistency & Realism Audit
    bg_audit = None if skip_bg_swap else audit_realism(scene_locked, anchor_path=real_base, use_local_onnx=True)
    vid_audit = audit_realism(final_mp4, anchor_path=video_source_img, use_local_onnx=True)
    bg_label = "直出无换背景" if skip_bg_swap else f"换背景锁脸={bg_audit.get('face_similarity_avg')}"
    log(
        f"[Stage 4] 质检完成 -> {bg_label}"
        f" | 视频 score={vid_audit.get('realism_score')} ai={vid_audit.get('ai_probability')} "
        f"face={vid_audit.get('face_similarity_avg')} | 总消耗 {total_pts:.2f} pts"
    )

    mem.record_publish({
        "route": "dance",
        "topic": f"二次元转真人-{name}-{'direct' if skip_bg_swap else scene}",
        "outfit_tag": f"cosplay_{name}",
        "scene_tag": "direct" if skip_bg_swap else scene,
        "reference_video": str(ref_video),
        "output_path": str(final_mp4),
        "charged_points": round(total_pts, 2),
        "task_ids": list(task_ids.values()),
        "notes": f"2097718173339865089 -> {'direct' if skip_bg_swap else bg_app} -> SCAIL2-V3 fast ({target_sec}s)",
    })

    rec = {
        "name": name,
        "scene": "direct" if skip_bg_swap else scene,
        "bg_app": "none" if skip_bg_swap else bg_app,
        "design_image": str(design_image),
        "ref_video": str(ref_video),
        "seconds": target_sec,
        "real_base": str(real_base),
        "scene_locked": None if skip_bg_swap else str(scene_locked),
        "video_path": str(final_mp4),
        "task_ids": task_ids,
        "total_points": round(total_pts, 2),
        "bg_audit": bg_audit,
        "video_audit": vid_audit,
    }
    (out_dir / "result.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    return rec


def main() -> None:
    p = argparse.ArgumentParser(description="三段式二次元设计图转真人 -> 锁脸换生活背景 -> 极速动作迁移视频流水线")
    p.add_argument("--config", default="", help="JSON 批量任务配置文件路径")
    p.add_argument("--name", default="", help="单任务角色名")
    p.add_argument("--design", default="", help="角色设计图路径")
    p.add_argument("--video", default="", help="参考舞蹈视频路径")
    p.add_argument("--scene", choices=list(SCENE_PROMPTS), default="park")
    p.add_argument("--bg-app", choices=["realskin", "kontext"], default="realskin")
    p.add_argument("--denoise", type=float, default=0.55)
    p.add_argument("--bounce", type=float, default=0.35)
    p.add_argument("--max-seconds", type=int, default=0)
    p.add_argument("--out-dir", default="")
    p.add_argument("--skip-bg-swap", action="store_true", help="省略 Stage 2 背景替换，直接拿 Stage 1 真人图驱动动作迁移")
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    jobs: list[dict[str, Any]] = []
    if args.config:
        jobs = json.loads(Path(args.config).read_text(encoding="utf-8"))
    elif args.name and args.design and args.video:
        jobs = [{
            "name": args.name,
            "design": args.design,
            "video": args.video,
            "scene": args.scene,
            "bg_app": args.bg_app,
            "denoise": args.denoise,
            "bounce": args.bounce,
            "max_seconds": args.max_seconds,
            "out_dir": args.out_dir or str(ROOT / "data" / "outputs" / "anime_to_real" / args.name),
        }]
    else:
        p.error("请提供 --config 或 (--name --design --video)")

    for j in jobs:
        if not Path(j["design"]).is_file():
            sys.exit(f"Missing design image: {j['design']}")
        if not Path(j["video"]).is_file():
            sys.exit(f"Missing ref video: {j['video']}")
    if args.dry_run:
        print(f"[DRY-RUN OK] {len(jobs)} anime-to-real jobs verified.", flush=True)
        return

    results = []
    for j in jobs:
        res = run_single_character(
            name=j["name"],
            design_image=Path(j["design"]),
            ref_video=Path(j["video"]),
            scene=j.get("scene", args.scene),
            out_dir=Path(j["out_dir"]),
            bg_app=j.get("bg_app", args.bg_app),
            denoise=float(j.get("denoise", args.denoise)),
            bounce=float(j.get("bounce", args.bounce)),
            max_seconds=int(j.get("max_seconds", args.max_seconds)),
            custom_scene_prompt=j.get("scene_prompt", ""),
            skip_bg_swap=bool(j.get("skip_bg_swap", args.skip_bg_swap)),
            force=args.force,
        )
        results.append(res)

    if args.config:
        summary_out = Path(args.config).with_name("batch_summary.json")
        summary_out.write_text(json.dumps({"completed": len(results), "items": results}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n=== ALL {len(results)} ANIME-TO-REAL JOBS COMPLETED -> {summary_out} ===", flush=True)


if __name__ == "__main__":
    main()
