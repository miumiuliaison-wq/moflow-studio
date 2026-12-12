"""3-Pass VQA anti-hallucination checklist generator & Multi-Model Prompt Compiler.

Compiles verified visual facts + bilingual reverse prompts into model-native syntax:
- Wan 2.2 I2V / T2V (leading <=4 cinematic tags + strong static-camera lock + real-time pace keeper)
- Hailuo AI / MiniMax (subject + action + setting + lighting + [Director Bracket Command])
- Kling AI (subject + visible action + spatial depth + X/Y/Z camera motion + micro-surface physics)
- Flux / Qwen-Image-Edit (rectified-flow natural prose hierarchy, anti-plastic candid texture)
"""
from __future__ import annotations

import math
import re

from typing import Any

from .cinematography_lexicon import build_lexicon_hints


def build_vqa_checklist(physical: dict[str, Any]) -> list[dict[str, str]]:
    """Generate 5 targeted Pass-2 VQA self-correction questions grounded in Layer-1 measurements."""
    region = physical.get("region_forensics") or {}
    shots = physical.get("shots", [])
    primary = shots[0] if shots else physical
    scale = str(primary.get("shot_scale") or "unknown")
    motion = str((primary.get("camera_motion") or {}).get("motion_type") or "static")
    lighting = primary.get("lighting_color") or {}
    light_dir = str(lighting.get("key_light_direction") or "front_or_diffused")
    dof = str(lighting.get("depth_of_field") or "medium_dof")
    domain = str((physical.get("source_domain") or {}).get("domain_hint") or "unknown")

    upper = region.get("upper_outfit_region") or {}
    lower = region.get("lower_outfit_region") or {}
    bg = region.get("background_scene_region") or {}
    hair = region.get("hair_region") or {}

    return [
        {
            "id": "vqa_person",
            "target_panel": "detail_sheet 格 1 (PERSON)",
            "question": (
                f"核实人物细节：头发实测主色 `{hair.get('color_zh', '未知')}` ({hair.get('hex', 'N/A')})，"
                "请对照格 1 确认真实发型/刘海/发饰、脸型五官、妆容浓淡及眼神表情，有无误把侧脸/遮挡当正面？"
            ),
        },
        {
            "id": "vqa_upper_clothing",
            "target_panel": "detail_sheet 格 2 (UPPER GARMENT)",
            "question": (
                f"核实上装细节：实测主色 `{upper.get('color_zh', '未知')}` ({upper.get('hex', 'N/A')})，"
                f"纹理 `{upper.get('texture', 'unknown')}`；请确认真实材质是针织/纯棉/雪纺/丝缎还是牛仔，领口/袖型/纽扣印花是否肉眼可见而非脑补？"
            ),
        },
        {
            "id": "vqa_lower_clothing",
            "target_panel": "detail_sheet 格 3 (LOWER GARMENT / ACTION)",
            "question": (
                f"核实下装与肢体：当前实测景别 `{scale}`，下装区域色 `{lower.get('color_zh', '未入镜/未知')}`；"
                "若下装/鞋袜未入镜，绝对禁止凭空编造裙裤或鞋子！"
            ),
        },
        {
            "id": "vqa_scene_background",
            "target_panel": "detail_sheet 格 4 (SCENE)",
            "question": (
                f"核实真实场景：背景实测主色 `{bg.get('color_zh', '未知')}`，复杂度 `{bg.get('scene_complexity', 'unknown')}`，"
                f"景深 `{dof}`；请列出肉眼确切可见的前/中/后景实体（墙面/窗户/家具/地板/建筑/树木），删去一切没看到的脑补物体。"
            ),
        },
        {
            "id": "vqa_camera_lighting_pace",
            "target_panel": "contact_sheet (全片时间轴)",
            "question": (
                f"核实运镜、光影与倍速：实测运镜 `{motion}`、主光方向 `{light_dir}`、域风格 `{domain}`；"
                "确认全片是否为正常实拍倍速（防开源模型默认慢动作偏移），以及主体阴影方向是否与主光一致。"
            ),
        },
    ]


def _video_variant(base: str, camera: str, physical: dict[str, Any], language: str, negative: str) -> str:
    """Preserve authored timing; supply a timed motion plan for sparse or still-image inputs."""
    seconds = float(physical.get("duration_sec") or 6)
    text = " ".join(base.split())
    timed = re.search(r"\d+(?:\.\d+)?\s*(?:s|秒)?\s*[-–—至到]\s*\d+(?:\.\d+)?\s*(?:s\b|秒)", text)
    if language == "zh":
        opening = "以原片或首帧为准，保持眼高与原有景别，人物在画面正中的原始偏移、近处地面和后方背景实体的透视一致，保留可见领口、袖缘、衣摆、织纹及受光方向。"
        beats = (
            "肩线与双手从开场姿态起步，重心保持原支撑，视线停在原落点，眉形放松，嘴唇轻合，衣领随肩线略微绷紧。",
            "头与前臂按参考方向和幅度过渡，手指沿参考屈伸，衣袖随腕部位移起短褶，视线只小幅移动，眨一次眼。背景光线和透视沿参考变化。",
            "肩线和手腕按参考落在结束位置，衣料松开后贴回腰侧，眉眼放松，目光停在结束落点，唇角仅轻微变化。",
        )
        constraints = "保持表情克制，不大笑、不夸张露齿，不出现多指、衣物穿模或背景扭曲。"
        if negative:
            constraints += "避免出现以下瑕疵：" + negative.strip(" .。;；") + "。"
    else:
        opening = ("Preserve the eye-level height and original framing, the subject's position at the center of the frame or just to one side, "
                   "and the original perspective between the near floor and the distant background. Keep the visible fabric, collar, sleeves, hem and direction of light.")
        beats = (
            "Hold the original support and let the shoulders and hands take up the opening pose. Keep her gaze at the original point, brows relaxed and lips gently together. The collar draws taut as the shoulders settle.",
            "Let the head and forearms follow the reference direction and travel. The wrist turns, fingers flex, and the sleeve gathers a short fold. Her gaze shifts a little and she blinks once. Background lighting and depth follow the reference.",
            "The shoulders and wrists settle at the final position. Fabric relaxes against the waist. Her gaze returns to the final point and her mouth corners barely lift, with her brows still relaxed.",
        )
        constraints = "Do not add a wide grin, an abrupt laugh, extra fingers, fabric clipping, or background warping."
        if negative:
            constraints += f" Avoid these artifacts: {negative.strip(' .;')}."
    if not timed:
        count = max(1, math.ceil(seconds / 2))
        unit = "秒" if language == "zh" else "s"
        sequence = [
            f"{i*seconds/count:.8g}–{(i+1)*seconds/count:.8g}{unit} {beats[min(2, i * 3 // count)]}"
            for i in range(count)
        ]
        if count < 3:
            sequence[-1] += " " + beats[1]
        text = " ".join((text, opening, *sequence))
    return " ".join(part for part in (camera.strip(), text.strip(), constraints) if part)


def compile_multi_model_prompts(
    physical: dict[str, Any],
    image_prompt_en: str = "",
    image_prompt_zh: str = "",
    video_prompt_en: str = "",
    video_prompt_zh: str = "",
    negative_prompt: str = "",
) -> dict[str, Any]:
    """Compile verified bilingual prompts into model-specific high-adherence templates."""
    hints = build_lexicon_hints(physical)
    base_img_en = image_prompt_en.strip()
    base_img_zh = image_prompt_zh.strip()
    base_vid_en = (video_prompt_en or image_prompt_en).strip()
    base_vid_zh = (video_prompt_zh or image_prompt_zh).strip()
    phys = hints["micro_physics"]

    wan_tags = ", ".join(hints["wan22_cinematic_tags"][:4])
    wan_en = _video_variant(f"{wan_tags}. {base_vid_en}", f"{hints['wan22_camera_anchor_en']} {hints['anti_slowmo_en']}.", physical, "en", negative_prompt)
    wan_zh = _video_variant(f"{hints['shot_scale_zh']}，{base_vid_zh}", f"{hints['wan22_camera_anchor_zh']}{hints['anti_slowmo_zh']}。", physical, "zh", negative_prompt)
    hailuo_cmd = hints["hailuo_director_command"]
    hailuo_en = _video_variant(base_vid_en, hailuo_cmd, physical, "en", negative_prompt)
    hailuo_zh = _video_variant(base_vid_zh, hailuo_cmd, physical, "zh", negative_prompt)
    kling_en = _video_variant(base_vid_en, f"Camera: {hints['shot_scale_en']}, {hints['wan22_camera_anchor_en']}", physical, "en", negative_prompt)
    kling_zh = _video_variant(base_vid_zh, f"{hints['shot_scale_zh']}，{hints['wan22_camera_anchor_zh']}", physical, "zh", negative_prompt)

    # 4. Flux / Qwen-Image-Edit First-Frame Image Formula (anti-plastic natural prose)
    flux_en = f"{base_img_en} {phys['skin_en']}.".strip() if base_img_en else ""
    flux_zh = f"{base_img_zh} {phys['skin_zh']}。".strip() if base_img_zh else ""

    return {
        "wan22_i2v": {
            "prompt_en": wan_en,
            "prompt_zh": wan_zh,
            "formula_note": "前置<=4摄影标签 + 强机位防漂移锚定 + 实时速度锚定 + 负向防慢动作",
        },
        "hailuo_i2v": {
            "prompt_en": hailuo_en,
            "prompt_zh": hailuo_zh,
            "director_command": hailuo_cmd,
            "formula_note": "MiniMax Hailuo 导演方括号运镜语法 + 自然微物理动态",
        },
        "kling_video": {
            "prompt_en": kling_en,
            "prompt_zh": kling_zh,
            "formula_note": "明确 X/Y/Z 运镜与景深视差 + 皮肤/布料/阴影物理联动",
        },
        "flux_qwen_image": {
            "prompt_en": flux_en,
            "prompt_zh": flux_zh,

            "formula_note": "Rectified-Flow 自然长句层级 + 反塑料感真实微表面纹理",
        },
    }
