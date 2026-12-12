import pytest

from backend.prompt_library import CURATED_PROMPT_ENTRIES, PromptCompiler
from backend.prompt_logic import audit_prompt, video_detail_issues


@pytest.mark.parametrize(
    ("code", "prompt", "options"),
    [
        ("camera_conflict", "固定机位，镜头缓缓推进。", {}),
        ("camera_conflict", "她自然眨眼 [Pan left,Pan right]。", {}),
        ("physical_causality", "密闭室内，微风吹拂长发飘扬。她自然眨眼。", {}),
        ("physical_causality", "深夜街头，正午阳光直射。她抬手。", {}),
        ("physical_causality", "保持坐姿同时迈步。", {}),
        ("physical_causality", "她低头看手机并直视镜头。", {}),
        ("framing_conflict", "全身照，双脚完整入镜，同一镜头为半身。", {}),
        ("framing_conflict", "半身构图，清楚看到脚掌落地。", {}),
        ("appearance_conflict", "她穿白色棉质衬衫。结尾她穿黑色丝绸衬衫。", {}),
        ("appearance_conflict", "她穿长袖上衣，画面结束时她穿短袖上衣。", {}),
        ("appearance_conflict", "她留着黑色长发。画面中她有红色长发。", {}),
        ("action_overload", "她抬手，转身，蹲下，然后跳跃。", {"duration_sec": 6}),
        ("i2v_missing_motion", "女人穿针织裙，窗边暖光。[Static shot]", {}),
        ("i2v_first_frame_conflict", "她朝镜头迈步。", {"first_frame_pose": "seated"}),
        ("i2v_first_frame_conflict", "她瞬移至门边，随后抬手。", {}),
        ("negative_conflict", "她抬手露齿微笑，使用浅景深。", {"negative_prompt": "不要露齿，不要背景虚化。"}),
        ("minimax_camera_syntax", "她抬手，[Handheld]。", {}),
        ("minimax_camera_syntax", "她抬手，[Pan left。", {}),
        ("image_slot_conflict", "图1提供服装，图2提供五官，图3提供背景。", {"num_images": 3, "model": "qwen21_headswap_scene"}),
        ("image_slot_conflict", "把 Image 4 的服装放进 Image 1。", {"num_images": 3, "model": "flux_kontext"}),
        ("fusion_lighting_conflict", "人物主光来自画面左侧，场景主光来自画面右侧。", {"num_images": 3, "model": "flux_kontext"}),
        ("fusion_lighting_conflict", "场景主光来自左侧，投影朝左侧延伸。", {"num_images": 3, "model": "flux_kontext"}),
    ],
)
def test_logic_detects_conflicts(code, prompt, options):
    result = audit_prompt(prompt, **{"model": "hailuo_i2v", **options})
    assert code in {issue["code"] for issue in result["issues"]}


@pytest.mark.parametrize("prompt", [
    "0–2秒她抬手 [Static shot]。2–6秒镜头缓缓推进 [Push in]。",
    "0s–2s she raises her right hand [Pan left,Pedestal up]. 2s to 6s she lowers it [Pan right].",
    "0–2秒她从坐姿起身。2–6秒向前走，头顶到脚完整入镜。",
    "第0秒至第3.5秒她低头看手机。第3.5秒至第6秒抬眼直视镜头。",
    "密闭室内，风扇送风，轻风吹拂发丝。0–6秒她朝镜头眨一次眼。",
    "她穿白色长袖衬衫配蓝色百褶裙。0–6秒她转头，黑色长发扎成的马尾微动。",
    "半身构图。0–6秒她抬手整理衣领，不显示脚步。[Static shot]",
])
def test_logic_respects_timing_scope_and_compatible_cues(prompt):
    assert not audit_prompt(prompt, model="hailuo_i2v")["issues"]


@pytest.mark.parametrize(("prompt", "code"), [
    ("她从腰侧抬右手到肩前，随后落回腰侧。", "missing_video_timeline"),
    ("0–2秒抬手。3–6秒把手收回腰侧。", "invalid_video_timeline"),
    ("0–4秒抬手。3–6秒把手收回腰侧。", "invalid_video_timeline"),
    ("0–2秒抬手。2–2秒停住。2–6秒收手。", "invalid_video_timeline"),
    ("0–2秒抬手。2–5秒把手收回腰侧。", "invalid_video_timeline"),
    ("0–2秒。2–6秒把手收回腰侧。", "empty_video_beat"),
])
def test_video_timeline_must_cover_target_duration(prompt, code):
    assert code in {issue["code"] for issue in audit_prompt(prompt, model="hailuo_t2v")["issues"]}


def test_compiler_applies_corrections_and_uses_one_dynamic_paragraph():
    result = PromptCompiler.compile(
        model="hailuo_i2v", first_frame_pose="seated", silent=False,
        action_beats="0–2秒保持坐姿同时迈步。2–4秒她抬手。[Handheld,Static shot] 4–6秒双手放下。",
        negative_prompt="不要露齿。不要拖影。",
    )
    assert not result["lint"]["passed"]  # The supplied script still needs six-dimensional detail.
    assert "起身" in result["prompt"]
    assert "[Shake]" in result["prompt"]
    assert result["prompt"].endswith("不要露齿。不要拖影。")
    assert "negative_prompt" not in result
    assert "\n" not in result["prompt"]
    assert "image0" not in result["prompt"]
    default = PromptCompiler.compile(model="hailuo_t2v", duration_sec=10)
    assert default["lint"]["passed"]
    assert all(label in default["prompt"] for label in ("0–2秒", "4–6秒", "8–10秒"))
    assert default["prompt_references"][0]["model"] == "hailuo_t2v"


@pytest.mark.parametrize("model", ["hailuo_i2v", "hailuo_t2v", "hailuo_video_edit", "scail2_v3", "wan22_animate"])
def test_video_defaults_are_detailed_and_use_one_combined_paragraph(model):
    result = PromptCompiler.compile(model=model)
    assert result["lint"]["passed"], result["lint"]["issues"]
    assert "\n" not in result["prompt"]
    assert "4–6秒" in result["prompt"] and "不出现多指" in result["prompt"]
    assert "眨" in result["prompt"] and "不要" not in result["prompt"].split("0–2秒")[0]


def test_sparse_video_reports_each_missing_dimension_and_constraints():
    result = PromptCompiler.lint_and_score("动作流畅自然，随后摆几个姿势。", model="hailuo_t2v")
    codes = {issue["code"] for issue in result["issues"]}
    assert {"missing_video_timeline", "missing_inline_negative", "video_detail_density"} <= codes
    assert {f"missing_video_{key}" for key in ("body_action", "expression", "scene", "camera", "direction", "clothing")} <= codes


def test_exaggerated_expression_requires_explicit_opt_in_and_ignores_negation():
    prompt = next(entry["prompt"] for entry in CURATED_PROMPT_ENTRIES if entry["id"] == "curated_hailuo_t2v_weight_shift")
    assert not video_detail_issues(prompt)
    dramatic = prompt.replace("嘴角极微上扬", "她突然开怀大笑").replace("不要突然张嘴大笑或露齿，", "")
    assert "exaggerated_expression" in {issue["code"] for issue in video_detail_issues(dramatic)}
    assert not video_detail_issues(dramatic, allow_exaggerated_expression=True)
