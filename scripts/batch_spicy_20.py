"""Resumable 20-Video Batch Runner for Account #2 (Varied 22yo Adult Women, Glamour/Sexy Outfits + High-Bounce HD Motion Transfer).

Pipeline per video (01..20 from d:/末流/data/library/dances/spicy_passed/):
  1. Generate a distinct photorealistic 22-year-old adult woman full-body image via 2065651452301078528
     (Z-Breast-Slider=1.5, breast_curtain=1.0, adazbsr=0.65).
  2. Run HD dance motion transfer via 2076539122554019842 (Plus 48G, bounce=0.75, up to 10s).
  3. Automatically unpack MP4, skip already-completed items on restart, and log progress to batch_log.json.
"""
from __future__ import annotations
import json, sys, time
from datetime import datetime, timezone
from pathlib import Path
import cv2
import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.workflow_runner import WorkflowRunner, APPS

OUTFIT_PROMPTS = [
    ("酒红丝绸蕾丝吊带裙", "22岁中国年轻美女，大波浪黑色长卷发，精致清甜妆容，身穿酒红色修身真丝蕾丝边吊带短裙配黑丝与细高跟，站在温馨暖光现代卧室全身镜旁"),
    ("黑色蕾丝束腰紧身短裙", "22岁中国冷艳御姐美女，中分黑长直发，红唇淡烟熏妆，身穿黑色法式蕾丝拼接束腰短款上衣与高腰包臀短裙、微透黑丝，站在现代轻奢公寓客厅"),
    ("奶白纯欲蕾丝睡裙", "22岁中国甜美纯欲美女，浅棕微卷长发配空气刘海，水润蜜桃妆，身穿奶白色蕾丝花边修身吊带连衣裙配白丝，站在阳光柔和的浅色系卧室"),
    ("粉黑撞色紧身辣妹装", "22岁中国活力辣妹，高马尾黑长发，精致猫眼妆，身穿粉色紧身一字肩露锁骨针织短上衣与黑色百褶超短裙、过膝黑丝，站在时尚现代室内房间"),
    ("香槟金缎面挂脖短裙", "22岁中国优雅妩媚美女，侧分波浪卷发，精致韩系妆容，身穿香槟金色修身缎面挂脖露背短款连衣裙配肤色丝袜，站在柔和暖灯酒店房间"),
    ("黑色网纱拼接紧身连衣裙", "22岁中国明艳美女，微卷锁骨发，清透纯欲妆，身穿黑色修身网纱袖紧身包臀短裙配黑丝，站在极简现代灰白色系室内"),
    ("暗红丝绒吊带套装", "22岁中国港风美人，蓬松复古黑卷发，复古红唇，身穿暗红色修身丝绒吊带短款上衣与同色系短裙、透肉黑丝，站在暖黄氛围灯客厅"),
    ("纯白紧身一字肩毛衣裙", "22岁中国清纯甜辣美女，柔顺黑长直发，清淡裸妆，身穿纯白色修身一字肩露肩针织包臀短裙配黑丝，站在明亮自然光窗边卧室"),
    ("藏青学院风纯欲JK黑丝", "22岁中国甜美御姐，双马尾低扎微卷发，元气甜妆，身穿修身短款白衬衫、深色领结、超短格纹百褶裙与黑丝，站在明亮室内房间"),
    ("雾霾蓝蕾丝修身吊带裙", "22岁中国温柔妩媚美女，棕色大波浪长发，温柔豆沙妆，身穿雾霾蓝色修身蕾丝边缎面吊带短裙配白丝，站在现代北欧风卧室"),
    ("黑色皮革紧身抹胸短裙", "22岁中国酷飒辣妹，利落黑色直长发，精致欧美微醺妆，身穿黑色修身吊带皮质短款上衣与高腰短裙、透肉黑丝，站在时尚现代公寓"),
    ("藕粉真丝吊带居家套装", "22岁中国软萌纯欲美女，茶色大卷发，甜美粉嫩妆，身穿藕粉色修身真丝蕾丝边吊带背心与同款短裤配白丝，站在温馨暖光卧室"),
    ("墨绿缎面开叉包臀裙", "22岁中国高挑气质美女，复古黑长卷发，精致亮眼妆容，身穿墨绿色修身缎面吊带小开叉短裙配黑丝，站在轻奢现代室内"),
    ("黑色紧身针织镂空上衣", "22岁中国甜酷辣妹，挑染暗棕微卷发，清透纯欲妆，身穿黑色修身胸前小镂空长袖针织衫与超短百褶裙、黑丝，站在现代明亮卧室"),
    ("白色法式方领紧身短裙", "22岁中国初恋感美女，自然黑茶色波浪发，清纯淡妆，身穿白色法式修身方领蕾丝边短款连衣裙配透肉白丝，站在柔和窗光房间"),
    ("紫色缎面蕾丝吊带裙", "22岁中国魅惑甜美美女，黑长卷发自然披肩，水光清透妆，身穿烟紫色修身缎面蕾丝边吊带短裙配黑丝，站在暖调氛围卧室"),
    ("灰色紧身纯欲运动辣妹装", "22岁中国健康性感美女，高丸子头带颊边碎发，自然淡妆，身穿浅灰色修身短款挂脖紧身背心与高腰包臀短裙、白袜，站在明亮落地窗室内"),
    ("黑色法式蝴蝶结吊带短裙", "22岁中国精致甜辣美女，黑色大波浪长发，亮泽粉唇妆，身穿黑色修身细吊带蝴蝶结短款包臀裙配黑丝，站在现代轻奢卧室"),
    ("米白针织开衫内搭蕾丝吊带", "22岁中国温柔纯欲美女，柔顺棕色长发，自然清透妆容，身穿米白色修身半敞短款针织开衫内搭白色蕾丝吊带与深色短裙、黑丝，站在自然光卧室"),
    ("正红修身挂脖包臀短裙", "22岁中国明艳大方美女，黑色蓬松大卷发，明艳精致妆容，身穿正红色修身挂脖露肩包臀短裙配微透黑丝，站在现代简约暖光客厅"),
]


def video_duration_seconds(path: Path) -> float:
    cap = cv2.VideoCapture(str(path))
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        return frames / fps if fps > 0 and frames > 0 else 10.0
    finally:
        cap.release()


def build_char_nodes(prompt: str) -> list[dict[str, str]]:
    full_prompt = (
        f"全身照，正面平视机位，手机/微单真实直出摄影质感，自然生活光线，真实细腻皮肤纹理与发丝，无AI塑料感。"
        f"{prompt}。身材丰满火辣匀称，曲线突出，头顶到双脚完整入镜，正面看着镜头微笑。"
    )
    return [
        {"nodeId": "111", "fieldName": "value", "fieldValue": "false"},
        {"nodeId": "12", "fieldName": "text", "fieldValue": full_prompt},
        {"nodeId": "37", "fieldName": "width", "fieldValue": "1080"},
        {"nodeId": "37", "fieldName": "height", "fieldValue": "1920"},
        {"nodeId": "37", "fieldName": "batch_size", "fieldValue": "1"},
        {"nodeId": "92", "fieldName": "lora_name", "fieldValue": "breast_curtain.safetensors"},
        {"nodeId": "92", "fieldName": "strength_model", "fieldValue": "1.0"},
        {"nodeId": "93", "fieldName": "lora_name", "fieldValue": "adazbsr_v2_0075.safetensors"},
        {"nodeId": "93", "fieldName": "strength_model", "fieldValue": "0.65"},
        {"nodeId": "94", "fieldName": "lora_name", "fieldValue": "Z-Breast-Slider.safetensors"},
        {"nodeId": "94", "fieldName": "strength_model", "fieldValue": "1.5"},
    ]


def main() -> None:
    ref_dir = ROOT / "data" / "library" / "dances" / "spicy_passed"
    out_dir = ROOT / "data" / "outputs" / "spicy_batch_20"
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "batch_log.json"

    videos = sorted(ref_dir.glob("*.mp4"))[:20]
    if not videos:
        sys.exit(f"未在 {ref_dir} 找到参考舞蹈视频")

    runner = WorkflowRunner()
    records = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else {"items": []}
    done_map = {x["index"]: x for x in records.get("items", []) if x.get("status") == "completed"}

    print(f"[BATCH START] 共 {len(videos)} 条性感舞蹈批量生成，输出目录: {out_dir}", flush=True)

    with httpx.Client(timeout=180, trust_env=False) as client:
        for idx, ref_vid in enumerate(videos, 1):
            char_out = out_dir / f"{idx:02d}_char.png"
            dance_out = out_dir / f"{idx:02d}_dance.mp4"
            style_name, desc = OUTFIT_PROMPTS[(idx - 1) % len(OUTFIT_PROMPTS)]

            if dance_out.is_file() and dance_out.stat().st_size > 100_000:
                print(f"[{idx:02d}/20] 已完成，跳过: {dance_out.name}", flush=True)
                continue

            item_log = {
                "index": idx,
                "style": style_name,
                "ref_video": str(ref_vid),
                "char_path": str(char_out),
                "dance_path": str(dance_out),
                "started_at": datetime.now(timezone.utc).isoformat(),
            }
            try:
                pts = 0.0
                # Step 1: Full-body 22yo woman image
                if not char_out.is_file():
                    print(f"[{idx:02d}/20] 生成22岁全身图 ({style_name})...", flush=True)
                    tid_c = runner.submit(client, APPS["character"], build_char_nodes(desc), instance_type="default")
                    res_c = runner.poll_and_download(client, tid_c, char_out)
                    pts += res_c["charged_points"]
                    item_log["char_task_id"] = tid_c
                    print(f"  -> 全身图完成 ({res_c['charged_points']} 积分)", flush=True)

                # Step 2: HD Motion Transfer with higher bounce (0.75)
                dur = video_duration_seconds(ref_vid)
                target_sec = max(6, min(10, int(dur)))
                print(f"[{idx:02d}/20] 提交高清动作迁移 ({target_sec}s, bounce=0.75) <- {ref_vid.name}", flush=True)
                img_url = runner.upload(client, char_out)
                vid_url = runner.upload(client, ref_vid)
                nodes_d = runner.build_dance_nodes(img_url, vid_url, seconds=target_sec, bounce=0.75)
                tid_d = runner.submit(client, APPS["dance"], nodes_d, instance_type="plus")
                res_d = runner.poll_and_download(client, tid_d, dance_out)
                pts += res_d["charged_points"]
                item_log["dance_task_id"] = tid_d
                item_log["charged_points"] = round(pts, 2)
                item_log["status"] = "completed"
                item_log["finished_at"] = datetime.now(timezone.utc).isoformat()
                print(f"[{idx:02d}/20] 成片完成 -> {dance_out.name} (本条合计 {pts:.2f} 积分)", flush=True)
            except Exception as e:
                item_log["status"] = "failed"
                item_log["error"] = str(e)
                print(f"[{idx:02d}/20] 失败（继续下一条）: {e}", flush=True)

            done_map[idx] = item_log
            all_items = [done_map[k] for k in sorted(done_map)]
            total_pts = round(sum(float(x.get("charged_points", 0) or 0) for x in all_items), 2)
            completed_cnt = sum(1 for x in all_items if x.get("status") == "completed")
            log_path.write_text(
                json.dumps({"completed": completed_cnt, "total": len(videos), "total_charged_points": total_pts, "items": all_items}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            time.sleep(2)

    print(f"\n[BATCH DONE] 全部 20 条处理结束！查看目录: {out_dir}", flush=True)


if __name__ == "__main__":
    main()
