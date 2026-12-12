"""Account #2 (Explicitly Labeled AI) — Batch #4 (#31..#40): High-Impact Tops + High-Waist Opaque-Brief Pantyhose (No Outer Skirt/Pants) + 10 Bold Hip-Sway Dances.

Pipeline per item (#31..#40, fully resumable):
  Step 1: Image generation via RunningHub 2065651452301078528
          - lora1 (node 92, breast_curtain.safetensors) = 2.0
          - lora2 (node 93, adazbsr_v2_0075.safetensors) = 2.0
          - lora3 (node 94, Z-Breast-Slider.safetensors) = 1.2
          - 10 distinct 22-24yo East Asian adult women (4 Chinese, 3 Korean, 3 Japanese)
          - Diverse trendy upper-body tops + high-waisted opaque-brief glossy pantyhose with NO outer skirt/pants
          - High-contrast warm rim-light / clean luxury minimalist background + 1:1 framing match to reference dance
  Step 2: Fast front-facing dance motion transfer via RunningHub 2076665141367066626 (SCAIL2-V3 Fast Mode)
          - 10 brand-new visually verified high-energy hip-sway/body-wave dances at FULL original duration, 576x1024, 24fps, bounce=0.80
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

B4_DIR = ROOT / "data" / "library" / "dances" / "spicy_fresh_b4"
B3_DIR = ROOT / "data" / "library" / "dances" / "spicy_fresh_b3"
OUT_DIR = ROOT / "data" / "outputs" / "ai_account2_spicy_batch4_10"

SLATE: list[dict[str, Any]] = [
    {
        "id": 31,
        "slug": "31_cn_deepv_knit_glossy_heisi",
        "origin": "中国",
        "style": "黑色深V交叉系带短款修身针织上衣+高腰油亮黑丝（无外搭）",
        "ref_video": B4_DIR / "08_BV1f7yzzuE8j_热舞.mp4",
        "framing": "中景大腿中部以上正面站姿，人物饱满居中，平视略低机位",
        "prompt": (
            "一位22岁高颜值中国明艳御姐网红美女，精致立体鹅蛋脸与魅惑桃花眼，乌黑蓬松侧分大波浪长卷发，水润高级微辣妆容配浆果红唇，"
            "丰满巨乳、极致蜂腰翘臀的惊艳沙漏身材，上半身穿黑色深V交叉系带露锁骨超修身短款针织上衣（勾勒傲人曲线），"
            "下半身无任何裙子或外搭，仅穿高腰加档不透底防走光油亮黑色连裤丝袜（腰腹紧致收束、勾勒饱满腰臀与修长双腿线条），"
            "背景为极简柔和暖日落窗光浅灰现代公寓墙面（简洁干净绝不穿帮），暖调侧逆光勾勒发丝与高光，正面直视镜头自信妩媚微笑。"
        ),
    },
    {
        "id": 32,
        "slug": "32_kr_offshoulder_crop_milky_baisi",
        "origin": "韩国",
        "style": "奶白一字肩超短露腰紧身上衣+高腰奶白连裤丝袜（无外搭）",
        "ref_video": B4_DIR / "01_BV1xX14zDEQZ_扭胯.mp4",
        "framing": "中景大腿中部以上正面站姿，人物饱满居中，平视机位",
        "prompt": (
            "一位22岁高颜值韩国甜辣女团风网红美女，白皙饱满鹅蛋脸配灵动猫眼，栗棕色柔顺微卷长发配轻薄空气刘海，韩系清透蜜桃水光妆，"
            "丰满巨乳、细腰马甲线与翘臀曲线极佳，上半身穿奶白色一字肩露香肩与锁骨的超修身短款露腰长袖上衣，"
            "下半身无任何裙子或外搭，仅穿高腰加档不透底防走光柔雾奶白色连裤丝袜（高腰包腹提臀、展现极致纯欲腿部曲线），"
            "背景为极简高级暖米白色柔光摄影棚无缝墙面（干净无杂物防穿帮），柔和奶油色自然光，正面看着镜头俏皮魅惑浅笑。"
        ),
    },
    {
        "id": 33,
        "slug": "33_jp_pink_offshoulder_sheer_baisi",
        "origin": "日本",
        "style": "樱花粉斜肩软糯短款针织衫+高腰柔光白丝连裤袜（无外搭）",
        "ref_video": B4_DIR / "02_BV1LisJ62E5G_快摇.mp4",
        "framing": "中景大腿中部以上正面站姿，人物饱满居中，平视机位",
        "prompt": (
            "一位22岁高颜值日本纯欲软萌辣妹网红美女，甜美圆润精致小脸配水润杏眼，浅棕柔顺双马尾微卷长发配耳侧碎发，日系微醺粉嫩妆，"
            "丰满巨乳、纤细腰肢与傲人腰臀比，上半身穿樱花粉色软糯斜肩微露锁骨与香肩的短款修身针织毛衣，"
            "下半身无任何裙子或外搭，仅穿高腰加档不透底防走光丝滑奶白色连裤丝袜（紧致包裹腰臀与匀称大腿线条），"
            "背景为极简暖白落地纱帘柔和逆光卧室墙面（背景简单不穿帮），柔和梦幻窗光，正面直视镜头温柔纯欲微笑。"
        ),
    },
    {
        "id": 34,
        "slug": "34_cn_white_silk_blouse_heisi",
        "origin": "中国",
        "style": "白色解扣修身真丝短衬衫+高腰油亮黑丝（无外搭）",
        "ref_video": B4_DIR / "03_BV1B6sW68E7S_就这个感觉，大扔子带劲儿！.mp4",
        "framing": "中景大腿中部以上正面站姿，人物饱满居中，平视机位",
        "prompt": (
            "一位23岁高颜值中国千金纯欲御姐网红美女，冷艳明媚小脸与精致鼻梁，黑茶色柔顺长直发自然披肩，高级清冷淡妆配正红雾面唇，"
            "丰满巨乳、极致收腰的火辣沙漏曲线，上半身穿修身垂坠感白色真丝长袖衬衫（领口自然解开微露锁骨、下摆于纤腰处打结露出小蛮腰），"
            "下半身无任何裙子或外搭，仅穿高腰加档不透底防走光超薄油亮黑色连裤丝袜（泛细腻丝绸高光、完美贴合腰臀与大腿），"
            "背景为极简高级深暖灰现代轻奢墙面（无杂物绝不穿帮），高对比柔和室内侧光，正面直视镜头慵懒妩媚浅笑。"
        ),
    },
    {
        "id": 35,
        "slug": "35_kr_metallic_halter_grey_tights",
        "origin": "韩国",
        "style": "银灰光泽挂脖紧身短背心+高腰烟灰连裤丝袜+高跟鞋（无外搭）",
        "ref_video": B4_DIR / "10_BV1PSsm6rE4e_欧巴欧巴欧.mp4",
        "framing": "全身正面站姿，头顶到双脚高跟鞋完整入镜，平视略低机位",
        "prompt": (
            "一位22岁高颜值韩国女团C位气质网红美女，精致立体高级感猫系五官，高挑飒爽黑长直高马尾配轻薄龙须碎发，韩系精致微辣舞台淡妆，"
            "丰满巨乳、蜂腰翘臀与逆天大长腿，上半身穿银灰色微金属光泽深V挂脖露肩紧身短款露腰背心配细黑色颈链，"
            "下半身无任何裙子或外搭，仅穿高腰加档不透底防走光高级烟灰色油亮连裤丝袜配黑色细跟尖头高跟鞋，"
            "背景为极简高级冷灰蓝色微光现代摄影棚纯色墙面（极简干净防穿帮），轮廓光与柔和面光结合，正面直视镜头自信酷辣微笑。"
        ),
    },
    {
        "id": 36,
        "slug": "36_cn_winered_velvet_bustier_heisi",
        "origin": "中国",
        "style": "酒红丝绒桃心领抹胸短上衣+高腰油亮黑丝（无外搭）",
        "ref_video": B4_DIR / "04_BV1b6nu6bErN_包臀裙黑丝真的是绝搭！.mp4",
        "framing": "中景大腿中部以上正面站姿，人物饱满居中，平视略低机位",
        "prompt": (
            "一位23岁高颜值中国港风冷艳大美女，明艳大气鹅蛋脸与深邃眼眸，复古蓬松乌黑大波浪卷发，精致港风微辣红唇妆，"
            "丰满巨乳、腰细臀翘的顶级沙漏身材，上半身穿酒红色高级丝绒材质桃心领修身抹胸短款束腰上衣配纤细珍珠锁骨链，"
            "下半身无任何裙子或外搭，仅穿高腰加档不透底防走光超薄油亮黑色连裤丝袜（高腰塑形紧致、大腿泛迷人丝光），"
            "背景为极简暖金氛围光暗调高级轻奢纯色墙面（无多余家具防穿帮），暖调高质感人像光影，正面直视镜头风情迷人微笑。"
        ),
    },
    {
        "id": 37,
        "slug": "37_jp_zipper_crop_polkadot_heisi",
        "origin": "日本",
        "style": "雾霾蓝半拉链露锁骨紧身短T+高腰波点油亮黑丝（无外搭）",
        "ref_video": B3_DIR / "09_BV1gBwrzxECD_鱼骨胸衣2.0.mp4",
        "framing": "中景大腿中部以上正面站姿，人物饱满居中，平视机位",
        "prompt": (
            "一位22岁高颜值日本甜酷辣妹网红美女，俏皮精致小瓜子脸配清澈大眼，深栗色慵懒半扎丸子头配自然卷碎发，日系清透水光蜜桃妆，"
            "丰满巨乳、极致腰臀比的迷人身材，上半身穿雾霾蓝色超贴身罗纹针织半拉链短款长袖上衣（胸口拉链微微拉低露精致锁骨），"
            "下半身无任何裙子或外搭，仅穿高腰加档不透底防走光法式微闪细波点黑色连裤丝袜（贴合紧致腰臀与修长腿部），"
            "背景为极简干净浅米灰色现代室内纯色墙面（简洁干净防穿帮），柔和均匀自然窗光，正面看着镜头俏皮撩人浅笑。"
        ),
    },
    {
        "id": 38,
        "slug": "38_kr_maillard_squareneck_coffee_tights",
        "origin": "韩国",
        "style": "焦糖美拉德方领超紧身短上衣+高腰丝滑咖色连裤丝袜（无外搭）",
        "ref_video": B3_DIR / "10_BV1Bx1szhEnC_18岁自己扭腰.mp4",
        "framing": "中景大腿中部以上正面站姿，人物饱满居中，平视机位",
        "prompt": (
            "一位23岁高颜值韩国财阀轻熟御姐网红美女，精致立体高级感鹅蛋脸，中分顺滑深咖色法式慵懒长卷发，韩系高级裸粉光泽妆，"
            "丰满巨乳、细腰翘臀的极致曲线，上半身穿焦糖棕色美拉德风方领露锁骨超修身长袖露腰短上衣，"
            "下半身无任何裙子或外搭，仅穿高腰加档不透底防走光丝滑深咖啡色油亮连裤丝袜（高级感微光泽包裹饱满腰臀与修长双腿），"
            "背景为极简高级奶油杏色柔和自然光室内纯色墙面（无杂物绝不穿帮），温暖午后自然日光，正面直视镜头优雅自信浅笑。"
        ),
    },
    {
        "id": 39,
        "slug": "39_cn_apricot_halter_skin_tights",
        "origin": "中国",
        "style": "奶杏色挂脖针织紧身短背心+高腰油亮光泽肤色连裤丝袜（无外搭）",
        "ref_video": B3_DIR / "12_BV1uHn2z7EDS_扭腰舞.mp4",
        "framing": "中景大腿中部以上正面站姿，人物饱满居中，平视略低机位",
        "prompt": (
            "一位22岁高颜值中国纯欲甜辣舞蹈生网红美女，清透精致鹅蛋脸配水润笑眼，乌黑顺滑长直发用简约抓夹半盘起配耳边碎发，自然伪素颜水光妆，"
            "丰满巨乳、极细小蛮腰与饱满翘臀曲线，上半身穿奶杏色微镂空针织深V挂脖露肩露腰紧身短背心，"
            "下半身无任何裙子或外搭，仅穿高腰加档不透底防走光油亮丝光肉色/裸肤色连裤丝袜（呈现细腻高级丝绸反光与紧致腿部线条），"
            "背景为极简明亮浅白色练舞室镜面柔光纯色墙面（背景干净无杂物），均匀明亮柔和自然光，正面看着镜头明媚甜辣浅笑。"
        ),
    },
    {
        "id": 40,
        "slug": "40_jp_y2k_cutout_crop_glossy_heisi",
        "origin": "日本",
        "style": "暗黑Y2K镂空系带紧身长袖短上衣+高腰油亮黑丝（无外搭）",
        "ref_video": B4_DIR / "05_BV1gp1xzpEaH_兔宝：到底借不借.mp4",
        "framing": "中景大腿中部以上正面站姿，人物饱满居中，平视机位",
        "prompt": (
            "一位22岁高颜值日本暗黑甜酷Y2K辣妹网红美女，精致小巧猫系五官配精致下至眼妆，黑茶色姬发式顺滑长直发，微辣清透红润唇妆，"
            "丰满巨乳、细腰丰臀的火辣沙漏身材，上半身穿暗黑Y2K风黑色胸前小镂空系带超修身露腰长袖短上衣配细银色腰链，"
            "下半身无任何裙子或外搭，仅穿高腰加档不透底防走光超薄油亮黑色连裤丝袜（质感丝滑透亮、腰臀曲线极致吸睛），"
            "背景为极简微冷灰紫氛围光现代纯色墙面（背景干净防穿帮），高级棚拍立体柔光，正面直视镜头酷辣迷人微笑。"
        ),
    },
]


def _prepare_upload_image(path: Path) -> Path:
    """Compress >900KB PNGs to quality-95 JPEG for fast reliable RunningHub LoadImageFromUrl fetches."""
    if path.suffix.lower() == ".png" and path.stat().st_size > 900_000:
        from PIL import Image

        jpg_path = path.with_name(f"{path.stem}_upload.jpg")
        with Image.open(path) as im:
            im.convert("RGB").save(jpg_path, "JPEG", quality=95, optimize=True)
        return jpg_path
    return path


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
    """2065651452301078528 with lora1=2.0, lora2=2.0, lora3=1.2."""
    full_prompt = (
        f"breast curtain,pelvic curtain,\n"
        f"{item['framing']}，标准偏广人像镜头，真实高清时尚棚拍/手机原相机高级摄影质感，细腻真实皮肤肌理与自然发丝，高对比立体光影，绝无AI塑料感。"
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
        {"nodeId": "94", "fieldName": "strength_model", "fieldValue": "1.2"},
    ]


def build_scail2_fast_nodes(video_url: str, image_url: str, seconds: int, bounce: float = 0.80) -> list[dict[str, str]]:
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
    p = argparse.ArgumentParser(description="Account #2 Batch #4 — 10 Diverse Tops + High-Waist Pantyhose (No Outer Layer) + Bold Dances")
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
        assert any(n["nodeId"] == "94" and n["fieldName"] == "strength_model" and n["fieldValue"] == "1.2" for n in nodes)
        assert "连裤丝袜" in item["prompt"], f"Missing pantyhose in #{item['id']}"
        assert "无任何裙子或外搭" in item["prompt"], f"Missing no-outer-layer guard in #{item['id']}"

    if args.dry_run:
        durs = {x["id"]: x["full_seconds"] for x in selected}
        print(f"[DRY-RUN OK] {len(selected)}/10 Batch #4 verified (high-waist pantyhose no outer layer, lora=2/2/1.2, bounce=0.80, full durations={durs}).", flush=True)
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

    log(f"=== 启动 2 号 AI 账号第四批 10 条（多样上装 + 高腰不透底连裤丝袜无外搭 + 10条全新高动态热舞） -> {OUT_DIR} ===")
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
            log(f"\n--- [#{item['id']:02d}/40] [{item['origin']}] {item['style']} | 舞: {item['ref_video'].name} ({full_sec}s 原时长) ---")
            item_pts = 0.0
            t1, t2 = "", ""
            try:
                if not args.force and img_path.is_file() and img_path.stat().st_size > 50_000:
                    log(f"  [Step 1] 复用已有生图: {img_path.name}")
                else:
                    for attempt in range(1, 4):
                        try:
                            t1 = runner.submit(client, "2065651452301078528", build_2065_image_nodes(item), instance_type="default")
                            log(f"  [Step 1 try {attempt}] 2065651452301078528 提交 taskId={t1}")
                            r1 = runner.poll_and_download(client, t1, img_path)
                            p1 = float(r1.get("charged_points") or 0)
                            item_pts += p1
                            log(f"  [Step 1] 生图完成: {img_path.name} ({p1:.2f} pts)")
                            break
                        except Exception as err:
                            log(f"  [Step 1 WARN try {attempt}] {err}")
                            if attempt == 3:
                                raise
                            time.sleep(5)

                upload_img = _prepare_upload_image(img_path)
                for attempt in range(1, 4):
                    try:
                        img_url = runner.upload(client, upload_img)
                        vid_url = runner.upload(client, item["ref_video"])
                        t2 = runner.submit(
                            client,
                            "2076665141367066626",
                            build_scail2_fast_nodes(vid_url, img_url, seconds=full_sec, bounce=0.80),
                            instance_type="default",
                        )
                        log(f"  [Step 2 try {attempt}] SCAIL2-V3 极速动作迁移({full_sec}s, bounce=0.80)提交 taskId={t2}")
                        r2 = runner.poll_and_download(client, t2, vid_path)
                        p2 = float(r2.get("charged_points") or 0)
                        item_pts += p2
                        log(f"  [Step 2] 舞蹈成片完成: {vid_path} ({p2:.2f} pts)")
                        break
                    except Exception as err:
                        log(f"  [Step 2 WARN try {attempt}] {err}")
                        if attempt == 3:
                            raise
                        time.sleep(5)

                mem.record_publish({
                    "route": "dance",
                    "topic": f"AI2号B4-{item['origin']}-{item['style']}",
                    "outfit_tag": item["slug"],
                    "scene_tag": "minimal_indoor",
                    "reference_video": str(item["ref_video"]),
                    "output_path": str(vid_path),
                    "charged_points": round(item_pts, 2),
                    "task_ids": [x for x in (t1, t2) if x],
                    "notes": "Account #2 Batch #4 high-waist pantyhose no outer layer 2065(2/2/1.2)+SCAIL2-V3 bounce=0.80",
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

    log(f"\n=== ACCOUNT #2 BATCH #4 FINISHED: {ok_cnt}/{len(SLATE)} 成功，总消耗 {tot_pts:.2f} pts ===")


if __name__ == "__main__":
    main()
