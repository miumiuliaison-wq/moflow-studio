"""Account #2 (Explicitly Labeled AI) — Batch #3 (#21..#30): 10 Diverse Viral Influencer OOTD Dances.

Pipeline per item (#21..#30, fully resumable):
  Step 1: Image generation via RunningHub 2065651452301078528
          - lora1 (node 92, breast_curtain.safetensors) = 2.0
          - lora2 (node 93, adazbsr_v2_0075.safetensors) = 2.0
          - lora3 (node 94, Z-Breast-Slider.safetensors) = 1.0
          - 10 distinct 20yo East Asian adult women (4 Chinese, 3 Japanese, 3 Korean)
          - Diverse 2026 viral Douyin/Xiaohongshu influencer fashion OOTD outfits (NOT just lingerie — Chanel-style tweed,
            Maillard leather jacket + pleated skirt, off-shoulder mohair + cake skirt, Y2K spicy, Korean blazer dress,
            college knit JK, French floral mini dress, sleek OL pencil skirt, winter shearling coat + mini dress, knit date dress)
          - Voluptuous hourglass curves ("丰满巨乳、细腰翘臀") + clean minimalist indoor backgrounds + 1:1 dance framing match
  Step 2: Fast front-facing dance motion transfer via RunningHub 2076665141367066626 (SCAIL2-V3 Fast Mode)
          - 10 brand-new visually verified dances from spicy_fresh_b3 at FULL original video duration, 576x1024, 24fps, bounce=0.65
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

B3_DIR = ROOT / "data" / "library" / "dances" / "spicy_fresh_b3"
OUT_DIR = ROOT / "data" / "outputs" / "ai_account2_spicy_batch3_10"

SLATE: list[dict[str, Any]] = [
    {
        "id": 21,
        "slug": "21_cn_tweed_chanel_ootd_heisi",
        "origin": "中国",
        "style": "网红小香风名媛粗花呢短外套+露锁骨针织+包臀短裙+黑丝",
        "ref_video": B3_DIR / "01_BV1iHyUztEjK_嘉桐摇.mp4",
        "framing": "全身正面站姿，头顶到双脚完整入镜，平视略低机位",
        "prompt": (
            "一位20岁高颜值中国千金名媛风网红美女，精致立体小鹅蛋脸，黑茶色蓬松侧分大波浪长卷发，清透高级淡妆配豆沙红唇，"
            "丰满巨乳、细腰长腿的傲人沙漏身材，身穿2026小红书爆火奶白色镶黑边金扣小香风粗花呢短外套，内搭修身露锁骨黑色紧身针织上衣，"
            "下搭高腰粗花呢包臀超短裙、油亮超薄高腰黑丝与黑色细跟短靴，"
            "背景为极简浅米白色高级现代公寓纯色墙面（简洁干净绝不穿帮），柔和自然日光，正面看着镜头自信甜美微笑。"
        ),
    },
    {
        "id": 22,
        "slug": "22_kr_maillard_leather_pleated_heisi",
        "origin": "韩国",
        "style": "美拉德焦糖短款皮夹克+奶白修身挂脖+格纹百褶短裙+黑丝",
        "ref_video": B3_DIR / "02_BV1f817zyE3V_鹤麦摇来啦！.mp4",
        "framing": "中景腰臀以上正面站姿，平视机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值韩国甜酷辣妹网红美女，精致水润桃花眼与饱满鹅蛋脸，栗棕色微卷锁骨中长发配空气刘海，韩系清透蜜桃微辣淡妆，"
            "丰满巨乳、腰细曲线极佳的火辣身材，身穿2026抖音爆火美拉德穿搭：复古焦糖棕色短款修身机车皮夹克敞开穿，内搭奶白色紧身挂脖针织短上衣，"
            "下搭高腰深咖色格纹百褶短裙与超薄透肉黑丝，"
            "背景为极简暖灰色哑光现代室内纯色墙面（无杂物防穿帮），柔和自然室内侧光，正面看着镜头俏皮甜辣浅笑。"
        ),
    },
    {
        "id": 23,
        "slug": "23_jp_mohair_offshoulder_cakeskirt_baisi",
        "origin": "日本",
        "style": "纯欲柔雾粉露肩马海毛毛衣+奶白蛋糕蓬蓬短裙+透肉白丝",
        "ref_video": B3_DIR / "03_BV1ruyUziE69_拿不下你_心好痛.mp4",
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值日本软萌纯欲网红美女，甜美圆润邻家鹅蛋脸配灵动杏眼，浅棕柔顺低扎双马尾配颊边微卷碎发，日系粉嫩水光淡妆，"
            "丰满巨乳、娇小匀称的傲人曲线，身穿小红书爆款柔雾粉色宽松马海毛针织毛衣（自然微露一侧精致锁骨与香肩），"
            "下搭奶白色层叠荷叶边蛋糕蓬蓬超短裙与高腰透肉白丝，"
            "背景为极简暖白色窗帘纯色卧室墙面（背景干净防穿帮），柔和均匀窗光，正面看着镜头温柔甜美浅笑。"
        ),
    },
    {
        "id": 24,
        "slug": "24_cn_y2k_asymmetric_leather_skirt_heisi",
        "origin": "中国",
        "style": "Y2K甜酷黑色斜肩镂空紧身上衣+金属腰链百褶皮裙+黑丝",
        "ref_video": B3_DIR / "04_BV1UD17zcEPw_这手势舞有劲.mp4",
        "framing": "全身正面站姿，头顶到双脚完整入镜，平视略低机位",
        "prompt": (
            "一位20岁高颜值中国甜酷Y2K辣妹网红美女，冷艳明媚猫系五官，高挑飒爽高马尾黑长直发配轻薄碎发，精致微辣猫眼淡妆，"
            "丰满巨乳、蜂腰翘臀与笔直大长腿，身穿抖音爆火Y2K甜酷风黑色修身斜肩微镂空长袖紧身上衣，下搭带细银色金属腰链的高腰黑色百褶迷你皮裙、"
            "高腰超薄透肉黑丝与辣妹厚底小皮鞋，"
            "背景为极简纯浅灰色现代摄影棚无缝墙面（无杂物绝不穿帮），干净柔和漫射光，正面看着镜头自信酷飒浅笑。"
        ),
    },
    {
        "id": 25,
        "slug": "25_kr_chaebol_blazer_mini_dress_heisi",
        "origin": "韩国",
        "style": "韩系财阀千金深藏青金扣收腰西装连衣短裙+超薄黑丝",
        "ref_video": B3_DIR / "05_BV1KJ1JzcEPz_全网最晚穿薄荷绿之人.mp4",
        "framing": "全身正面站姿，头顶到双脚完整入镜，平视略低机位",
        "prompt": (
            "一位20岁高颜值韩国财阀千金气质网红美女，清冷立体高级感鹅蛋脸，中分顺滑深茶色波浪长发，韩系精致清冷淡妆，"
            "丰满巨乳、极致收腰的沙漏曲线与修长美腿，身穿2026爆火韩系老钱风深海军蓝双排金扣修身V领收腰包臀西装连衣短裙，"
            "搭配高腰油亮超薄黑丝与黑色尖头细跟高跟鞋，"
            "背景为极简米灰色纯色现代轻奢墙面（极简防穿帮），均匀自然柔光，正面看着镜头优雅迷人微笑。"
        ),
    },
    {
        "id": 26,
        "slug": "26_jp_college_knit_jk_pleated_heisi",
        "origin": "日本",
        "style": "纯欲学院风灰白边针织开衫+白T+酒红格JK百褶裙+黑丝",
        "ref_video": B3_DIR / "08_BV1xUQuBAE5u_我没耍帅_有些东西是天生的.mp4",
        "framing": "中景腰臀以上正面站姿，平视机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值日本清纯元气网红美女，清甜可爱初恋感鹅蛋脸，乌黑柔顺半扎公主头配奶白小蝴蝶结发夹与自然碎发，日系清透伪素颜淡妆，"
            "丰满巨乳、腰细匀称的纯欲身材，身穿爆火学院风叠穿：浅灰色白边V领短款针织开衫内搭贴身白色短款T恤，"
            "下搭酒红深灰格子高腰JK百褶短裙与透肉黑丝，"
            "背景为极简明亮浅白色室内墙面（简洁干净防穿帮），自然柔和散射日光，正面看着镜头元气甜笑。"
        ),
    },
    {
        "id": 27,
        "slug": "27_cn_french_floral_squareneck_baisi",
        "origin": "中国",
        "style": "法式南法奶底碎花方领泡泡袖抽绳收腰短连衣裙+透肉白丝",
        "ref_video": B3_DIR / "13_BV1Pbsv6qE2V_御姐我喜欢.mp4",
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值中国初恋氛围感网红美女，明媚柔和鹅蛋脸与清澈大眼，蓬松自然黑茶色大波浪长发，清透水润蜜桃淡妆，"
            "丰满巨乳、细腰翘臀的极佳曲线，身穿小红书爆火法式南法奶白色底碎玫瑰花方领露锁骨泡泡袖胸前抽绳收腰修身A字短连衣裙，"
            "搭配高腰纯白透肉白丝，"
            "背景为极简浅奶油色柔和窗光室内纯色墙面（背景干净绝不穿帮），温暖自然日光，正面看着镜头明媚甜笑。"
        ),
    },
    {
        "id": 28,
        "slug": "28_kr_sleek_ol_chiffon_pencil_heisi",
        "origin": "韩国",
        "style": "韩系冷艳职场纯欲白色丝质V领衬衫+黑色高腰开叉包臀裙+油亮黑丝",
        "ref_video": B3_DIR / "14_BV1ecyizWEDd_不是一见钟情_而是第一次见面穿了黑丝包臀裙.mp4",
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值韩国轻熟御姐网红美女，精致冷艳鹅蛋脸，乌黑长发慵懒低丸子头配两缕自然微卷龙须碎发，韩系清透气质淡妆配正红微雾唇，"
            "丰满巨乳、惊艳腰臀比的傲人沙漏曲线，身穿抖音爆火职场纯欲OL穿搭：修身垂坠白色真丝V领长袖衬衫扎进高腰黑色包臀小开叉一步超短裙，"
            "搭配高腰油亮超薄透肉黑丝，"
            "背景为极简浅灰白色干净现代办公室纯色墙面（无杂物防穿帮），柔和明亮室内自然光，正面看着镜头妩媚优雅微笑。"
        ),
    },
    {
        "id": 29,
        "slug": "29_jp_winter_shearling_blackdress_heisi",
        "origin": "日本",
        "style": "冬日氛围白色羊羔毛短外套+黑色紧身抹胸针织短裙+黑丝",
        "ref_video": B3_DIR / "15_BV1QjxizBEJK_半身包臀裙可以吗.mp4",
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值日本甜辣冬日网红美女，娇俏圆润精致小脸，深棕色柔顺波浪披肩长发配轻薄空气刘海，日系微醺红晕淡妆，"
            "丰满巨乳、腰肢纤细的迷人曲线，身穿2026冬日爆火约会穿搭：奶白色毛绒羊羔毛短款小香风外套微敞，内搭黑色超修身抹胸针织包臀连衣短裙，"
            "搭配高腰透肉黑丝，"
            "背景为极简暖米色纯色温馨卧室墙面（背景简单不穿帮），柔和暖白自然光，正面看着镜头俏皮迷人微笑。"
        ),
    },
    {
        "id": 30,
        "slug": "30_cn_mistblue_knit_date_dress_baisi",
        "origin": "中国",
        "style": "网红约会斩男风雾霾蓝挂脖长袖针织假两件包臀短裙+透肉白丝",
        "ref_video": B3_DIR / "16_BV1cqKM6kERD_不一样的感觉～包臀裙.mp4",
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值中国纯欲斩男网红美女，温柔明艳鹅蛋脸，黑茶色柔顺长发用优雅珍珠抓夹半盘起配耳侧碎发，清透水润自然淡妆，"
            "丰满巨乳、细腰翘臀的极致身材曲线，身穿小红书爆火约会斩男风雾霾蓝色超修身露肩挂脖长袖针织假两件包臀连衣短裙，"
            "搭配高腰透肉白丝，"
            "背景为极简干净浅米白现代公寓纯色墙面（无多余家具防穿帮），柔和均匀自然散射光，正面看着镜头温柔妩媚浅笑。"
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
        f"{item['framing']}，标准偏广镜头，真实高清时尚人像摄影质感，细腻真实皮肤肌理与自然发丝，无AI塑料感。"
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
    p = argparse.ArgumentParser(description="Account #2 Batch #3 — 10 Diverse Viral Influencer OOTD Dances (Full Duration)")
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
        print(f"[DRY-RUN OK] {len(selected)}/10 Batch #3 verified (diverse OOTD, 0 pants, lora1=2/lora2=2/lora3=1, full durations={durs}).", flush=True)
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

    log(f"=== 启动 2 号 AI 账号第三批 10 条（多样化爆火网红穿搭 + 10条全新热舞，原时长全长） -> {OUT_DIR} ===")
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
            log(f"\n--- [#{item['id']:02d}/30] [{item['origin']}] {item['style']} | 舞: {item['ref_video'].name} ({full_sec}s 原时长) ---")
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
                    "topic": f"AI2号B3-{item['origin']}-{item['style']}",
                    "outfit_tag": item["slug"],
                    "scene_tag": "minimal_indoor",
                    "reference_video": str(item["ref_video"]),
                    "output_path": str(vid_path),
                    "charged_points": round(item_pts, 2),
                    "task_ids": [x for x in (t1, t2) if x],
                    "notes": "Account #2 Batch #3 diverse viral influencer OOTD 2065(2/2/1)+SCAIL2-V3 full dur",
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

    log(f"\n=== ACCOUNT #2 BATCH #3 FINISHED: {ok_cnt}/{len(SLATE)} 成功，总消耗 {tot_pts:.2f} pts ===")


if __name__ == "__main__":
    main()
