"""Zero-cost automated tests for Atelier Bleu v2 production upgrade modules."""
from __future__ import annotations

import json
import math
import struct
import wave
from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest
import respx
from PIL import Image

from backend.character_passport import generate_passport, list_passport_images
from backend.core import Store
from backend.montage_assembler import (
    assemble_beat_montage,
    find_steadiest_window,
    make_verification_strip,
    probe_video_info,
)
from backend.persona_store import PersonaInput, Personas
from backend.scene_composer import (
    ReferenceBlueprint,
    compile_original_prompts,
    compose_complex_scene,
    extract_reference_blueprint,
)
from backend.workflow_runner import APPS, WorkflowRunner


def _make_sample_png(path: Path, color: tuple[int, int, int] = (180, 140, 110), size: tuple[int, int] = (360, 640)) -> Path:
    im = Image.new("RGB", size, color)
    im.save(path, format="PNG")
    return path


def _make_synthetic_clip(path: Path, *, seconds: float = 3.5, fps: int = 24, color_base: int = 80, noisy_tail: bool = False) -> Path:
    w, h = 240, 426
    n_frames = int(seconds * fps)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    rng = np.random.default_rng(123)
    for i in range(n_frames):
        frame = np.full((h, w, 3), color_base, dtype=np.uint8)
        # Gentle moving rectangle so frames aren't completely static
        x = 20 + (i * 2) % 120
        cv2.rectangle(frame, (x, 80), (x + 60, 260), (220, 190, 150), -1)
        if noisy_tail and i >= int(n_frames * 0.72):
            frame = rng.integers(0, 255, size=(h, w, 3), dtype=np.uint8)
        writer.write(frame)
    writer.release()
    return path


def _make_wav(path: Path, seconds: float = 6.0, freq: float = 440.0, rate: int = 22050) -> Path:
    n = int(seconds * rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        frames = bytearray()
        for i in range(n):
            sample = int(8000 * math.sin(2 * math.pi * freq * i / rate))
            frames.extend(struct.pack("<h", sample))
        wf.writeframes(bytes(frames))
    return path


def test_workflow_runner_v2_builders():
    assert APPS["qwen21_edit"] == "2102758266219864065"
    assert APPS["dance_fast2066"] == "2066908863349215233"
    assert APPS["dance_scail2"] == "2076665141367066626"

    q_nodes = WorkflowRunner.build_qwen21_edit_nodes("https://base.jpg", "保持人物不变")
    assert any(n["nodeId"] == "470" and n["fieldValue"] == "https://base.jpg" for n in q_nodes)
    assert any(n["nodeId"] == "534" and n["fieldValue"] == "保持人物不变" for n in q_nodes)

    empty_nodes = WorkflowRunner.build_empty_scene_nodes("雨夜街角空景")
    assert any(n["nodeId"] == "94" and n["fieldName"] == "strength_model" and n["fieldValue"] == "0" for n in empty_nodes)

    # Multi-angle passport distribution across 6 H3 slots & 5s default
    i2v = WorkflowRunner.build_daily_i2v_nodes(
        "https://shot.jpg",
        "image0: 自然微风吹拂发丝",
        passport_urls=["https://p1.jpg", "https://p2.jpg", "https://p3.jpg"],
    )
    slot_vals = {n["nodeId"]: n["fieldValue"] for n in i2v if n["fieldName"] == "image"}
    assert slot_vals["121"] == "https://shot.jpg"
    assert slot_vals["122"] == "https://p1.jpg"
    assert slot_vals["123"] == "https://p2.jpg"
    assert slot_vals["112"] == "https://p3.jpg"
    assert any(n["nodeId"] == "184" and n["fieldValue"] == "5" for n in i2v)


def test_persona_store_passport_and_hook_fields(tmp_path):
    db = Store(tmp_path / "app.db")
    store = Personas(db)
    created = store.save(PersonaInput(
        persona_name="小蓝学姐",
        disclosure_mode="aigc",
        passport_dir="data/passports/xiaolan",
        hook_style="前2秒回眸眼神杀+卡点换装",
    ))
    fetched = store.get(created.id)
    assert fetched.disclosure_mode == "aigc"
    assert fetched.passport_dir == "data/passports/xiaolan"
    assert "回眸" in fetched.hook_style


@respx.mock
def test_extract_reference_blueprint_local_vlm_and_fallback(tmp_path):
    ref_img = _make_sample_png(tmp_path / "third_party_secret_name.png", color=(210, 160, 120))

    # 1) Pure-CPU OpenCV fallback (offline, zero VLM configured)
    bp_fb = extract_reference_blueprint(ref_img)
    assert bp_fb.extractor == "opencv_fallback"
    assert bp_fb.source_kind == "image"
    prompts = compile_original_prompts(bp_fb)
    assert "third_party_secret_name" not in json.dumps(prompts, ensure_ascii=False)
    assert "没有任何人物" in prompts["empty_scene_prompt"]
    assert "ambient occlusion" in prompts["character_merge_prompt"]

    # 2) Local small Ollama VLM integration
    respx.post("http://127.0.0.1:11434/api/chat").mock(
        return_value=httpx.Response(
            200,
            json={
                "message": {
                    "content": json.dumps({
                        "shot_scale": "七分身中景",
                        "camera_angle": "微仰拍50mm自然街拍",
                        "lighting_direction": "右侧暖阳轮廓逆光",
                        "color_temp": "金色落日暖调",
                        "pose_action": "单手轻搭复古木栏杆自然微笑",
                        "original_scene_concept": "夕阳下的海滨复古木栈道与波光水面，无行人",
                        "motion_beat_hint": "微风轻拂发丝，缓缓转头浅笑",
                    }, ensure_ascii=False)
                }
            },
        )
    )
    bp_vlm = extract_reference_blueprint(
        ref_img,
        vlm_base_url="http://127.0.0.1:11434",
        vlm_model="qwen2.5vl:7b",
        provider="ollama",
    )
    assert bp_vlm.extractor == "local_vlm:ollama:qwen2.5vl:7b"
    assert "海滨复古木栈道" in bp_vlm.original_scene_concept


@respx.mock
def test_character_passport_and_clean_still_gate(tmp_path):
    base = _make_sample_png(tmp_path / "base_char.png")
    fake_png_bytes = base.read_bytes()

    respx.post("https://www.runninghub.ai/openapi/v2/media/upload/binary").mock(
        return_value=httpx.Response(200, json={"code": 0, "data": {"download_url": "https://cdn.rh/u.png"}})
    )
    respx.post("https://www.runninghub.ai/openapi/v2/run/ai-app/2102758266219864065").mock(
        return_value=httpx.Response(200, json={"taskId": "tid-pass-1"})
    )
    respx.post("https://www.runninghub.ai/openapi/v2/query").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "SUCCESS",
                "results": [{"url": "https://cdn.rh/out.png", "outputType": "png"}],
                "usage": {"chargedPoint": 15.2},
            },
        )
    )
    respx.get("https://cdn.rh/out.png").mock(return_value=httpx.Response(200, content=fake_png_bytes))

    wf = WorkflowRunner(api_key="test-key")
    manifest = generate_passport(
        base,
        "persona_alpha",
        runner=wf,
        specs=[{"slug": "01_front", "label": "正面", "prompt": "测试正面"}],
        out_root=tmp_path / "passports",
        audit_fn=lambda *a, **k: {"passed": True, "face_similarity": 0.82, "realism_score": 88.0},
    )
    assert manifest["verified_count"] == 1
    assert manifest["spent_points"] == 15.2
    assert len(list_passport_images("persona_alpha", root=tmp_path / "passports")) == 1

    # Now test Scene-First composer Clean Still Gate fail-fast rejection
    respx.post("https://www.runninghub.ai/openapi/v2/run/ai-app/2065651452301078528").mock(
        return_value=httpx.Response(200, json={"taskId": "tid-plate"})
    )
    respx.post("https://www.runninghub.ai/openapi/v2/run/ai-app/1938438216678834178").mock(
        return_value=httpx.Response(200, json={"taskId": "tid-merge"})
    )
    res = compose_complex_scene(
        base,
        ReferenceBlueprint(),
        out_dir=tmp_path / "scene_fail",
        runner=wf,
        max_retries=0,
        polish_output=False,
        audit_fn=lambda *a, **k: {"passed": False, "face_similarity": 0.21, "realism_score": 30.0},
    )
    assert res["approved_for_video"] is False
    assert Path(res["scene_plate_path"]).is_file()


def test_montage_assembler_steady_window_and_audio_mux(tmp_path):
    c1 = _make_synthetic_clip(tmp_path / "c1.mp4", seconds=3.5, color_base=90, noisy_tail=True)
    c2 = _make_synthetic_clip(tmp_path / "c2.mp4", seconds=3.0, color_base=130, noisy_tail=False)
    c3 = _make_synthetic_clip(tmp_path / "c3.mp4", seconds=3.0, color_base=160, noisy_tail=False)
    bgm = _make_wav(tmp_path / "bgm.wav", seconds=8.0)

    # Steady window finder must avoid the noisy tail of c1
    start, dur = find_steadiest_window(c1, window_sec=1.5, skip_tail_sec=0.3)
    assert start <= 1.2
    assert 1.4 <= dur <= 1.6

    out_mp4 = tmp_path / "final_montage.mp4"
    res = assemble_beat_montage(
        [c1, c2, c3],
        out_mp4,
        durations=[1.2, 1.2, 1.2],
        bgm_path=bgm,
        width=360,
        height=640,
        fps=24,
        flash_cuts=True,
    )
    assert out_mp4.is_file()
    assert res["has_audio"] is True
    assert res["cost_points"] == 0
    assert res["size_bytes"] > 10_000
    info = probe_video_info(out_mp4)
    assert info["width"] == 360 and info["height"] == 640
    assert 3.4 <= info["duration_sec"] <= 3.8

    strip = make_verification_strip(out_mp4, tmp_path / "strip.jpg", samples=6)
    assert strip.is_file()
