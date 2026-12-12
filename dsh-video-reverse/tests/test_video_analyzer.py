"""Automated tests for dsh-video-reverse v2.0 local Python CV, ONNX forensics, VLM & prompt verifier."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
import respx

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT))

from python.cinematography_lexicon import build_lexicon_hints
from python.model_compiler import build_vqa_checklist, compile_multi_model_prompts
from python.ollama_vlm import analyze_frames_with_ollama, discover_ollama_vision_models
from python.prompt_verifier import retrieve_github_prompt_references, verify_reverse_prompt, verify_video_draft
from python.video_analyzer import _estimate_camera_motion, analyze_media

MODELS_DIR = Path(r"d:\末流\data\cache\models")
SAMPLE_VIDEO = Path(r"d:\末流\data\ref_dance.mp4")
SAMPLE_IMAGE = Path(r"d:\末流\data\character_anchor_v3_realface.jpg")


def test_measured_shots_and_pose_samples_are_separate(tmp_path):
    import cv2
    import numpy as np

    video = tmp_path / "hard_cut.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 25, (160, 144))
    assert writer.isOpened()
    for index in range(60):
        color = (200, 0, 0) if index < 29 else (0, 180, 190)
        writer.write(np.full((144, 160, 3), color, dtype=np.uint8))
    writer.release()

    result = analyze_media(video, tmp_path / "out", max_shots=2, compact=True)
    assert result["aspect_ratio"] == "10:9"
    assert result["shot_count"] == 2
    assert result["duration_sec"] == 2.4
    assert result["shots"][0]["end_sec"] == result["shots"][1]["start_sec"] == 29 / 25
    assert len(result["shots"][0]["action_samples"]) == 3
    assert result["shots"][0]["camera_motion"]["motion_type"] == "unknown"
    limited = analyze_media(video, tmp_path / "limited", max_shots=1, compact=True)
    assert limited["shot_count"] == 2
    assert limited["sampled_shot_count"] == 1


def test_texture_and_direction_are_required_for_flow():
    import cv2
    import numpy as np

    frame = np.random.default_rng(3).integers(0, 256, (200, 160, 3), dtype=np.uint8)
    shifted = cv2.warpAffine(frame, np.float32([[1, 0, -3], [0, 1, 0]]), (160, 200))
    motion = _estimate_camera_motion(frame, shifted)
    assert motion["motion_type"] == "pan_right"
    assert motion["confidence"] > .6
    assert _estimate_camera_motion(frame, frame)["motion_type"] == "static"


@pytest.mark.skipif(not SAMPLE_VIDEO.is_file(), reason="Sample video missing")
def test_analyze_real_video_v2_forensics(tmp_path: Path) -> None:
    res = analyze_media(
        media_path=SAMPLE_VIDEO,
        work_dir=tmp_path,
        models_dir=MODELS_DIR,
        max_shots=6,
        max_hero_frames=2,
    )
    assert res["media_type"] == "video"
    assert res["duration_sec"] > 0
    assert res["contact_sheet_path"] and Path(res["contact_sheet_path"]).is_file()
    assert res["detail_sheet_path"] and Path(res["detail_sheet_path"]).is_file()
    beats = res["timeline_by_second"]
    assert beats and beats[0]["t_range"].startswith("0.00-")
    assert all("motion_type" in beat["camera_motion"] and beat["subject_position_and_shift"] for beat in beats)
    assert res["source_domain"]["available"] is True
    assert res["source_domain"]["domain_hint"] in {"real_camera_footage", "ai_or_stylized_render", "hybrid_or_retouched"}
    assert "background_scene_region" in res["region_forensics"]
    assert res["face_consistency"]["available"] is True
    for shot in res["shots"]:
        assert shot["facing_direction"] in {"front", "three_quarter_left", "three_quarter_right", "side_profile", "back_or_turned", "none"}
        assert shot["framing_placement"] in {"centered", "left_third", "right_third"}
        assert shot["lighting_color"]["key_light_direction"] in {"front_or_diffused", "left_side_lit", "right_side_lit", "backlit_rim", "top_lit"}
        assert shot["lighting_color"]["depth_of_field"] in {"shallow_dof_bokeh", "medium_dof", "deep_focus"}


@pytest.mark.skipif(not SAMPLE_IMAGE.is_file(), reason="Sample image missing")
def test_analyze_real_image_v2_forensics(tmp_path: Path) -> None:
    res = analyze_media(
        media_path=SAMPLE_IMAGE,
        work_dir=tmp_path,
        models_dir=MODELS_DIR,
    )
    assert res["media_type"] == "image"
    assert res["detail_sheet_path"] and Path(res["detail_sheet_path"]).is_file()
    assert res["source_domain"]["available"] is True
    assert "key_light_direction" in res["lighting_color"]
    assert "depth_of_field" in res["lighting_color"]


def test_prompt_verifier_catches_contradictions_and_passes_clean_draft() -> None:
    fake_phys = {
        "media_type": "video",
        "duration_sec": 6.0,
        "source_domain": {"domain_hint": "real_camera_footage"},
        "region_forensics": {
            "upper_outfit_region": {"color_en": "black", "color_zh": "黑色", "hex": "#18181c"},
        },
        "shots": [
            {
                "shot_index": 1,
                "shot_scale": "full_body",
                "pose_detected": True,
                "face_visible": True,
                "people_detected": 1,
                "camera_motion": {"motion_type": "static", "intensity": 0.25},
                "lighting_color": {"color_temperature": "cool"},
            }
        ],
    }

    bad = verify_reverse_prompt(
        physical=fake_phys,
        image_prompt_zh="面部特写镜头，极致唯美无瑕瓷肌，身穿白色上衣和时尚穿搭，暖黄夕阳逆光下的女孩。",
        image_prompt_en="Extreme close-up portrait, masterpiece, 8k, flawless skin, white top, stylish outfit, warm sunset golden hour.",
        video_prompt_zh="快速推镜跟拍推进，环绕运镜。",
        video_prompt_en="Fast tracking shot orbiting camera.",
    )
    assert bad["passed"] is False
    assert bad["tri_core_passed"] is False
    assert {i["core"] for i in bad["tri_core_issues"]} >= {"clothing", "scene"}
    assert bad["precision_score"] < 50
    fields = {c["field"] for c in bad["contradictions"]}
    assert {"shot_scale", "camera_motion", "color_temperature"}.issubset(fields)
    assert bad["ai_slop_severity"] == "error"

    from backend.prompt_library import PromptCompiler
    detailed = PromptCompiler.compile(
        model="hailuo_t2v", framing="full_body", outfit_desc="黑色细针织上衣配深灰百褶裙",
        scene_detail="近处木地板，中景人物，后方浅色木墙与窗框", lighting_detail="左侧冷调自然窗光",
    )["prompt"]
    good = verify_reverse_prompt(
        physical=fake_phys,
        image_prompt_zh="竖屏全身入镜，平视固定机位，20岁年轻女性长黑发配自然刘海微笑站立，身穿黑色细针织上衣与深灰百褶裙，室内明亮木质墙面与落地窗背景，柔和自然散射冷调窗光，真实手机实拍质感与自然景深虚化。",
        image_prompt_en="Vertical full-body shot, eye-level static tripod camera, young woman with long black hair and soft bangs smiling, wearing a black fine-knit top and dark grey pleated skirt, indoor bright wooden wall and window background, soft diffused cool natural window light, candid smartphone grain and shallow bokeh.",
        video_prompt_zh=detailed,
    )
    assert good["passed"] is True
    assert good["tri_core_passed"] is True
    assert good["precision_score"] >= 95
    assert good["contradictions"] == []
    assert good["runninghub_advice"]["recommended_params"]["anti_ai_slop_strict"] is True

    refs = retrieve_github_prompt_references(fake_phys, limit=3)
    assert len(refs) >= 1


def test_confirmed_tights_must_appear_in_affirmative_outfit_description():
    from backend.prompt_library import PromptCompiler

    physical = {"media_type": "video", "duration_sec": 6, "user_visual_notes": "下装为黑色裤袜"}
    prompt = PromptCompiler.compile(
        model="hailuo_t2v", outfit_desc="白色细针织上衣和黑色裤袜", negative_prompt="不要把裤袜变成长裤",
    )["prompt"]
    assert verify_video_draft(physical, prompt)["passed"]
    wrong = verify_video_draft(physical, prompt.replace("黑色裤袜", "黑色长裤"))
    assert not wrong["passed"]
    assert "confirmed_clothing_mismatch" in {issue["code"] for issue in wrong["issues"]}


@respx.mock
def test_ollama_discovery_prefers_lightweight_and_never_pulls(tmp_path: Path) -> None:
    base = "http://127.0.0.1:19999"
    respx.get(f"{base}/api/tags").mock(return_value=httpx.Response(200, json={
        "models": [
            {"name": "deepseek-r1:8b", "size": 4_900_000_000},
            {"name": "qwen2.5vl:7b", "size": 5_800_000_000},
            {"name": "qwen2.5vl:3b", "size": 2_900_000_000},
        ]
    }))
    info = discover_ollama_vision_models(base)
    assert info["recommended_model"] == "qwen2.5vl:3b"

    img_path = tmp_path / "dummy.jpg"
    from PIL import Image
    Image.new("RGB", (64, 64), (120, 140, 160)).save(img_path)
    missing = analyze_frames_with_ollama([img_path], base_url=base, model="nonexistent-vl:9b")
    assert missing["used"] is False
    assert missing["reason"] == "model_not_installed_locally"


def test_v3_vqa_checklist_and_multi_model_compiler() -> None:
    fake_phys = {
        "media_type": "video",
        "duration_sec": 8.5,
        "source_domain": {"domain_hint": "real_camera_footage"},
        "region_forensics": {
            "hair_region": {"color_zh": "黑色", "hex": "#181818"},
            "upper_outfit_region": {"color_zh": "浅灰/米白", "hex": "#dcdcdc", "texture": "fine_knit_or_subtle_texture"},
            "background_scene_region": {"color_zh": "米色/卡其/驼色", "scene_complexity": "structured_indoor_or_street"},
        },
        "shots": [
            {
                "shot_index": 1,
                "shot_scale": "waist_up",
                "pose_detected": True,
                "face_visible": True,
                "people_detected": 1,
                "camera_motion": {"motion_type": "static", "intensity": 0.2},
                "lighting_color": {"color_temperature": "neutral", "key_light_direction": "left_side_lit", "depth_of_field": "shallow_dof_bokeh"},
            }
        ],
    }

    checklist = build_vqa_checklist(fake_phys)
    assert len(checklist) == 5
    assert {q["id"] for q in checklist} == {"vqa_person", "vqa_upper_clothing", "vqa_lower_clothing", "vqa_scene_background", "vqa_camera_lighting_pace"}

    hints = build_lexicon_hints(fake_phys)
    assert hints["hailuo_director_command"] == "[Static shot]"
    assert "no camera movement" in hints["wan22_camera_anchor_en"]

    compiled = compile_multi_model_prompts(
        physical=fake_phys,
        image_prompt_en="Medium waist-up shot of a young woman in a light grey knit top.",
        image_prompt_zh="半身中景，年轻女性身穿浅灰针织上衣。",
        video_prompt_en="She smiles and waves naturally in a sunlit room.",
        video_prompt_zh="她在阳光充足的房间内自然微笑挥手。",
        negative_prompt="blurry, extra fingers",
    )
    assert set(compiled.keys()) == {"wan22_i2v", "hailuo_i2v", "kling_video", "flux_qwen_image"}
    assert "real-time natural speed" in compiled["wan22_i2v"]["prompt_en"]
    assert "extra fingers" in compiled["wan22_i2v"]["prompt_en"]
    assert "negative_prompt" not in compiled["wan22_i2v"]
    assert "8.5s" in compiled["wan22_i2v"]["prompt_en"]
    assert "[Static shot]" in compiled["hailuo_i2v"]["prompt_en"]
    assert "Camera:" in compiled["kling_video"]["prompt_en"]


def test_cli_check_env_v3_and_verify_prompt() -> None:
    cli = PLUGIN_ROOT / "python" / "cli.py"
    p1 = subprocess.run(
        [sys.executable, "-X", "utf8", str(cli), "check-env", "--models-dir", str(MODELS_DIR), "--ollama-url", "http://127.0.0.1:19998"],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    env_data = json.loads(p1.stdout)
    assert env_data["version"] == "3.0.0"
    assert env_data["onnxruntime_available"] is True
    assert env_data["github_prompt_library"]["available"] is True
    assert env_data["github_prompt_library"]["entries"] > 0
