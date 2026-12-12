"""Unified CLI entrypoint for dsh-video-reverse v2.0 (JSON on stdout, logs on stderr)."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
PKG_PARENT = str(PLUGIN_ROOT)
if PKG_PARENT not in sys.path:
    sys.path.insert(0, PKG_PARENT)

from python.cinematography_lexicon import build_lexicon_hints
from python.model_compiler import build_vqa_checklist, compile_multi_model_prompts
from python.ollama_vlm import (
    analyze_frames_with_ollama,
    discover_ollama_vision_models,
    discover_openai_local_vision_models,
)
from python.prompt_verifier import (
    build_runninghub_advice,
    resolve_community_index,
    retrieve_github_prompt_references,
    verify_reverse_prompt,
    verify_video_draft,
)
from python.sync_community_prompts import sync_community_prompts

DEFAULT_MODELS_DIR = r"d:\末流\data\cache\models"
DEFAULT_WORK_DIR = r"d:\末流\data\cache\video_reverse"
DEFAULT_OUTPUT_DIR = r"d:\末流\data\outputs\video_reverse"


def _emit(payload: dict[str, Any], exit_code: int = 0) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    sys.stdout.flush()
    raise SystemExit(exit_code)


def _cmd_check_env(args: argparse.Namespace) -> dict[str, Any]:
    import cv2
    import PIL

    mdir = Path(args.models_dir)
    local_weights = []
    if mdir.is_dir():
        for p in sorted(mdir.iterdir()):
            if p.is_file():
                local_weights.append({
                    "name": p.name,
                    "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
                })

    mp_ok = False
    ort_ok = False
    try:
        import mediapipe  # noqa: F401
        mp_ok = True
    except Exception:
        pass
    try:
        import onnxruntime  # noqa: F401
        ort_ok = True
    except Exception:
        pass

    ollama = discover_ollama_vision_models(args.ollama_url)
    openai_local = discover_openai_local_vision_models()
    gh_idx = resolve_community_index()
    gh_index_exists = gh_idx.is_file()
    gh_count = 0
    if gh_index_exists:
        try:
            gh_count = int(json.loads(gh_idx.read_text(encoding="utf-8")).get("total_entries", 0))
        except Exception:
            pass

    return {
        "ok": True,
        "version": "3.0.0",
        "python_version": sys.version.split()[0],
        "opencv_version": cv2.__version__,
        "pillow_version": PIL.__version__,
        "mediapipe_available": mp_ok,
        "onnxruntime_available": ort_ok,
        "models_dir": str(mdir),
        "existing_local_cv_models": local_weights,
        "github_prompt_library": {"available": gh_index_exists, "entries": gh_count, "path": str(gh_idx)},
        "ollama": ollama,
        "openai_local_fallback": openai_local,
        "zero_auto_download": True,
    }


def _cmd_extract(args: argparse.Namespace) -> dict[str, Any]:
    from python.video_analyzer import analyze_media

    data = analyze_media(
        media_path=args.media_path,
        work_dir=args.work_dir,
        models_dir=args.models_dir,
        max_shots=args.max_shots,
        max_hero_frames=args.max_hero_frames,
    )
    return {
        "ok": True,
        "physical": data,
        "runninghub_advice": build_runninghub_advice(data),
    }


def _cmd_vlm_analyze(args: argparse.Namespace) -> dict[str, Any]:
    paths = [p for p in args.images if p]
    res = analyze_frames_with_ollama(
        image_paths=paths,
        base_url=args.ollama_url,
        model=args.ollama_model,
        media_type=args.media_type,
        timeout_sec=args.timeout_sec,
    )
    return {"ok": True, "local_vlm": res}


def _physical_brief(physical: dict[str, Any]) -> dict[str, Any]:
    def light(shot: dict[str, Any]) -> dict[str, Any]:
        data = shot.get("lighting_color") or {}
        return {
            "direction_hint": data.get("key_light_direction"),
            "color_cast": data.get("color_temperature"),
            "dof_hint": data.get("depth_of_field"),
        }

    first = (physical.get("shots") or [physical])[0]
    domain = physical.get("source_domain") or {}
    brief = {
        "media_type": physical["media_type"],
        "resolution": f"{physical['width']}x{physical['height']}",
        "aspect_ratio": physical.get("aspect_ratio"),
        "shot_scale": first.get("shot_scale"),
        "framing_basis": "pose" if first.get("pose_detected") else "image_review",
        "light": light(first),
        "crop_color_hints": {
            name: detail.get("color_en")
            for name, detail in (physical.get("region_forensics") or {}).items()
            if name in {"upper_outfit_region", "lower_outfit_region"} and detail.get("color_en")
        },
        "color_hints_basis": "crop_pixels_only",
    }
    if physical["media_type"] == "video":
        brief.update({
            "duration_sec": physical["duration_sec"],
            "timeline_by_second": physical["timeline_by_second"],
            "contact_sheet_times_sec": physical["contact_sheet_times_sec"],
            "fps": physical["fps"],
            "shot_count": physical["shot_count"],
            "cut_sample_interval_sec": physical["cut_sample_interval_sec"],
            "visual_domain_hint": domain.get("domain_hint"),
            "domain_model_ai_probability": domain.get("ensemble_ai_prob"),
            "shots": [
                {
                    "shot": shot["shot_index"],
                    "time": [shot["start_sec"], shot["end_sec"]],
                    "framing": shot["shot_scale"],
                    "framing_basis": "pose" if shot.get("pose_detected") else "image_review",
                    "camera": shot["camera_motion"],
                    "light": light(shot),
                    "action": [
                        {k: v for k, v in sample.items() if k != "subject_center_x"}
                        for sample in shot["action_samples"]
                    ],
                }
                for shot in physical.get("shots", [])
            ],
        })
    return brief


def _cmd_pipeline(args: argparse.Namespace) -> dict[str, Any]:
    from python.video_analyzer import analyze_media

    physical = analyze_media(
        media_path=args.media_path,
        work_dir=args.work_dir,
        models_dir=args.models_dir,
        max_shots=args.max_shots,
        max_hero_frames=args.max_hero_frames,
        compact=args.compact,
    )
    brief = _physical_brief(physical)
    if args.visual_notes:
        brief["user_visual_notes"] = physical["user_visual_notes"] = args.visual_notes
    is_image = physical["media_type"] == "image"
    prompt_mode = "hailuo_i2v" if args.image_to_video else "image" if is_image else "hailuo_t2v"
    prompt_context: dict[str, Any] = {"prompt_mode": prompt_mode}
    if prompt_mode != "image":
        sys.path.insert(0, str(PLUGIN_ROOT.parent))
        from backend.prompt_library import video_prompt_references

        terms = [args.prompt_query]
        if is_image:
            terms.extend(("静图", "微动", "眨眼"))
        else:
            for shot in brief["shots"]:
                command = shot["camera"].get("minimax_camera")
                if command:
                    terms.append(command.strip("[]"))
                if any(sample["limbs"] for sample in shot["action"]):
                    terms.extend(("手势", "gesture"))
        prompt_context.update({
            "prompt_duration_sec": args.duration_sec if is_image else physical["duration_sec"],
            "prompt_references": video_prompt_references(" ".join(dict.fromkeys(terms)), prompt_mode),
        })
    main_image = (
        next(iter(physical.get("hero_frame_paths") or []), None) if is_image
        else physical.get("contact_sheet_path")
    )
    attach_images = list(dict.fromkeys(p for p in (main_image, physical.get("detail_sheet_path")) if p))
    if args.skip_local_vlm:
        local_vlm = {"used": False, "reason": "skipped_by_request"}
    else:
        local_vlm = analyze_frames_with_ollama(
            image_paths=attach_images,
            base_url=args.ollama_url,
            model=args.ollama_model,
            media_type=physical["media_type"],
            physical_summary=brief,
            timeout_sec=args.timeout_sec,
        )

    if args.compact:
        return {
            "ok": True,
            **prompt_context,
            "physical_brief": brief,
            "local_vlm": {
                key: local_vlm[key] for key in ("used", "backend", "model", "reason", "probe_sec", "observation")
                if key in local_vlm
            },
            "elapsed_sec": physical["elapsed_sec"],
            "attach_images": attach_images,
        }

    for key in ("contact_sheet_path", "detail_sheet_path"):
        p = physical.get(key)
        if p and p not in attach_images:
            attach_images.append(p)
    for hp in physical.get("hero_frame_paths", []):
        if hp and hp not in attach_images:
            attach_images.append(hp)

    gh_refs = retrieve_github_prompt_references(physical, limit=4)
    rh_advice = build_runninghub_advice(physical)
    vqa_checklist = build_vqa_checklist(physical)
    lexicon_hints = build_lexicon_hints(physical)

    return {
        "ok": True,
        **prompt_context,
        "physical": physical,
        "local_vlm": local_vlm,
        "vqa_checklist": vqa_checklist,
        "lexicon_hints": lexicon_hints,
        "github_prompt_references": gh_refs,
        "runninghub_advice": rh_advice,
        "attach_images": attach_images[:4],
    }


def _cmd_compile_models(_args: argparse.Namespace) -> dict[str, Any]:
    raw_in = sys.stdin.read()
    payload = json.loads(raw_in) if raw_in.strip() else {}
    compiled = compile_multi_model_prompts(
        physical=payload.get("physical") or {},
        image_prompt_en=str(payload.get("image_prompt_en") or ""),
        image_prompt_zh=str(payload.get("image_prompt_zh") or ""),
        video_prompt_en=str(payload.get("video_prompt_en") or ""),
        video_prompt_zh=str(payload.get("video_prompt_zh") or ""),
        negative_prompt=str(payload.get("negative_prompt") or ""),
    )
    return {"ok": True, "compiled": compiled}


def _cmd_sync_prompts(args: argparse.Namespace) -> dict[str, Any]:
    return sync_community_prompts(timeout_sec=args.timeout_sec)


def _cmd_verify_prompt(_args: argparse.Namespace) -> dict[str, Any]:
    raw_in = sys.stdin.read()
    payload = json.loads(raw_in) if raw_in.strip() else {}
    physical = payload.get("physical") or {}
    if payload.get("prompt") is not None:
        model = str(payload.get("model") or ("hailuo_t2v" if physical.get("media_type") == "video" else ""))
        if model or physical.get("media_type") == "video":
            return {"ok": True, "verification": verify_video_draft(
                physical, str(payload["prompt"]), model=model,
                duration_sec=payload.get("duration_sec"), first_frame_pose=str(payload.get("first_frame_pose") or ""),
                allow_exaggerated_expression=bool(payload.get("allow_exaggerated_expression")),
            )}
        sys.path.insert(0, str(PLUGIN_ROOT.parent))
        from backend.prompt_logic import audit_prompt

        prompt = str(payload["prompt"]).strip()
        shot = next(iter(physical.get("shots") or []), physical)
        shot_scale = shot.get("shot_scale") or shot.get("framing") or ""
        framing = {
            "waist_up": "half_body", "chest_up": "close_up",
        }.get(shot_scale, shot_scale)
        report = audit_prompt(
            prompt, model=model, duration_sec=float(payload.get("duration_sec") or 6),
            first_frame_pose=str(payload.get("first_frame_pose") or ""),
            negative_prompt=str(payload.get("negative_prompt") or ""),
            target_framing=framing,
        )
        passed = bool(prompt) and not report["issues"] and "\n" not in prompt
        return {"ok": True, "verification": {"passed": passed, **report}}
    report = verify_reverse_prompt(
        physical=physical,
        image_prompt_zh=str(payload.get("image_prompt_zh") or ""),
        image_prompt_en=str(payload.get("image_prompt_en") or ""),
        video_prompt_zh=str(payload.get("video_prompt_zh") or ""),
        video_prompt_en=str(payload.get("video_prompt_en") or ""),
        negative_prompt=str(payload.get("negative_prompt") or ""),
        allow_exaggerated_expression=bool(payload.get("allow_exaggerated_expression")),
    )
    return {"ok": True, "verification": report}


def _cmd_save(args: argparse.Namespace) -> dict[str, Any]:
    raw_in = sys.stdin.read()
    payload = json.loads(raw_in) if raw_in.strip() else {}
    out_dir = Path(payload.get("output_dir") or args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    stem = Path(str(payload.get("source_path") or "reverse_result")).stem
    safe_stem = "".join(c if c.isalnum() or c in ("-", "_", ".") else "_" for c in stem)[:48] or "reverse"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = out_dir / f"{safe_stem}_{ts}"

    md_path = base.with_suffix(".md")
    json_path = base.with_suffix(".json")

    md_text = str(payload.get("markdown") or "").strip()
    if not md_text:
        parts = [f"# 视频/图片提示词逆向报告：{payload.get('title') or safe_stem}\n"]
        if payload.get("source_path"):
            parts.append(f"- 源文件：`{payload['source_path']}`\n")
        for key, heading in [
            ("storyboard", "## 分镜脚本 (Storyboard)"),
            ("image_prompt_zh", "## 首帧/生图提示词（中文）"),
            ("image_prompt_en", "## First-Frame / Image Prompt (EN)"),
            ("video_prompt_zh", "## 视频生成提示词（中文）"),
            ("video_prompt_en", "## Video Generation Prompt (EN)"),
            ("negative_prompt", "## 负向提示词 (Negative Prompt)"),
            ("cross_check_notes", "## 双眼交叉核验与精准度自检记录"),
        ]:
            val = payload.get(key)
            if val:
                parts.append(f"\n{heading}\n\n{val}\n")
        md_text = "\n".join(parts)

    md_path.write_text(md_text, encoding="utf-8")
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "ok": True,
        "markdown_path": str(md_path.resolve()),
        "json_path": str(json_path.resolve()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="dsh-video-reverse v2.0 local engine")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_env = sub.add_parser("check-env")
    p_env.add_argument("--models-dir", default=DEFAULT_MODELS_DIR)
    p_env.add_argument("--ollama-url", default="http://127.0.0.1:11434")

    p_ext = sub.add_parser("extract")
    p_ext.add_argument("--media-path", required=True)
    p_ext.add_argument("--work-dir", default=DEFAULT_WORK_DIR)
    p_ext.add_argument("--models-dir", default=DEFAULT_MODELS_DIR)
    p_ext.add_argument("--max-shots", type=int, default=8)
    p_ext.add_argument("--max-hero-frames", type=int, default=2)

    p_vlm = sub.add_parser("vlm-analyze")
    p_vlm.add_argument("--images", nargs="+", required=True)
    p_vlm.add_argument("--media-type", default="video")
    p_vlm.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    p_vlm.add_argument("--ollama-model", default="")
    p_vlm.add_argument("--timeout-sec", type=float, default=600.0)

    p_pipe = sub.add_parser("pipeline")
    p_pipe.add_argument("--media-path", required=True)
    p_pipe.add_argument("--work-dir", default=DEFAULT_WORK_DIR)
    p_pipe.add_argument("--models-dir", default=DEFAULT_MODELS_DIR)
    p_pipe.add_argument("--max-shots", type=int, default=8)
    p_pipe.add_argument("--max-hero-frames", type=int, default=2)
    p_pipe.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    p_pipe.add_argument("--ollama-model", default="")
    p_pipe.add_argument("--timeout-sec", type=float, default=4.0)
    p_pipe.add_argument("--skip-local-vlm", action="store_true")
    mode = p_pipe.add_mutually_exclusive_group()
    mode.add_argument("--compact", dest="compact", action="store_true", default=True)
    mode.add_argument("--full", dest="compact", action="store_false")
    p_pipe.add_argument("--image-to-video", action="store_true")
    p_pipe.add_argument("--duration-sec", type=float, default=6)
    p_pipe.add_argument("--prompt-query", default="")
    p_pipe.add_argument("--visual-notes", default="")

    sub.add_parser("verify-prompt")
    sub.add_parser("compile-models")

    p_sync = sub.add_parser("sync-prompts")
    p_sync.add_argument("--timeout-sec", type=float, default=15.0)

    p_save = sub.add_parser("save")
    p_save.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR)

    args = parser.parse_args()
    try:
        handlers = {
            "check-env": _cmd_check_env,
            "extract": _cmd_extract,
            "vlm-analyze": _cmd_vlm_analyze,
            "pipeline": _cmd_pipeline,
            "verify-prompt": _cmd_verify_prompt,
            "compile-models": _cmd_compile_models,
            "sync-prompts": _cmd_sync_prompts,
            "save": _cmd_save,
        }
        _emit(handlers[args.cmd](args), 0)
    except Exception as exc:
        _emit({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 1)


if __name__ == "__main__":
    main()
