from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from PIL import Image, PngImagePlugin

from backend.ai_realism_gate import DEFAULT_ANCHOR, audit_realism
from backend.prompt_library import PromptCompiler, search_prompts
from backend.realism_post import polish_image_realism
from backend.workflow_runner import WorkflowRunner


def test_prompt_sanitizer_and_compiler():
    dirty = "masterpiece, best quality, 8k, photorealistic girl with flawless skin in a park, 磨皮, 精修大片"
    cleaned, removed = PromptCompiler.sanitize(dirty)
    assert "masterpiece" in removed
    assert "8k" in removed
    assert "flawless skin" in removed
    assert "磨皮" in removed
    assert "8k" not in cleaned.lower()

    p_i2v = PromptCompiler.compile(model="hailuo_i2v", scene="park_walk", hairstyle="ponytail")
    assert p_i2v["prompt"].startswith("沿用首帧")
    assert "嘴唇自然轻合" in p_i2v["prompt"]
    assert "路人" not in p_i2v["prompt"]

    p_edit = PromptCompiler.compile(model="hailuo_video_edit", scene="dorm_desk", hairstyle="high_bun")
    assert "视频1为动作参考" in p_edit["prompt"]
    assert "图片1提供人物身份" in p_edit["prompt"]
    assert "\n" not in p_edit["prompt"]

    p_flux = PromptCompiler.compile(model="flux_kontext", scene="campus_boulevard", hairstyle="half_up_bow")
    assert "facial identity" in p_flux["prompt"].lower()
    assert "8k" not in p_flux["prompt"].lower()


def test_prompt_retry_mutation_and_social_copy():
    base = "image0: 公园自拍"
    mutated = PromptCompiler.mutate_for_retry(
        base,
        model="hailuo_i2v",
        failure_reasons=["ai_probability_high:0.78>0.55", "face_similarity_low:0.32<0.45"],
        attempt=1,
    )
    assert "质检重试强化#1" in mutated
    assert "毛孔" in mutated
    assert "五官骨相" in mutated

    copy = PromptCompiler.generate_social_copy("银杏道散步", hairstyle="高马尾", outfit_tag="jk", scene_tag="park_walk")
    assert "总而言之" not in copy["body"]
    assert "#JK穿搭" in copy["hashtags"]


def test_realism_post_strips_generator_metadata(tmp_path):
    src = tmp_path / "comfy_out.png"
    dst = tmp_path / "polished.png"
    meta = PngImagePlugin.PngInfo()
    meta.add_text("workflow", '{"nodes": "ComfyUI"}')
    Image.new("RGB", (256, 256), color=(180, 150, 140)).save(src, pnginfo=meta)

    res = polish_image_realism(src, dst, grain_sigma=2.5, vignette=0.05)
    assert dst.is_file()
    assert res["size_bytes"] > 0
    with Image.open(dst) as cleaned_im:
        assert "workflow" not in (cleaned_im.info or {})


def test_workflow_runner_realism_gate_auto_retry_and_budget_cap(tmp_path):
    anchor = tmp_path / "anchor.png"
    out_img = tmp_path / "gen.png"
    Image.new("RGB", (128, 128), color=(150, 130, 120)).save(anchor)
    Image.new("RGB", (128, 128), color=(150, 130, 120)).save(out_img)

    runner = WorkflowRunner(api_key="dummy")
    seen_prompts: list[str] = []

    def fake_run_recipe(mode, character_path, **kwargs):
        seen_prompts.append(kwargs.get("motion_prompt", ""))
        return {"status": "completed", "mode": mode, "output_path": str(out_img), "charged_points": 40.0, "task_ids": ["t1"]}

    audit_seq = iter([
        {"passed": False, "realism_score": 48.0, "ai_probability": 0.77, "face_similarity_avg": 0.55, "failure_reasons": ["ai_probability_high:0.77>0.55"]},
        {"passed": True, "realism_score": 84.5, "ai_probability": 0.31, "face_similarity_avg": 0.62, "failure_reasons": []},
    ])

    with patch.object(runner, "run_recipe", side_effect=fake_run_recipe), patch(
        "backend.ai_realism_gate.audit_realism", side_effect=lambda *a, **kw: next(audit_seq)
    ):
        res = runner.run_with_realism_gate(
            mode="daily_i2v",
            character_path=anchor,
            motion_prompt="image0: 8k masterpiece 公园散步",
            max_retries=2,
            max_points_cap=120.0,
        )

    assert res["gate_passed"] is True
    assert res["attempts_count"] == 2
    assert res["total_spent_points"] == 80.0
    assert "8k" not in seen_prompts[0].lower()
    assert "质检重试强化#1" in seen_prompts[1]


def test_real_face_self_consistency_and_cli_smoke():
    if DEFAULT_ANCHOR.is_file():
        rep = audit_realism(DEFAULT_ANCHOR, anchor_path=DEFAULT_ANCHOR, use_local_onnx=False)
        assert rep["faces_detected"] == 1
        assert rep["face_similarity_avg"] is not None
        assert rep["face_similarity_avg"] > 0.95

    root = Path(__file__).resolve().parent.parent
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "moflow_cli.py"), "prompt", "build", "--model", "hailuo_i2v", "--scene", "park_walk"],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    data = json.loads(proc.stdout)
    assert data["prompt"].startswith("沿用首帧")
    assert len(search_prompts("park")) >= 1
