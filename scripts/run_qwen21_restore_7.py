"""Restore all 7 screenshots into clean, uncropped, full-body upright portraits using RunningHub 2102758266219864065 (QwenImage2.1 Image Editing) while preserving 100% of original person, outfit, and environment."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.workflow_runner import WorkflowRunner

OUT_DIR = ROOT / "data" / "outputs" / "qwen21_restored_7"
PREP_DIR = OUT_DIR / "inputs_cropped"
UPLOAD_BASE = Path(r"C:\Users\LENOVO\.gemini\antigravity\brain\1693da79-ea98-49af-aad0-9690714e7b1c\.user_uploaded")

TASKS: list[dict[str, Any]] = [
    {
        "id": 1,
        "slug": "01_night_puffer",
        "src": UPLOAD_BASE / "media_1796119773686_4d014d48.jpg",
        "crop": (0.045, 0.885),
        "prompt": (
            "仅以图1为唯一参考，严格保持图1中的女生五官长相、深棕双麻花辫发型、浅灰羽绒服、灰白条纹围巾、黑色短裤与炭黑丝袜、白色堆堆袜、黑色帆布鞋，"
            "以及夜晚路边柏油路、白色弯曲路灯红旗、暗夜建筑与右上角绿树枝叶的原有背景环境完全不变。"
            "彻底清除画面中所有手机界面图标、顶部菜单文字、左下角字幕、点赞评论按钮与水印；"
            "将人物模糊摆动的手臂修正为清晰的正面自然直立全身站姿（双臂放松垂于身侧，头顶到帆布鞋底完整清晰入镜），提升人物脸部与服装清晰度，保持原图夜晚真实手机实拍光线与质感。"
        ),
    },
    {
        "id": 2,
        "slug": "02_dark_jk_glasses",
        "src": UPLOAD_BASE / "media_1796119780902_272e0c6e.jpg",
        "crop": (0.045, 0.885),
        "prompt": (
            "仅以图1为唯一参考，严格保持图1中的女生五官长相、黑框圆眼镜、乌黑内扣短发、深灰针织V领开衫、白衬衫与黑色大蝴蝶结、灰白格纹JK百褶短裙、黑丝袜、奶白厚堆堆袜与米白厚底短靴，"
            "以及暗调深暖灰墙面、后方低矮墙台、左侧深色小铁艺栅栏与右侧灰色立柱的原有背景环境完全不变。"
            "彻底清除画面中央的半透明三角形播放按钮、搜同款JK制服套装弹窗、顶部菜单、右侧点赞栏与左下角所有文字水印；"
            "将略微运动模糊的姿态修正为清晰锐利的正面自然直立全身站姿（双臂放松自然垂于身侧，头顶到厚底靴底完整清晰入镜），保持原图暗调光线、色彩与真实手机实拍质感完全不变。"
        ),
    },
    {
        "id": 3,
        "slug": "03_bedroom_lolita",
        "src": UPLOAD_BASE / "media_1796119785535_de927c91.jpg",
        "crop": (0.045, 0.885),
        "prompt": (
            "仅以图1为唯一参考，严格保持图1中的女生五官长相、黑长直齐刘海发型、白色毛绒蕾丝粉飘带发箍、淡粉白层叠网纱荷叶边洛丽塔公主短裙、纯白色连裤丝袜，"
            "以及原有明亮少女卧室背景环境完全不变（包括卡通小熊花朵床单、床头粉色抱枕与毛绒公仔挂件、左侧白墙粉白卡通挂毯、右上方白色壁挂空调与插座、床头柜粉色玩偶和水杯）。"
            "彻底清除画面中搜同款公主裙弹窗、顶部菜单文字、右侧点赞收藏图标与左下角账号水印；"
            "保持人物站在床上的完整清晰正面全身自然站姿（双手放松自然微垂或轻提裙角，头顶到白丝双脚完整入镜），提升人物与服装清晰度，不改变原图卧室背景与明亮自然光。"
        ),
    },
    {
        "id": 4,
        "slug": "04_sofa_sailor_dots",
        "src": UPLOAD_BASE / "media_1796119789331_0f885086.jpg",
        "crop": (0.045, 0.885),
        "prompt": (
            "仅以图1为唯一参考，严格保持图1中的女生深棕黑色齐下巴短发、两侧白色毛绒球发饰、奶油白拼灰褐色条纹水手领卡通小熊小猫按扣开衫外套、乳白色细黑小波点连裤丝袜、右大腿白色蕾丝心形小腿环、黑色亮面一字扣玛丽珍皮鞋，"
            "以及浅灰墙面转角、身后铺着浅米色纯棉沙发巾的沙发、右侧白色卡通笑脸毛绒抱枕和浅色木地板的原有背景环境完全不变。"
            "完全去除脸部马赛克遮挡，自然还原补全一张与该女生发型气质高度协调的清甜可爱东亚年轻女性真实清晰五官（明亮水润双眼、精致小巧鼻梁、柔和淡粉腮红与自然甜美微笑）；"
            "彻底清除所有手机顶部菜单、右侧点赞栏与底部文字标签；将抬手动作调整为清晰的正面自然直立全身站姿（双臂放松自然垂于身侧，头顶到黑色玛丽珍鞋底完整入镜），保持原有客厅背景与柔和光线完全不变。"
        ),
    },
    {
        "id": 5,
        "slug": "05_catear_maid",
        "src": UPLOAD_BASE / "media_1796119792470_01567b96.jpg",
        "crop": (0.045, 0.885),
        "prompt": (
            "仅以图1为唯一参考，严格保持图1中的女生五官长相、黑色毛绒粉内耳猫耳发箍、乌黑双麻花辫与空气刘海、白蕾丝粉蝴蝶结颈链、淡粉白层叠荷叶边蝴蝶结无袖女仆迷你连衣裙、白色蕾丝花边裤边、白色过膝大腿丝袜，"
            "以及原有暖米色室内墙面与右后方米白色木门框的背景环境与柔和暖光完全不变。"
            "彻底清除搜同款连衣裙弹窗、抖音水印、顶部菜单、右侧点赞按钮与左下角所有文字；"
            "镜头自然略微向后拉远，在原有暖米色房间墙面与浅暖色木地板环境下向下完整补全为清晰的正面自然直立全身图（完整展现双腿、白色过膝丝袜与浅粉白色蝴蝶结玛丽珍平底鞋，双手自然轻垂身侧或轻搭腰侧，从猫耳头顶到鞋底完整入镜），严格不改变原人物与原有室内环境。"
        ),
    },
    {
        "id": 6,
        "slug": "06_alley_bob_skirt",
        "src": UPLOAD_BASE / "media_1796119796819_c8569dcf.jpg",
        "crop": (0.045, 0.885),
        "prompt": (
            "仅以图1为唯一参考，严格保持图1中的女生五官长相、深棕蓬松空气刘海齐下巴短发、奶鹅黄色双层娃娃领两粒扣泡泡袖绑带短开衫、白色打底背心、米白底棕粉蝴蝶碎花蛋糕迷你短裙、纯白色连裤丝袜、手腕细金色手链，"
            "以及原有午后金色暖阳斜照的乡村老砖窄巷、青石板地、斑驳土黄灰砖墙、老木柱与远处沐浴在阳光下的乡村老瓦房背景环境完全不变。"
            "彻底清除搜同款上衣弹窗、底部相关搜索条、顶部菜单与右侧所有点赞图标文字；"
            "将原图前倾弯腰姿态自然修正为面向镜头的近距离完整直立全身站姿（镜头自然略微后退，双臂放松自然轻垂身侧，完整展现头顶到脚穿米白色小皮鞋/小白鞋的双脚与青石板巷道地面），严格保持原人物五官、服装细节、老砖巷环境与午后金色阳光完全不变。"
        ),
    },
    {
        "id": 7,
        "slug": "07_room_tube_green",
        "src": UPLOAD_BASE / "media_1796119811857_4422cb72.jpg",
        "crop": (0.045, 0.870),
        "prompt": (
            "仅以图1为唯一参考，严格保持图1中的女生五官长相、栗棕色松散盘发与空气刘海、颈部细链绿色小翡翠玉坠项链、浅裸杏色横向细褶皱无肩带抹胸短款露脐上衣、高腰深墨绿色腰部荷叶边包臀迷你短裙、原图自然曲线身材，"
            "以及原有简约室内米白色衣柜门板、浅白墙面、右下角铺着米色褶皱布罩的矮柜与深炭灰色皮质手提包的背景环境完全不变。"
            "彻底清除左上角bilibili水印、人数提示、底部播放按钮与时间进度条；"
            "将双拳抬起半身画面自然向后拉远补全为清晰的正面自然直立全身站姿（双臂放松自然垂于身侧，向下自然延伸展示完整修长白皙双腿、浅裸色细带低跟单鞋与浅色木地板，头顶到双脚完整入镜），严格保持原人物五官、服装与原有室内衣柜背景光线完全不变。"
        ),
    },
]


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    PREP_DIR.mkdir(parents=True, exist_ok=True)
    runner = WorkflowRunner()
    summary_path = OUT_DIR / "batch_summary.json"
    results: list[dict[str, Any]] = []
    total_pts = 0.0

    with httpx.Client(timeout=240, trust_env=False) as client:
        for t in TASKS:
            out_img = OUT_DIR / f"{t['slug']}.png"
            if out_img.is_file() and out_img.stat().st_size > 100_000:
                print(f"[{time.strftime('%H:%M:%S')}] [SKIP #{t['id']:02d}] 复用已生成: {out_img.name}", flush=True)
                results.append({"id": t["id"], "slug": t["slug"], "path": str(out_img), "status": "REUSED", "points": 0.0})
                continue

            top_r, bot_r = t["crop"]
            inp_path = PREP_DIR / f"{t['slug']}_crop.jpg"
            with Image.open(t["src"]) as im:
                w, h = im.size
                im.crop((0, int(h * top_r), w, int(h * bot_r))).save(inp_path, quality=95)

            for attempt in range(1, 4):
                try:
                    up = runner.upload(client, inp_path)
                    nodes = [
                        {"nodeId": "470", "fieldName": "image", "fieldValue": up},
                        {"nodeId": "534", "fieldName": "text", "fieldValue": t["prompt"]},
                        {"nodeId": "13", "fieldName": "aspect_ratio", "fieldValue": "9:16 (Portrait Widescreen)"},
                        {"nodeId": "13", "fieldName": "megapixels", "fieldValue": "2"},
                    ]
                    tid = runner.submit(client, "2102758266219864065", nodes, instance_type="default")
                    print(f"[{time.strftime('%H:%M:%S')}] [#{t['id']:02d}/7 try {attempt}] {t['slug']} -> taskId={tid}", flush=True)
                    r = runner.poll_and_download(client, tid, out_img)
                    pts = float(r.get("charged_points") or 0)
                    total_pts += pts
                    print(f"[{time.strftime('%H:%M:%S')}] [#{t['id']:02d}/7 DONE] {out_img.name} ({pts:.2f} pts)", flush=True)
                    results.append({
                        "id": t["id"],
                        "slug": t["slug"],
                        "path": str(out_img),
                        "task_id": tid,
                        "points": round(pts, 2),
                        "status": "SUCCESS",
                    })
                    break
                except Exception as exc:
                    print(f"[{time.strftime('%H:%M:%S')}] [WARN #{t['id']:02d} try {attempt}] {exc}", flush=True)
                    if attempt == 3:
                        results.append({"id": t["id"], "slug": t["slug"], "status": "FAILED", "error": str(exc)})
                    else:
                        time.sleep(4)

            summary_path.write_text(
                json.dumps(
                    {
                        "completed": sum(1 for x in results if x["status"] in {"SUCCESS", "REUSED"}),
                        "total_points_this_run": round(total_pts, 2),
                        "items": results,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

    print(f"\n=== ALL 7 QWEN2.1 RESTORATIONS DONE: {len(results)}/7, this_run={total_pts:.2f} pts -> {OUT_DIR} ===", flush=True)


if __name__ == "__main__":
    main()
