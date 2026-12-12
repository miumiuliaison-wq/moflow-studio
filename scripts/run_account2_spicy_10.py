"""Account #2 (Explicitly Labeled AI) — 10-Video Glamorous/Sexy Dance Batch.

Pipeline per item (01..10, fully resumable):
  Step 1: Image generation via RunningHub 2065651452301078528
          - lora1 (node 92, breast_curtain.safetensors) = 2.0
          - lora2 (node 93, adazbsr_v2_0075.safetensors) = 2.0
          - lora3 (node 94, Z-Breast-Slider.safetensors) = 1.0
          - 10 distinct 20yo East Asian adult women (4 Chinese, 3 Japanese, 3 Korean)
          - Non-repeating glamorous lingerie / high-waist sheer black tights / white stockings outfits
          - Clean minimalist glitch-free indoor backgrounds & matched standing framing
  Step 2: Fast sexy front-facing dance motion transfer via RunningHub 2076665141367066626 (SCAIL2-V3 Fast Mode)
          - 431=false (Motion Transfer mode), 441=false (Fast mode), 451=0.60 (chest bounce), 576x1024, 24fps, 7-8s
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
OUT_DIR = ROOT / "data" / "outputs" / "ai_account2_spicy_10"

SLATE: list[dict[str, Any]] = [
    {
        "id": 1,
        "slug": "01_cn_black_lace_heisi",
        "origin": "中国",
        "style": "黑色法式蕾丝内衣+高腰黑丝+皮裙",
        "ref_video": SPICY_DIR / "02_BV1h2596rE8p_辣妹.mp4",
        "seconds": 8,
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值中国辣妹美女，精致明艳鹅蛋脸，大波浪黑色长卷发，清透淡妆配微润红唇，"
            "身穿黑色法式蕾丝修身内衣抹胸上衣、高腰黑色包臀超短皮裙与高腰透肉黑丝，"
            "背景为极简干净的暖白色现代卧室纯色墙面（无杂物、无镜子防穿帮），柔和自然室内光线，正面看着镜头迷人微笑。"
        ),
    },
    {
        "id": 2,
        "slug": "02_kr_cream_lace_baisi",
        "origin": "韩国",
        "style": "奶白法式蕾丝薄纱内衣+高腰白丝",
        "ref_video": SPICY_DIR / "03_BV1CKy5z6E2h_经典大摆锤.mp4",
        "seconds": 8,
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值韩国甜辣美女，柔美鹅蛋脸与精致五官，浅棕色微卷长发，韩系清透水光淡妆，"
            "身穿奶白色法式精致蕾丝花边修身内衣吊带、白色超短荷叶边短裤与高腰透肉白丝，"
            "背景为极简浅米色纯色窗帘与干净墙面（背景简洁防穿帮），柔和自然窗光，正面看着镜头甜美浅笑。"
        ),
    },
    {
        "id": 3,
        "slug": "03_jp_wine_satin_corset_heisi",
        "origin": "日本",
        "style": "酒红缎面蕾丝胸衣+高腰黑丝+短裙",
        "ref_video": SPICY_DIR / "04_BV1wFyYztEQL_酣醉-抹绿~【六夏未晚】.mp4",
        "seconds": 8,
        "framing": "中景腰臀以上正面站姿，平视机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值日本妩媚甜美美女，圆润柔美杏眼长相，黑茶色微卷披肩长发配轻薄空气刘海，日系清淡蜜桃妆，"
            "身穿酒红色真丝缎面蕾丝边修身内衣束腰上衣、黑色超短百褶裙与高腰透肉黑丝，"
            "背景为极简暖灰色纯色哑光墙面（背景干净无杂物），柔和暖白室内柔光，正面看着镜头温柔浅笑。"
        ),
    },
    {
        "id": 4,
        "slug": "04_cn_white_halter_lingerie_baisi",
        "origin": "中国",
        "style": "纯白镂空挂脖蕾丝内衣+透肉白丝",
        "ref_video": SPICY_DIR / "05_BV1TgWmzsEbb_白色连衣裙小个子__可爱甜妹__长腿女神__小性感.mp4",
        "seconds": 8,
        "framing": "中景大腿以上正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值中国纯欲甜妹美女，精致小巧瓜子脸，慵懒高丸子头配颊边微卷碎发，自然清纯伪素颜淡妆，"
            "身穿纯白色法式蕾丝镂空修身挂脖内衣短上衣、白色高腰超短裤与透肉高腰白丝，"
            "背景为极简浅木色与米白墙面的现代房间（背景干净防穿帮），明亮自然柔和散射光，正面看着镜头俏皮微笑。"
        ),
    },
    {
        "id": 5,
        "slug": "05_kr_black_mesh_bodysuit_heisi",
        "origin": "韩国",
        "style": "黑色透视网纱蕾丝连体衣+超薄高腰黑丝",
        "ref_video": SPICY_DIR / "08_BV1gfLR6jE4e_大胸美女跳舞.mp4",
        "seconds": 8,
        "framing": "全身正面站姿，头顶到双脚完整入镜，平视略低机位",
        "prompt": (
            "一位20岁高颜值韩国冷艳御姐美女，高级感精致立体五官，中分柔顺黑色长直发，韩系清透微醺淡妆，"
            "身穿黑色法式蕾丝网纱拼接修身内衣连体衣配高腰超薄透肉黑丝与黑色细跟高跟鞋，"
            "背景为极简纯浅灰色无缝影棚纯色墙面（无任何杂物绝不穿帮），均匀柔和摄影棚漫射光，正面看着镜头自信浅笑。"
        ),
    },
    {
        "id": 6,
        "slug": "06_jp_pink_silk_lingerie_baisi",
        "origin": "日本",
        "style": "樱花粉真丝蕾丝内衣+过膝白丝",
        "ref_video": SPICY_DIR / "09_BV17Rtt67E2B_一分裤热舞.mp4",
        "seconds": 7,
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值日本软萌纯欲美女，精致甜美小圆脸与灵动大眼，自然黑色低扎双马尾配轻薄刘海，日系粉嫩清淡妆容，"
            "身穿樱花粉色真丝蕾丝边修身内衣吊带、白色超短热裤与高腰蕾丝边透肉白丝，"
            "背景为极简纯白色干净卧室墙面（背景简单不穿帮），柔和明亮自然光，正面看着镜头甜美浅笑。"
        ),
    },
    {
        "id": 7,
        "slug": "07_cn_black_cardigan_bralette_heisi",
        "origin": "中国",
        "style": "黑色蕾丝内衣+半敞短开衫+高腰黑丝",
        "ref_video": SPICY_DIR / "12_BV1HTyZzfERQ_手势舞又来了.mp4",
        "seconds": 8,
        "framing": "中景大腿以上七分正面站姿，平视机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值中国港风明艳美女，大气明媚五官，蓬松侧分黑茶色大波浪卷发，轻复古气质淡妆，"
            "身穿黑色精致法式蕾丝内衣抹胸外搭半敞短款黑色薄针织开衫、高腰黑色迷你短裙与高腰透肉黑丝，"
            "背景为极简暖米色纯色公寓墙面（无复杂家具防穿帮），柔和暖白氛围光，正面看着镜头明媚微笑。"
        ),
    },
    {
        "id": 8,
        "slug": "08_kr_champagne_silk_lingerie_heisi",
        "origin": "韩国",
        "style": "香槟金真丝蕾丝内衣套装+透肉黑丝",
        "ref_video": SPICY_DIR / "15_BV1EcxX6CETe_狐媚子来咯.mp4",
        "seconds": 8,
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值韩国妩媚气质美女，清冷微魅猫系五官，深棕色大波浪披肩长发，精致韩系气质妆容，"
            "身穿香槟金色修身真丝蕾丝边内衣吊带套装与超薄高腰透肉黑丝，"
            "背景为极简现代灰白色哑光墙面（简洁干净不穿帮），柔和室内漫射自然光，正面看着镜头浅笑迷人。"
        ),
    },
    {
        "id": 9,
        "slug": "09_jp_mistblue_lace_lingerie_baisi",
        "origin": "日本",
        "style": "雾霾蓝法式蕾丝内衣+高腰纯白透肉白丝",
        "ref_video": SPICY_DIR / "17_BV15tuj6hE9H_就像Love去掉一半变loli.mp4",
        "seconds": 8,
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值日本清纯纯欲美女，精致温柔鹅蛋脸，浅栗色半扎公主头微卷长发，日系清透淡妆，"
            "身穿雾霾蓝色法式蕾丝修身内衣吊带上衣、浅蓝迷你短裙与高腰纯白透肉白丝，"
            "背景为极简浅米白柔和纯色墙面（无杂物防穿帮），柔和均匀自然窗光，正面看着镜头温柔甜笑。"
        ),
    },
    {
        "id": 10,
        "slug": "10_cn_sheer_jk_black_lingerie_heisi",
        "origin": "中国",
        "style": "微透白衬衫内搭黑蕾丝内衣+JK短裙+高腰黑丝",
        "ref_video": SPICY_DIR / "19_BV14Po6BwEjR_范夫人～JK_EP1.mp4",
        "seconds": 8,
        "framing": "中景大腿以上七分正面站姿，平视略低机位，头顶留白自然",
        "prompt": (
            "一位20岁高颜值中国纯欲甜辣美女，清秀明艳鹅蛋脸，元气高马尾黑长发配微卷碎发，清透水润淡妆，"
            "身穿修身微透白色学院短衬衫微敞领口内搭黑色蕾丝内衣、藏青超短JK百褶裙与高腰透肉黑丝，"
            "背景为极简干净浅白色现代室内墙面（简洁不穿帮），自然明亮漫射光线，正面看着镜头灵动浅笑。"
        ),
    },
]


def build_2065_image_nodes(item: dict[str, Any]) -> list[dict[str, str]]:
    """2065651452301078528 with user-requested LoRA weights: lora1=2.0, lora2=2.0, lora3=1.0."""
    full_prompt = (
        f"breast curtain,pelvic curtain,\n"
        f"{item['framing']}，标准偏广镜头，真实高清人像摄影质感，细腻真实肤质与自然发丝，身材丰满火辣匀称、腰细腿长曲线突出。"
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


def get_video_duration_sec(path: Path) -> int:
    """Return full duration of the reference video in whole seconds (ceil, min 5s)."""
    cap = cv2.VideoCapture(str(path))
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if fps > 0 and frames > 0:
            return max(5, int(math.ceil(frames / fps)))
        return 10
    finally:
        cap.release()


def build_scail2_fast_nodes(video_url: str, image_url: str, seconds: int = 8, bounce: float = 0.60) -> list[dict[str, str]]:
    """2076665141367066626 (SCAIL2-V3) Fast Motion Transfer Mode (431=false, 441=false, 576x1024, 24fps)."""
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
    p = argparse.ArgumentParser(description="Account #2 10-Video Sexy Dance Batch (2065651452301078528 + SCAIL2-V3 Fast)")
    p.add_argument("--only", type=int, nargs="*", default=None)
    p.add_argument("--force", action="store_true", help="重新生成已存在的条目")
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

    if args.dry_run:
        durs = {x["id"]: x["full_seconds"] for x in selected}
        print(f"[DRY-RUN OK] {len(selected)}/10 verified (lora1=2/lora2=2/lora3=1, full durations={durs}).", flush=True)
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

    log(f"=== 启动 2 号 AI 账号 10 条性感热舞批量生产 (2065651452301078528[2/2/1] -> 2076665141367066626 SCAIL2-V3极速) -> {OUT_DIR} ===")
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
            log(f"\n--- [#{item['id']:02d}/10] [{item['origin']}] {item['style']} | 舞: {item['ref_video'].name} ({full_sec}s 原时长) ---")
            item_pts = 0.0
            t1, t2 = "", ""
            try:
                # Step 1: Generate 20yo distinct East Asian glamour image (lora1=2, lora2=2, lora3=1)
                if img_path.is_file() and img_path.stat().st_size > 50_000:
                    log(f"  [Step 1] 复用已有生图: {img_path.name}")
                else:
                    t1 = runner.submit(client, "2065651452301078528", build_2065_image_nodes(item), instance_type="default")
                    log(f"  [Step 1] 2065651452301078528 提交 taskId={t1}")
                    r1 = runner.poll_and_download(client, t1, img_path)
                    p1 = float(r1.get("charged_points") or 0)
                    item_pts += p1
                    log(f"  [Step 1] 生图完成: {img_path.name} ({p1:.2f} pts)")

                # Step 2: Fast sexy front-facing motion transfer (SCAIL2-V3 Fast Mode)
                img_url = runner.upload(client, img_path)
                vid_url = runner.upload(client, item["ref_video"])
                for attempt in range(1, 3):
                    try:
                        t2 = runner.submit(
                            client,
                            "2076665141367066626",
                            build_scail2_fast_nodes(vid_url, img_url, seconds=full_sec, bounce=0.60),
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
                    "topic": f"AI2号-{item['origin']}-{item['style']}",
                    "outfit_tag": item["slug"],
                    "scene_tag": "minimal_indoor",
                    "reference_video": str(item["ref_video"]),
                    "output_path": str(vid_path),
                    "charged_points": round(item_pts, 2),
                    "task_ids": [x for x in (t1, t2) if x],
                    "notes": "Account #2 AI-labeled 2065651452301078528(2/2/1) + SCAIL2-V3 fast",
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

    log(f"\n=== ACCOUNT #2 BATCH FINISHED: {ok_cnt}/{len(SLATE)} 成功，总消耗 {tot_pts:.2f} pts ===")


if __name__ == "__main__":
    main()
