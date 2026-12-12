"""Programmatic inventory & provenance cataloger for all generated videos under data/outputs/.

Scans every .mp4 file, extracts exact video metadata (resolution, fps, duration, size,
mtime), correlates each batch with its generator script, RunningHub app_id(s), source
images/driving videos, task IDs, and charged points, and writes:
  - data/outputs/generated_videos_registry.json
  - data/outputs/GENERATED_VIDEOS_CATALOG.md

Usage:
  uv --directory d:\末流 run python scripts/catalog_generated_videos.py
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.montage_assembler import probe_video_info

OUTPUTS_ROOT = ROOT / "data" / "outputs"

# Verified mapping from output batch folder -> generator script & RunningHub workflow pipeline
BATCH_PROVENANCE: dict[str, dict[str, Any]] = {
    "ai_account2_spicy_10": {
        "script": "scripts/run_account2_spicy_10.py",
        "pipeline": "2065651452301078528 (T2I 角色) -> 2076665141367066626 (SCAIL2-V3 Fast 576x1024 24fps)",
        "category": "dance_motion_transfer",
    },
    "ai_account2_spicy_batch2_10": {
        "script": "scripts/run_account2_spicy_batch2_10.py",
        "pipeline": "2065651452301078528 (T2I 角色) -> 2076665141367066626 (SCAIL2-V3 Fast 576x1024 24fps)",
        "category": "dance_motion_transfer",
    },
    "ai_account2_spicy_batch3_10": {
        "script": "scripts/run_account2_spicy_batch3_10.py",
        "pipeline": "2065651452301078528 (T2I 角色) -> 2076665141367066626 (SCAIL2-V3 Fast 576x1024 24fps)",
        "category": "dance_motion_transfer",
    },
    "ai_account2_spicy_batch4_10": {
        "script": "scripts/run_account2_spicy_batch4_10.py",
        "pipeline": "2065651452301078528 (T2I 角色) -> 2076665141367066626 (SCAIL2-V3 Fast 576x1024 24fps)",
        "category": "dance_motion_transfer",
    },
    "college_10_batch": {
        "script": "scripts/run_college_10_batch.py",
        "pipeline": "2021150820246495234 (换衣) -> 2086109153915162626 (MiniMax H3 I2V 704x1216 24fps)",
        "category": "daily_i2v",
    },
    "college_10_v2": {
        "script": "scripts/run_college_10_v2.py",
        "pipeline": "2021150820246495234 (换衣) -> 2086109153915162626 (MiniMax H3 自拍) / 2085254849725251585 (H3 视频编辑舞蹈)",
        "category": "hybrid_selfie_and_dance",
    },
    "dorm_bed_curtain_h3_10s": {
        "script": "inline/WorkflowRunner",
        "pipeline": "2086109153915162626 (MiniMax H3 I2V 10s)",
        "category": "daily_i2v",
    },
    "dorm_finger_dance_wan22_real": {
        "script": "scripts/run_dorm_finger_dance_wan22.py",
        "pipeline": "2065651452301078528 (宿舍图) -> 2076539122554019842 (Wan2.2 HD 动作迁移 720x1280 30fps)",
        "category": "dance_motion_transfer",
    },
    "dorm_hallway_hazy_ootd_edit": {
        "script": "inline/WorkflowRunner",
        "pipeline": "2021150820246495234 (换衣) -> 2085254849725251585 (H3 视频编辑 480x864 24fps)",
        "category": "video_edit",
    },
    "dorm_winter_selfie_gesture": {
        "script": "inline/WorkflowRunner",
        "pipeline": "2085254849725251585 (H3 视频编辑 480x864 24fps)",
        "category": "video_edit",
    },
    "fast2066_glamour_4_videos": {
        "script": "scripts/run_fast2066_glamour_4.py",
        "pipeline": "2066908863349215233 (Animate2.0Fast 528x960 48fps)",
        "category": "dance_motion_transfer",
    },
    "jk_lowtwintails_campus_dance_wan22": {
        "script": "scripts/run_jk_lowtwintails_dance_wan22.py",
        "pipeline": "2076539122554019842 (Wan2.2 HD 动作迁移 720x1280 30fps)",
        "category": "dance_motion_transfer",
    },
    "morning_classroom_jk_8s": {
        "script": "inline/WorkflowRunner",
        "pipeline": "2086109153915162626 (MiniMax H3 I2V 8s 704x1216 24fps)",
        "category": "daily_i2v",
    },
    "morning_classroom_v2_7s": {
        "script": "inline/WorkflowRunner",
        "pipeline": "2086109153915162626 (MiniMax H3 I2V 7s 704x1216 24fps)",
        "category": "daily_i2v",
    },
    "qwen21_6_spicy_hd30": {
        "script": "scripts/run_qwen21_6_spicy_hd30.py",
        "pipeline": "2102758266219864065 (Qwen2.1 还原全身底图) -> 2076665141367066626 (SCAIL2-V3 Quality 720x1280 30fps)",
        "category": "dance_motion_transfer",
    },
    "rural_headswap_dance": {
        "script": "scripts/extract_dance_backgrounds_qwen21.py + inline Qwen2.1/SCAIL2-V3",
        "pipeline": "2102758266219864065 (三图换头+农房场景融合) -> 2076665141367066626 (SCAIL2-V3 Quality 720x1280 30fps)",
        "category": "headswap_dance_motion_transfer",
    },
    "shiroko_upper_gesture_dance": {
        "script": "scripts/run_anime_to_real_video.py",
        "pipeline": "2076539122554019842 (动作迁移 720x1280 30fps)",
        "category": "dance_motion_transfer",
    },
    "spicy_batch_20": {
        "script": "scripts/batch_spicy_20.py",
        "pipeline": "2076539122554019842 (动作迁移 720x1280 30fps)",
        "category": "dance_motion_transfer",
    },
    "stairwell_lowangle_ootd_7s": {
        "script": "inline/WorkflowRunner",
        "pipeline": "2086109153915162626 (MiniMax H3 I2V 7s 704x1216 24fps)",
        "category": "daily_i2v",
    },
    "v2_alley_montage_demo": {
        "script": "scripts/run_v2_alley_montage.py",
        "pipeline": "2102758266219864065 (3场景关键帧) -> 2086109153915162626 (4x5s H3 短镜头) -> montage_assembler.py (0点卡点合片 720x1280 30fps)",
        "category": "multi_shot_montage",
    },
    "winter_jk_campus_10s": {
        "script": "inline/WorkflowRunner",
        "pipeline": "1950219582398185474 (Wan2.2 14B I2V 432x768 15fps)",
        "category": "daily_i2v",
    },
    "winter_jk_h3_selfie_10s": {
        "script": "inline/WorkflowRunner",
        "pipeline": "2086109153915162626 (MiniMax H3 I2V 10s 704x1216 24fps)",
        "category": "daily_i2v",
    },
    "zzz_trio_real_videos": {
        "script": "inline/Batch",
        "pipeline": "2076665141367066626 (SCAIL2-V3 Fast 576x1024 24fps)",
        "category": "dance_motion_transfer",
    },
}


def _load_json(path: Path) -> dict[str, Any] | list[Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None


def _extract_batch_items(batch_dir: Path) -> tuple[dict[str, dict[str, Any]], float | None]:
    """Build per-slug/per-filename metadata lookup and total batch points from summary JSONs."""
    by_key: dict[str, dict[str, Any]] = {}
    total_pts: float | None = None

    for jname in ("batch_summary.json", "final_v2_report.json", "final_report.json", "result.json", "batch_log.json"):
        data = _load_json(batch_dir / jname)
        if not isinstance(data, dict):
            continue
        for pt_key in ("total_points", "total_points_used", "total_points_this_run", "points"):
            if data.get(pt_key) is not None and total_pts is None:
                try:
                    total_pts = float(data[pt_key])
                except (TypeError, ValueError):
                    pass
        if isinstance(data.get("poll"), dict):
            poll = data["poll"]
            out_p = str(poll.get("output_path") or "")
            pts = poll.get("charged_points")
            if pts is not None and total_pts is None:
                total_pts = float(pts)
            by_key[Path(out_p).name] = {
                "points": pts,
                "task_id": poll.get("task_id"),
                "source_image": (data.get("hero_audit") or {}).get("path", ""),
            }
        if jname == "final_v2_report.json" and data.get("output"):
            by_key[Path(str(data["output"])).name] = {
                "points": data.get("points"),
                "task_id": data.get("task_id"),
                "source_image": str(batch_dir / "01_headswapped_rural_v2.png"),
                "driving_video": str(ROOT / "data" / "library" / "dances" / "spicy_fresh_b4" / "02_BV1LisJ62E5G_快摇.mp4"),
            }
        if jname == "final_report.json" and data.get("final_video"):
            by_key[Path(str(data["final_video"])).name] = {
                "points": data.get("total_points"),
                "source_image": str(batch_dir / "keyframes"),
            }
            for clip in data.get("clips") or []:
                cp = str(clip.get("clip_path") or "")
                if cp:
                    by_key[Path(cp).name] = {
                        "points": clip.get("points"),
                        "task_id": clip.get("task_id"),
                    }
        for item in data.get("items") or []:
            if not isinstance(item, dict):
                continue
            slug = str(item.get("slug") or "")
            vp = str(item.get("video_path") or item.get("path") or "")
            rec = {
                "title": item.get("title") or item.get("label") or item.get("style") or "",
                "points": item.get("points") if item.get("points") is not None else item.get("total_points"),
                "task_id": item.get("task_id") or item.get("step2_taskId") or "",
                "source_image": item.get("image_path") or item.get("dressed_path") or "",
                "driving_video": item.get("ref_video") or "",
                "status": item.get("status") or "",
            }
            if slug:
                by_key[slug] = rec
            if vp:
                by_key[Path(vp).name] = rec
    return by_key, total_pts


def build_catalog() -> dict[str, Any]:
    batches: list[dict[str, Any]] = []
    all_videos: list[dict[str, Any]] = []

    for d in sorted(OUTPUTS_ROOT.iterdir()):
        if not d.is_dir():
            continue
        mp4s = sorted(p for p in d.rglob("*.mp4") if p.is_file())
        if not mp4s:
            continue

        prov = BATCH_PROVENANCE.get(d.name, {
            "script": "unknown",
            "pipeline": "unknown",
            "category": "other",
        })
        meta_map, batch_pts = _extract_batch_items(d)
        batch_videos: list[dict[str, Any]] = []

        for mp4 in mp4s:
            info = probe_video_info(mp4)
            rel = str(mp4.relative_to(d)).replace("\\", "/")
            slug_guess = mp4.parent.name if mp4.parent != d else mp4.stem
            matched = meta_map.get(mp4.name) or meta_map.get(slug_guess) or {}
            mtime = datetime.fromtimestamp(mp4.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            entry = {
                "batch": d.name,
                "rel_path": rel,
                "path": str(mp4),
                "uri": "file:///" + str(mp4).replace("\\", "/"),
                "width": info["width"],
                "height": info["height"],
                "fps": info["fps"],
                "duration_sec": info["duration_sec"],
                "size_mb": round(mp4.stat().st_size / (1024 * 1024), 2),
                "modified_at": mtime,
                "title": matched.get("title") or slug_guess,
                "points": matched.get("points"),
                "task_id": matched.get("task_id") or "",
                "source_image": matched.get("source_image") or "",
                "driving_video": matched.get("driving_video") or "",
                "script": prov["script"],
                "pipeline": prov["pipeline"],
                "category": prov["category"],
            }
            batch_videos.append(entry)
            all_videos.append(entry)

        # Compute batch points sum if batch_pts was None
        if batch_pts is None:
            pts_vals = [float(v["points"]) for v in batch_videos if isinstance(v.get("points"), (int, float))]
            batch_pts = round(sum(pts_vals), 2) if pts_vals else None

        batches.append({
            "batch": d.name,
            "dir": str(d),
            "video_count": len(batch_videos),
            "category": prov["category"],
            "script": prov["script"],
            "pipeline": prov["pipeline"],
            "batch_points": round(batch_pts, 2) if batch_pts is not None else None,
            "videos": batch_videos,
        })

    registry = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "total_batches": len(batches),
        "total_videos": len(all_videos),
        "batches": batches,
    }
    reg_path = OUTPUTS_ROOT / "generated_videos_registry.json"
    reg_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")

    # Write clean human-readable Markdown catalog
    md_lines = [
        "# 已生成视频程序化总台账（Atelier Bleu）",
        "",
        f"- **统计时间**：`{registry['generated_at']}`",
        f"- **总批次数**：`{registry['total_batches']}` 个目录 | **总视频数**：`{registry['total_videos']}` 条 `.mp4`",
        f"- **机器可读 JSON 注册表**：[generated_videos_registry.json](file:///{str(reg_path).replace(chr(92), '/')})",
        f"- **自动更新脚本**：[catalog_generated_videos.py](file:///{str(ROOT / 'scripts' / 'catalog_generated_videos.py').replace(chr(92), '/')})",
        "",
        "## 一、按批次与生成程序总览",
        "",
        "| 批次目录 | 数量 | 生成程序 / 脚本 | 工作流与参数 | 批次耗点 |",
        "| :--- | :---: | :--- | :--- | :---: |",
    ]
    for b in batches:
        dir_uri = "file:///" + b["dir"].replace("\\", "/")
        sc_path = ROOT / b["script"] if b["script"].startswith("scripts/") else None
        sc_col = f"[{Path(b['script']).name}](file:///{str(sc_path).replace(chr(92), '/')})" if (sc_path and sc_path.is_file()) else f"`{b['script']}`"
        pts_col = f"{b['batch_points']:.2f}" if b["batch_points"] is not None else "—"
        md_lines.append(f"| [{b['batch']}]({dir_uri}) | {b['video_count']} | {sc_col} | {b['pipeline']} | {pts_col} |")

    md_lines.extend(["", "## 二、全部视频逐条明细", ""])
    for b in batches:
        md_lines.append(f"### {b['batch']}（{b['video_count']} 条）")
        md_lines.append(f"- **程序**：`{b['script']}` | **工作流**：`{b['pipeline']}`")
        md_lines.append("")
        md_lines.append("| # | 视频文件 | 分辨率 / 帧率 / 时长 | 大小 | 耗点 | 主题 / 备注 | 生成时间 |")
        md_lines.append("| :---: | :--- | :--- | :---: | :---: | :--- | :--- |")
        for idx, v in enumerate(b["videos"], 1):
            pts_str = f"{float(v['points']):.2f}" if isinstance(v.get("points"), (int, float)) else "—"
            title_clean = str(v["title"]).replace("|", "/")[:48]
            md_lines.append(
                f"| {idx:02d} | [{v['rel_path']}]({v['uri']}) | "
                f"{v['width']}x{v['height']} / {v['fps']}fps / {v['duration_sec']}s | "
                f"{v['size_mb']} MB | {pts_str} | {title_clean} | {v['modified_at']} |"
            )
        md_lines.append("")

    md_path = OUTPUTS_ROOT / "GENERATED_VIDEOS_CATALOG.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    print(f"CATALOG WRITTEN:\n  JSON: {reg_path}\n  MD  : {md_path}\n  TOTAL: {registry['total_batches']} batches, {registry['total_videos']} videos")
    return registry


if __name__ == "__main__":
    build_catalog()
