"""Community-verified cinematography, camera-lock, anti-slow-motion, and micro-surface physics lexicon.

Distilled from official Wan 2.2 / Hailuo (MiniMax) / Kling prompting guides and
r/StableDiffusion & r/comfyui community best practices.
"""
from __future__ import annotations

from typing import Any

# Hailuo Director-Model bracketed camera commands
HAILUO_CAMERA_MAP: dict[str, str] = {
    "static": "[Static shot]",
    "push_in": "[Push in]",
    "pull_out": "[Pull out]",
    "pan_left": "[Pan left]",
    "pan_right": "[Pan right]",
    "tilt_up": "[Tilt up]",
    "tilt_down": "[Tilt down]",
    "tracking": "[Tracking shot]",
    "handheld": "[Shake]",
}

# Wan 2.2 camera phrasing (strong anchoring prevents static-shot drift)
WAN22_CAMERA_MAP: dict[str, dict[str, str]] = {
    "static": {
        "tag": "static fixed camera",
        "anchor_en": "A single, unmoving shot, the camera remains fixed and steady throughout, no camera movement.",
        "anchor_zh": "单一固定机位，全程镜头稳固静止无偏移、无推拉摇移。",
    },
    "push_in": {
        "tag": "slow dolly-in",
        "anchor_en": "The camera smoothly dollies forward toward the subject at a steady pace with natural background parallax.",
        "anchor_zh": "镜头以平稳速度向前缓缓推进靠近主体，背景产生自然纵深视差。",
    },
    "pull_out": {
        "tag": "smooth dolly-out",
        "anchor_en": "The camera smoothly pulls back, gradually revealing more of the surrounding environment.",
        "anchor_zh": "镜头平稳向后拉远，逐步展现更完整的周围环境空间。",
    },
    "pan_left": {
        "tag": "steady pan left",
        "anchor_en": "The camera rotates smoothly to the left on a fixed axis, keeping horizon level.",
        "anchor_zh": "镜头绕固定轴平稳向左横摇，保持地平线稳定。",
    },
    "pan_right": {
        "tag": "steady pan right",
        "anchor_en": "The camera rotates smoothly to the right on a fixed axis, keeping horizon level.",
        "anchor_zh": "镜头绕固定轴平稳向右横摇，保持地平线稳定。",
    },
    "tilt_up": {
        "tag": "smooth tilt up",
        "anchor_en": "The camera tilts steadily upward along the vertical axis.",
        "anchor_zh": "镜头沿垂直轴平稳向上仰摇。",
    },
    "tilt_down": {
        "tag": "smooth tilt down",
        "anchor_en": "The camera tilts steadily downward along the vertical axis.",
        "anchor_zh": "镜头沿垂直轴平稳向下俯摇。",
    },
    "handheld": {
        "tag": "natural handheld camera",
        "anchor_en": "Subtle organic handheld camera micro-movement following the subject at eye level.",
        "anchor_zh": "平视机位伴随轻微真实手持呼吸感微晃，自然跟随主体。",
    },
}

SHOT_SCALE_EN: dict[str, str] = {
    "full_body": "full-body shot (head-to-toe visible)",
    "three_quarter": "three-quarter medium-long shot (mid-thigh up)",
    "waist_up": "medium shot (waist up)",
    "chest_up": "medium close-up (chest up)",
    "close_up": "close-up portrait",
    "scene_or_object": "wide environmental shot",
}

SHOT_SCALE_ZH: dict[str, str] = {
    "full_body": "全身入镜（头顶至双脚完整可见）",
    "three_quarter": "中景七分（大腿中部以上入镜）",
    "waist_up": "中景半身（腰臀以上入镜）",
    "chest_up": "近景（胸部以上入镜）",
    "close_up": "特写近景",
    "scene_or_object": "环境广角镜头",
}

LIGHT_DIR_EN: dict[str, str] = {
    "front_or_diffused": "soft diffused front natural light",
    "left_side_lit": "soft directional side light from the left",
    "right_side_lit": "soft directional side light from the right",
    "backlit_rim": "natural backlighting with subtle rim light",
    "top_lit": "soft overhead ambient light",
}

DOF_EN: dict[str, str] = {
    "shallow_dof_bokeh": "shallow depth of field with natural background bokeh",
    "medium_dof": "natural medium depth of field",
    "deep_focus": "deep focus with crisp background details",
}

# Anti-slow-motion pace keepers (prevents Pexels/stock slow-mo bias in open-source video models)
ANTI_SLOWMO_POSITIVE_EN = "real-time natural speed, crisp fluid motion"
ANTI_SLOWMO_POSITIVE_ZH = "正常实拍倍速，动作流畅利落无拖影"
ANTI_SLOWMO_NEGATIVE = "slow-motion, timewarp, sluggish movement, 慢动作, 画面拖影"

# Micro-surface texture & physical motion cues to prevent "plastic skin / stiff sticker" AI look
MICRO_PHYSICS_HINTS: dict[str, dict[str, str]] = {
    "real_camera_footage": {
        "skin_en": "natural skin texture with subtle pores and realistic soft specular highlights, zero airbrushing",
        "skin_zh": "保留真实细腻皮肤肌理与自然微瑕，无过度磨皮零塑料感",
        "motion_en": "natural fabric folds shifting with body motion, loose hair strands swaying organically, shadows tracking movement consistently",
        "motion_zh": "衣料褶皱随肢体动作自然牵动摆动，发丝轻扬，主体投影随位移同步自然变化",
    },
    "ai_or_stylized_render": {
        "skin_en": "clean stylized shading with crisp line/surface definition and consistent material speculars",
        "skin_zh": "清晰统一的风格化光影层次与材质质感，线条与表面细节稳定无闪烁",
        "motion_en": "fluid cloth drape and hair physics reacting cleanly to movement without geometry warping",
        "motion_zh": "衣摆与发丝随动作流畅飘动，轮廓与五官全程稳定无畸变",
    },
}


def build_lexicon_hints(physical: dict[str, Any]) -> dict[str, Any]:
    """Derive exact camera-lock, Hailuo director bracket, pace, and micro-physics cues from physical telemetry."""
    shots = physical.get("shots", [])
    primary = shots[0] if shots else physical
    motion = str((primary.get("camera_motion") or {}).get("motion_type") or ("static" if physical.get("media_type") == "image" else "unknown"))
    scale = str(primary.get("shot_scale") or "waist_up")
    lighting = primary.get("lighting_color") or {}
    light_dir = str(lighting.get("key_light_direction") or "front_or_diffused")
    dof = str(lighting.get("depth_of_field") or "medium_dof")
    domain = str((physical.get("source_domain") or {}).get("domain_hint") or "real_camera_footage")

    wan_cam = WAN22_CAMERA_MAP.get(motion, WAN22_CAMERA_MAP["static"])
    physics = MICRO_PHYSICS_HINTS.get(
        "ai_or_stylized_render" if domain == "ai_or_stylized_render" else "real_camera_footage"
    )

    return {
        "shot_scale_en": SHOT_SCALE_EN.get(scale, scale),
        "shot_scale_zh": SHOT_SCALE_ZH.get(scale, scale),
        "wan22_cinematic_tags": [
            wan_cam["tag"],
            SHOT_SCALE_EN.get(scale, "medium shot"),
            LIGHT_DIR_EN.get(light_dir, "natural light"),
            DOF_EN.get(dof, "natural depth of field"),
        ],
        "wan22_camera_anchor_en": wan_cam["anchor_en"],
        "wan22_camera_anchor_zh": wan_cam["anchor_zh"],
        "hailuo_director_command": HAILUO_CAMERA_MAP.get(motion, ""),
        "anti_slowmo_en": ANTI_SLOWMO_POSITIVE_EN,
        "anti_slowmo_zh": ANTI_SLOWMO_POSITIVE_ZH,
        "anti_slowmo_negative": ANTI_SLOWMO_NEGATIVE,
        "micro_physics": physics,
    }
