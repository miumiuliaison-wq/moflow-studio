"""End-to-end Atelier Bleu v2 verification on user-supplied portrait:
1. Phase 'keyframes': Build 4-shot multi-angle & multi-scene keyframes from Shot 1
   (user's uploaded portrait) using QwenImage2.1 Edit (2102758266219864065) +
   Clean Still Gate (SFace face consistency + visual contact sheet).
2. Phase 'video': Animate all 4 verified keyframes with 5s anti-drift MiniMax H3
   (2086109153915162626) + zero-point local beat-sync montage assembly via
   backend/montage_assembler.py + verification frame strip.
"""
from __future__ import annotations

import argparse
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

from backend.ai_realism_gate import audit_realism
from backend.montage_assembler import assemble_beat_montage, make_verification_strip, probe_video_info
from backend.realism_post import polish_image_realism
from backend.workflow_runner import APPS, WorkflowRunner

DEFAULT_SRC = Path(
    r"C:\Users\LENOVO\.gemini\antigravity\brain\1693da79-ea98-49af-aad0-9690714e7b1c\.user_uploaded\media_1796138954777_d00345e1.jpg"
)
OUT_DIR = ROOT / "data" / "outputs" / "v2_alley_montage_demo"

OUTFIT_LOCK = (
    "严格保持图1女生的五官长相、深棕蓬松空气刘海齐下巴短发、"
    "奶鹅黄色双层娃娃领两粒扣泡泡袖绑带短开衫、白色打底背心、"
    "米白底棕粉蝴蝶碎花层叠蛋糕短裙、纯白丝袜与手腕细金色手链完全一致"
)

SHOTS: list[dict[str, Any]] = [
    {
        "id": 1,
        "slug": "01_alley_fullbody_hook",
        "title": "古巷暖阳全身定场",
        "use_source": True,
        "duration_cut": 2.4,
        "motion_prompt": (
            "image0: 午后金色阳光老砖窄巷中的短发女孩，身穿奶黄色娃娃领泡泡袖短开衫与碎花蛋糕短裙和白丝。"
            "以参考图image0为首帧，镜头从正面极轻微平滑缓推拉近，午后微风轻拂女孩发梢与裙摆，"
            "女孩自然眨眼并露出清甜温柔浅笑，头部极轻微自然晃动，双手保持自然放松轻垂身侧不畸形，"
            "老砖墙光影与青石板透视完全稳定不扭曲，真实手机微单实拍电影质感。"
        ),
    },
    {
        "id": 2,
        "slug": "02_alley_closeup_lookback",
        "title": "古巷85mm逆光回眸近景",
        "use_source": False,
        "duration_cut": 2.4,
        "edit_prompt": (
            f"仅以图1为唯一人物与穿搭参考，{OUTFIT_LOCK}。"
            "保持在同一个午后金色阳光斜照的乡村老砖窄巷环境中，将镜头切换为电影感85mm齐胸近景特写："
            "女孩微侧身回眸看向镜头，露出清甜自然的微微一笑，双眼带有明亮清晰眼神光，单手自然轻抚耳侧发梢（手指比例自然清晰），"
            "午后金色侧逆阳光洒在她的蓬松短发边缘与肩头形成温暖轮廓光，背景老砖墙与远方阳光老屋自然柔和浅景深虚化，"
            "真实皮肤毛孔质感与自然淡妆，原相机微单直出，无美颜磨皮塑料感。"
        ),
        "motion_prompt": (
            "image0: 午后暖阳老砖窄巷中85mm近景回眸的短发女孩。"
            "以参考图image0为首帧，暖阳微风轻轻吹动耳畔细碎刘海与发丝，"
            "女孩眼神灵动地望向镜头自然眨眼，嘴角缓缓扬起更明媚治愈的浅笑，肩头极轻微自然呼吸起伏，"
            "背景砖墙暖阳散景稳定柔和，真实电影级人像实拍质感。"
        ),
    },
    {
        "id": 3,
        "slug": "03_vintage_cafe_window",
        "title": "复杂场景·暖阳复古咖啡馆临窗",
        "use_source": False,
        "duration_cut": 2.6,
        "edit_prompt": (
            f"仅以图1为唯一人物与穿搭参考，{OUTFIT_LOCK}。"
            "将女孩自然置身于一个全新的100%原创复杂高质感场景中：午后斜阳洒入的欧式木质复古街角咖啡馆临窗木桌旁。"
            "七分身坐姿中景，女孩自然坐在复古藤编木椅上，一手轻握桌面玻璃杯冰拿铁，另一手自然轻搭木桌边缘（避免悬空复杂手势），"
            "身旁有精致陶瓷甜点盘与暖光台灯，大片落地玻璃窗外是阳光斑驳的绿植街景与柔和虚化散景。"
            "窗外午后暖金色侧光准确投射在她的脸颊、短发与桌面上，形成真实的桌面投影与身体接触阴影（ambient occlusion），"
            "完全融入环境绝无贴图浮空感，真实微单原相机直出质感与细腻肤质。"
        ),
        "motion_prompt": (
            "image0: 午后暖阳洒入的复古木质临窗咖啡馆中，坐在木桌旁手扶冰拿铁玻璃杯的短发女孩。"
            "以参考图image0为首帧，镜头极轻微平滑横向微移，窗外柔和树影阳光在桌面上微微晃动，"
            "女孩自然眨眼微笑，微微偏头望向镜头，呼吸与发丝自然微动，手中玻璃杯与桌面咖啡器皿完全稳固不穿模，"
            "真实电影生活Vlog实拍质感。"
        ),
    },
    {
        "id": 4,
        "slug": "04_sunset_riverside_promenade",
        "title": "复杂场景·日落林荫江畔轮廓光",
        "use_source": False,
        "duration_cut": 2.8,
        "edit_prompt": (
            f"仅以图1为唯一人物与穿搭参考，{OUTFIT_LOCK}。"
            "将女孩自然置身于一个全新的100%原创复杂高质感场景中：日落黄金时刻的城市江畔林荫石质步道旁。"
            "七分身平视中景，女孩微侧身轻倚在暖色复古石质江畔护栏旁，一手自然轻搭在护栏顶面，另一手自然轻垂身侧，"
            "身后是波光粼粼洒满金色夕阳的开阔江面、随风摇曳的树梢枝叶与远处柔和虚化的暖调城市天际线。"
            "金橘色夕阳从右后方勾勒出她蓬松短发与奶黄色泡泡袖肩部的绝美金色逆光轮廓光，面部受柔和自然环境反射补光清晰立体，"
            "真实皮肤质感、柔和日落胶片影调，微单原相机实拍直出，无AI塑料感。"
        ),
        "motion_prompt": (
            "image0: 日落黄金时刻城市江畔林荫石质护栏旁的短发女孩，金色夕阳逆光勾勒发丝。"
            "以参考图image0为首帧，江畔傍晚微风轻轻吹拂她的短发与碎花短裙裙摆，身后金色江面波光温柔闪烁，"
            "女孩保持一手稳稳轻搭护栏，眼神温柔望向镜头自然眨眼微笑，镜头极缓慢向后微拉收尾，"
            "真实电影感黄金时刻Vlog实拍质感。"
        ),
    },
]


def _save_grid(paths: list[Path], labels: list[str], out_path: Path) -> None:
    tiles: list[Image.Image] = []
    tw, th = 360, 640
    for p, lbl in zip(paths, labels):
        with Image.open(p) as im:
            rgb = im.convert("RGB")
            rgb.thumbnail((tw, th), Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", (tw, th), (18, 18, 18))
            canvas.paste(rgb, ((tw - rgb.width) // 2, (th - rgb.height) // 2))
            draw = ImageDraw.Draw(canvas)
            draw.rectangle([0, 0, tw, 30], fill=(0, 0, 0))
            draw.text((8, 7), lbl, fill=(255, 255, 255))
            tiles.append(canvas)
    sheet = Image.new("RGB", (tw * len(tiles), th), (18, 18, 18))
    for i, t in enumerate(tiles):
        sheet.paste(t, (i * tw, 0))
    sheet.save(out_path, format="JPEG", quality=92)


def run_keyframes(src_image: Path, out_dir: Path) -> dict[str, Any]:
    kf_dir = out_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)
    wf = WorkflowRunner()
    total_pts = 0.0
    items: list[dict[str, Any]] = []

    with httpx.Client(timeout=240, trust_env=False) as client:
        up_src: str | None = None
        for shot in SHOTS:
            out_img = kf_dir / f"{shot['slug']}.png"
            if shot["use_source"]:
                if not out_img.is_file():
                    with Image.open(src_image) as im:
                        im.convert("RGB").save(out_img, format="PNG")
                items.append({
                    "id": shot["id"],
                    "slug": shot["slug"],
                    "title": shot["title"],
                    "path": str(out_img),
                    "points": 0.0,
                    "status": "SOURCE",
                    "face_similarity": 1.0,
                })
                continue

            if out_img.is_file() and out_img.stat().st_size > 50_000:
                audit = audit_realism(out_img, anchor_path=src_image, use_local_onnx=False, use_sightengine=False)
                items.append({
                    "id": shot["id"],
                    "slug": shot["slug"],
                    "title": shot["title"],
                    "path": str(out_img),
                    "points": 0.0,
                    "status": "REUSED",
                    "face_similarity": audit.get("face_similarity"),
                    "realism_score": audit.get("realism_score"),
                })
                print(f"[{time.strftime('%H:%M:%S')}] [REUSE KF #{shot['id']}] {out_img.name}", flush=True)
                continue

            if up_src is None:
                up_src = wf.upload(client, wf.prepare_upload_image(src_image))

            nodes = wf.build_qwen21_edit_nodes(up_src, shot["edit_prompt"])
            tid = wf.submit(client, APPS["qwen21_edit"], nodes, instance_type="default")
            print(f"[{time.strftime('%H:%M:%S')}] [KF #{shot['id']}] submitted taskId={tid}", flush=True)
            res = wf.poll_and_download(client, tid, out_img)
            pts = float(res.get("charged_points") or 0.0)
            total_pts += pts
            polish_image_realism(out_img, out_img, grain_sigma=2.0, vignette=0.04)
            audit = audit_realism(out_img, anchor_path=src_image, use_local_onnx=False, use_sightengine=False)
            print(
                f"[{time.strftime('%H:%M:%S')}] [KF #{shot['id']} DONE] {out_img.name} "
                f"pts={pts:.2f} face_sim={audit.get('face_similarity')} score={audit.get('realism_score')}",
                flush=True,
            )
            items.append({
                "id": shot["id"],
                "slug": shot["slug"],
                "title": shot["title"],
                "path": str(out_img),
                "task_id": tid,
                "points": round(pts, 2),
                "status": "SUCCESS",
                "face_similarity": audit.get("face_similarity"),
                "realism_score": audit.get("realism_score"),
            })

    grid_path = out_dir / "keyframes_grid.jpg"
    _save_grid(
        [Path(x["path"]) for x in items],
        [f"#{x['id']} sim={x.get('face_similarity')}" for x in items],
        grid_path,
    )
    report = {
        "phase": "keyframes",
        "source": str(src_image),
        "grid_path": str(grid_path),
        "keyframes_points": round(total_pts, 2),
        "items": items,
    }
    (out_dir / "keyframes_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"=== KEYFRAMES DONE: {len(items)}/4, points={total_pts:.2f}, grid={grid_path} ===", flush=True)
    return report


def run_video(out_dir: Path, bgm_path: Path | None = None) -> dict[str, Any]:
    kf_dir = out_dir / "keyframes"
    clip_dir = out_dir / "clips_5s"
    clip_dir.mkdir(parents=True, exist_ok=True)
    wf = WorkflowRunner()
    video_pts = 0.0
    clips_meta: list[dict[str, Any]] = []

    with httpx.Client(timeout=240, trust_env=False) as client:
        # Pre-upload Shot 1 & Shot 2 so same-scene alley shots share multi-angle passport refs
        kf_paths = {s["id"]: kf_dir / f"{s['slug']}.png" for s in SHOTS}
        for sid, p in kf_paths.items():
            if not p.is_file():
                raise FileNotFoundError(f"缺少关键帧 #{sid}: {p}（请先运行 --phase keyframes）")

        uploaded_cache: dict[int, str] = {}

        def get_url(sid: int) -> str:
            if sid not in uploaded_cache:
                uploaded_cache[sid] = wf.upload(client, wf.prepare_upload_image(kf_paths[sid]))
            return uploaded_cache[sid]

        for shot in SHOTS:
            sid = shot["id"]
            clip_out = clip_dir / f"{shot['slug']}_5s.mp4"
            if clip_out.is_file() and clip_out.stat().st_size > 100_000:
                print(f"[{time.strftime('%H:%M:%S')}] [REUSE CLIP #{sid}] {clip_out.name}", flush=True)
                clips_meta.append({
                    "id": sid,
                    "slug": shot["slug"],
                    "clip_path": str(clip_out),
                    "points": 0.0,
                    "status": "REUSED",
                    "info": probe_video_info(clip_out),
                })
                continue

            img_url = get_url(sid)
            # Same-scene alley shots (#1 & #2) share each other as multi-angle passport anchors;
            # distinct complex scenes (#3 café, #4 riverside) bind strictly to their own keyframe
            # to prevent background bleed.
            passport_urls = [get_url(2 if sid == 1 else 1)] if sid in {1, 2} else None
            nodes = wf.build_daily_i2v_nodes(
                img_url,
                shot["motion_prompt"],
                seconds=5,
                optimize_prompt=False,
                passport_urls=passport_urls,
            )
            tid = wf.submit(client, APPS["daily_i2v"], nodes, instance_type="default")
            print(f"[{time.strftime('%H:%M:%S')}] [CLIP #{sid} 5s] submitted taskId={tid}", flush=True)
            res = wf.poll_and_download(client, tid, clip_out)
            pts = float(res.get("charged_points") or 0.0)
            video_pts += pts
            info = probe_video_info(clip_out)
            print(
                f"[{time.strftime('%H:%M:%S')}] [CLIP #{sid} DONE] {clip_out.name} "
                f"pts={pts:.2f} {info['width']}x{info['height']} {info['duration_sec']}s",
                flush=True,
            )
            clips_meta.append({
                "id": sid,
                "slug": shot["slug"],
                "clip_path": str(clip_out),
                "task_id": tid,
                "points": round(pts, 2),
                "status": "SUCCESS",
                "info": info,
            })

    final_mp4 = out_dir / "v2_alley_golden_hour_montage.mp4"
    montage = assemble_beat_montage(
        [Path(x["clip_path"]) for x in clips_meta],
        final_mp4,
        durations=[float(s["duration_cut"]) for s in SHOTS],
        bgm_path=bgm_path,
        width=720,
        height=1280,
        fps=30,
        crop_ratio=0.015,
        grain_sigma=1.6,
        vignette=0.04,
        flash_cuts=True,
        auto_steady_window=True,
    )
    strip_path = make_verification_strip(final_mp4, out_dir / "final_verification_strip.jpg", samples=8)

    kf_report_path = out_dir / "keyframes_report.json"
    kf_pts = 0.0
    if kf_report_path.is_file():
        kf_pts = float(json.loads(kf_report_path.read_text(encoding="utf-8")).get("keyframes_points") or 0.0)

    final_report = {
        "phase": "complete",
        "final_video": str(final_mp4),
        "verification_strip": str(strip_path),
        "keyframes_points": round(kf_pts, 2),
        "video_points": round(video_pts, 2),
        "total_points": round(kf_pts + video_pts, 2),
        "montage": montage,
        "clips": clips_meta,
    }
    (out_dir / "final_report.json").write_text(json.dumps(final_report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"\n=== V2 MONTAGE COMPLETE ===\n"
        f"Final MP4 : {final_mp4} ({montage['duration_sec']}s, {montage['width']}x{montage['height']} @ {montage['fps']}fps)\n"
        f"Points    : keyframes={kf_pts:.2f} + video={video_pts:.2f} => TOTAL={kf_pts + video_pts:.2f} pts\n"
        f"QC Strip  : {strip_path}",
        flush=True,
    )
    return final_report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["keyframes", "video", "all"], default="keyframes")
    parser.add_argument("--src", type=Path, default=DEFAULT_SRC)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--bgm", type=Path, default=None)
    args = parser.parse_args()

    if args.phase in {"keyframes", "all"}:
        run_keyframes(args.src, args.out)
    if args.phase in {"video", "all"}:
        run_video(args.out, bgm_path=args.bgm)


if __name__ == "__main__":
    main()
