"""RunningHub 国际版 (runninghub.ai) v2 OpenAPI 一键实测脚本
已内置从官网提取的精确 nodeId / fieldName：
- 2065651452301078528: 极致真实人像文生图（12:text 提示词，94:strength_model 为 Z-Breast-Slider 胸部权重）
- 2012848202482978818: 超高一致性一键换装（107:image 模特图，285:image 衣服图，223:value 提示词）
- 2076539122554019842: 动作迁移（高品质）zip（1031:image 人物图，1055:video 舞蹈视频，1063:value 帧数=秒×30+1，1072:value 抖胸幅度）

用法：
  $env:RUNNINGHUB_API_KEY="你的国际版APIKey"
  uv run python scripts/rh_quickstart.py character --bust 1.15 --out data/character_anchor.png
  uv run python scripts/rh_quickstart.py dress --character data/character_anchor.png --clothing data/outfit.jpg --out data/dressed.png
  uv run python scripts/rh_quickstart.py dance --character data/character_anchor.png --video data/ref_dance.mp4 --seconds 10 --out data/dance_out.mp4
"""
from __future__ import annotations
import argparse, json, mimetypes, os, sys, time, zipfile
from pathlib import Path
import httpx

SITE = "https://www.runninghub.ai"
DEFAULT_CHARACTER_APP = "2065651452301078528"
DEFAULT_DRESS_APP = "2012848202482978818"
DEFAULT_MOTION_APP = "2076539122554019842"

DEFAULT_PROMPT = (
    "全身照，平视机位，标准镜头，浅景深。一位20岁的中国甜美可爱女大学生，身高160cm娇小匀称比例，"
    "D罩杯自然丰满身材，肌肤白皙透亮，真实细腻皮肤纹理与自然发丝，清纯自然淡妆，水润粉色唇釉，"
    "眼神灵动甜美带笑意。黑色长直发微卷自然垂落肩头，轻薄空气刘海。身穿修身奶白色短款针织开衫"
    "与深色高腰百褶短裙、纯白及膝袜与乐福鞋。她自然站立在明亮整洁的现代室内舞蹈练习室中，"
    "头顶到双脚完整入镜，正面平视镜头，自然窗光均匀漫射，手机/微单真实直出摄影质感，无AI塑料感，无过度磨皮。"
)


def api_key() -> str:
    key = os.environ.get("RUNNINGHUB_API_KEY", "").strip()
    if not key:
        sys.exit("请先设置环境变量 RUNNINGHUB_API_KEY（RunningHub 国际版 API Key）")
    return key


def rh_upload_v2(client: httpx.Client, file_path: Path) -> str:
    key = api_key()
    mime = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    for attempt in range(5):
        try:
            with file_path.open("rb") as f:
                r = client.post(
                    SITE + "/openapi/v2/media/upload/binary",
                    files={"file": (file_path.name, f, mime)},
                    headers={"Authorization": "Bearer " + key},
                )
            r.raise_for_status()
            body = r.json()
            if str(body.get("code", "0")) != "0":
                raise RuntimeError(f"Upload failed: {body}")
            data = body.get("data") or body
            return str(data.get("download_url") or data.get("url") or data.get("fileName") or data)
        except httpx.HTTPError as e:
            if attempt == 4:
                raise
            print(f"  [上传重试 {attempt+1}/5] {file_path.name}: {e}")
            time.sleep(2)


def rh_submit_v2(client: httpx.Client, app_id: str, nodes: list[dict], instance_type: str = "default") -> str:
    key = api_key()
    payload = {
        "nodeInfoList": nodes,
        "instanceType": instance_type,
        "usePersonalQueue": "false",
    }
    for attempt in range(5):
        try:
            r = client.post(
                f"{SITE}/openapi/v2/run/ai-app/{app_id}",
                json=payload,
                headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
            )
            r.raise_for_status()
            body = r.json()
            task_id = body.get("taskId") or (body.get("data") or {}).get("taskId")
            if not task_id:
                raise RuntimeError(f"Submit failed: {body}")
            return str(task_id)
        except httpx.HTTPError as e:
            if attempt == 4:
                raise
            print(f"  [提交重试 {attempt+1}/5] {e}")
            time.sleep(2)


def poll_and_download(client: httpx.Client, task_id: str, out_path: Path) -> Path:
    key = api_key()
    print(f"[RunningHub v2] 跟踪任务 taskId={task_id}，等待云端生成...")
    for i in range(240):
        try:
            r = client.post(
                SITE + "/openapi/v2/query",
                json={"taskId": task_id},
                headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
            )
            r.raise_for_status()
            body = r.json()
        except httpx.HTTPError as e:
            print(f"  [重试] 查询网络抖动: {e}")
            time.sleep(5)
            continue
        state = body.get("status") or (body.get("data") or {}).get("status")
        if state in {"SUCCESS", "COMPLETED"}:
            results = body.get("results") or (body.get("data") or {}).get("results") or []
            if not results:
                raise RuntimeError(f"任务完成但无输出文件: {body}")
            url = results[0].get("url") or results[0].get("fileUrl")
            out_type = str(results[0].get("outputType") or "").lower()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            download_target = out_path.with_suffix(".zip") if (out_type == "zip" or ".zip" in url.lower()) else out_path
            for dl_try in range(5):
                try:
                    with client.stream("GET", url, follow_redirects=True) as resp:
                        resp.raise_for_status()
                        with download_target.open("wb") as f:
                            for chunk in resp.iter_bytes(256 * 1024):
                                f.write(chunk)
                    break
                except httpx.HTTPError as e:
                    if dl_try == 4:
                        raise
                    print(f"  [下载重试 {dl_try+1}/5] {e}")
                    time.sleep(3)
            if download_target.suffix.lower() == ".zip" and out_path.suffix.lower() != ".zip":
                with zipfile.ZipFile(download_target) as zf:
                    media_names = [n for n in zf.namelist() if Path(n).suffix.lower() in {".mp4", ".mov", ".png", ".jpg", ".jpeg", ".webp"}]
                    if media_names:
                        out_path.write_bytes(zf.read(media_names[0]))
                        print(f"[RunningHub v2] 已从 zip 解包主产物 -> {out_path}")
            usage = body.get("usage") or {}
            print(f"[RunningHub v2] 完成 -> {out_path} (usage={usage})")
            return out_path
        if state in {"FAILED", "FAIL", "CANCELLED"}:
            raise RuntimeError(f"云端任务失败: {body.get('errorMessage') or body.get('failedReason') or state}")
        if i % 4 == 0:
            print(f"  状态: {state} ({i * 5}s)...")
        time.sleep(5)
    raise TimeoutError(f"等待超时，taskId={task_id} 仍在运行")


def cmd_character(client: httpx.Client, prompt: str, bust: float, lora2: float, width: int, height: int, out: Path) -> None:
    nodes = [
        {"nodeId": "111", "fieldName": "value", "fieldValue": "false"},
        {"nodeId": "12", "fieldName": "text", "fieldValue": prompt},
        {"nodeId": "37", "fieldName": "width", "fieldValue": str(width)},
        {"nodeId": "37", "fieldName": "height", "fieldValue": str(height)},
        {"nodeId": "37", "fieldName": "batch_size", "fieldValue": "1"},
        {"nodeId": "92", "fieldName": "lora_name", "fieldValue": "breast_curtain.safetensors"},
        {"nodeId": "92", "fieldName": "strength_model", "fieldValue": "0.65"},
        {"nodeId": "93", "fieldName": "lora_name", "fieldValue": "adazbsr_v2_0075.safetensors"},
        {"nodeId": "93", "fieldName": "strength_model", "fieldValue": str(lora2)},
        {"nodeId": "94", "fieldName": "lora_name", "fieldValue": "Z-Breast-Slider.safetensors"},
        {"nodeId": "94", "fieldName": "strength_model", "fieldValue": str(bust)},
    ]
    task_id = rh_submit_v2(client, DEFAULT_CHARACTER_APP, nodes, instance_type="default")
    poll_and_download(client, task_id, out)


def cmd_dress(client: httpx.Client, character: Path, clothing: Path, prompt: str, out: Path) -> None:
    char_url = rh_upload_v2(client, character)
    cloth_url = rh_upload_v2(client, clothing)
    nodes = [
        {"nodeId": "107", "fieldName": "image", "fieldValue": char_url},
        {"nodeId": "285", "fieldName": "image", "fieldValue": cloth_url},
        {"nodeId": "223", "fieldName": "value", "fieldValue": prompt},
    ]
    task_id = rh_submit_v2(client, DEFAULT_DRESS_APP, nodes, instance_type="default")
    poll_and_download(client, task_id, out)


def cmd_dance(client: httpx.Client, character: Path, video: Path, seconds: int, bounce: float, out: Path) -> None:
    char_url = rh_upload_v2(client, character)
    vid_url = rh_upload_v2(client, video)
    frames = str(seconds * 30 + 1)
    nodes = [
        {"nodeId": "1031", "fieldName": "image", "fieldValue": char_url},
        {"nodeId": "1055", "fieldName": "video", "fieldValue": vid_url},
        {"nodeId": "1048", "fieldName": "value", "fieldValue": "30"},
        {"nodeId": "1049", "fieldName": "value", "fieldValue": "720"},
        {"nodeId": "1050", "fieldName": "value", "fieldValue": "1280"},
        {"nodeId": "1063", "fieldName": "value", "fieldValue": frames},
        {"nodeId": "1072", "fieldName": "value", "fieldValue": str(bounce)},
    ]
    task_id = rh_submit_v2(client, DEFAULT_MOTION_APP, nodes, instance_type="plus")
    poll_and_download(client, task_id, out)


def main() -> None:
    parser = argparse.ArgumentParser(description="RunningHub 国际版舞蹈闭环一键验证工具 (v2 OpenAPI)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_char = sub.add_parser("character", help="生成固定女大学生全身母版图 (2065651452301078528)")
    p_char.add_argument("--prompt", default=DEFAULT_PROMPT)
    p_char.add_argument("--bust", type=float, default=1.10, help="Z-Breast-Slider LoRA 权重（原默认 0.8，建议 1.0~1.3）")
    p_char.add_argument("--lora2", type=float, default=0.45, help="adazbsr 质感/美颜 LoRA 权重（调低可减少网红脸感，默认 0.45）")
    p_char.add_argument("--width", type=int, default=1080)
    p_char.add_argument("--height", type=int, default=1920)
    p_char.add_argument("--out", default="data/character_anchor.png")

    p_dress = sub.add_parser("dress", help="超高一致性一键换装 (2012848202482978818)")
    p_dress.add_argument("--character", required=True)
    p_dress.add_argument("--clothing", required=True)
    p_dress.add_argument("--prompt", default="让图一的人物穿上图二的衣服，保持人物五官、身材比例与自然真实光影完全一致")
    p_dress.add_argument("--out", default="data/dressed.png")

    p_dance = sub.add_parser("dance", help="高清动作迁移 Plus 48G (2076539122554019842)")
    p_dance.add_argument("--character", required=True)
    p_dance.add_argument("--video", required=True)
    p_dance.add_argument("--seconds", type=int, default=10, help="目标秒数（自动换算为 秒×30+1）")
    p_dance.add_argument("--bounce", type=float, default=0.35, help="抖胸幅度 0~1（默认 0.35）")
    p_dance.add_argument("--out", default="data/dance_out.mp4")

    p_poll = sub.add_parser("poll", help="断点续查已有 taskId 并下载结果（不重复扣费）")
    p_poll.add_argument("--task-id", required=True)
    p_poll.add_argument("--out", required=True)

    args = parser.parse_args()
    with httpx.Client(timeout=180, trust_env=False) as client:
        if args.cmd == "character":
            cmd_character(client, args.prompt, args.bust, args.lora2, args.width, args.height, Path(args.out))
        elif args.cmd == "dress":
            cmd_dress(client, Path(args.character), Path(args.clothing), args.prompt, Path(args.out))
        elif args.cmd == "dance":
            cmd_dance(client, Path(args.character), Path(args.video), args.seconds, args.bounce, Path(args.out))
        elif args.cmd == "poll":
            poll_and_download(client, args.task_id, Path(args.out))


if __name__ == "__main__":
    main()
