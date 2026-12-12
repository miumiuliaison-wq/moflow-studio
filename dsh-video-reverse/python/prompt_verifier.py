"""Prompt accuracy verifier, physical contradiction catcher, GitHub lexicon retriever,
and RunningHub parameter advisor (100% offline/local, zero downloads).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_COMMUNITY_INDEX_V3 = Path(r"d:\末流\data\prompts\community\index_v3.json")
DEFAULT_COMMUNITY_INDEX = Path(r"d:\末流\data\prompts\community\index.json")


def resolve_community_index() -> Path:
    return DEFAULT_COMMUNITY_INDEX_V3 if DEFAULT_COMMUNITY_INDEX_V3.is_file() else DEFAULT_COMMUNITY_INDEX

BANNED_AI_SLOP = (
    "masterpiece",
    "best quality",
    "ultra detailed",
    "hyperrealistic",
    "hyper-realistic",
    "photorealistic",
    "8k uhd",
    "8k",
    "4k ultra",
    "unreal engine",
    "octane render",
    "flawless skin",
    "perfect skin",
    "airbrushed",
    "porcelain skin",
    "perfect symmetry",
    "极致唯美",
    "绝美女神",
    "电影级光影",
    "无瑕瓷肌",
    "无瑕肌肤",
    "完美对称",
)

# Physical contradiction rules: (measured_value, forbidden_patterns_in_prompt, human_reason)
SHOT_SCALE_CONTRADICTIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "full_body": (
        ("extreme close-up", "close-up portrait", "headshot", "特写镜头", "面部特写", "大头照"),
        "物理实测景别为全身 (full_body)，但提示词中误写了特写/大头照描述",
    ),
    "close_up": (
        ("full body", "full-body", "head to toe", "head-to-toe", "全身站姿", "头顶到双脚", "全身入镜"),
        "物理实测景别为特写 (close_up)，但提示词中误写了全身入镜描述",
    ),
    "chest_up": (
        ("full body", "full-body", "head to toe", "头顶到双脚", "全身入镜"),
        "物理实测景别为胸上近景 (chest_up)，但提示词中误写了全身入镜描述",
    ),
}

MOTION_CONTRADICTIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "static": (
        ("fast pan", "whip pan", "tracking shot", "orbiting camera", "drone shot", "大幅横摇", "环绕运镜", "跟拍推进", "快速推镜"),
        "物理光流实测为固定机位 (static)，但提示词中误写了大幅运镜描述",
    ),
}

COLOR_TEMP_CONTRADICTIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "cool": (
        ("golden hour", "warm sunset", "orange glow", "暖黄夕阳", "日落暖光", "金色黄昏"),
        "物理色温实测偏冷 (cool)，但提示词中误写了暖黄/日落光线",
    ),
    "warm": (
        ("icy blue", "cold fluorescent", "frigid blue", "冷蓝荧光", "冰冷蓝调"),
        "物理色温实测偏暖 (warm)，但提示词中误写了冷蓝光线",
    ),
}

# 8 mandatory dimensions for complete reverse-engineered prompts
DIMENSION_PATTERNS: list[tuple[str, str, tuple[str, ...]]] = [
    ("subject", "主体外貌/人物", ("woman", "girl", "man", "person", "female", "male", "character", "女", "男", "人", "少女", "主体")),
    ("hair_face", "发型与五官表情", ("hair", "ponytail", "bangs", "smile", "face", "eye", "发", "马尾", "刘海", "五官", "微笑", "表情", "眼神")),
    ("outfit", "服装与材质", ("wear", "dress", "shirt", "jacket", "skirt", "jeans", "knit", "cotton", "denim", "top", "穿", "衣", "裙", "裤", "衬衫", "针织", "面料", "配饰")),
    ("pose_action", "姿态与动作节拍", ("stand", "sit", "walk", "turn", "wave", "dance", "pose", "hand", "look", "站", "坐", "走", "转", "挥手", "舞", "动作", "手势", "姿态")),
    ("framing_scale", "景别与机位构图", ("full-body", "full body", "medium shot", "waist", "close-up", "eye-level", "low angle", "vertical", "全身", "半身", "中景", "近景", "特写", "平视", "仰拍", "机位", "竖屏")),
    ("camera_motion", "镜头运动/稳定度", ("static", "tripod", "handheld", "push", "pull", "pan", "tilt", "camera", "固定机位", "手持", "推进", "拉远", "横摇", "运镜", "镜头")),
    ("environment", "场景与背景层次", ("background", "room", "street", "park", "indoor", "outdoor", "wall", "window", "背景", "室内", "室外", "房间", "街道", "公园", "窗", "墙")),
    ("lighting_texture", "光线色温与画质质感", ("light", "sunlight", "shadow", "soft", "diffused", "natural", "candid", "grain", "bokeh", "光", "日光", "逆光", "柔光", "色温", "虚化", "质感", "噪点")),
]


def retrieve_github_prompt_references(
    physical: dict[str, Any],
    query_hints: list[str] | None = None,
    index_path: Path | None = None,
    limit: int = 4,
) -> list[dict[str, Any]]:
    """Retrieve matching battle-tested prompts from the locally synced GitHub community index."""
    idx_file = index_path or resolve_community_index()
    if not idx_file.is_file():
        return []
    try:
        data = json.loads(idx_file.read_text(encoding="utf-8"))
        entries = data.get("entries", [])
    except Exception:
        return []

    tokens: set[str] = set()
    for q in query_hints or []:
        for tok in re.split(r"[\s,，、/_-]+", q.lower()):
            if len(tok) >= 2:
                tokens.add(tok)

    media_type = physical.get("media_type", "video")
    if media_type == "video":
        tokens.update({"video", "i2v", "camera", "motion", "hailuo"})
    else:
        tokens.update({"image", "portrait", "candid", "flux"})

    domain = (physical.get("source_domain") or {}).get("domain_hint", "")
    if domain == "real_camera_footage":
        tokens.update({"candid", "iphone", "natural", "photoreal", "skin"})

    scored: list[tuple[int, dict[str, Any]]] = []
    for e in entries:
        hay = " ".join([
            str(e.get("title", "")),
            str(e.get("model", "")),
            " ".join(e.get("tags", [])),
            str(e.get("prompt", ""))[:260],
        ]).lower()
        score = sum(2 if t in " ".join(e.get("tags", [])).lower() else 1 for t in tokens if t in hay)
        if score > 0:
            scored.append((score, {
                "id": e.get("id"),
                "source": e.get("source"),
                "model": e.get("model"),
                "title": e.get("title"),
                "tags": e.get("tags", [])[:6],
                "prompt_excerpt": str(e.get("prompt", ""))[:320],
            }))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in scored[:limit]]


def build_runninghub_advice(physical: dict[str, Any]) -> dict[str, Any]:
    """Generate RunningHub-specific production recommendations from Layer 1 physical telemetry."""
    media_type = physical.get("media_type", "video")
    shots = physical.get("shots", [])
    first_shot = shots[0] if shots else physical
    scale = first_shot.get("shot_scale", "unknown")
    motion = (first_shot.get("camera_motion") or {}).get("motion_type", "static") if media_type == "video" else "static"
    intensity = float((first_shot.get("camera_motion") or {}).get("intensity", 0.0)) if media_type == "video" else 0.0
    domain = (physical.get("source_domain") or {}).get("domain_hint", "unknown")
    duration = float(physical.get("duration_sec", 0.0)) if media_type == "video" else 0.0

    advice: dict[str, Any] = {
        "framing_alignment_rule": f"底图景别必须严格对齐为 `{scale}`（与参考素材 1:1 匹配，避免 RunningHub 动作迁移拉伸穿帮）",
        "suggested_workflows": [],
        "recommended_params": {},
        "cost_saving_tips": [],
    }

    if media_type == "video":
        if motion == "static" and first_shot.get("pose_detected"):
            advice["suggested_workflows"] = ["SCAIL2-V3 (动作迁移)", "Hailuo I2V (图生视频)"]
            bounce = round(min(0.75, max(0.35, 0.35 + intensity * 0.45)), 2)
            advice["recommended_params"]["scail2_bounce"] = bounce
        else:
            advice["suggested_workflows"] = ["Hailuo I2V (运镜+自然动作)", "Wan 2.2 I2V"]
        if duration > 12.0:
            advice["cost_saving_tips"].append(f"原视频时长 {duration}s 偏长，送 RunningHub 前建议裁剪至 6-10s 精华段可省 30%-50% 积分")
        if first_shot.get("face_visible") is False:
            advice["cost_saving_tips"].append("首镜未检测到清晰正脸，送 RunningHub 动作迁移前建议从正脸清晰帧起裁")
    else:
        advice["suggested_workflows"] = ["Flux Kontext (风格/穿搭/换景)", "Qwen-Image-Edit (人物一致性编辑)"]
        if domain == "ai_or_stylized_render":
            advice["recommended_params"]["anime_to_real_denoise"] = 0.55

    if domain == "real_camera_footage":
        advice["recommended_params"]["anti_ai_slop_strict"] = True
    return advice


def verify_video_draft(
    physical: dict[str, Any], prompt: str, *, model: str = "hailuo_t2v",
    duration_sec: float | None = None, first_frame_pose: str = "",
    allow_exaggerated_expression: bool = False,
) -> dict[str, Any]:
    repo_root = str(Path(__file__).resolve().parents[2])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from backend.prompt_library import PromptCompiler
    from backend.prompt_logic import video_positive_text

    shot = next(iter(physical.get("shots") or []), physical)
    scale = shot.get("shot_scale") or shot.get("framing") or ""
    framing = {"waist_up": "half_body", "chest_up": "close_up"}.get(scale, scale)
    report = PromptCompiler.lint_and_score(
        prompt.strip(), model=model, target_framing=framing,
        duration_sec=float(physical.get("duration_sec") or duration_sec or 6),
        first_frame_pose=first_frame_pose, allow_exaggerated_expression=allow_exaggerated_expression,
    )
    positive = video_positive_text(prompt).lower()
    extra = []
    is_tights = bool(re.search(r"裤袜|\btights\b|pantyhose", positive))
    disputed_type = re.search(r"(?:下身|下装|下半身)[^，。]{0,16}长裤|黑色(?:贴身|紧身)?长裤|\bblack (?:trousers|pants)\b", positive)
    if "裤袜" in str(physical.get("user_visual_notes", "")) and (not is_tights or disputed_type):
        extra.append({"code": "confirmed_clothing_mismatch", "severity": "error", "detail": "用户已确认下装为裤袜，请使用正确的服装类别。"})
    timeline = physical.get("timeline_by_second") or []
    if timeline and all(beat["camera_motion"]["motion_type"] == "static" and beat["camera_motion"]["confidence"] >= .6 for beat in timeline):
        bad_terms, reason = MOTION_CONTRADICTIONS["static"]
        if any(term in positive for term in bad_terms) or re.search(r"\[(?:Push in|Pull out|Pan |Tilt |Zoom |Shake|Tracking shot)", prompt, re.I):
            extra.append({"code": "source_camera_mismatch", "severity": "error", "detail": reason})
    report["issues"].extend(extra)
    if extra:
        report["score"] = max(0, report["score"] - 20 * len(extra))
        report["passed"] = False
    return report


def verify_reverse_prompt(
    physical: dict[str, Any],
    image_prompt_zh: str = "",
    image_prompt_en: str = "",
    video_prompt_zh: str = "",
    video_prompt_en: str = "",
    negative_prompt: str = "",
    *, allow_exaggerated_expression: bool = False,
) -> dict[str, Any]:
    """Audit drafted bilingual prompts against Layer 1 physical facts, 8-dim coverage, and AI-slop rules."""
    combined = "\n".join([image_prompt_zh, image_prompt_en, video_prompt_zh, video_prompt_en]).strip()
    combined_low = combined.lower()

    shots = physical.get("shots", [])
    primary = shots[0] if shots else physical
    scale = str(primary.get("shot_scale") or "")
    motion = str((primary.get("camera_motion") or {}).get("motion_type") or "")
    color_temp = str((primary.get("lighting_color") or {}).get("color_temperature") or "")
    domain = str((physical.get("source_domain") or {}).get("domain_hint") or "")

    contradictions: list[dict[str, str]] = []
    if scale in SHOT_SCALE_CONTRADICTIONS:
        bad_terms, reason = SHOT_SCALE_CONTRADICTIONS[scale]
        hit = next((t for t in bad_terms if t in combined_low), None)
        if hit:
            contradictions.append({"field": "shot_scale", "matched_term": hit, "reason": reason})

    if physical.get("media_type") == "video" and motion in MOTION_CONTRADICTIONS:
        # Only flag static contradiction if ALL shots are static
        all_static = all((s.get("camera_motion") or {}).get("motion_type") == "static" for s in shots) if shots else (motion == "static")
        if all_static:
            bad_terms, reason = MOTION_CONTRADICTIONS["static"]
            hit = next((t for t in bad_terms if t in combined_low), None)
            if hit:
                contradictions.append({"field": "camera_motion", "matched_term": hit, "reason": reason})

    if color_temp in COLOR_TEMP_CONTRADICTIONS:
        bad_terms, reason = COLOR_TEMP_CONTRADICTIONS[color_temp]
        hit = next((t for t in bad_terms if t in combined_low), None)
        if hit:
            contradictions.append({"field": "color_temperature", "matched_term": hit, "reason": reason})

    # 8-dimension coverage check
    missing_dims: list[dict[str, str]] = []
    covered_dims: list[str] = []
    for dim_key, dim_label, kws in DIMENSION_PATTERNS:
        if dim_key == "camera_motion" and physical.get("media_type") == "image":
            covered_dims.append(dim_key)
            continue
        if any(k in combined_low for k in kws):
            covered_dims.append(dim_key)
        else:
            missing_dims.append({"dimension": dim_key, "label": dim_label})

    # AI-slop buzzword audit (strict when source is real footage or hybrid)
    slop_hits = [w for w in BANNED_AI_SLOP if w in combined_low]
    slop_severity = "error" if (slop_hits and domain == "real_camera_footage") else ("warning" if slop_hits else "none")

    # A single requested language is sufficient in either modality.
    bilingual_issues: list[str] = []
    if physical.get("media_type") != "video" and len(image_prompt_zh.strip()) < 20 and len(image_prompt_en.strip()) < 25:
        bilingual_issues.append("图片提示词过短或缺失")
    video_checks = [
        verify_video_draft(physical, video, allow_exaggerated_expression=allow_exaggerated_expression)
        for video in (video_prompt_zh, video_prompt_en) if video.strip()
    ] if physical.get("media_type") == "video" else []
    if physical.get("media_type") == "video" and not video_checks:
        bilingual_issues.append("缺少一条可校验的视频提示词")

    # ── Tri-Core Precision Audit: Person / Clothing / Scene ──────────────────
    tri_core_issues: list[dict[str, str]] = []
    region = physical.get("region_forensics") or {}

    # 1. Person precision: hair + facial expression/features + subject identity
    person_sub = {
        "hair": ("hair", "ponytail", "bangs", "bun", "twintails", "braid", "short hair", "long hair", "发", "马尾", "刘海", "丸子头", "披发", "短发", "长发"),
        "expression_or_face": ("smile", "expression", "gaze", "eye", "blush", "makeup", "lip", "smiling", "微笑", "表情", "眼神", "五官", "妆", "嘴角", "神态"),
    }
    if primary.get("people_detected", 0) > 0:
        for sub_k, kws in person_sub.items():
            if not any(k in combined_low for k in kws):
                tri_core_issues.append({
                    "core": "person",
                    "issue": f"人物描述缺少 `{sub_k}` 细节（请对照 detail_sheet 格 1 补全发型/发色/五官/表情）",
                })

    # 2. Clothing precision: specific garment + fabric/fit + color anchor check + ban vague filler
    vague_clothing = ("stylish outfit", "nice clothes", "fashionable clothes", "pretty dress", "时尚穿搭", "漂亮衣服", "好看的衣服")
    vague_c_hit = next((v for v in vague_clothing if v in combined_low), None)
    if vague_c_hit:
        tri_core_issues.append({
            "core": "clothing",
            "issue": f"服装描述出现空泛词 `{vague_c_hit}`，必须对照 detail_sheet 格 2/3 写明具体款式、颜色、领口袖型与面料材质",
        })
    fabric_kws = (
        "knit", "cotton", "denim", "silk", "satin", "linen", "wool", "lace", "chiffon", "leather", "ribbed", "pleated", "sheer", "plaid", "striped",
        "针织", "纯棉", "棉质", "牛仔", "丝绸", "缎面", "雪纺", "蕾丝", "毛呢", "皮质", "百褶", "罗纹", "条纹", "格纹", "纯色", "薄纱", "灯芯绒",
    )
    if primary.get("people_detected", 0) > 0 and not any(k in combined_low for k in fabric_kws):
        tri_core_issues.append({
            "core": "clothing",
            "issue": "服装缺少具体面料/纹路/版型词（如针织/棉质/牛仔/百褶/丝缎等），请对照 detail_sheet 格 2/3 补全",
        })
    # Check extreme color contradiction on upper outfit (e.g. measured black/dark vs prompt claims pure white only)
    upper_col = (region.get("upper_outfit_region") or {}).get("color_en", "")
    if upper_col in {"black", "charcoal_dark", "navy_dark_blue"}:
        if any(w in combined_low for w in ("white top", "white shirt", "白色上衣", "白衬衫", "纯白上衣")) and not any(
            w in combined_low for w in ("black", "navy", "dark", "charcoal", "黑", "深", "藏青")
        ):
            tri_core_issues.append({
                "core": "clothing",
                "issue": f"上装物理实测偏深色 ({upper_col})，但提示词写了白色上衣，请对照 detail_sheet 格 2 核实真实服装颜色",
            })

    # 3. Scene precision: concrete physical elements, not generic "indoor/outdoor background"
    scene_concrete_kws = (
        "wall", "window", "curtain", "bed", "desk", "table", "chair", "shelf", "bookshelf", "floor", "wood", "tile", "sofa", "door", "mirror",
        "street", "sidewalk", "tree", "park", "building", "cafe", "classroom", "corridor", "stair", "sky", "rail", "car", "shop", "balcony",
        "墙", "窗", "窗帘", "床", "桌", "椅", "书架", "地板", "木", "瓷砖", "沙发", "门", "镜子", "街道", "树", "公园", "建筑", "教室", "走廊", "楼梯", "天空", "栏杆", "阳台", "幕布",
    )
    if not any(k in combined_low for k in scene_concrete_kws):
        tri_core_issues.append({
            "core": "scene",
            "issue": "场景描述过于空泛，缺少具体物理空间元素（如墙面/窗户/家具/地板/街道/树木等），请对照 detail_sheet 格 4 补全",
        })

    # ── v3.0 Community Best-Practice Advisories (Camera-Lock / Anti-SlowMo / Micro-Physics) ──
    community_advisories: list[str] = []
    vid_text_low = (video_prompt_zh + "\n" + video_prompt_en).lower()
    neg_low = negative_prompt.lower()
    if physical.get("media_type") == "video":
        all_static = all((s.get("camera_motion") or {}).get("motion_type") == "static" for s in shots) if shots else (motion == "static")
        if all_static and not any(k in vid_text_low for k in ("fixed", "unmoving", "remains fixed", "no camera movement", "固定机位", "静止", "[static")):
            community_advisories.append("实测全片为固定机位，建议在视频词中加入强防漂移锚定句（如 'camera remains fixed and steady, no camera movement' 或 '[Static shot]'）")
        if not any(k in vid_text_low for k in ("real-time", "natural speed", "normal speed", "正常倍速", "正常速度", "实拍倍速")) and "slow-motion" not in neg_low and "慢动作" not in neg_low:
            community_advisories.append("防开源视频模型默认慢动作偏移（Slow-Motion Bias）：建议正向加 'real-time natural speed' 或负向加 'slow-motion, timewarp'")
        if not any(k in vid_text_low for k in ("fabric", "hair", "fold", "sway", "drape", "shadow", "布料", "衣料", "发丝", "褶皱", "摆动", "光影", "投影")):
            community_advisories.append("建议在视频词中补充至少 1 处微表面物理动态（如布料褶皱随动作摆动、发丝轻扬、投影同步变化），消除贴图僵硬感")

    tri_core_passed = len(tri_core_issues) == 0

    passed = (
        len(contradictions) == 0
        and len(missing_dims) <= 1
        and slop_severity != "error"
        and len(bilingual_issues) == 0
        and tri_core_passed
        and all(check["passed"] for check in video_checks)
    )

    score = 100
    score -= len(contradictions) * 25
    score -= len(missing_dims) * 8
    score -= len(slop_hits) * (10 if slop_severity == "error" else 3)
    score -= len(bilingual_issues) * 10
    score -= len(tri_core_issues) * 8
    if video_checks:
        score = min(score, *(check["score"] for check in video_checks))
    score = max(0, min(100, score))

    return {
        "passed": passed,
        "precision_score": score,
        "tri_core_passed": tri_core_passed,
        "tri_core_issues": tri_core_issues,
        "community_advisories": community_advisories,
        "contradictions": contradictions,
        "missing_dimensions": missing_dims,
        "covered_dimensions": covered_dims,
        "ai_slop_hits": slop_hits,
        "ai_slop_severity": slop_severity,
        "bilingual_issues": bilingual_issues,
        "video_checks": video_checks,
        "runninghub_advice": build_runninghub_advice(physical),
    }
