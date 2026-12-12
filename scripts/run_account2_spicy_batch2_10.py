"""Account #2 (Explicitly Labeled AI) — Batch #2: 10 Viral Influencer Skirt/Dress/Lingerie Dances.

Pipeline per item (#11..#20, fully resumable):
  Step 1: Image generation via RunningHub 2065651452301078528
          - lora1 (node 92, breast_curtain.safetensors) = 2.0
          - lora2 (node 93, adazbsr_v2_0075.safetensors) = 2.0
          - lora3 (node 94, Z-Breast-Slider.safetensors) = 1.0
          - 10 distinct 20yo East Asian adult women (4 Chinese, 3 Japanese, 3 Korean)
          - Explicit hourglass & voluptuous bust descriptors ("丰满巨乳、细腰翘臀、沙漏曲线")
          - 100% viral Douyin/Xiaohongshu dresses, mini skirts & lingerie-style outfits (ZERO pants!)
          - Clean minimalist indoor backgrounds to prevent dance motion-transfer artifacts
  Step 2: Fast front-facing dance motion transfer via RunningHub 2076665141367066626 (SCAIL2-V3 Fast Mode)
          - Full original duration of each reference dance video, 576x1024, 24fps, bounce=0.65
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.memory_store import MemoryStore
from backend.workflow_runner import WorkflowRunner

SPICY_DIR = ROOT / "data" / "library" / "dances" / "spicy_passed"
FRESH_DIR = ROOT / "data" / "library" / "dances" / "spicy_fresh_15"
OUT_DIR = ROOT / "data" / "outputs" / "ai_account2_spicy_batch2_10"

SLATE: list[dict[str, Any]] = [
    {
        "id": 11,
        "slug": "11_cn_modern_qipao_heisi",
        "origin": "中国",
        "style": "网红新中式高开叉真丝改良旗袍短裙+油亮黑丝",
        "ref_video": FRESH_DIR / "01_BV1QjDLBsEXu_⁺✞ʚ感觉已经升天了ɞ✟₊.mp4",
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁绝美中国新中式网红美女，清冷精致古典鹅蛋脸，乌黑低盘发插素雅木簪配颊边微卷碎发，清冷红唇淡妆，"
            "丰满巨乳、细腰翘臀的极致沙漏曲线，身穿2026抖音爆火淡青色暗纹刺绣修身短款高开叉新中式真丝改良旗袍连衣裙，搭配高腰油亮透肉黑丝，"
            "背景为极简浅米白素雅纯色室内墙面（无杂物绝不穿帮），柔和自然窗光，正面看着镜头自信妩媚微笑。"
        ),
    },
    {
        "id": 12,
        "slug": "12_kr_offshoulder_knit_dress_heisi",
        "origin": "韩国",
        "style": "爆火纯欲一字肩露锁骨紧身针织包臀短裙+高腰黑丝",
        "ref_video": FRESH_DIR / "02_BV1aqjE6mEvb_“斑斓巨蟒”.mp4",
        "framing": "中景腰臀以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值韩国纯欲网红美女，柔美饱满心形脸与水汪汪桃花眼，焦糖棕色大波浪长卷发，韩系清透水光蜜桃淡妆，"
            "丰满巨乳、腰细腿长的火辣身材曲线，身穿小红书爆款奶杏色一字肩露锁骨超修身坑条针织包臀短裙，搭配超薄高腰透肉黑丝，"
            "背景为极简柔和浅米灰纯色现代卧室墙面（背景干净防穿帮），温暖自然室内柔光，正面看着镜头甜辣浅笑。"
        ),
    },
    {
        "id": 13,
        "slug": "13_jp_french_corset_dress_baisi",
        "origin": "日本",
        "style": "网红法式复古鱼骨束腰抹胸短裙+蕾丝高腰白丝",
        "ref_video": FRESH_DIR / "03_BV1zjyxzYEEv_小妈の暴力炸金～.mp4",
        "framing": "中景大腿以上七分正面站姿，平视机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值日本甜美纯欲网红美女，圆润小巧甜美脸庞配灵动杏眼，黑茶色俏皮双丸子头配自然碎发，日系微醺粉嫩淡妆，"
            "丰满巨乳、极致收腰的沙漏身材曲线，身穿网红爆款奶白与黑色拼接法式复古鱼骨束腰抹胸修身蓬蓬短裙，搭配蕾丝花边高腰透肉白丝，"
            "背景为极简纯白色干净摄影室墙面（无杂物防穿帮），均匀柔和自然柔光，正面看着镜头俏皮甜笑。"
        ),
    },
    {
        "id": 14,
        "slug": "14_cn_pearl_halter_satin_dress_heisi",
        "origin": "中国",
        "style": "抖音爆火极简缎面挂脖包臀短裙+油亮黑丝",
        "ref_video": FRESH_DIR / "04_BV16yykzEEj9_Jhh摇真的好爽….mp4",
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值中国氛围感网红美女，立体明艳小V鹅蛋脸，柔顺中分黑长直发垂落双肩，精致清纯淡妆配水光唇釉，"
            "丰满巨乳、迷人直角肩与腰臀比突出的傲人身材，身穿抖音爆火珍珠白色极简修身真丝缎面挂脖包臀短连衣裙，搭配油亮超薄高腰黑丝，"
            "背景为极简暖灰色哑光纯色高级墙面（干净不穿帮），柔和侧逆自然光，正面看着镜头温柔迷人浅笑。"
        ),
    },
    {
        "id": 15,
        "slug": "15_kr_balletcore_velvet_tutu_baisi",
        "origin": "韩国",
        "style": "爆款黑天鹅芭蕾风丝绒抹胸纱裙+高腰透肉白丝",
        "ref_video": FRESH_DIR / "10_BV1nr1xzgE4k_jhh摇.mp4",
        "framing": "全身正面站姿，头顶到双脚完整入镜，平视略低机位",
        "prompt": (
            "一位20岁高颜值韩国芭蕾风甜酷网红美女，清透冷白皮精致小脸，黑长发扎高马尾系细黑丝带蝴蝶结，韩系清甜裸感淡妆，"
            "丰满巨乳、纤细腰肢与修长双腿，身穿2026爆火黑天鹅芭蕾风黑色修身丝绒抹胸束腰叠加层叠薄纱蓬蓬超短裙，搭配高腰纯白透肉白丝与芭蕾细带鞋，"
            "背景为极简浅灰白色纯色落地纱帘墙面（极简防穿帮），明亮自然柔和散射光，正面看着镜头甜美浅笑。"
        ),
    },
    {
        "id": 16,
        "slug": "16_jp_white_lace_slip_lingerie_baisi",
        "origin": "日本",
        "style": "纯欲天花板法式重工蕾丝微透吊带睡裙+过膝白丝",
        "ref_video": FRESH_DIR / "06_BV1cHW36wEHZ_不要.mp4",
        "framing": "中景腰臀以上近景正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值日本软萌纯欲网红美女，无辜感清纯幼态美颜，浅栗棕色蓬松微卷披肩长发配空气刘海，日系清透伪素颜淡妆，"
            "丰满巨乳、柔美匀称娇小身材曲线，身穿小红书爆火奶白色法式重工蕾丝花边修身细吊带内衣风微透短睡裙，搭配高腰蕾丝边过膝透肉白丝，"
            "背景为极简暖白阳光窗帘纯色卧室墙面（简洁防穿帮），柔和晨光漫射，正面看着镜头清甜浅笑。"
        ),
    },
    {
        "id": 17,
        "slug": "17_cn_red_velvet_slit_dress_heisi",
        "origin": "中国",
        "style": "网红港风正红丝绒深V开叉包臀短裙+超薄黑丝",
        "ref_video": FRESH_DIR / "11_BV1RbdwBiEpq_仙子这是什么表情.mp4",
        "framing": "中景腰臀以上正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值中国港风明艳网红美女，大气明媚浓颜五官，蓬松复古黑色大波浪长卷发，港风质感红唇轻妆，"
            "丰满巨乳、凹凸有致的极佳身材曲线，身穿爆火复古正红色修身丝绒深V细吊带小开叉包臀短裙，搭配高腰超薄透肉黑丝，"
            "背景为极简暖米色纯色现代室内墙面（干净无杂物防穿帮），柔和暖调氛围光，正面看着镜头明艳迷人微笑。"
        ),
    },
    {
        "id": 18,
        "slug": "18_kr_lace_bow_corset_pleated_heisi",
        "origin": "韩国",
        "style": "网红镂空蝴蝶结蕾丝内衣胸衣+超短百褶裙+高腰黑丝",
        "ref_video": FRESH_DIR / "12_BV1uUT96REZH_不知道_身材很曼妙.mp4",
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值韩国甜辣御姐网红美女，冷艳微魅猫系电眼五官，深棕色侧分锁骨微卷发，韩系精致微辣猫眼妆，"
            "丰满巨乳、极致细腰翘臀的沙漏曲线，身穿抖音爆火黑色法式蕾丝蝴蝶结镂空修身内衣胸衣，下搭深灰格纹超短百褶裙与高腰透肉黑丝，"
            "背景为极简浅灰白纯色现代公寓墙面（无多余家具防穿帮），柔和均匀自然光，正面看着镜头妩媚浅笑。"
        ),
    },
    {
        "id": 19,
        "slug": "19_jp_champagne_sparkle_bodycon_heisi",
        "origin": "日本",
        "style": "爆款香槟粉细闪水钻细吊带辣妹包臀短裙+高腰黑丝",
        "ref_video": SPICY_DIR / "01_BV1xsyfzTE7e_嘿嘿.mp4",
        "framing": "中景腰臀以上正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值日本甜御风网红美女，精致立体柔美鹅蛋脸，黑茶色侧披温柔微卷长发，日系清透水光亮眼妆容，"
            "丰满巨乳、玲珑有致的火辣身材曲线，身穿网红爆款香槟粉色细闪水钻细肩带超修身包臀辣妹短连衣裙，搭配超薄高腰透肉黑丝，"
            "背景为极简柔和暖灰纯色墙面（极简防穿帮），柔和漫射室内光线，正面看着镜头自信俏皮浅笑。"
        ),
    },
    {
        "id": 20,
        "slug": "20_cn_open_shirt_winelace_skirt_heisi",
        "origin": "中国",
        "style": "网红爆火微敞白衬衫+酒红蕾丝内衣+包臀短裙+高腰黑丝",
        "ref_video": SPICY_DIR / "16_BV1ots46NEPM_敷衍一下大家_算姐感嘛宝宝们#甜御_#shyel摇#改版手势舞.mp4",
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值中国纯欲辣妹网红美女，明媚清纯又带一丝慵懒感的鹅蛋脸，黑发用磨砂鲨鱼夹慵懒盘起配颊边微卷龙须碎发，清透水润淡妆，"
            "丰满巨乳、细腰长腿的完美曲线，身穿小红书爆火微敞薄款白色男友风衬衫自然滑落半肩，内搭酒红色法式蕾丝精致内衣，下搭高腰黑色包臀超短裙与高腰透肉黑丝，"
            "背景为极简干净浅白室内墙面（简洁绝不穿帮），柔和自然日光，正面看着镜头慵懒迷人微笑。"
        ),
    },
]


def get_video_duration_sec(path: Path) -> int:
    cap = cv2.VideoCapture(str(path))
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if fps > 0 and frames > 0:
            return max(5, int(math.ceil(frames / fps)))
        return 12
    finally:
        cap.release()


def build_2065_image_nodes(item: dict[str, Any]) -> list[dict[str, str]]:
    """2065651452301078528 with lora1=2.0, lora2=2.0, lora3=1.0."""
    full_prompt = (
        f"breast curtain,pelvic curtain,\n"
        f"{item['framing']}，标准偏广镜头，真实高清人像摄影质感，细腻真实皮肤肌理与自然发丝，无AI塑料感。"
        f"{item['prompt']}"
    )
    return [
        {"nodeId": "111", "fieldName": "value", "fieldValue": "false"},
        {"nodeId": "12", "fieldName": "text", "fieldValue": full_prompt},
        {"nodeId": "37", "fieldName": "width", "fieldValue": "1080"},
        {"nodeId": "37", "fieldName": "height", "fieldValue": "1920"},
        {"nodeId": "37", "fieldName": "batch_size", "fieldValue": "1"},
        {"nodeId": "92", "fieldName": "lora_name", "fieldValue": "breast_curtain.safetensors"},
        {"nodeId": "92", "fieldName": "strength_model", "fieldValue": "2.0"},
        {"nodeId": "93", "fieldName": "lora_name", "fieldValue": "adazbsr_v2_0075.safetensors"},
        {"nodeId": "93", "fieldName": "strength_model", "fieldValue": "2.0"},
        {"nodeId": "94", "fieldName": "lora_name", "fieldValue": "Z-Breast-Slider.safetensors"},
        {"nodeId": "94", "fieldName": "strength_model", "fieldValue": "1.0"},
    ]


def build_scail2_fast_nodes(video_url: str, image_url: str, seconds: int, bounce: float = 0.65) -> list[dict[str, str]]:
    """2076665141367066626 (SCAIL2-V3) Fast Motion Transfer Mode at full original video duration."""
    return [
        {"nodeId": "33", "fieldName": "video", "fieldValue": video_url},
        {"nodeId": "30", "fieldName": "image", "fieldValue": image_url},
        {"nodeId": "431", "fieldName": "value", "fieldValue": "false"},
        {"nodeId": "443", "fieldName": "prompt", "fieldValue": "女人"},
        {"nodeId": "320", "fieldName": "value", "fieldValue": "1"},
        {"nodeId": "451", "fieldName": "value", "fieldValue": str(bounce)},
        {"nodeId": "427", "fieldName": "value", "fieldValue": "576"},
        {"nodeId": "428", "fieldName": "value", "fieldValue": "1024"},
        {"nodeId": "430", "fieldName": "value", "fieldValue": str(int(seconds))},
        {"nodeId": "429", "fieldName": "value", "fieldValue": "24"},
        {"nodeId": "441", "fieldName": "value", "fieldValue": "false"},
        {"nodeId": "446", "fieldName": "value", "fieldValue": "false"},
    ]


def main() -> None:
    p = argparse.ArgumentParser(description="Account #2 Batch #2 — 10 Viral Skirt/Dress/Lingerie Dances (Full Duration)")
    p.add_argument("--only", type=int, nargs="*", default=None)
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    selected = [x for x in SLATE if (not args.only or x["id"] in args.only)]
    for item in selected:
        if not item["ref_video"].is_file():
            sys.exit(f"Missing ref_video for #{item['id']}: {item['ref_video']}")
        item["full_seconds"] = get_video_duration_sec(item["ref_video"])
        nodes = build_2065_image_nodes(item)
        assert any(n["nodeId"] == "92" and n["fieldName"] == "strength_model" and n["fieldValue"] == "2.0" for n in nodes)
        assert any(n["nodeId"] == "93" and n["fieldName"] == "strength_model" and n["fieldValue"] == "2.0" for n in nodes)
        assert any(n["nodeId"] == "94" and n["fieldName"] == "strength_model" and n["fieldValue"] == "1.0" for n in nodes)
        assert "裤" not in item["prompt"], f"Pants detected in #{item['id']}"

    if args.dry_run:
        durs = {x["id"]: x["full_seconds"] for x in selected}
        print(f"[DRY-RUN OK] {len(selected)}/10 Batch #2 verified (0 pants, lora1=2/lora2=2/lora3=1, full durations={durs}).", flush=True)
        return

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    log_file = OUT_DIR / "run.log"
    summary_path = OUT_DIR / "batch_summary.json"

    def log(msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        with log_file.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    runner = WorkflowRunner()
    mem = MemoryStore()
    existing = json.loads(summary_path.read_text(encoding="utf-8")).get("items", []) if summary_path.is_file() else []
    by_id = {x["id"]: x for x in existing}

    log(f"=== 启动 2 号 AI 账号第二批 10 条（爆火网红裙装/内衣+丰满曲线，原时长全长） -> {OUT_DIR} ===")
    with httpx.Client(timeout=180, trust_env=False) as client:
        for item in selected:
            item_dir = OUT_DIR / item["slug"]
            item_dir.mkdir(parents=True, exist_ok=True)
            img_path = item_dir / "01_char.png"
            vid_path = item_dir / "final_dance.mp4"

            if not args.force and vid_path.is_file() and vid_path.stat().st_size > 100_000 and item["id"] in by_id:
                log(f"[SKIP #{item['id']:02d}] 已存在成品: {vid_path.name}")
                continue

            full_sec = int(item["full_seconds"])
            log(f"\n--- [#{item['id']:02d}/20] [{item['origin']}] {item['style']} | 舞: {item['ref_video'].name} ({full_sec}s 原时长) ---")
            item_pts = 0.0
            t1, t2 = "", ""
            try:
                if not args.force and img_path.is_file() and img_path.stat().st_size > 50_000:
                    log(f"  [Step 1] 复用已有生图: {img_path.name}")
                else:
                    t1 = runner.submit(client, "2065651452301078528", build_2065_image_nodes(item), instance_type="default")
                    log(f"  [Step 1] 2065651452301078528 提交 taskId={t1}")
                    r1 = runner.poll_and_download(client, t1, img_path)
                    p1 = float(r1.get("charged_points") or 0)
                    item_pts += p1
                    log(f"  [Step 1] 生图完成: {img_path.name} ({p1:.2f} pts)")

                img_url = runner.upload(client, img_path)
                vid_url = runner.upload(client, item["ref_video"])
                for attempt in range(1, 3):
                    try:
                        t2 = runner.submit(
                            client,
                            "2076665141367066626",
                            build_scail2_fast_nodes(vid_url, img_url, seconds=full_sec, bounce=0.65),
                            instance_type="default",
                        )
                        log(f"  [Step 2 try {attempt}] SCAIL2-V3 极速动作迁移({full_sec}s 原时长)提交 taskId={t2}")
                        r2 = runner.poll_and_download(client, t2, vid_path)
                        p2 = float(r2.get("charged_points") or 0)
                        item_pts += p2
                        log(f"  [Step 2] 舞蹈成片完成: {vid_path} ({p2:.2f} pts)")
                        break
                    except Exception as err:
                        log(f"  [WARN try {attempt}] {err}")
                        if attempt == 2:
                            raise
                        time.sleep(5)

                mem.record_publish({
                    "route": "dance",
                    "topic": f"AI2号B2-{item['origin']}-{item['style']}",
                    "outfit_tag": item["slug"],
                    "scene_tag": "minimal_indoor",
                    "reference_video": str(item["ref_video"]),
                    "output_path": str(vid_path),
                    "charged_points": round(item_pts, 2),
                    "task_ids": [x for x in (t1, t2) if x],
                    "notes": "Account #2 Batch #2 viral skirts/dresses/lingerie 2065(2/2/1)+SCAIL2-V3 full dur",
                })
                by_id[item["id"]] = {
                    "id": item["id"],
                    "slug": item["slug"],
                    "origin": item["origin"],
                    "style": item["style"],
                    "status": "SUCCESS",
                    "image_path": str(img_path),
                    "video_path": str(vid_path),
                    "ref_video": str(item["ref_video"]),
                    "full_seconds": full_sec,
                    "task_ids": {"image": t1, "dance": t2},
                    "total_points": round(item_pts, 2),
                }
            except Exception as exc:
                log(f"  [FAIL #{item['id']:02d}] {exc}")
                by_id[item["id"]] = {
                    "id": item["id"],
                    "slug": item["slug"],
                    "status": "FAILED",
                    "error": str(exc),
                    "total_points": round(item_pts, 2),
                }

            ordered = [by_id[k] for k in sorted(by_id)]
            ok_cnt = sum(1 for x in ordered if x.get("status") == "SUCCESS")
            tot_pts = round(sum(float(x.get("total_points") or 0) for x in ordered), 2)
            summary_path.write_text(
                json.dumps({"completed": ok_cnt, "total_target": len(SLATE), "total_points_used": tot_pts, "items": ordered}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    log(f"\n=== ACCOUNT #2 BATCH #2 FINISHED: {ok_cnt}/{len(SLATE)} 成功，总消耗 {tot_pts:.2f} pts ===")


if __name__ == "__main__":
    main()
