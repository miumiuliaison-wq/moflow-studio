"""Generate 10 high-detail 1080x1920 adult glamour portraits via RunningHub 2065651452301078528.

LoRA settings: lora1=2.0 (breast_curtain), lora2=2.0 (adazbsr), lora3=1.2 (Z-Breast-Slider).
Covers: JK + black stockings, Gothic/Sweet Lolita, Rojita Jirai/Ryousangata, French lace lingerie sets,
modern silk cheongsam, and velvet corset mini dress.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.workflow_runner import WorkflowRunner

OUT_DIR = ROOT / "data" / "outputs" / "glamour_10_photos_gcup"

SLATE: list[dict[str, Any]] = [
    {
        "id": 1,
        "slug": "01_jk_white_sailor_glossy_heisi",
        "theme": "JK 白色修身水手服 + 藏青百褶超短裙 + 油亮黑丝",
        "prompt": (
            "一位22岁高颜值中国纯欲校园女神，精致立体鹅蛋脸与清澈水润桃花眼，黑茶色柔顺及腰大波浪长发配轻薄空气刘海，清透微醺蜜桃淡妆配水光豆沙红唇，"
            "丰满傲人上围、极致盈盈一握细腰与修长笔直美腿的绝美沙漏身材。"
            "身穿超修身纯白色长袖JK水手服上衣（贴合自然勾勒饱满胸型弧度，配深藏青色丝滑缎面大领结与双白线水手领），"
            "下搭高腰经典深藏青细褶JK超短百褶裙、高腰超薄透肉油亮黑色连裤丝袜（大腿呈现细腻丝绸反光高光）与黑色漆皮圆头玛丽珍小皮鞋。"
            "全身正面略微侧身站姿，头顶到双脚完整入镜，背景为午后柔和斜射日光的干净日系教室窗边浅米色墙面，自然光勾勒发丝与丝袜光泽，"
            "35mm全画幅人像定焦镜头实拍，细腻真实皮肤肌理与毛孔，自然生动眼神直视镜头甜美略带纯欲微笑，绝无AI塑料感。"
        ),
    },
    {
        "id": 2,
        "slug": "02_jk_open_cardigan_redplaid_heisi",
        "theme": "JK 敞开灰开衫 + 紧身解扣白衬衫 + 酒红格裙 + 过膝黑丝",
        "prompt": (
            "一位22岁高颜值韩国甜辣学姐风美女，白皙高级感瓜子脸与魅惑杏眼，深栗棕色低扎蓬松双马尾配颊边微卷龙须碎发，韩系清透纯欲裸粉水光妆，"
            "丰满迷人曲线、极细小蛮腰与饱满翘臀身材。"
            "身穿学院纯欲叠穿：浅灰色柔软针织V领开衫自然敞开滑落一侧香肩，内搭超贴身白色短袖JK衬衫（领口解开一颗扣子隐约显露深邃锁骨与饱满胸型轮廓，配酒红斜纹领带），"
            "下搭高腰酒红暗格纹JK迷你百褶裙，搭配蕾丝花边防滑高腰超薄油亮黑丝袜与复古深棕厚底乐福鞋。"
            "七分大腿以下至全身正面站姿，单手轻拨耳边碎发微微歪头，背景为极简暖白自然窗光高级现代室内浅灰墙面，柔和自然侧逆光，"
            "iPhone原相机与专业人像摄影融合的真实直出质感，细腻皮肤纹理，眼神撩人自信浅笑，无磨皮塑料感。"
        ),
    },
    {
        "id": 3,
        "slug": "03_lolita_gothic_black_burgundy_lace",
        "theme": "暗黑哥特洛丽塔（黑红丝绒蕾丝束腰洋装 + 黑色蕾丝过膝丝袜）",
        "prompt": (
            "一位23岁高颜值日系暗黑洋娃娃系冷艳美女，精致洋瓷般白皙立体小脸配深邃大眼与精致下至眼妆，乌黑蓬松双螺旋长卷发配黑色蕾丝珍珠发箍与酒红丝绒蝴蝶结，暗红丝绒雾面唇妆，"
            "极致丰满的G罩杯傲人巨乳、蕾丝鱼骨束腰勒出的纤细蜂腰与优雅沙漏曲线。"
            "身穿华丽精致的黑红配色哥特洛丽塔（Gothic Lolita）低胸方领鱼骨束腰收腰蓬蓬短裙洋装：黑色高级丝绒拼接酒红色缎面胸前交叉绑带、"
            "繁复精致黑色法式睫毛蕾丝花边领口与荷叶边泡袖、胸口点缀暗银十字架宝石吊坠与黑色丝绒蕾丝颈链，下摆撑起饱满华丽的层叠黑纱蕾丝蓬蓬裙，"
            "搭配超薄油亮黑色提花蕾丝边过膝丝袜与黑色漆皮交叉绑带高跟洛丽塔鞋。"
            "全身正面优雅站姿，背景为柔和暖金复古烛光氛围的极简深暖灰欧式暗调墙壁（背景简洁虚化突出人物），电影级高级柔和轮廓光，真实细腻肌肤质感，优雅冷艳又魅惑的眼神直视镜头。"
        ),
    },
    {
        "id": 4,
        "slug": "04_lolita_sweet_cream_pink_ribbon",
        "theme": "甜系纯欲奶油粉白洛丽塔（束腰方领缎面裙 + 透肉奶白丝）",
        "prompt": (
            "一位22岁高颜值日本软萌纯欲甜妹美女，圆润精致初恋鹅蛋脸配水灵清澈杏眼，浅亚麻栗色蓬松大波浪长卷发半扎奶白色真丝大蝴蝶结，日系粉嫩水光微醺红晕妆，"
            "反差感拉满的G罩杯超丰满巨乳、极致收腰的娇小傲人身材曲线。"
            "身穿高定质感甜系奶白配樱花粉洛丽塔（Sweet Lolita）低胸方领系带束腰短连衣裙：胸前细腻粉白提花缎面配立体珍珠纽扣与精致层叠白蕾丝花边、"
            "露锁骨柔和泡泡短袖、收腰鱼骨结构极致凸显G罩杯饱满上围与纤细腰身、裙摆为轻盈蓬松多层纱裙，"
            "下搭高腰透肉丝滑奶白色连裤丝袜（腿部泛柔润微光）与奶白色蝴蝶结漆皮粗跟玛丽珍鞋。"
            "全身正面甜美微侧站姿，双手轻提裙角俏皮灵动，背景为午后温暖阳光透过白色落地蕾丝纱帘洒入的极简奶油色法式房间，柔焦奶油自然光，真实细腻皮肤质感与发丝细节。"
        ),
    },
    {
        "id": 5,
        "slug": "05_rojita_black_pink_heartbuckle_heisi",
        "theme": "Rojita 经典黑粉地雷量产型（蕾丝心形扣衬衫 + 高腰背带短裙 + 油亮黑丝）",
        "prompt": (
            "一位22岁高颜值日本原宿甜辣地雷系（Jirai Kei / Rojita 风格）网红美女，精致小巧猫系瓜子脸配楚楚动人泪袋大眼妆，黑茶色姬发式顺滑长直发双侧扎精致黑粉缎带蝴蝶结配水钻发夹，水光樱桃红唇，"
            "极具冲击力的G罩杯丰满巨乳、极细腰身与修长美腿。"
            "身穿原版 Rojita 标志性黑粉量产型穿搭：柔雾樱花粉色修身荷叶边蕾丝娃娃领长袖上衣（胸前装饰黑色丝绒蝴蝶结配闪亮银色心形水钻搭扣与黑色蕾丝竖褶，紧身剪裁凸显G罩杯傲人饱满曲线），"
            "下搭高腰黑色双排银色心形扣荷叶边背带包臀百褶超短裙、高腰超薄油亮黑色连裤丝袜与黑色厚底水钻扣小皮鞋。"
            "全身正面站姿，一只手轻触颈侧精致黑色丝带颈链，背景为极简干净高级冷浅灰白日系室内墙面，均匀柔和自然散射光，真实高清人像实拍质感，细腻皮肤毛孔与衣料蕾丝纹理分明。"
        ),
    },
    {
        "id": 6,
        "slug": "06_rojita_dustypink_lace_dress_baisi",
        "theme": "Rojita 烟粉白蕾丝荷叶边露肩连衣短裙 + 透肉白丝",
        "prompt": (
            "一位22岁高颜值中韩混血感甜酷洋气美女，白皙立体小脸配迷人桃花眼，暖茶棕色微卷齐胸长发配空气刘海与两侧细丝带蝴蝶结，清透甜欲蜜桃妆，"
            "极其丰满的G罩杯傲人巨乳、纤细沙漏腰肢与圆润匀称双腿。"
            "身穿爆火 Rojita 甜欲风灰粉色拼接白色蕾丝荷叶边一字肩修身收腰连衣短裙：肩部精致白色镂空蕾丝花边自然微露香肩与锁骨、"
            "胸口立体心形珍珠水钻蝴蝶结与修身收腰设计将G罩杯饱满胸型与纤腰比例衬托到极致、下摆微蓬短裙配白色细蕾丝花边，"
            "搭配高腰透肉柔光白色连裤丝袜与奶白蝴蝶结细跟凉鞋/玛丽珍鞋。"
            "七分至全身正面站姿，微微倾身直视镜头露出纯欲甜美笑容，背景为柔和暖调自然窗光的极简浅米白轻奢室内纯色墙面，自然光影层次高级，真实高清摄影质感。"
        ),
    },
    {
        "id": 7,
        "slug": "07_lingerie_champagne_blacklace_heisi",
        "theme": "法式黑蕾丝香槟缎面文胸三角裤两件套 + 滑肩真丝睡袍 + 油亮黑丝",
        "prompt": (
            "一位23岁高颜值中国明艳港风性感御姐，精致立体鹅蛋脸与深邃魅惑眼眸，乌黑蓬松慵懒大波浪长卷发披散在肩头，高级微辣雾面正红唇妆，"
            "极具视觉冲击力的G罩杯傲人巨乳、极致细腰马甲线与丰满翘臀的顶级沙漏身材。"
            "身穿高级法式性感时尚内衣画报套装：精致黑色法式睫毛蕾丝拼接香槟金真丝聚拢文胸（完整承托并勾勒G罩杯饱满深邃弧度，肩带精致细巧）搭配同系列黑色蕾丝高腰修身三角裤，"
            "外披一件轻盈香槟色真丝长袖薄开衫自然滑落臂弯露出迷人香肩与锁骨，下搭高腰蕾丝花边超薄油亮黑色吊带过膝丝袜。"
            "大腿以上七分正面微侧站姿居中入镜，背景为傍晚暖金色落日余晖洒入的高级极简暗调轻奢卧室窗边墙面（简洁干净绝无杂物），暖金轮廓光勾勒发丝、真丝与细腻肌肤光泽，"
            "时尚杂志大片与真实原相机结合的高级人像摄影质感，真实细腻皮肤纹理，眼神慵懒妩媚直视镜头，绝无塑料感。"
        ),
    },
    {
        "id": 8,
        "slug": "08_lingerie_purewhite_lace_set_sunlit",
        "theme": "纯欲白色刺绣蕾丝文胸三角裤两件套 + 高腰透肉奶白丝",
        "prompt": (
            "一位22岁高颜值日本纯欲写真女神，清甜精致小鹅蛋脸与水润无辜杏眼，自然黑茶色柔顺微卷中长发散落肩颈，日系清透伪素颜微醺水光妆配樱花唇釉，"
            "惊艳反差感的G罩杯超丰满巨乳、极致盈盈细腰与纤细修长双腿。"
            "身穿高定纯欲白色法式立体花卉刺绣蕾丝文胸（精致白蕾丝与细缎带蝴蝶结完整包裹承托饱满G罩杯曲线）搭配同系列纯白色高腰荷叶边蕾丝三角裤，"
            "搭配高腰蕾丝边超薄透肉奶白色长筒丝袜，颈间戴一条纤细珍珠锁骨链。"
            "大腿中部以上七分正面站姿，自然舒展双肩微仰脸直视镜头露出纯欲温柔浅笑，背景为柔和明亮午后日光透过纯白薄纱落地窗帘的极简暖白少女卧室，"
            "柔润通透的自然逆光与漫射光，真实细腻肌肤毛孔与蕾丝刺绣细节清晰可见，高级日系私房时尚写真实拍质感，零AI塑料感。"
        ),
    },
    {
        "id": 9,
        "slug": "09_cheongsam_crimson_silk_keyhole_heisi",
        "theme": "新中式改良酒红真丝水滴镂空高开叉短旗袍 + 油亮黑丝",
        "prompt": (
            "一位23岁高颜值中国新中式冷艳妖娆大美女，古典精致丹凤桃花眼与绝美骨相鹅蛋脸，乌黑长发优雅盘成慵懒低发髻插一支精致白玉流苏步摇并垂落两缕微卷碎发，高级明艳复古红唇妆，"
            "极致丰满的G罩杯傲人巨乳、极细小蛮腰与惊艳腰臀比的顶级东方沙漏身材。"
            "身穿高级定制酒红色暗纹真丝改良修身包臀超短旗袍：传统立领配胸前精致水滴形小镂空与手工银丝盘扣（贴身真丝完美贴合G罩杯饱满立体弧度泛出细腻流光）、"
            "侧边高开叉修身包臀剪裁尽显修长美腿，下搭高腰超薄透肉油亮黑色连裤丝袜与黑色细带漆皮细高跟鞋。"
            "全身正面略微转胯站姿，尽显S型曲线美感，背景为柔和暖调光影的极简浅暖灰新中式素雅屏风墙面（简洁干净防穿帮），高端时尚人像摄影质感，真实细腻皮肤纹理，风情优雅迷人微笑。"
        ),
    },
    {
        "id": 10,
        "slug": "10_velvet_corset_bustier_lace_heisi",
        "theme": "法式暗黑丝绒桃心领束腰超短裙 + 细钻颈链 + 蕾丝边油亮黑丝",
        "prompt": (
            "一位22岁高颜值韩国财阀辣妹御姐，精致冷艳立体小脸与勾人猫眼，银灰挑染黑茶色蓬松大波浪长卷发自然披肩，韩系高级光泽红棕微辣妆，"
            "极具压迫感的G罩杯超丰满巨乳、鱼骨束腰勾勒的极致蜂腰与修长笔直大长腿。"
            "身穿2026爆火法式夜宴暗黑辣妹风黑色丝绒桃心领抹胸鱼骨束腰包臀超短连衣裙（深V桃心领与鱼骨立体剪裁极致凸显G罩杯饱满上围与优雅锁骨，"
            "腰侧细银色流苏水钻点缀），颈间戴一条细黑丝绒钻饰Choker，下搭高腰超薄油亮黑色连裤丝袜与黑色漆皮细跟尖头高跟鞋。"
            "全身正面微侧站姿，一手轻搭纤腰一手自然垂放，背景为微暖氛围侧光的高级暗灰现代极简轻奢墙面，强对比立体人像光影勾勒丝绒质感、肌肤光泽与黑丝反光，"
            "真实高清摄影直出质感，自信明艳魅惑微笑直视镜头，绝无AI塑料感。"
        ),
    },
]


def build_nodes(prompt: str, lora3: float = 1.2) -> list[dict[str, str]]:
    full_prompt = (
        "breast curtain,pelvic curtain,\n"
        f"{prompt}"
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
        {"nodeId": "94", "fieldName": "strength_model", "fieldValue": str(lora3)},
    ]


def main() -> None:
    p = argparse.ArgumentParser(description="Generate 10 high-detail 1080x1920 glamour photos")
    p.add_argument("--only", type=int, nargs="*", default=None)
    p.add_argument("--lora3", type=float, default=1.2)
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    selected = [x for x in SLATE if (not args.only or x["id"] in args.only)]
    for item in selected:
        nodes = build_nodes(item["prompt"], lora3=args.lora3)
        assert any(n["nodeId"] == "92" and n["fieldValue"] == "2.0" for n in nodes)
        assert any(n["nodeId"] == "93" and n["fieldValue"] == "2.0" for n in nodes)
        assert any(n["nodeId"] == "94" and n["fieldValue"] == str(args.lora3) for n in nodes)

    if args.dry_run:
        print(f"[DRY-RUN OK] {len(selected)} prompts verified (lora=2.0/2.0/{args.lora3}, 1080x1920).", flush=True)
        return

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = OUT_DIR / "batch_summary.json"
    runner = WorkflowRunner()
    results: list[dict[str, Any]] = []
    total_pts = 0.0

    with httpx.Client(timeout=180, trust_env=False) as client:
        for item in selected:
            out_img = OUT_DIR / f"{item['slug']}.png"
            if not args.force and out_img.is_file() and out_img.stat().st_size > 50_000:
                print(f"[{time.strftime('%H:%M:%S')}] [SKIP #{item['id']:02d}] 复用已有: {out_img.name}", flush=True)
                results.append({"id": item["id"], "slug": item["slug"], "theme": item["theme"], "path": str(out_img), "points": 0.0, "status": "REUSED"})
                continue

            pts = 0.0
            tid = ""
            for attempt in range(1, 4):
                try:
                    tid = runner.submit(client, "2065651452301078528", build_nodes(item["prompt"], lora3=args.lora3), instance_type="default")
                    print(f"[{time.strftime('%H:%M:%S')}] [#{item['id']:02d}/10 try {attempt}] {item['theme']} -> taskId={tid}", flush=True)
                    r = runner.poll_and_download(client, tid, out_img)
                    pts = float(r.get("charged_points") or 0)
                    total_pts += pts
                    print(f"[{time.strftime('%H:%M:%S')}] [#{item['id']:02d}/10 DONE] {out_img.name} ({pts:.2f} pts)", flush=True)
                    results.append({
                        "id": item["id"],
                        "slug": item["slug"],
                        "theme": item["theme"],
                        "prompt": item["prompt"],
                        "path": str(out_img),
                        "task_id": tid,
                        "points": round(pts, 2),
                        "status": "SUCCESS",
                    })
                    break
                except Exception as err:
                    print(f"[{time.strftime('%H:%M:%S')}] [WARN #{item['id']:02d} try {attempt}] {err}", flush=True)
                    if attempt == 3:
                        results.append({"id": item["id"], "slug": item["slug"], "theme": item["theme"], "status": "FAILED", "error": str(err)})
                    else:
                        time.sleep(4)

            summary_path.write_text(
                json.dumps({"completed": sum(1 for x in results if x["status"] in {"SUCCESS", "REUSED"}), "total_points": round(total_pts, 2), "items": results}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    print(f"\n=== ALL 10 GLAMOUR PHOTOS DONE: {len(results)}/10, total={total_pts:.2f} pts -> {OUT_DIR} ===", flush=True)


if __name__ == "__main__":
    main()
