"""Tests for DSH v2.0 prompt compiler, 6-dimension prompt linter, and bridge endpoints."""
from __future__ import annotations

import json
from pathlib import Path

from backend.prompt_library import PromptCompiler, record_golden_prompt, search_prompts
from backend.user_memory import UserMemoryStore


def test_compile_new_mainline_models_pass_lint():
    r1 = PromptCompiler.compile(
        model="qwen21_headswap_scene",
        outfit_desc="white ribbed crop top and dark denim skirt",
        framing="three_quarter",
    )
    assert "Image 1" in r1["prompt"] and "Image 2" in r1["prompt"] and "Image 3" in r1["prompt"]
    assert "\n" not in r1["prompt"]
    assert "- Subject" not in r1["prompt"]
    assert r1["lint"]["passed"] is True
    assert r1["lint"]["score"] >= 85
    assert r1["lint"]["detected_framing"] == "three_quarter"

    r2 = PromptCompiler.compile(model="qwen21_empty_bg")
    assert "Remove the person" in r2["prompt"]
    assert "\n" not in r2["prompt"]
    assert r2["lint"]["passed"] is True
    assert r2["lint"]["score"] >= 85

    r3 = PromptCompiler.compile(
        model="scail2_v3",
        hairstyle="ponytail",
        outfit_desc="浅灰细针织短开衫配藏青百褶裙",
        framing="full_body",
    )
    assert "全身正面站姿" in r3["prompt"]
    assert "\n" not in r3["prompt"]
    assert "【" not in r3["prompt"]
    assert r3["lint"]["passed"] is True
    assert r3["lint"]["detected_framing"] == "full_body"


def test_lint_catches_ai_slop_and_framing_conflict():
    bad = "masterpiece, 8k, flawless skin, 全身正面站姿，穿好看的衣服站在简约背景里"
    res = PromptCompiler.lint_and_score(bad, model="scail2_v3", target_framing="three_quarter")
    codes = {i["code"] for i in res["issues"]}
    assert res["passed"] is False
    assert "ai_slop_words" in codes
    assert "vague_terms" in codes
    assert "framing_conflict" in codes
    assert "8k" not in res["sanitized_prompt"].lower()
    assert "masterpiece" not in res["sanitized_prompt"].lower()


def test_lint_catches_missing_multi_image_slots():
    bad_comp = "把人物放到这个真实卧室背景里，自然窗光，七分中景小腿上半部分入镜，iPhone原相机实拍毛孔清晰"
    res = PromptCompiler.lint_and_score(bad_comp, model="qwen21_headswap_scene", target_framing="three_quarter", num_images=3)
    codes = {i["code"] for i in res["issues"]}
    assert res["passed"] is False
    assert "missing_image_slots" in codes
    assert "too_brief_for_multimg" in codes


def test_lint_blocks_short_lazy_multimg_prompt():
    short_p = "Take face from Image 1, outfit from Image 2, place in Image 3, natural look, three-quarter shot."
    res = PromptCompiler.lint_and_score(short_p, model="qwen21_headswap_scene", target_framing="three_quarter", num_images=3)
    codes = {i["code"] for i in res["issues"]}
    assert res["passed"] is False
    assert "too_brief_for_multimg" in codes


def test_selective_user_memory_store(tmp_path: Path):
    mem = UserMemoryStore(tmp_path / "user_mem.json")
    recalled = mem.recall()
    assert recalled["total"] >= 5

    # Reject ephemeral noise and low-importance chatter
    rej1 = mem.remember("https://item.taobao.com/item.htm?id=123", importance=5)
    assert rej1["stored"] is False
    rej2 = mem.remember("今天随便试试这个颜色", importance=2)
    assert rej2["stored"] is False

    # Store durable rule & reinforce on repeated emphasis
    r1 = mem.remember("人物皮肤必须保留真实毛孔与自然暖调，严禁冷白皮塑料感", category="style", importance=4)
    assert r1["stored"] is True and r1["action"] == "created"
    r2 = mem.remember("人物皮肤必须保留真实毛孔与自然暖调，严禁冷白皮塑料感", category="style", importance=5)
    assert r2["stored"] is True and r2["action"] == "reinforced"
    assert r2["item"]["mentions"] == 2 and r2["item"]["importance"] == 5

    # Forget works cleanly
    f = mem.forget(memory_id=r1["item"]["id"])
    assert f["removed"] == 1


def test_golden_prompt_learning_boosted_in_search(tmp_path: Path):
    golden_file = tmp_path / "golden.jsonl"
    record_golden_prompt(
        title="真实木门框七分换头融合",
        prompt="Seamless composite using Image 1 face, Image 2 ribbed knit top and denim skirt, Image 3 wooden doorway with warm daylight.",
        model="qwen21_headswap_scene",
        framing="three_quarter",
        tags=["doorway", "headswap"],
        path=golden_file,
    )
    hits = search_prompts(query="doorway headswap", model="qwen21_headswap_scene", golden_path=golden_file)
    assert len(hits) >= 1
    assert hits[0]["source"] == "golden_learned"


def test_hailuo_knowledge_is_available_with_an_existing_index(tmp_path: Path):
    index = tmp_path / "index.json"
    index.write_text(json.dumps({
        "entries": [{"id": "curated_mirror_phone_selfie", "model": "hailuo_i2v", "prompt": "image0: legacy"}],
    }), encoding="utf-8")
    hits = search_prompts("ootd", "hailuo_i2v", index_dir=tmp_path)
    assert len(hits) == 1
    assert "沿用首帧" in hits[0]["prompt"]
    assert search_prompts("手势", "hailuo_t2v", index_dir=tmp_path)[0]["source"] == "curated_moflow"

